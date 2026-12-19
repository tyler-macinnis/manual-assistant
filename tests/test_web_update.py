"""The update notice, the Update button, Check now and the setting that turns the check off."""

import os
import tempfile
import threading
import time
from pathlib import Path

import pytest

from manual_assistant import __version__, updates
from manual_assistant.__main__ import main
from manual_assistant.updates import Release, UpdateError
from manual_assistant.web import create_app, update_page

from .fakes import FakeClient
from .web import browser, make_app

NEW = Release("9.9.9", updates.DOWNLOADS + "/v9.9.9/setup.exe", "0" * 64, 1000)
PAGES = ("/", "/library", "/history", "/settings")
# The real one, taken before the autouse fixture in conftest.py replaces it for every test.
CHECK_IN_BACKGROUND = update_page.Updater.check_in_background
FORM = {"ollama_url": "http://127.0.0.1:11434", "context_tokens": "8192", "max_pages": "0"}


@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(updates, "kind", lambda: "installed")
    monkeypatch.setattr(update_page, "SHOWN", 0)


def finished(updater, name: str = "update", timeout: float = 10) -> None:
    """Wait for the thread itself: its stage changes before it has done everything."""
    for thread in threading.enumerate():
        if thread.name == name:
            thread.join(timeout)
            assert not thread.is_alive(), f"the {name} thread did not finish"


def test_no_notice_until_a_newer_version_is_found(tmp_path):
    with make_app(tmp_path) as app:
        c = browser(app)
        for path in PAGES:
            assert 'id="update"' not in c.get(path).text, path
        assert c.get("/update").text.strip() == ""


def test_the_notice_is_on_every_page_and_says_how_this_copy_updates(tmp_path, monkeypatch):
    with make_app(tmp_path) as app:
        app.state.updates.release = NEW
        c = browser(app)
        for path in PAGES:
            html = c.get(path).text
            assert f"Version 9.9.9 is available. This is version {__version__}." in html, path
            assert f'href="{updates.RELEASES}"' in html, path
        assert "pipx reinstall manual-assistant" in html and 'action="/update"' not in html

        monkeypatch.setattr(updates, "kind", lambda: "portable")
        html = c.get("/").text
        assert "Download the installer from that page" in html and 'action="/update"' not in html

        monkeypatch.setattr(updates, "kind", lambda: "installed")
        html = c.get("/").text
        assert '<form method="post" action="/update">' in html and "Update now" in html
        assert f'name="csrf_token" value="{app.state.csrf}"' in html

        # A release with no installer GitHub lists a digest for: nothing to run, so no button.
        app.state.updates.release = Release("9.9.9")
        assert 'action="/update"' not in c.get("/").text


def test_update_downloads_runs_the_installer_and_stops_the_server(tmp_path, monkeypatch, installed):
    calls = []

    folders = []

    def download(release, folder, progress):
        # A new folder of its own, in the temp folder: nothing else can swap the file in it.
        assert folder.is_dir() and not any(folder.iterdir())
        assert folder.parent == Path(tempfile.gettempdir())
        assert folder.name.startswith(updates.TEMP_PREFIX)
        folders.append(folder)
        progress(400)
        return folder / "setup.exe"

    monkeypatch.setattr(updates, "download", download)
    monkeypatch.setattr(updates, "install", lambda setup, log: calls.append((setup, log)))
    with make_app(tmp_path) as app:
        updater = app.state.updates
        updater.release, updater.stop = NEW, lambda: calls.append("stopped")
        c = browser(app)
        r = c.post("/update", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"
        finished(updater)
        data = tmp_path / "data"
        # Installer first, then the server ends: the exe is free once this process is gone.
        assert calls == [(folders[0] / "setup.exe", data / "update.log"), "stopped"]
        folders[0].rmdir()
        html = c.get("/update").text
        assert "Installing version 9.9.9" in html and "hx-get" not in html  # the last poll
        c.post("/update")  # a second press while installing starts nothing
        assert len(calls) == 2


def test_the_notice_polls_while_the_installer_downloads(tmp_path):
    with make_app(tmp_path) as app:
        updater = app.state.updates
        updater.release, updater.stage, updater.done = NEW, "downloading", 400
        html = browser(app).get("/").text
        assert 'hx-get="/update" hx-trigger="every 1s" hx-swap="outerHTML"' in html
        assert '<progress id="update-progress" max="1000" value="400">' in html
        assert 'action="/update"' not in html


def test_a_failed_update_says_why_and_can_be_tried_again(tmp_path, monkeypatch, installed):
    stopped = []

    def download(release, folder, progress):
        seen.append(folder)
        raise UpdateError("The downloaded installer is not the file GitHub lists.")

    seen = []
    monkeypatch.setattr(updates, "download", download)
    monkeypatch.setattr(updates, "install", lambda *a: pytest.fail("ran an unverified installer"))
    with make_app(tmp_path) as app:
        updater = app.state.updates
        updater.release, updater.stop = NEW, lambda: stopped.append(1)
        c = browser(app)
        c.post("/update")
        finished(updater)
        html = c.get("/").text
        assert "is not the file GitHub lists" in html and "Try again" in html
        assert "hx-get" not in html.split('id="update"')[1].split(">")[0]  # no longer polling
        assert not stopped  # the app keeps running
        assert not seen[0].exists()  # the failed download's folder is removed


def test_an_unexpected_error_ends_the_download_stage(tmp_path, monkeypatch, installed):
    def download(release, folder, progress):
        raise ValueError("bad Content-Length")

    monkeypatch.setattr(updates, "download", download)
    with make_app(tmp_path) as app:
        updater = app.state.updates
        updater.release = NEW
        browser(app).post("/update")
        finished(updater)
        assert updater.stage == "failed" and "bad Content-Length" in updater.error
        assert "The update stopped" in updater.error
        assert "Try again" in browser(app).get("/").text


def test_an_installed_copy_without_a_verifiable_installer_says_why(tmp_path, installed):
    with make_app(tmp_path) as app:
        app.state.updates.release = Release("9.9.9")  # no installer with a listed digest
        html = browser(app).get("/").text
        assert "has no installer the app can check" in html and 'action="/update"' not in html
        assert "one click from now on" not in html


def test_the_check_at_start_says_nothing_when_it_fails(tmp_path, monkeypatch, capsys):
    def offline():
        raise UpdateError("offline")

    monkeypatch.setattr(updates, "latest", offline)
    with make_app(tmp_path) as app:
        CHECK_IN_BACKGROUND(app.state.updates)  # the real one, on its thread
        finished(app.state.updates, "update-check")
        assert app.state.updates.release is None
    assert capsys.readouterr() == ("", "")


def test_the_check_at_start_finds_a_newer_version(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "latest", lambda: NEW)
    with make_app(tmp_path) as app:
        CHECK_IN_BACKGROUND(app.state.updates)
        finished(app.state.updates, "update-check")
        assert app.state.updates.release == NEW


def test_update_does_nothing_for_a_copy_the_installer_did_not_install(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "download", lambda *a: pytest.fail("downloaded"))
    with make_app(tmp_path) as app:
        app.state.updates.release = NEW
        assert browser(app).post("/update", follow_redirects=False).status_code == 303
        assert app.state.updates.stage == ""


def test_update_needs_the_csrf_token(tmp_path, installed):
    with make_app(tmp_path) as app:
        app.state.updates.release = NEW
        c = browser(app)
        del c.headers["X-CSRF-Token"]
        for path in ("/update", "/update/check"):
            assert c.post(path).status_code == 403, path
        assert app.state.updates.stage == ""


def test_check_now_reports_on_the_settings_page(tmp_path, monkeypatch):
    with make_app(tmp_path) as app:
        c = browser(app)
        monkeypatch.setattr(updates, "latest", lambda: Release(__version__))
        html = c.post("/update/check").text  # follows the redirect to Settings
        assert "This is the latest version." in html and 'id="update"' not in html

        monkeypatch.setattr(updates, "latest", lambda: NEW)
        html = c.post("/update/check").text
        assert "Version 9.9.9 is available" in html and "This is the latest version." not in html

        def offline():
            raise UpdateError("offline")

        monkeypatch.setattr(updates, "latest", offline)
        r = c.post("/update/check", follow_redirects=False)
        assert r.headers["location"] == "/settings?checked=failed#updates"
        assert "GitHub could not be asked" in c.get(r.headers["location"]).text
        assert "9.9.9" in c.get("/").text  # a failed check keeps what the last one found


def test_an_older_or_equal_release_is_no_update(tmp_path, monkeypatch):
    with make_app(tmp_path) as app:
        for version in ("0.0.1", __version__):
            monkeypatch.setattr(updates, "latest", lambda version=version: Release(version))
            app.state.updates.check()
            assert app.state.updates.release is None


def test_the_setting_is_a_checkbox_saved_with_the_form(tmp_path):
    with make_app(tmp_path) as app:
        c = browser(app)
        assert app.state.lib.settings().update_check  # on unless turned off
        assert 'name="update_check" value="on" checked' in c.get("/settings").text
        c.post("/settings", data=FORM)  # an unticked checkbox is not sent
        assert not app.state.lib.settings().update_check
        assert 'name="update_check" value="on">' in c.get("/settings").text
        c.post("/settings", data=FORM | {"update_check": "on"})
        assert app.state.lib.settings().update_check


@pytest.mark.parametrize(("setting", "checks"), [(None, 1), ("off", 0), ("on", 1)])
def test_serve_checks_at_start_unless_the_setting_is_off(monkeypatch, capsys, setting, checks):
    seen = []
    monkeypatch.setattr("uvicorn.Server.run", lambda self, sockets=None: None)
    monkeypatch.setattr(update_page.Updater, "check_in_background", lambda self: seen.append(self))
    if setting:
        assert main(["settings", "--update-check", setting], FakeClient()) == 0
        assert f"Update check: {setting}" in capsys.readouterr().out
    assert main(["serve", "--no-browser"], FakeClient()) == 0
    assert len(seen) == checks


def test_create_app_alone_never_checks(tmp_path, monkeypatch):
    def checked(*args, **kwargs):
        pytest.fail("asked GitHub")

    monkeypatch.setattr(update_page.Updater, "check_in_background", checked)
    monkeypatch.setattr(update_page.Updater, "check", checked)
    with make_app(tmp_path) as app:
        c = browser(app)
        for path in PAGES:
            assert c.get(path).status_code == 200, path
        assert app.state.updates.release is None


def test_a_start_removes_old_downloads_only(tmp_path):
    old = Path(tempfile.mkdtemp(prefix=updates.TEMP_PREFIX))
    (old / "manual-assistant-Setup-9.9.9.exe").write_bytes(b"old")
    an_hour_ago = time.time() - 2 * 3600
    os.utime(old, (an_hour_ago, an_hour_ago))
    recent = Path(tempfile.mkdtemp(prefix=updates.TEMP_PREFIX))  # another copy, updating now
    theirs = tmp_path / "data" / "updates"  # a folder of the user's, in a --data folder
    theirs.mkdir(parents=True)
    (theirs / "firmware.pdf").write_bytes(b"%PDF-")
    try:
        with make_app(tmp_path):
            assert not old.exists()
            assert recent.is_dir() and (theirs / "firmware.pdf").is_file()
    finally:
        recent.rmdir()


def test_serve_gives_the_updater_a_way_to_stop_the_server(monkeypatch):
    seen = {}

    def run(self, sockets=None):
        seen["server"] = self
        seen["updater"].stop()  # what the update thread does once the installer is started
        seen["should_exit"] = self.should_exit

    original = create_app

    def spy(*args, **kwargs):
        app = original(*args, **kwargs)
        seen["updater"] = app.state.updates
        return app

    monkeypatch.setattr("manual_assistant.web.create_app", spy)
    monkeypatch.setattr("uvicorn.Server.run", run)
    assert main(["serve", "--no-browser"], FakeClient()) == 0
    assert seen["should_exit"] is True


def test_the_cli_flag_does_not_start_indexing(monkeypatch, capsys):
    from manual_assistant.library import Library

    monkeypatch.setattr(Library, "process", lambda *a, **k: pytest.fail("indexing started"))
    assert main(["settings", "--update-check", "off"], FakeClient()) == 0
    assert "Update check: off" in capsys.readouterr().out
