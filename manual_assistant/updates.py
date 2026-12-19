"""The update check against GitHub Releases, and installing the update it finds.

The only code that contacts anything but the llama.cpp address: one GET for the latest release
when the app starts (Settings turns that off) or when asked on the Settings page, and the
installer's download when the user presses Update. Nothing about the library is sent."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import __version__

REPO = "tyler-macinnis/manual-assistant"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download"
# Each download gets its own folder of this name in the user's temp folder, private to the user
# and unique, so nothing else can swap the verified file before it runs.
TEMP_PREFIX = "manual-assistant-update-"
# The installer's name in a release: scripts/package.py and packaging/manual-assistant.iss use
# it too.
SETUP = "manual-assistant-Setup-{version}.exe"
CHECK_TIMEOUT = 5.0
DOWNLOAD_TIMEOUT = 30.0  # per read, not for the whole file
MAX_ANSWER = 1 << 20  # bytes of GitHub's answer that are read
MAX_SETUP = 1 << 30  # a listed size above this is not believed

# ASCII digits only, and few of them: int() refuses over 4300 digits, outside any handler.
_VERSION = re.compile(r"v?(\d{1,9})\.(\d{1,9})\.(\d{1,9})", re.ASCII)
_DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
_HEADERS = {"User-Agent": f"manual-assistant/{__version__}"}  # GitHub refuses a request without


class UpdateError(Exception):
    """Why a check or an update did not happen, worded for the page."""


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """GitHub redirects a download to its file host; nothing may redirect to plain http."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            return None  # the 3xx surfaces as an HTTPError
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# The system's proxy settings apply here, unlike for llama.cpp: no document text goes this way.
_open = urllib.request.build_opener(_HttpsOnly).open


@dataclass(frozen=True)
class Release:
    version: str  # "0.4.0": digits and dots only, so it is safe to show and to put in a path
    url: str = ""  # the installer's address; "" when the release has no installer to verify
    sha256: str = ""
    size: int = 0


def parse(version: str) -> tuple[int, ...] | None:
    """'v0.4.0' or '0.4.0' as (0, 4, 0); None for anything else."""
    match = _VERSION.fullmatch(version)
    return tuple(int(part) for part in match.groups()) if match else None


def newer(version: str, current: str = __version__) -> bool:
    found, mine = parse(version), parse(current)
    return bool(found and mine and found > mine)


def kind() -> str:
    """How this copy was installed: "installed" by the installer, "portable" for the bare exe,
    "source" for pipx, uv or a checkout. Only an installed copy can update itself."""
    if not getattr(sys, "frozen", False):
        return "source"
    # The installer puts its uninstaller beside the exe.
    return "installed" if (Path(sys.executable).parent / "unins000.exe").exists() else "portable"


def latest(timeout: float = CHECK_TIMEOUT) -> Release:
    """The latest release on GitHub. Everything in the answer is untrusted: only a version of
    digits, a SHA-256 and a size are taken from it, and the download address is built here."""
    request = urllib.request.Request(
        LATEST,
        headers={
            **_HEADERS,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with _open(request, timeout=timeout) as response:
            data = json.loads(response.read(MAX_ANSWER))
    # HTTPException: a connection cut mid-answer (IncompleteRead) is not an OSError.
    # RecursionError: deeply nested JSON, which a broken or hostile proxy could send.
    except (OSError, http.client.HTTPException, ValueError, RecursionError) as exc:
        raise UpdateError(
            "GitHub could not be asked for the latest version. Check the connection, then "
            "try again."
        ) from exc
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if not isinstance(tag, str) or not parse(tag):
        raise UpdateError("GitHub's answer names no version. Try again later.")
    version = tag.removeprefix("v")
    name = SETUP.format(version=version)
    assets = data.get("assets")
    for asset in assets if isinstance(assets, list) else []:
        if not isinstance(asset, dict) or asset.get("name") != name:
            continue
        digest, size = asset.get("digest"), asset.get("size")
        match = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
        if match and isinstance(size, int) and 0 < size <= MAX_SETUP:
            return Release(version, f"{DOWNLOADS}/{tag}/{name}", match[1], size)
    return Release(version)


def download(
    release: Release, folder: Path, progress: Callable[[int], None] = lambda done: None
) -> Path:
    """Save the release's installer in folder. The file is kept only when its size and
    SHA-256 are the ones GitHub lists for it; otherwise it is deleted and UpdateError says why."""
    path = folder / SETUP.format(version=release.version)
    sha, done = hashlib.sha256(), 0
    try:
        request = urllib.request.Request(release.url, headers=_HEADERS)
        with _open(request, timeout=DOWNLOAD_TIMEOUT) as response, path.open("wb") as out:
            # One chunk past the listed size is enough to know the file is not the listed one.
            while done <= release.size and (chunk := response.read(1 << 20)):
                out.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                progress(min(done, release.size))
    except (OSError, http.client.HTTPException) as exc:
        path.unlink(missing_ok=True)
        raise UpdateError(
            "The update could not be downloaded. Check the connection, then try again."
        ) from exc
    except BaseException:
        path.unlink(missing_ok=True)  # never leave part of an installer behind
        raise
    if done != release.size or sha.hexdigest() != release.sha256:
        path.unlink(missing_ok=True)
        raise UpdateError(
            "The downloaded installer is not the file GitHub lists for this release, so it "
            "was not run. Try again, or download it from the releases page."
        )
    return path


def install(setup: Path, log: Path) -> None:
    """Start the installer without questions. It waits for this app to exit, replaces the
    exe and starts the new version; what it did is written to log."""
    subprocess.Popen(
        [str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log}"],
        # Without this the new exe would take over this one's PyInstaller unpack folder,
        # which is deleted when this app exits.
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),  # outlives this console
        close_fds=True,
    )
