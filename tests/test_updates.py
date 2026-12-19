"""The update check and the installer download: what is taken from GitHub's answer, what is
refused, and how the installer is started."""

import hashlib
import http.client
import io
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from manual_assistant import __version__, updates
from manual_assistant.updates import Release, UpdateError

SETUP = b"MZ installer bytes " * 1000
SHA = hashlib.sha256(SETUP).hexdigest()
NAME = "manual-assistant-Setup-9.9.9.exe"
URL = "https://github.com/tyler-macinnis/manual-assistant/releases/download/v9.9.9/" + NAME
RELEASE = Release("9.9.9", URL, SHA, len(SETUP))


def asset(**changes) -> dict:
    listed = {
        "name": NAME,
        "size": len(SETUP),
        "digest": f"sha256:{SHA}",
        "browser_download_url": "https://evil.example/setup.exe",  # never used
    }
    return listed | changes


def answers(monkeypatch, body, seen=None):
    """GitHub answers every request with body: bytes, or an exception to raise."""

    def fake_open(request, timeout=None):
        if seen is not None:
            seen.append(request)
        if isinstance(body, Exception):
            raise body
        return io.BytesIO(body)

    monkeypatch.setattr(updates, "_open", fake_open)


def latest(monkeypatch, release) -> Release:
    answers(monkeypatch, json.dumps(release).encode())
    return updates.latest()


@pytest.mark.parametrize(
    ("text", "parsed"),
    [
        ("v0.4.0", (0, 4, 0)),
        ("10.20.30", (10, 20, 30)),
        ("0.4", None),
        ("v0.4.0-rc1", None),
        ("0.4.0\n", None),
        ("<b>1.2.3</b>", None),
        ("", None),
        ("v\uff11\uff10.0.0", None),  # fullwidth digits
        ("v1\u0660.0.0", None),  # Arabic-Indic zero
        ("1234567890.0.0", None),  # more digits than any version needs
        ("123456789.0.0", (123456789, 0, 0)),
    ],
)
def test_a_version_is_three_numbers_and_nothing_else(text, parsed):
    assert updates.parse(text) == parsed


def test_newer_compares_numbers_not_text():
    assert updates.newer("0.10.0", "0.9.9")
    assert not updates.newer("0.9.9", "0.10.0")
    assert not updates.newer(__version__)
    assert not updates.newer("not a version")


def test_latest_takes_only_the_version_the_digest_and_the_size(monkeypatch):
    seen = []
    answers(monkeypatch, json.dumps({"tag_name": "v9.9.9", "assets": [asset()]}).encode(), seen)
    assert updates.latest() == RELEASE  # the address is built here, not read from the answer
    (request,) = seen
    assert request.full_url == updates.LATEST
    assert request.full_url.startswith("https://api.github.com/repos/tyler-macinnis/")
    assert request.get_header("User-agent") == f"manual-assistant/{__version__}"
    assert request.data is None  # a GET: nothing is sent


@pytest.mark.parametrize(
    "listed",
    [
        asset(digest=None),  # an old release, from before GitHub listed digests
        asset(digest="sha256:" + "g" * 64),
        asset(digest="md5:" + "a" * 32),
        asset(size=0),
        asset(size="12"),
        asset(size=updates.MAX_SETUP + 1),
        asset(name="manual-assistant-9.9.9.exe"),  # the bare exe is not an installer
        "not an object",
    ],
)
def test_a_release_without_a_verifiable_installer_has_no_download(monkeypatch, listed):
    found = latest(monkeypatch, {"tag_name": "v9.9.9", "assets": [listed]})
    assert found == Release("9.9.9") and not found.url


@pytest.mark.parametrize("assets", [None, "text", 7, {"name": NAME}])
def test_assets_that_are_not_a_list_are_ignored(monkeypatch, assets):
    assert latest(monkeypatch, {"tag_name": "9.9.9", "assets": assets}) == Release("9.9.9")


@pytest.mark.parametrize(
    "release",
    [
        {"tag_name": "<script>alert(1)</script>"},
        {"tag_name": "v9.9.9/../../x"},
        {"tag_name": 9},
        {"tag_name": "v" + "9" * 5000 + ".0.0"},  # int() would refuse it, outside the handler
        {},
        ["v9.9.9"],
        "v9.9.9",
    ],
)
def test_an_answer_without_a_plain_version_is_refused(monkeypatch, release):
    with pytest.raises(UpdateError, match="names no version"):
        latest(monkeypatch, release)


@pytest.mark.parametrize(
    "body",
    [
        b"<html>rate limited</html>",
        urllib.error.URLError("offline"),
        TimeoutError("slow"),
        http.client.IncompleteRead(b"{"),  # cut mid-answer; not an OSError
        b"[" * 100_000,  # nested deep enough for a RecursionError
    ],
)
def test_github_unreachable_or_not_json_is_one_plain_message(monkeypatch, body):
    answers(monkeypatch, body)
    with pytest.raises(UpdateError, match="could not be asked"):
        updates.latest()


def test_download_keeps_the_file_github_lists(monkeypatch, tmp_path):
    seen, progress = [], []
    answers(monkeypatch, SETUP, seen)
    path = updates.download(RELEASE, tmp_path, progress.append)
    assert path == tmp_path / NAME and path.read_bytes() == SETUP
    assert seen[0].full_url == URL and progress[-1] == len(SETUP)


@pytest.mark.parametrize(
    "body",
    [
        SETUP[:-1] + b"!",  # same size, other bytes
        SETUP[:-1],  # cut short
        SETUP + b"more",  # longer than listed
        b"",
    ],
)
def test_download_deletes_a_file_that_is_not_the_listed_one(monkeypatch, tmp_path, body):
    answers(monkeypatch, body)
    with pytest.raises(UpdateError, match="not the file GitHub lists"):
        updates.download(RELEASE, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_download_stops_reading_past_the_listed_size(monkeypatch, tmp_path):
    read = []

    class Counted(io.BytesIO):
        def read(self, size=-1):
            read.append(len(chunk := super().read(size)))
            return chunk

    body = Counted(SETUP + b"x" * (8 << 20))
    monkeypatch.setattr(updates, "_open", lambda request, timeout=None: body)
    with pytest.raises(UpdateError):
        updates.download(RELEASE, tmp_path)
    assert sum(read) <= len(SETUP) + (2 << 20)  # a chunk or two past the size, not 8 MB


@pytest.mark.parametrize(
    "error",
    [ConnectionResetError("cut"), http.client.IncompleteRead(b"x" * 100, 1000)],
)
def test_a_download_that_breaks_leaves_no_file(monkeypatch, tmp_path, error):
    class Breaks(io.BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise error
            return super().read(100)

    monkeypatch.setattr(updates, "_open", lambda request, timeout=None: Breaks(SETUP))
    with pytest.raises(UpdateError, match="could not be downloaded"):
        updates.download(RELEASE, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_any_other_failure_mid_download_leaves_no_file(monkeypatch, tmp_path):
    def progress(done):
        raise RuntimeError("unexpected")

    answers(monkeypatch, SETUP)
    with pytest.raises(RuntimeError):
        updates.download(RELEASE, tmp_path, progress)
    assert list(tmp_path.iterdir()) == []


def test_redirects_stay_on_https():
    handler = updates._HttpsOnly()
    request = urllib.request.Request(URL)
    assert handler.redirect_request(request, None, 302, "Found", {}, "http://x/setup.exe") is None
    onward = handler.redirect_request(request, None, 302, "Found", {}, "https://x/setup.exe")
    assert onward.full_url == "https://x/setup.exe"


def test_kind_is_read_from_how_the_exe_sits(monkeypatch, tmp_path):
    assert updates.kind() == "source"  # the tests run from source
    exe = tmp_path / "manual-assistant.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert updates.kind() == "portable"
    (tmp_path / "unins000.exe").write_bytes(b"")  # the installer's uninstaller
    assert updates.kind() == "installed"


def test_install_runs_the_installer_without_questions(monkeypatch, tmp_path):
    seen = {}

    def popen(args, **kwargs):
        seen.update(args=args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", popen)
    setup, log = tmp_path / NAME, tmp_path / "update.log"
    updates.install(setup, log)
    assert seen["args"] == [str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log}"]
    # Otherwise the new exe would run from this one's unpack folder, which is being deleted.
    assert seen["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_the_installer_script_writes_the_name_the_app_looks_for():
    script = Path(__file__).parent.parent / "packaging" / "manual-assistant.iss"
    text = script.read_text(encoding="utf-8")
    name = updates.SETUP.format(version="{#AppVersion}").removesuffix(".exe")
    assert f"\nOutputBaseFilename={name}\n" in text
    assert "\nPrivilegesRequired=lowest\n" in text  # no admin rights, so the app can run it
    # After a silent install, which is an update, Setup starts the app again.
    assert "Flags: nowait skipifnotsilent" in text
