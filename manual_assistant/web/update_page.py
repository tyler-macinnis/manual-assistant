"""The update notice on every page, and the Update button behind it."""

from __future__ import annotations

import contextlib
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from .. import updates
from ..library import ORPHAN_AGE
from .core import render

router = APIRouter()

SHOWN = 2.5  # seconds "Installing" stays up before the server ends: over two polls of the notice


class Updater:
    """What the notice shows, and the download behind Update. One per app."""

    def __init__(self, data: Path) -> None:
        self.log = data / "update.log"  # what the last installer run did
        self.release: updates.Release | None = None  # set only when newer than this version
        self.stage = ""  # "" | "downloading" | "installing" | "failed"
        self.done = 0  # bytes downloaded
        self.error = ""
        self.stop: Callable[[], None] = lambda: None  # ends the server; serve() sets it
        self._lock = threading.Lock()
        # Left by the last update (its installer was running, so it could not go then) or by a
        # download the app was closed on. Only old ones: another copy may be updating now.
        for folder in Path(tempfile.gettempdir()).glob(updates.TEMP_PREFIX + "*"):
            with contextlib.suppress(OSError):
                if time.time() - folder.stat().st_mtime > ORPHAN_AGE:
                    shutil.rmtree(folder, ignore_errors=True)

    def check(self) -> None:
        """Ask GitHub now. Raises UpdateError when it cannot be asked."""
        found = updates.latest()
        if self.stage not in ("downloading", "installing"):  # those keep their release
            self.release = found if updates.newer(found.version) else None

    def check_in_background(self) -> None:
        """The check at start: the app never waits for it, and a failure says nothing."""

        def quietly() -> None:
            # Offline, or GitHub is down: the next start asks again.
            with contextlib.suppress(updates.UpdateError):
                self.check()

        threading.Thread(target=quietly, name="update-check", daemon=True).start()

    def start(self) -> None:
        """Download the installer and run it, on a thread. A second press changes nothing."""
        with self._lock:
            release = self.release
            if self.stage in ("downloading", "installing") or not (release and release.url):
                return
            self.stage, self.done, self.error = "downloading", 0, ""
        threading.Thread(target=self._run, args=(release,), name="update", daemon=True).start()

    def _run(self, release: updates.Release) -> None:
        folder = None
        try:
            folder = Path(tempfile.mkdtemp(prefix=updates.TEMP_PREFIX))
            setup = updates.download(release, folder, self._progress)
            self.stage = "installing"
            time.sleep(SHOWN)
            updates.install(setup, self.log)
        except Exception as exc:  # noqa: BLE001 - the notice must never stay on "downloading"
            if folder:
                shutil.rmtree(folder, ignore_errors=True)
            # The error first: a poll that sees "failed" must also see why.
            if isinstance(exc, updates.UpdateError):
                self.error = str(exc)
            else:
                self.error = f"The update stopped: {exc}. Try again, or download the installer."
            self.stage = "failed"
            return
        self.stop()  # the installer replaces the exe once this process is gone

    def _progress(self, done: int) -> None:
        self.done = done


@router.get("/update")
def notice(request: Request) -> Response:
    """The polled notice: progress while the installer downloads."""
    return render(request, "_update.html")


@router.post("/update")
def update(request: Request) -> Response:
    if updates.kind() == "installed":  # nothing else has an installer to run over itself
        request.app.state.updates.start()
    return RedirectResponse("/", 303)


@router.post("/update/check")
def check(request: Request) -> Response:
    """Check now, from Settings. The answer is a fixed word, so the page shows fixed text;
    #updates scrolls to it, at the foot of a long page."""
    try:
        request.app.state.updates.check()
    except updates.UpdateError:
        return RedirectResponse("/settings?checked=failed#updates", 303)
    return RedirectResponse("/settings?checked=ok#updates", 303)
