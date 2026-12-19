"""What the app says when something goes wrong: Ollama stops mid-question, a chosen model has
been removed, the data folder cannot be written. Every message is worded for the app, never
with a command to type."""

import ast
import io
import json
import time
import urllib.error
import urllib.parse
from pathlib import Path

import manual_assistant.library
from manual_assistant import client
from manual_assistant.pdfgen import make_pdf
from manual_assistant.web import close, create_app
from manual_assistant.web.core import for_app

from .fakes import FakeClient
from .web import add_doc, ask, browser, make_app

PASSAGE = "The widget runs at up to 12 volts."
MANUAL = make_pdf([["1 Ratings", PASSAGE, "Caution: the case gets hot."]])
OTHER = make_pdf([["2 Storage", "Store the widget somewhere dry."]])
CHAT, EMBED = "my-chat:1b", "my-embed:2b"  # not the defaults


def answered(app, question: str = "How many volts?") -> str:
    html = ask(browser(app), question)
    assert "Traceback" not in html
    return html


def test_ollama_stops_mid_question(tmp_path):
    fake = FakeClient()
    with make_app(tmp_path, fake) as app:
        app.state.lib.set_settings(chat_model="fake-chat", embed_model="fake-embed")
        add_doc(app, "m", MANUAL)
        fake.chat_fails = True  # the question's embedding works, the chat call does not
        html = answered(app)
    assert "could not reach Ollama" in html and "These are the matching passages" in html
    assert PASSAGE in html and "keyword and embedding search" in html
    assert "Test in Settings" in html and "manual-assistant" not in html


def ollama(monkeypatch, installed: set[str]) -> None:
    """The real OllamaClient talks to this: models in `installed` answer, any other gets the
    404 Ollama sends for a model it does not have."""

    def open_(request, timeout):
        path = urllib.parse.urlsplit(request.full_url).path
        body = json.loads(request.data) if request.data else {}
        if path == "/api/tags":
            reply = {"models": [{"name": name} for name in sorted(installed)]}
        elif body["model"] not in installed:
            not_found = io.BytesIO(b'{"error":"model not found"}')
            raise urllib.error.HTTPError(request.full_url, 404, "", None, not_found)
        elif path == "/api/show":
            reply = {"capabilities": ["embedding" if body["model"] == EMBED else "completion"]}
        elif path == "/api/embed":
            reply = {"embeddings": FakeClient().embed(body["model"], body["input"])}
        else:  # /api/chat: nothing in the excerpts answers it
            reply = {"message": {"content": json.dumps({"answer": "", "chunk_ids": []})}}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(client, "_open", open_)


def removed(tmp_path, monkeypatch, model: str) -> tuple[str, str]:
    """Index with both models installed, remove one, then ask: the Ask and Settings pages."""
    installed = {CHAT, EMBED}
    ollama(monkeypatch, installed)
    app = create_app(tmp_path / "data")  # no client: the real OllamaClient
    try:
        app.state.indexer.wait()
        app.state.lib.set_settings(chat_model=CHAT, embed_model=EMBED)
        add_doc(app, "m", MANUAL)
        installed.discard(model)
        html = answered(app)
        settings = browser(app).get("/settings")
        assert settings.status_code == 200
        return html, settings.text
    finally:
        close(app)


def test_chat_model_removed(tmp_path, monkeypatch):
    html, settings = removed(tmp_path, monkeypatch, CHAT)
    assert f"model {CHAT} is not installed: ollama pull {CHAT}, or choose another in Settings" in (
        html
    )
    assert "These are the matching passages" in html and PASSAGE in html
    assert "keyword and embedding search" in html and "manual-assistant" not in html
    assert f"{CHAT} (not installed)" in settings


def test_embedding_model_removed(tmp_path, monkeypatch):
    html, settings = removed(tmp_path, monkeypatch, EMBED)
    assert (
        f"The embedding request failed (model {EMBED} is not installed: ollama pull {EMBED}, "
        "or choose another in Settings), so search is by keyword only."
    ) in html
    assert PASSAGE in html and "keyword search only" in html
    assert f"{EMBED} (not installed)" in settings


def test_upload_to_a_read_only_folder_is_refused_not_an_error(tmp_path, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionError(13, "Access is denied")

    with make_app(tmp_path) as app:
        monkeypatch.setattr("manual_assistant.web.library_page.tempfile.mkstemp", denied)
        r = browser(app).post("/library/upload", files={"files": ("m.pdf", MANUAL)})
        listed = app.state.lib.documents()
    assert r.status_code == 200 and "Not added" in r.text
    assert f"the data folder {tmp_path / 'data'} cannot be written" in r.text
    assert "MANUAL_ASSISTANT_DATA" in r.text and not listed


def library_messages() -> list[str]:
    """Every string and f-string in library.py that names a command, placeholders as X."""
    tree = ast.parse(Path(manual_assistant.library.__file__).read_text(encoding="utf-8"))
    # Pieces of an f-string are checked as the whole; docstrings are not messages.
    skip = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    skip |= {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    texts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            texts.append(
                "".join(v.value if isinstance(v, ast.Constant) else "X" for v in node.values)
            )
        elif (
            isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
        ):
            texts.append(node.value)
    return [text for text in texts if "manual-assistant " in text]


def test_no_library_message_names_a_command_in_the_app():
    messages = library_messages()
    assert len(messages) >= 10  # the walk finds them
    assert [m for m in messages if "manual-assistant " in for_app(m)] == []


def test_for_app_rewrites_into_plain_text():
    assert for_app("Check Ollama, then ask again (manual-assistant models --test).") == (
        "Check Ollama, then ask again (Test in Settings)."
    )
    hostile = "instead: manual-assistant remove <b>x</b>, then add it again."
    assert for_app(hostile) == "instead: remove <b>x</b> on the Library page, then add it again."
    assert type(for_app(hostile)) is str  # never Markup: autoescape still applies


def test_pages_name_no_command(tmp_path):
    fake = FakeClient()
    fake.embed_fails = True  # vectors cannot be built: the Library page's note
    with make_app(tmp_path, fake) as app:
        app.state.lib.set_settings(chat_model="fake-chat", embed_model="fake-embed")
        add_doc(app, "m", MANUAL)
        add_doc(app, "copy", MANUAL)  # the same file under a second name is refused
        app.state.lib.add(OTHER, "other.pdf")  # read, not yet embedded: still indexing
        fake.chat_fails = True
        asked = answered(app)
        c = browser(app)
        library = c.get("/library").text
        settings = c.post("/settings", data={"ollama_url": "ftp://x", "context_tokens": "1"}).text
    assert "still being indexed: other" in asked and "Test in Settings" in asked
    assert "remove m on the Library page" in library and "use Try again" in library
    assert "for example: http://" in settings
    for html in (asked, library, settings):
        assert "manual-assistant" not in html


def test_the_wording_filter_stays_fast_on_hostile_text():
    # for_app runs on untrusted text (Ollama errors, stored history); a regex that is
    # quadratic on it would let one reply stall every page that shows it.
    hostile = "manual-assistant remove x" * 40_000  # 1 MB
    started = time.perf_counter()
    for_app(hostile)
    assert time.perf_counter() - started < 1.0
