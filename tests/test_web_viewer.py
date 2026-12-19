"""The source viewer page: a citation's page in PDF.js under its own policy. What happens in
the browser is the browser test's; this checks what the server sends."""

import json
import re

import pytest

from manual_assistant.answer import excerpt
from manual_assistant.web import core

from .fakes import FakeClient
from .test_web_ask import ANSWER, MANUAL
from .web import add_doc, ask, browser, make_app

STATIC_CSP = "default-src 'none'"


@pytest.fixture
def app(tmp_path):
    reply = json.dumps({"answer": ANSWER, "chunk_ids": ["m:0"]})
    with make_app(tmp_path, FakeClient([reply])) as app:
        app.state.lib.set_settings(chat_model="fake-chat")
        add_doc(app, "m", MANUAL)
        ask(browser(app), "How many volts?")
        yield app


def test_viewer_page(app):
    (answer,) = app.state.lib.history()
    c = answer.citations[0]
    r = browser(app).get(f"/source/{answer.id}/0")
    assert r.status_code == 200
    assert r.headers["content-security-policy"] == core.VIEWER_CSP.format(host="127.0.0.1:8765")
    assert "sandbox allow-scripts allow-same-origin" in core.VIEWER_CSP
    assert "connect-src http://{host}/pdf;" in core.VIEWER_CSP
    assert "unsafe" not in core.VIEWER_CSP
    assert r.headers["cache-control"] == "no-store"
    html = r.text
    assert "<title>Source - Manual assistant</title>" in html
    root = re.search(r"<div id=\"viewer\"[^>]*>", html).group()
    assert root == '<div id="viewer" hx-disable data-first="1" data-last="1">'
    assert f'<pre class="excerpt" id="passage">{excerpt(c, ANSWER)}</pre>' in html
    assert '<a id="plain" href="/pdf?name=m#page=1">Open in the browser\'s viewer</a>' in html
    assert re.findall(r"<script\b[^>]*>", html, re.IGNORECASE) == [
        '<script type="module" src="/static/viewer.js">'
    ]
    assert "hx-headers" not in html and app.state.csrf not in html


def test_viewer_follows_the_host_it_was_opened_on(app):
    (answer,) = app.state.lib.history()
    r = browser(app).get(f"/source/{answer.id}/0", headers={"Host": "localhost:9000"})
    assert "connect-src http://localhost:9000/pdf;" in r.headers["content-security-policy"]


def test_viewer_refusals(app):
    c = browser(app)
    (answer,) = app.state.lib.history()
    cases = {
        f"/source/{answer.id + 1}/0": (404, "That answer is no longer in History."),
        f"/source/{answer.id}/1": (404, "That source is not in this answer."),
        f"/source/{answer.id}/{2**63 - 1}": (404, "That source is not in this answer."),
        f"/source/{2**63 - 1}/0": (404, "That answer is no longer in History."),
        f"/source/{answer.id}/-1": (400, "Reload this page and try again."),
        f"/source/{2**63}/0": (400, "Reload this page and try again."),
        f"/source/{answer.id}/x": (400, "Reload this page and try again."),
    }
    for path, expected in cases.items():
        r = c.get(path)
        assert (r.status_code, r.text) == expected, path
    app.state.indexer.remove("m")
    app.state.indexer.wait()
    r = c.get(f"/source/{answer.id}/0")
    assert r.status_code == 404
    assert r.text == "That document is not in the library. Add it again on the Library page."


def test_static_files_may_load_nothing_as_a_page_or_worker(app):
    c = browser(app)
    for path in ("/static/pdf.worker.min.mjs", "/static/pdf.min.mjs", "/static/viewer.js"):
        r = c.get(path)
        assert r.status_code == 200, path
        assert r.headers["content-type"].startswith("text/javascript"), path
        assert r.headers["content-security-policy"] == STATIC_CSP == core.STATIC_CSP, path
