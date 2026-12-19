"""The app: server-rendered pages over the library, served on this computer only."""

from __future__ import annotations

import contextlib
import secrets
import socket
import sys
import threading
import time
import webbrowser
from collections.abc import Iterator
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp

from .. import __version__
from ..client import LLMClient
from ..library import ORPHAN_AGE, Library, LibraryError
from . import ask_page, library_page, settings_page, update_page, viewer_page
from .core import HERE, STOP_WAIT, Guard, Indexer, check_csrf

PORT = 8765
PORTS = 20  # tried in turn: 8765 to 8784


class _App(FastAPI):
    def build_middleware_stack(self) -> ASGIApp:
        # Outside Starlette's error middleware too, so a 500 also gets the security headers.
        return Guard(super().build_middleware_stack(), self.state.csrf)


def create_app(data: str | Path | None = None, client: LLMClient | None = None) -> FastAPI:
    """The app on one data folder. Opens three Library objects there, one per thread of
    work, so neither indexing nor a chat call holds the lock that page requests take."""
    lib = Library(data, client)
    app = _App(
        docs_url=None,  # the built-in docs pages load scripts from a CDN
        redoc_url=None,
        openapi_url=None,
        # No telemetry: FastAPI can export to OpenTelemetry, and an environment
        # variable can switch that on.
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
        dependencies=[Depends(check_csrf)],
    )
    app.state.csrf = secrets.token_urlsafe(32)  # one per process; no cookie
    app.state.lib, app.state.lock = lib, threading.Lock()
    app.state.ask_lib, app.state.ask_lock = Library(lib.data, client), threading.Lock()
    app.state.indexer = Indexer(Library(lib.data, client))
    app.state.uploads = uploads = lib.data / "uploads"
    uploads.mkdir(exist_ok=True)
    for file in uploads.iterdir():
        # Left by a crash or a stop. A recent one may be another serve's, still queued there.
        if time.time() - file.stat().st_mtime > ORPHAN_AGE:
            with contextlib.suppress(PermissionError):
                file.unlink(missing_ok=True)
    app.state.jobs = {}
    app.state.updates = update_page.Updater(lib.data)  # checks nothing until serve() asks
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    for page in (ask_page, library_page, settings_page, update_page, viewer_page):
        app.include_router(page.router)

    @app.exception_handler(HTTPException)
    def _refused(_request: Request, exc: HTTPException) -> PlainTextResponse:
        return PlainTextResponse(str(exc.detail), exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    def _invalid(_request: Request, _exc: RequestValidationError) -> PlainTextResponse:
        return PlainTextResponse("Reload this page and try again.", 400)

    app.state.indexer.process()  # queued re-chunks, missing vectors, interrupted work
    return app


def close(app: FastAPI) -> None:
    if app.state.indexer.stop():  # a read still running keeps its Library until it ends
        app.state.indexer.lib.close()
    app.state.ask_lib.close()
    app.state.lib.close()


def bind_local(first: int = PORT, count: int = PORTS) -> socket.socket:
    """A listening socket on 127.0.0.1, on the first free port from first. Bound here,
    not by uvicorn, so there is no gap between finding a free port and taking it."""
    for port in range(first, first + count):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if sys.platform == "win32":
            # Without it Windows lets another program bind the same port alongside.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            # Lets a restart reuse the port while the last run's connections sit in TIME_WAIT;
            # a live listener still refuses the bind.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            sock.close()
            continue
        sock.listen()
        return sock
    raise LibraryError(
        f"Ports {first} to {first + count - 1} are all taken. Stop another "
        "manual-assistant serve (Ctrl+C in its window), then run it again."
    )


def _config(app: FastAPI, port: int) -> uvicorn.Config:
    """How the app is served, by serve() and by the self-test."""
    return uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        access_log=False,
        proxy_headers=False,
        server_header=False,
        log_level="warning",
    )


@contextlib.contextmanager
def _window_title(title: str) -> Iterator[None]:
    """Name the console window while the app runs; a double-clicked exe shows its path there.
    shortcut: Windows only, where the exe is; other terminals keep their title."""
    if sys.platform != "win32":
        yield
        return
    import ctypes

    kernel32 = ctypes.windll.kernel32
    old = ctypes.create_unicode_buffer(1024)
    had = kernel32.GetConsoleTitleW(old, len(old))  # 0 without a console
    kernel32.SetConsoleTitleW(title)
    try:
        yield
    finally:
        if had:  # PowerShell does not put its own title back
            kernel32.SetConsoleTitleW(old.value)


def serve(
    data: str | Path | None = None, client: LLMClient | None = None, browser: bool = True
) -> int:
    """Run the app until Ctrl+C. Raises LibraryError for a folder or port it cannot use."""
    app = create_app(data, client)
    try:
        sock = bind_local()
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        taken = f"  ({PORT} was taken)" if port != PORT else ""
        print(
            f"Manual assistant {__version__}\n\n"
            f"  Open      {url}{taken}\n"
            f"  Library   {app.state.lib.data}\n"
            "  Stop      Ctrl+C, or close this window\n",
            flush=True,
        )
        if browser:
            webbrowser.open(url)
        server = uvicorn.Server(_config(app, port))
        # An update ends the server as Ctrl+C does, so the installer can replace the exe.
        app.state.updates.stop = lambda: setattr(server, "should_exit", True)
        if app.state.lib._update_check():  # not settings(): that may wait for llama.cpp
            app.state.updates.check_in_background()
        # On Ctrl+C uvicorn shuts down, then raises it again: that is a normal stop here.
        with sock, _window_title("Manual assistant"), contextlib.suppress(KeyboardInterrupt):
            server.run(sockets=[sock])
        # progress too: the start-up job is busy for a moment with nothing to index.
        if app.state.indexer.busy and app.state.indexer.progress:
            print(
                f"Stopping: waiting up to {STOP_WAIT:.0f} seconds for the document being "
                "indexed. It continues the next time the app starts.",
                flush=True,
            )
    finally:
        close(app)
    print("Stopped.", flush=True)
    return 0
