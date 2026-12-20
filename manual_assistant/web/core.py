"""What every page shares: the request guard, the CSRF check, templates, the shared
Library, the indexing thread and the first-run state."""

from __future__ import annotations

import contextlib
import hmac
import mimetypes
import queue
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .. import __version__, updates
from ..client import CONTEXT_TOKENS
from ..ingest import doc_name
from ..library import Library, Models

HERE = Path(__file__).parent
UPLOAD_LIMIT = 500 * 1024 * 1024  # bytes per upload request, so per PDF too
FORM_LIMIT = 64 * 1024  # bytes for any other POST
CSP = "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
# The source viewer runs PDF.js on an untrusted PDF. It may fetch only /pdf (a path source
# ignores the query), so it cannot read a page's CSRF token; the sandbox drops forms and
# popups. allow-same-origin stays: without it the module scripts and the worker would be
# cross-origin loads, and /pdf would have to let any site read it. {host} is the request's
# Host, which Guard has already limited to a local name and port.
VIEWER_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src http://{host}/pdf; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
    "sandbox allow-scripts allow-same-origin"
)
# A static file's own policy applies only when it runs as a worker or is opened as a page,
# never when a page loads it. The PDF.js worker parses untrusted PDFs: it may fetch nothing.
STATIC_CSP = "default-src 'none'"
SECURITY_HEADERS = {
    "content-security-policy": CSP,
    "x-content-type-options": "nosniff",
    # Not no-referrer: browsers then send "Origin: null" on form posts, which the guard refuses.
    "referrer-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
}
LOCAL_HOSTS = ("127.0.0.1", "localhost")
RELOAD = "Reload this page."
# The setup steps: a link for the user to follow; the app itself never requests it.
README = f"https://github.com/{updates.REPO}#set-up-the-models"
STOP_WAIT = 10.0  # seconds stop() waits for the indexer thread

# The Windows registry can map .js to text/plain, and nosniff would then block htmx.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")  # PDF.js; Python can map it to text/plain
mimetypes.add_type("text/css", ".css")

templates = Jinja2Templates(
    env=Environment(
        loader=FileSystemLoader(HERE / "templates"), autoescape=True, undefined=StrictUndefined
    )
)
templates.env.globals.update(
    CONTEXT_TOKENS=CONTEXT_TOKENS,
    README=README,
    VERSION=__version__,
    RELEASES=updates.RELEASES,
    update_kind=lambda: updates.kind(),  # looked up at each call, so a test can replace it
)

# The library words its messages for the command line; in the app the fix is a page or a
# button. Rewritten when a page is drawn, so answers already in history read the same way.
# tests/test_web_messages.py fails when a message in library.py is left with a command.
APP_WORDING = [
    (re.compile(p), r)
    for p, r in (
        (r"manual-assistant models --test", "Test in Settings"),
        (r": manual-assistant add FILE\.pdf", " on the Library page"),
        (r" ?(See the names: manual-assistant list|\(manual-assistant list\))", ""),
        (
            r"Choose one: manual-assistant settings --\S+ NAME \(see manual-assistant models\)",
            "Choose one in Settings",
        ),
        (
            r"manual-assistant settings --\S+ NAME \(see manual-assistant models\)",
            "choose one in Settings",
        ),
        (r" \(manual-assistant settings --\S+ NAME\)", " in Settings"),
        (r"for example: manual-assistant settings --\S+ ", "for example: "),
        # Bounded: this runs on untrusted text, and an unbounded lazy group is quadratic on it.
        (r"manual-assistant remove ([^\n,]{1,300}), then", r"remove \1 on the Library page, then"),
        (r"run the command again", "use Try again"),
    )
]


def for_app(text: str) -> str:
    """A message with its command-line fix replaced by the app's. Always a plain str, never
    one marked safe, so autoescape still applies to the untrusted text in it."""
    for pattern, replacement in APP_WORDING:
        text = pattern.sub(replacement, text)
    return str(text)  # drops a safe-string subclass


templates.env.filters["app"] = for_app


def same(given: str, token: str) -> bool:
    return hmac.compare_digest(given.encode(), token.encode())


class Guard:
    """Outermost ASGI layer. A local server is reachable from any page in the browser, so
    every request is checked here, in this order, before a route or the body is touched:
    Host, method, Origin, Content-Length, the CSRF header on multipart, size.
    Refusals are fixed text that echoes nothing back."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        static = scope["path"].startswith("/static/")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if static:
                    headers["content-security-policy"] = STATIC_CSP
                # Only when unset, so a page (the source viewer) can send its own policy.
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
                if not static:
                    headers.setdefault("cache-control", "no-store")
            await send(message)

        refusal = await self._refusal(scope, receive)
        if refusal:
            await refusal(scope, receive, send_with_headers)
        else:
            await self.app(scope, receive, send_with_headers)

    async def _refusal(self, scope: Scope, receive: Receive) -> Response | None:
        headers = Headers(scope=scope)
        host = headers.get("host", "")
        name, _, port = host.partition(":")
        if name not in LOCAL_HOSTS or not (port == "" or port.isdigit()):
            # DNS rebinding: a foreign name that resolves to this machine.
            return PlainTextResponse("Open the address that manual-assistant serve printed.", 400)
        method = scope["method"]
        if method in ("GET", "HEAD"):
            return None
        if method != "POST":
            return PlainTextResponse("Only GET and POST are used here.", 405)
        if headers.get("origin") != f"http://{host}":
            return PlainTextResponse(RELOAD, 403)
        length = headers.get("content-length", "")
        if not length.isdigit():
            return PlainTextResponse("Send the request with a Content-Length.", 411)
        multipart = headers.get("content-type", "").startswith("multipart/form-data")
        # Uploads must carry the header, so a forged upload is refused before it is read.
        if multipart and not same(headers.get("x-csrf-token", ""), self.token):
            return PlainTextResponse(RELOAD, 403)
        if int(length) > (UPLOAD_LIMIT if multipart else FORM_LIMIT):
            # Read and dropped, so the browser gets this answer, not a reset connection.
            while (await receive()).get("more_body"):
                pass
            if multipart:
                mb = UPLOAD_LIMIT // (1024 * 1024)
                text = f"That upload is over {mb} MB. Add the files a few at a time."
            else:
                text = "That request is too large."
            return PlainTextResponse(text, 413)
        return None


async def check_csrf(request: Request) -> None:
    """App-wide dependency: a POST carries the token as a header (htmx) or as the
    csrf_token field of a urlencoded form (plain forms). Multipart needs the header."""
    if request.method in ("GET", "HEAD"):
        return
    token = request.app.state.csrf
    if same(request.headers.get("x-csrf-token", ""), token):
        return
    if request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
        form = await request.form()
        if same(str(form.get("csrf_token", "")), token):
            return
    raise HTTPException(403, RELOAD)


def render(request: Request, template: str, status_code: int = 200, **context) -> Response:
    """A template with the CSRF token, for base.html and csrf_field(), and the update notice's
    state, for _update.html."""
    state = request.app.state
    return templates.TemplateResponse(
        request,
        template,
        {"csrf": state.csrf, "update": state.updates, **context},
        status_code=status_code,
    )


@contextmanager
def locked(request: Request) -> Iterator[Library]:
    """The request handlers' Library. One sqlite connection, so one handler at a time."""
    with request.app.state.lock:
        yield request.app.state.lib


class Indexer:
    """Adds, removes and processes in order on one thread with its own Library, so a long
    read or embed never holds the request lock and a remove cannot race an add.

    add(), remove() and stop() cut embedding at the next batch, so an upload does not wait
    for a long document; the next job's process() resumes the saved batches.
    shortcut: an upload still queued when the app stops is dropped (add it again); record
    a row at upload time if that ever matters.
    """

    def __init__(self, lib: Library) -> None:
        self.lib = lib
        self.progress: dict[str, tuple[str, int, int]] = {}  # name -> (stage, done, total)
        self.refused: list[tuple[str, str]] = []  # refusals that leave no failed row
        self.note = ""  # why vectors could not be built, or why a job stopped
        self.queued: list[str] = []  # names of uploads whose job has not started
        self._jobs: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._lock = threading.Lock()
        self._removing = 0  # remove jobs queued and not yet started
        self._stopping = False
        self._thread = threading.Thread(target=self._run, name="indexer", daemon=True)
        self._thread.start()

    @property
    def busy(self) -> bool:
        # Counted by put(), so a page rendered right after a submit already shows busy.
        return self._jobs.unfinished_tasks > 0

    def add(self, filename: str, source: bytes | Path) -> None:
        """A Path is an upload's own file: the job deletes it, whatever happens."""
        with self._lock:
            self.queued.append(doc_name(filename))
        self._jobs.put(lambda: self._add(filename, source))

    def remove(self, name: str | None) -> None:
        """None removes every document. Waits behind queued adds, but cuts the embedding
        in progress at its next batch; the remove job then resumes it."""
        with self._lock:
            self._removing += 1
        self._jobs.put(lambda: self._remove(name))

    def process(self) -> None:
        self._jobs.put(self._process)

    def wait(self, timeout: float = 30) -> None:
        deadline = time.monotonic() + timeout
        while self.busy:
            if time.monotonic() > deadline:
                raise TimeoutError("The indexer is still busy.")
            time.sleep(0.01)

    def stop(self) -> bool:
        """Drop the queued jobs, cut embedding at the next batch, and wait for the thread.
        True if it ended: a read in progress cannot be cut and may outlast the wait."""
        self._stopping = True
        with contextlib.suppress(queue.Empty):
            while True:
                self._jobs.get_nowait()
                self._jobs.task_done()
        self._jobs.put(None)
        self._thread.join(timeout=STOP_WAIT)
        return not self._thread.is_alive()

    def _stop(self) -> bool:
        return self._stopping or self._removing > 0 or bool(self.queued)

    def _run(self) -> None:
        while (job := self._jobs.get()) is not None:
            self.progress = {}
            try:
                job()
            except Exception as exc:  # noqa: BLE001 - the thread must outlive a failed job
                self.note = f"Indexing stopped: {exc}"
            finally:
                self._jobs.task_done()
        self._jobs.task_done()

    def _progress(self, name: str, stage: str, done: int, total: int) -> None:
        self.progress[name] = (stage, done, total)

    def _add(self, filename: str, source: bytes | Path) -> None:
        with self._lock:
            self.queued.remove(doc_name(filename))
        try:
            info = self.lib.add(source, filename, self._progress)
        finally:
            if isinstance(source, Path):
                # Open in another program on Windows: create_app deletes it later.
                with contextlib.suppress(PermissionError):
                    source.unlink(missing_ok=True)
        # A refused replacement or a second name for the same file leaves no failed row.
        if info.status == "failed" and not any(
            d.name == info.name and d.sha256 == info.sha256 for d in self.lib.documents()
        ):
            self.refused.append((info.name, info.error))
        self._process()

    def _remove(self, name: str | None) -> None:
        with self._lock:
            self._removing -= 1
        for doc in self.lib.documents():
            if name is None or doc.name == name:
                self.lib.remove(doc.name)
        self._process()  # resume the embedding this remove cut

    def _process(self) -> None:
        self.note = self.lib.process(self._progress, self._stop)


@dataclass
class Setup:
    state: str  # "" (nothing to set up) | "down" | "no-models" | "choose"
    address: str
    error: str = ""  # from llama.cpp: untrusted
    installed: list[str] = field(default_factory=list)  # from llama.cpp: untrusted
    missing: list[str] = field(default_factory=list)  # "chat", "embedding"
    gone: list[str] = field(default_factory=list)  # chosen models the server does not offer


def setup_state(lib: Library, found: Models | None = None) -> Setup:
    """What the first-run panel says: llama.cpp down, no models, or a model not chosen.
    found: lib.models() when the caller already has it, so llama.cpp is asked once."""
    found, settings = found or lib.models(), lib.settings()
    if found.error:
        return Setup("down", settings.server_url, found.error)
    installed = list(dict.fromkeys(found.chat + found.embed))
    if not installed:
        return Setup("no-models", settings.server_url)
    missing = [
        kind
        for kind, model in (("chat", settings.chat_model), ("embedding", settings.embed_model))
        if not model
    ]
    # Every library that used Ollama starts here: llama.cpp knows its models by other names.
    chosen = dict.fromkeys(m for m in (settings.chat_model, settings.embed_model) if m)
    gone = [model for model in chosen if model not in installed]
    state = "choose" if missing or gone else ""
    return Setup(state, settings.server_url, "", installed, missing, gone)
