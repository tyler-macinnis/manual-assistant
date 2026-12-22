"""The Settings page: model pickers with Test, the llama.cpp address and the data
folder. Model names are never the defaults, so nothing passes by suggestion."""

import re
from html.parser import HTMLParser

from manual_assistant.client import DEFAULT_CHAT_MODEL, DEFAULT_EMBED_MODEL, SERVER_URL
from manual_assistant.pdfgen import make_pdf

from .fakes import FakeClient
from .web import add_doc, browser, make_app

VOLTS = make_pdf([["1 Ratings", "The widget runs at up to 12 volts."]], outline=[("1 Ratings", 0)])
MODELS = {
    "alpha-chat": ["completion"],
    "beta-embed": ["embedding"],
    "gamma-any": None,
    "delta-eyes": ["completion", "image"],
}
FORM = {
    "chat_model": "alpha-chat",
    "embed_model": "beta-embed",
    "server_url": SERVER_URL,
    "max_pages": "0",
}


class Selects(HTMLParser):
    """Each select's options as (value, text, selected), by the select's name."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.selects: dict[str, list[list]] = {}
        self._select = self._option = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "select":
            self._select = self.selects.setdefault(attrs["name"], [])
        elif tag == "option" and self._select is not None:
            self._option = [attrs["value"], "", "selected" in attrs]
            self._select.append(self._option)

    def handle_data(self, data):
        if self._option is not None:
            self._option[1] += data

    def handle_endtag(self, tag):
        if tag == "option":
            self._option = None
        elif tag == "select":
            self._select = None


def options(html: str, name: str) -> list[str]:
    return [value for value, _, _ in Selects(html).selects[name]]


def selected(html: str, name: str) -> tuple[str, str]:
    (choice,) = [(v, text.strip()) for v, text, on in Selects(html).selects[name] if on]
    return choice


def test_pickers_follow_reported_capability(tmp_path):
    with make_app(tmp_path, FakeClient(models=MODELS)) as app:
        html = browser(app).get("/settings").text
        # A model that reports nothing is offered in both.
        assert options(html, "chat_model") == ["", "alpha-chat", "gamma-any", "delta-eyes"]
        assert options(html, "embed_model") == ["", "beta-embed", "gamma-any"]
        assert options(html, "ocr_model") == ["", "gamma-any", "delta-eyes"]
        assert selected(html, "chat_model") == selected(html, "ocr_model") == ("", "(none)")
        assert '<label for="chat_model">' in html and '<label for="embed_model">' in html
        assert 'type="url"' in html and 'type="number"' in html and 'min="0"' in html
        # A request cannot set llama.cpp's context size, so there is no field: a hint instead.
        assert "context_tokens" not in html and "<code>-c 8192</code>" in html


def test_save_round_trips_and_none_unsets(tmp_path):
    with make_app(tmp_path, FakeClient(models=MODELS)) as app:
        c = browser(app)
        r = c.post(
            "/settings", data=FORM | {"server_url": "http://box:8080"}, follow_redirects=False
        )
        assert r.status_code == 303
        settings = app.state.lib.settings()
        assert (settings.chat_model, settings.embed_model) == ("alpha-chat", "beta-embed")
        assert settings.server_url == "http://box:8080"
        html = c.get(r.headers["location"]).text
        assert "Saved." in html
        assert selected(html, "chat_model") == ("alpha-chat", "alpha-chat")
        assert 'value="http://box:8080"' in html

        c.post("/settings", data=FORM | {"chat_model": ""})
        assert app.state.lib.settings().chat_model == ""
        assert selected(c.get("/settings").text, "chat_model") == ("", "(none)")


def test_a_removed_model_shows_not_offered(tmp_path):
    client = FakeClient(models=dict(MODELS))
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(chat_model="alpha-chat")
        del client.models["alpha-chat"]
        html = browser(app).get("/settings").text
        assert selected(html, "chat_model") == ("alpha-chat", "alpha-chat (not offered)")


def test_a_new_embedding_model_embeds_every_document(tmp_path):
    models = {"alpha-chat": ["completion"], "beta-embed": ["embedding"], "delta-embed": None}
    with make_app(tmp_path, FakeClient(models=models)) as app:
        app.state.lib.set_settings(embed_model="beta-embed")
        add_doc(app, "manual", VOLTS)
        add_doc(app, "other", VOLTS.replace(b"12 volts", b"14 volts"))
        assert all(d.embedded for d in app.state.lib.documents())

        browser(app).post("/settings", data=FORM | {"embed_model": "delta-embed"})
        app.state.indexer.wait()
        docs = app.state.lib.documents()
        assert len(docs) == 2 and all(d.embedded and d.status == "ready" for d in docs)
        assert app.state.lib.settings().embed_model == "delta-embed"


def test_bad_values_give_400_store_nothing_and_keep_the_typed_values(tmp_path):
    with make_app(tmp_path, FakeClient(models=MODELS)) as app:
        c = browser(app)
        before = app.state.lib.settings()
        for change, fix in (
            ({"server_url": "file:///etc/passwd"}, "must start with http://"),
            ({"max_pages": "-1"}, "no limit, for example: 0"),
            ({"max_pages": "lots"}, "no limit, for example: 0"),
        ):
            r = c.post("/settings", data=FORM | change)
            assert r.status_code == 400, change
            assert fix in r.text
            assert app.state.lib.settings() == before
            (value,) = change.values()
            assert f'value="{value}"' in r.text
            assert selected(r.text, "chat_model") == ("alpha-chat", "alpha-chat")


def test_page_limit_field_saves_and_applies_to_stored_documents(tmp_path):
    two_pages = make_pdf([["Page one is about volts."], ["Page two is about amps."]])
    with make_app(tmp_path, FakeClient(models=MODELS)) as app:
        add_doc(app, "manual", two_pages)
        c = browser(app)
        html = c.get("/settings").text
        assert '<label for="max_pages">Page limit per document (0 = no limit)</label>' in html
        (field,) = re.findall(r'<input id="max_pages"[^>]*>', html)
        assert 'name="max_pages" type="number" min="0" step="1" required value="0"' in field

        r = c.post("/settings", data=FORM | {"max_pages": "1"}, follow_redirects=False)
        assert r.status_code == 303 and app.state.lib.settings().max_pages == 1
        app.state.indexer.wait()  # the save queued process(), which reads it again
        (doc,) = app.state.lib.documents()
        assert (doc.pages, doc.status) == (1, "ready")
        assert doc.warnings == ["manual has 2 pages; only the first 1 were indexed."]
        assert 'value="1"' in re.findall(r'<input id="max_pages"[^>]*>', c.get("/settings").text)[0]


def test_test_shows_seconds_or_the_error_without_saving(tmp_path):
    client = FakeClient(replies=["OK"], models=MODELS)
    with make_app(tmp_path, client) as app:
        c = browser(app)
        before = app.state.lib.settings()

        r = c.post("/settings/test", data=FORM | {"test": "chat", "max_pages": "99"})
        assert r.status_code == 200
        assert "Chat model: OK in 0.0 s" in r.text
        assert client.chat_calls  # the typed model was asked
        assert 'value="99"' in r.text  # typed values kept
        assert app.state.lib.settings() == before

        client.embed_fails = True
        r = c.post("/settings/test", data=FORM | {"test": "embed"})
        assert "fake embedding failure" in r.text
        assert app.state.lib.settings() == before

        r = c.post("/settings/test", data=FORM | {"test": "chat", "chat_model": ""})
        assert "Choose a chat model first" in r.text

        assert c.post("/settings/test", data=FORM | {"test": "other"}).status_code == 400


def test_llama_cpp_down_still_shows_the_page(tmp_path):
    client = FakeClient(models=MODELS)
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(chat_model="alpha-chat")
        client.down = True
        r = browser(app).get("/settings")
        assert r.status_code == 200
        assert "llama.cpp is not answering" in r.text and "Check again" in r.text
        # Unknown, not missing: llama.cpp could not be asked.
        assert selected(r.text, "chat_model") == ("alpha-chat", "alpha-chat")

        # After a Test the page sits at /settings/test; Check again still goes to /settings.
        r = browser(app).post("/settings/test", data=FORM | {"test": "chat"})
        assert "is llama-server running?" in r.text and 'formaction="/settings"' in r.text


def test_no_models_shows_the_setup_steps(tmp_path):
    with make_app(tmp_path, FakeClient(models={})) as app:
        html = browser(app).get("/settings").text
        assert "llama.cpp has no models" in html and "Start <code>llama-server</code>" in html
        assert options(html, "chat_model") == [""]


def test_data_folder_is_shown(tmp_path):
    with make_app(tmp_path) as app:
        html = browser(app).get("/settings").text
        assert str(tmp_path / "data") in html


def test_llama_cpp_text_is_escaped_and_inside_hx_disable(tmp_path):
    hostile = '<b hx-get="/x">m</b>'
    with make_app(tmp_path, FakeClient(models={hostile: None})) as app:
        app.state.lib.set_settings(chat_model=hostile)
        html = browser(app).get("/settings").text
        assert hostile not in html and "&lt;b hx-get=" in html
        form = html[html.index('<form method="post" action="/settings"') :]
        assert form.split(">", 1)[0].endswith("hx-disable")


def test_settings_says_llama_cpp_answers_and_what_it_has(tmp_path):
    client = FakeClient(models={"alpha-chat": ["completion"], "beta-embed": ["embedding"]})
    with make_app(tmp_path, client) as app, browser(app) as c:
        page = c.get("/settings").text
    assert f"llama.cpp answers at {SERVER_URL} and offers 2 models." in page


def test_saving_while_llama_cpp_is_down_keeps_the_suggestions(tmp_path):
    # First run: llama.cpp is not reachable, so the pickers offer only "(none)" and the user
    # saves just a corrected address. Once llama.cpp answers, the installed defaults are chosen.
    client = FakeClient(
        models={DEFAULT_CHAT_MODEL: ["completion"], DEFAULT_EMBED_MODEL: ["embedding"]}
    )
    client.down = True
    with make_app(tmp_path, client) as app, browser(app) as c:
        form = {**FORM, "chat_model": "", "embed_model": ""}
        assert c.post("/settings", data=form, follow_redirects=False).status_code == 303
        client.down = False
        chosen = app.state.lib.settings()
    assert (chosen.chat_model, chosen.embed_model) == (DEFAULT_CHAT_MODEL, DEFAULT_EMBED_MODEL)
