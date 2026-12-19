"""The app's shared parts: vendored htmx, templates, static files, the indexer, the
first-run state and the local socket."""

import hashlib
import json
import re
import socket
import threading
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest
from jinja2 import StrictUndefined

from manual_assistant.client import SERVER_URL
from manual_assistant.library import LibraryError
from manual_assistant.pdfgen import make_pdf
from manual_assistant.web import bind_local, close, core, create_app
from manual_assistant.web.core import setup_state, templates

from .fakes import FakeClient
from .test_library import SECTIONS
from .web import add_doc, browser, make_app

WEB = Path(core.__file__).parent
STATIC = WEB / "static"
VOLTS = make_pdf([["1 Ratings", "The widget runs at up to 12 volts."]], outline=[("1 Ratings", 0)])
SCAN = make_pdf([[]])


def render(template: str, **context) -> str:
    request = SimpleNamespace(url=SimpleNamespace(path="/library"))
    context = {"update": SimpleNamespace(release=None)} | context  # no newer version found
    return templates.env.get_template(template).render(request=request, csrf="TOKEN", **context)


class Tags(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


# Vendored htmx and PDF.js

VENDORED = {  # file -> (package, version, how the file names its version, licence)
    "htmx.min.js": ("htmx.org", "2.0.11", b'version:"2.0.11"', "0BSD"),
    "pdf.min.mjs": ("pdfjs-dist", "6.5.438", b'"6.5.438"', "Apache-2.0"),
    "pdf.worker.min.mjs": ("pdfjs-dist", "6.5.438", b'"6.5.438"', "Apache-2.0"),
}


def test_vendored_files_match_vendor_json():
    entries = json.loads((STATIC / "vendor.json").read_text())
    assert sorted(e["file"] for e in entries) == sorted(VENDORED)
    for entry in entries:
        name, version, marker, licence = VENDORED[entry["file"]]
        data = (STATIC / entry["file"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], entry["file"]
        assert (entry["name"], entry["version"], entry["license"]) == (name, version, licence)
        assert marker in data, entry["file"]
        assert entry["url"] == f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz"
        assert entry["archive_integrity"].startswith("sha512-")
    assert (STATIC / "pdf.js-LICENSE").read_text().lstrip().startswith("Apache License")


def test_pdfjs_has_no_eval_and_no_scripting_is_shipped_or_used():
    for name in ("pdf.min.mjs", "pdf.worker.min.mjs"):
        text = (STATIC / name).read_text(encoding="utf-8")
        assert not re.search(r"\bFunction\s*\(", text) and "eval(" not in text, name
    assert "isEvalSupported" not in (STATIC / "pdf.min.mjs").read_text(encoding="utf-8")
    # PDF scripting lives only in pdf.min.mjs's annotation layer, which the viewer never builds.
    assert "enableScripting" not in (STATIC / "pdf.worker.min.mjs").read_text(encoding="utf-8")
    viewer = (STATIC / "viewer.js").read_text(encoding="utf-8")
    assert "AnnotationLayer" not in viewer and "enableScripting" not in viewer
    assert "enableXfa: false" in viewer and "useWasm: false" in viewer
    assert not [p.name for p in STATIC.iterdir() if "sandbox" in p.name or p.suffix == ".wasm"]


def test_htmx_config_turns_off_eval_scripts_and_inline_styles():
    tags = Tags(render("base.html")).tags
    (meta,) = [a for t, a in tags if t == "meta" and a.get("name") == "htmx-config"]
    config = json.loads(meta["content"])
    assert config["allowEval"] is False
    assert config["allowScriptTags"] is False
    assert config["selfRequestsOnly"] is True
    assert config["includeIndicatorStyles"] is False  # an inline <style> the CSP would block
    assert config["allowNestedOobSwaps"] is False
    # Refusals (a stale token, a too-large upload) are shown in the target, not dropped.
    assert {"code": "[45]..", "swap": True, "error": True, "swapOverride": "innerHTML"} in (
        config["responseHandling"]
    )


def test_base_page_shell():
    html = render("base.html")
    tags = Tags(html).tags
    assert ("html", {"lang": "en"}) in tags
    (body,) = [a for t, a in tags if t == "body"]
    assert json.loads(body["hx-headers"]) == {"X-CSRF-Token": "TOKEN"}
    assert [a["src"] for t, a in tags if t == "script"] == ["/static/htmx.min.js"]
    assert [a["href"] for t, a in tags if t == "link"] == ["/static/app.css", "/static/icon.ico"]
    assert ("a", {"class": "skip", "href": "#main"}) in tags
    assert ("main", {"id": "main"}) in tags
    assert ("a", {"href": "/library", "aria-current": "page"}) in tags
    assert ("a", {"href": "/"}) in tags  # only the current page is marked
    assert "Answers only from the PDFs you load" in html


def test_csrf_field_macro():
    template = templates.env.from_string(
        '{% from "_macros.html" import csrf_field with context %}{{ csrf_field() }}'
    )
    assert template.render(csrf="T&K") == '<input type="hidden" name="csrf_token" value="T&amp;K">'


# Escaping rules, checked in the source of every template and module of the app

TEMPLATES = sorted((WEB / "templates").glob("*.html"))
SOURCES = [*TEMPLATES, *sorted(WEB.glob("*.py")), STATIC / "app.css", STATIC / "viewer.js"]
FORBIDDEN = [
    r"\|\s*safe",
    r"Markup",
    r"autoescape\s*=\s*False",
    r"\{%-?\s*autoescape",
    r"\bstyle\s*=",
    r"<style",
    r"hx-on",
    r"hx-boost",
    r"hx-push-url",
    r"hx-swap-oob",
    r"\bon[a-z]+\s*=\s*[\"']",
    r"(src|href|action)\s*=\s*[\"']?\s*(https?:)?//",
    r"url\(\s*[\"']?\s*(https?:)?//",
    r"javascript:",
]


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_source_lint(path):
    text = path.read_text(encoding="utf-8")
    for pattern in FORBIDDEN:
        assert not re.search(pattern, text), (path.name, pattern)


def test_viewer_js_lint():
    """The app's own script writes text only through textContent and loads nothing remote."""
    text = (STATIC / "viewer.js").read_text(encoding="utf-8")
    for pattern in (
        r"innerHTML",
        r"outerHTML",
        r"insertAdjacentHTML",
        r"document\.write",
        r"\beval\b",
        r"\bFunction\s*\(",
        r"setAttribute\(\s*[\"']style",
        r"https?:",
        r"[\"'`]//",  # a protocol-relative URL
    ):
        assert not re.search(pattern, text), pattern


SCRIPT_TAGS = {  # template -> its one script tag; no other template has one, none inline
    "base.html": '<script src="/static/htmx.min.js">',
    "viewer.html": '<script type="module" src="/static/viewer.js">',
}


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: p.name)
def test_template_lint(path):
    text = path.read_text(encoding="utf-8")
    for match in re.finditer(r"<script\b[^>]*>", text, re.IGNORECASE):
        assert match.group() == SCRIPT_TAGS.get(path.name), path.name
    # A value in an attribute is double-quoted, so text cannot end the attribute; the one
    # exception is hx-headers, whose JSON (by tojson) has its quotes escaped.
    for match in re.finditer(r"=\s*(?!\")\{\{|='[^']*\{\{[^']*'", text):
        assert match.group().startswith('=\'{{ {"X-CSRF-Token"'), (path.name, match.group())


def test_environment_escapes_and_fails_on_missing_values():
    assert templates.env.autoescape is True
    assert templates.env.undefined is StrictUndefined


# Static files


def test_static_types_and_paths(tmp_path):
    with make_app(tmp_path) as app:
        c = browser(app)
        js = c.get("/static/htmx.min.js")
        assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
        assert c.get("/static/app.css").headers["content-type"].startswith("text/css")
        for path in (
            "/static/%2e%2e/core.py",
            "/static/..%2fcore.py",
            "/static/%2e%2e%2f__init__.py",
        ):
            assert c.get(path).status_code == 404, path


# The app's Library objects


def test_three_libraries_on_one_folder(tmp_path):
    with make_app(tmp_path) as app:
        s = app.state
        libs = [s.lib, s.ask_lib, s.indexer.lib]
        assert len({id(lib) for lib in libs}) == 3
        assert {lib.data for lib in libs} == {tmp_path / "data"}
        assert s.lock is not s.ask_lock
        assert s.jobs == {}


def test_telemetry_is_off_even_when_the_environment_asks(tmp_path, monkeypatch):
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    with make_app(tmp_path) as app:
        config = app._telemetry
        assert not any(config[k] for k in ("tracing", "metrics", "logs", "auto_configure"))


# Indexer


class BlockingClient(FakeClient):
    """Embedding waits for release, and records what the indexer reported meanwhile."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.release = threading.Event()
        self.indexer = None
        self.seen: list[dict] = []

    def embed(self, model, texts):
        if self.indexer is not None:
            self.seen.append(dict(self.indexer.progress))
        self.release.wait(10)
        return super().embed(model, texts)


def test_indexer_adds_with_progress_and_vectors(tmp_path):
    client = BlockingClient()
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed")
        indexer = client.indexer = app.state.indexer
        indexer.add("widget manual.pdf", VOLTS)
        assert indexer.busy  # at once, before the job has run
        client.release.set()
        indexer.wait()
        assert not indexer.busy
        assert client.seen[0]["widget_manual"] == ("reading", 1, 1)
        assert indexer.progress["widget_manual"] == ("embedding", 1, 1)
        (doc,) = app.state.lib.documents()
        assert (doc.name, doc.status, doc.embedded) == ("widget_manual", "ready", True)
        assert indexer.note == "" and indexer.refused == []


def test_indexer_refusals_without_a_failed_row(tmp_path):
    with make_app(tmp_path) as app:
        indexer = app.state.indexer
        add_doc(app, "m", VOLTS)
        add_doc(app, "m", SCAN)  # a refused replacement keeps the old file
        add_doc(app, "copy", VOLTS)  # the same file under a second name
        add_doc(app, "scan", SCAN)  # a new file refused: shown as a failed row instead
        assert [name for name, _ in indexer.refused] == ["m", "copy"]
        assert "already in the library as m" in indexer.refused[1][1]
        docs = {d.name: d.status for d in app.state.lib.documents()}
        assert docs == {"m": "ready", "scan": "failed"}


def test_indexer_note_when_embedding_fails(tmp_path):
    client = FakeClient()
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed")
        client.embed_fails = True
        add_doc(app, "m", VOLTS)
        assert "could not be built" in app.state.indexer.note
        assert app.state.lib.documents()[0].status == "ready"
        client.embed_fails = False
        app.state.indexer.process()
        app.state.indexer.wait()
        assert app.state.indexer.note == ""
        assert app.state.lib.documents()[0].embedded


def test_indexer_survives_a_failing_job(tmp_path, monkeypatch):
    with make_app(tmp_path) as app:
        indexer = app.state.indexer

        def broken(*args, **kwargs):
            raise LibraryError("disk full")

        monkeypatch.setattr(indexer.lib, "add", broken)
        add_doc(app, "m", VOLTS)
        assert indexer.note == "Indexing stopped: disk full"
        monkeypatch.undo()
        add_doc(app, "m", VOLTS)
        assert [d.name for d in app.state.lib.documents()] == ["m"]


def test_indexer_add_deletes_the_file_even_when_the_job_fails(tmp_path, monkeypatch):
    with make_app(tmp_path) as app:
        indexer = app.state.indexer
        upload = tmp_path / "upload.tmp"
        upload.write_bytes(VOLTS)
        indexer.add("m.pdf", upload)
        indexer.wait()
        assert not upload.exists()
        assert [(d.name, d.status) for d in app.state.lib.documents()] == [("m", "ready")]

        def broken(*args, **kwargs):
            raise LibraryError("disk full")

        monkeypatch.setattr(indexer.lib, "add", broken)
        upload.write_bytes(VOLTS)
        indexer.add("n.pdf", upload)
        indexer.wait()
        assert not upload.exists() and indexer.note == "Indexing stopped: disk full"


class GatedClient(FakeClient):
    """Embedding waits for release; started is set when a call is waiting."""

    def __init__(self) -> None:
        super().__init__()
        self.started, self.release = threading.Event(), threading.Event()

    def embed(self, model, texts):
        self.started.set()
        self.release.wait(10)
        return super().embed(model, texts)


def test_remove_cuts_embedding_at_the_next_batch_and_the_others_resume(tmp_path):
    client = GatedClient()
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed")
        indexer = app.state.indexer
        indexer.add("keep.pdf", SECTIONS)  # 7 batches
        assert client.started.wait(10)  # its first batch is waiting
        indexer.add("gone.pdf", VOLTS)
        indexer.remove("gone")  # waits behind the add, but cuts keep's embedding now
        client.release.set()
        indexer.wait()

        (doc,) = app.state.lib.documents()
        assert (doc.name, doc.status, doc.embedded) == ("keep", "ready", True)
        embedded = [text for call in client.embed_calls for text in call]
        assert len(client.embed_calls) == 7 and len(embedded) == len(set(embedded))
        # Uncut, keep's job would have finished, then gone's add would have embedded gone.
        assert not any("volts" in text for text in embedded)


def test_remove_cuts_the_document_being_embedded(tmp_path):
    client = GatedClient()
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed")
        indexer = app.state.indexer
        indexer.add("gone.pdf", SECTIONS)
        assert client.started.wait(10)
        indexer.remove("gone")
        client.release.set()
        indexer.wait()
        assert len(client.embed_calls) == 1  # the batch in flight, then no more
        assert app.state.lib.documents() == []
        assert list((tmp_path / "data" / "pdfs").iterdir()) == []


def test_stop_cuts_embedding_and_drops_the_queue(tmp_path):
    client = GatedClient()
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed")
        indexer = app.state.indexer
        indexer.add("m.pdf", SECTIONS)
        assert client.started.wait(10)
        indexer.add("later.pdf", VOLTS)  # dropped: queued uploads are not resumed
        threading.Timer(0.2, client.release.set).start()
        assert indexer.stop() is True  # the thread ended
        assert len(client.embed_calls) == 1
        assert [(d.name, d.status) for d in app.state.lib.documents()] == [("m", "embedding")]
        assert not indexer.busy


def test_close_leaves_the_indexer_library_open_while_its_thread_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "STOP_WAIT", 0.1)
    client = GatedClient()
    app = create_app(tmp_path / "data", client)
    try:
        app.state.lib.set_settings(embed_model="fake-embed")
        app.state.indexer.add("m.pdf", SECTIONS)
        assert client.started.wait(10)
        close(app)  # the batch is still in flight
        app.state.indexer.lib.documents()  # not closed under the thread
    finally:
        client.release.set()
        app.state.indexer._thread.join(10)
        app.state.indexer.lib.close()
    assert not app.state.indexer._thread.is_alive()


def test_indexer_removes_one_or_all(tmp_path):
    with make_app(tmp_path) as app:
        for name in ("a", "b", "c"):
            add_doc(app, name, make_pdf([[f"Document {name} talks about volts."]]))
        app.state.indexer.remove("b")
        app.state.indexer.wait()
        assert [d.name for d in app.state.lib.documents()] == ["a", "c"]
        app.state.indexer.remove(None)
        app.state.indexer.wait()
        assert app.state.lib.documents() == []
        assert list((tmp_path / "data" / "pdfs").iterdir()) == []


# First run


def test_setup_states_and_panel(tmp_path):
    client = FakeClient(models={"alpha-chat": ["completion"], "beta-embed": ["embedding"]})
    with make_app(tmp_path, client) as app:
        lib = app.state.lib

        client.down = True
        state = setup_state(lib)
        assert (state.state, state.address) == ("down", SERVER_URL)
        assert "is llama-server running?" in state.error
        html = render("_setup.html", setup=state)
        assert "You can still search" in html and "Check again" in html
        assert "llama.cpp is not answering" in html and f'href="{core.README}"' in html
        assert '<form method="get">' in html and "hx-disable" in html

        client.down = False
        state = setup_state(lib)
        assert (state.state, state.installed) == ("choose", ["alpha-chat", "beta-embed"])
        assert state.missing == ["chat", "embedding"]
        html = render("_setup.html", setup=state)
        assert "alpha-chat" in html and "beta-embed" in html and 'href="/settings"' in html
        assert "Check again" not in html

        lib.set_settings(chat_model="alpha-chat")
        assert setup_state(lib).missing == ["embedding"]
        lib.set_settings(embed_model="beta-embed")
        assert setup_state(lib).state == ""
        assert render("_setup.html", setup=setup_state(lib)).strip() == ""

        # A model chosen under a name the server does not have: what a library moved from
        # Ollama starts with.
        lib.set_settings(chat_model="qwen2.5:7b")
        state = setup_state(lib)
        assert (state.state, state.missing, state.gone) == ("choose", [], ["qwen2.5:7b"])
        html = render("_setup.html", setup=state)
        assert "does not offer it: <code>qwen2.5:7b</code>" in html and "Not chosen" not in html
        lib.set_settings(chat_model="alpha-chat")

        client.models = {}
        state = setup_state(lib)
        assert state.state == "no-models"
        html = render("_setup.html", setup=state)
        assert "llama.cpp has no models" in html and f'href="{core.README}"' in html
        assert "Check again" in html


def test_setup_panel_escapes_llama_cpp_text(tmp_path):
    state = core.Setup("down", "http://x", "<script>alert(1)</script>")
    html = render("_setup.html", setup=state)
    assert "<script>" not in html and "&lt;script&gt;" in html


# The local socket


def test_bind_local_takes_the_next_free_port():
    first = bind_local()
    try:
        host, port = first.getsockname()
        assert host == "127.0.0.1"
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            pass  # listening already, before any server runs
        second = bind_local(port)
        try:
            assert second.getsockname()[1] > port
        finally:
            second.close()
        with pytest.raises(LibraryError, match="all taken"):
            bind_local(port, 1)
    finally:
        first.close()
