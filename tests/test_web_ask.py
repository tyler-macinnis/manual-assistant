"""The Ask page and History: stages while a question is answered, then the answer with its
citations; saved answers newest first."""

import json
import re
import threading
import time

from manual_assistant import library
from manual_assistant.__main__ import main
from manual_assistant.answer import excerpt
from manual_assistant.pdfgen import make_pdf

from .fakes import FakeClient
from .web import add_doc, ask, browser, make_app

MANUAL = make_pdf(
    [
        [
            "1 Ratings",
            "The widget runs at up to 12 volts.",
            "Caution: the case gets hot.",
            "Store it somewhere dry.",
            "Clean it with a soft cloth.",
            "Recycle the battery at a depot.",
            "Keep the box for returns.",
            "Charge the pack overnight.",
        ]
    ],
    outline=[("1 Ratings", 0)],
)
ANSWER = "12 volts; the case gets hot."


def reply(ids: list[str], answer: str = ANSWER) -> str:
    return json.dumps({"answer": answer, "chunk_ids": ids})


def ready(app, models: bool = True) -> None:
    if models:
        app.state.lib.set_settings(chat_model="fake-chat", embed_model="fake-embed")
    add_doc(app, "m", MANUAL)


def start(c, question: str) -> str:
    r = c.post("/ask", data={"question": question}, follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"].split("job=", 1)[1]


def finish(c, job: str, timeout: float = 10) -> list[str]:
    """Every poll response until the job stops polling; the last one holds the end."""
    seen = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = c.get(f"/ask/{job}")
        assert r.status_code == 200
        seen.append(r.text)
        if 'hx-get="/ask/' not in r.text:
            return seen
        time.sleep(0.02)
    raise TimeoutError(job)


class SlowChat(FakeClient):
    """Chat waits for release, so a test can look at the page meanwhile."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.entered, self.release = threading.Event(), threading.Event()

    def chat(self, *args, **kwargs) -> str:
        self.entered.set()
        self.release.wait(10)
        return super().chat(*args, **kwargs)


def test_question_box(tmp_path):
    with make_app(tmp_path) as app:
        html = browser(app).get("/").text
    form = re.search(r'<form method="post" action="/ask">.*?</form>', html, re.DOTALL).group()
    assert 'name="csrf_token"' in form
    assert '<label for="question">' in form
    (box,) = re.findall(r"<input [^>]*id=\"question\"[^>]*>", form)
    assert 'name="question"' in box and "autofocus" in box and "required" in box
    assert '<button type="submit">' in form  # so Enter asks


def test_stages_then_answer(tmp_path):
    client = SlowChat([reply(["m:0"])])
    with make_app(tmp_path, client) as app:
        ready(app)
        c = browser(app)
        job = start(c, "How many volts?")
        assert client.entered.wait(5)
        lib, app.state.lib = app.state.lib, None  # the job pages never touch a Library
        try:
            page, poll = c.get(f"/?job={job}"), c.get(f"/ask/{job}")
        finally:
            app.state.lib = lib
        for r in (page, poll):
            assert r.status_code == 200
            assert '<li aria-current="step">Reading the excerpts</li>' in r.text
            assert '<li class="done">Searching</li>' in r.text
            assert f'hx-get="/ask/{job}"' in r.text and "12 volts;" not in r.text
        assert '<div role="status" aria-live="polite">' in page.text

        client.release.set()
        html = finish(c, job)[-1]
        chunk = lib.search("volts").chunks[0]
        assert ANSWER in html
        assert '<article class="answer" hx-disable>' in html
        assert 'role="note"' in html and "Caution: the case gets hot." in html
        answer_id = app.state.jobs[job].answer.id
        source = re.search(rf'<a href="/source/{answer_id}/0"[^>]*>([^<]*)', html)
        assert source.group(1) == "m p. 1 · Ratings"
        pdf = re.search(r'<a href="/pdf\?name=m#page=1"[^>]*>([^<]*)', html)
        assert pdf.group(1) == "Open in the browser's viewer"
        for link in (source.group(), pdf.group()):
            assert 'target="_blank"' in link and 'rel="noopener"' in link
        assert html.count("(opens in a new tab)") == 2
        shown = excerpt(chunk, ANSWER)
        assert shown != chunk.text  # the lines that match the answer, not the whole chunk
        assert f'<pre class="excerpt">{shown}</pre>' in html
        assert re.search(r"\d+\.\d s", html)
        assert "What was retrieved (1)" in html
        assert "needed a retry" not in html
        assert ANSWER in c.get(f"/?job={job}").text


def test_retry_note(tmp_path):
    with make_app(tmp_path, FakeClient([reply(["nope:1"]), reply(["m:0"])])) as app:
        ready(app)
        html = ask(browser(app), "How many volts?")
    assert "needed a retry" in html and ANSWER in html


def test_bad_citations_twice_show_nothing_the_model_wrote(tmp_path):
    secret = "SECRET REPLY"
    client = FakeClient([reply(["nope:1"], secret), reply(["nope:2"], secret)])
    with make_app(tmp_path, client) as app:
        ready(app)
        c = browser(app)
        job = start(c, "How many volts?")
        seen = [c.get(f"/?job={job}").text, *finish(c, job), c.get("/history").text]
    assert "couldn&#39;t find that in these documents" in seen[-2]
    assert not any(secret in text for text in seen)


def test_no_chat_model_gives_passages(tmp_path):
    with make_app(tmp_path) as app:
        ready(app, models=False)
        c = browser(app)
        r = c.post("/ask", data={"question": "How many volts?"})
        assert r.status_code == 200
        html = ask(c, "How many volts?")
    assert "No chat model is chosen" in html and 'href="/settings"' in html
    assert "<details open>" in html and "up to 12 volts" in html


def test_llama_cpp_down_gives_passages(tmp_path):
    client = FakeClient()
    with make_app(tmp_path, client) as app:
        ready(app)
        client.down = True
        c = browser(app)
        job = start(c, "How many volts?")
        page = c.get(f"/?job={job}")
        html = finish(c, job)[-1]
    assert page.status_code == 200 and "llama.cpp is not answering" in page.text
    assert "could not reach llama.cpp" in html and "up to 12 volts" in html


def test_empty_library_starts_no_job(tmp_path):
    with make_app(tmp_path) as app:
        c = browser(app)
        assert 'href="/library"' in c.get("/").text
        r = c.post("/ask", data={"question": "How many volts?"}, follow_redirects=False)
        assert r.status_code == 200 and "The library is empty" in r.text
        assert app.state.jobs == {}


class IndexerHeld(FakeClient):
    """Embedding on the indexer's thread waits for release; a question's embedding does not."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.held, self.release = threading.Event(), threading.Event()

    def embed(self, model, texts):
        if threading.current_thread().name == "indexer" and not self.release.is_set():
            self.held.set()
            self.release.wait(10)
        return super().embed(model, texts)


OTHER = make_pdf([["1 Supply", "The gadget runs at up to 48 volts."]], outline=[("1 Supply", 0)])


def upload(c, name: str, pdf: bytes) -> None:
    c.post("/library/upload", files=[("files", (name, pdf, "application/pdf"))])


def test_a_question_is_answered_while_another_document_indexes(tmp_path):
    client = IndexerHeld([reply(["m:0"])])
    with make_app(tmp_path, client) as app:
        client.release.set()
        ready(app)  # document A, m: ready with vectors
        client.release.clear()
        c = browser(app)
        upload(c, "b.pdf", OTHER)  # document B: held while it embeds
        assert client.held.wait(10)
        assert {d.name: d.status for d in app.state.lib.documents()} == {
            "b": "embedding",
            "m": "ready",
        }

        job = start(c, "How many volts?")
        html = finish(c, job)[-1]
        answer = app.state.jobs[job].answer
        assert answer.mode == "hybrid" and "keyword and embedding search" in html
        assert ANSWER in html and 'href="/pdf?name=m#page=1"' in html
        assert {chunk.doc for chunk in answer.retrieved} == {"m"}
        assert "48 volts" not in html and "name=b" not in html
        assert "Not searched yet, still being indexed: b." in html

        client.release.set()
        app.state.indexer.wait()
        assert {d.status for d in app.state.lib.documents()} == {"ready"}


def test_documents_still_indexing_are_not_an_empty_library(tmp_path):
    client = IndexerHeld()
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed")
        c = browser(app)
        upload(c, "b.pdf", OTHER)
        assert client.held.wait(10)
        waiting = "Your documents are still being indexed. Ask again when the"
        for r in (c.get("/"), c.post("/ask", data={"question": "How many volts?"})):
            assert r.status_code == 200 and waiting in r.text
            assert "shows them ready" in r.text and "library is empty" not in r.text
        assert app.state.jobs == {}
        client.release.set()
        app.state.indexer.wait()
        assert waiting not in c.get("/").text


def test_unknown_job(tmp_path):
    with make_app(tmp_path) as app:
        c = browser(app)
        for path in ("/?job=nope", "/ask/nope"):
            r = c.get(path)
            assert r.status_code == 200 and "Ask again, or see" in r.text
            assert "hx-get" not in r.text


def test_failed_job_stops_polling(tmp_path, monkeypatch):
    with make_app(tmp_path) as app:
        ready(app)

        def broken(*args, **kwargs):
            raise RuntimeError("<b>disk</b> full")

        monkeypatch.setattr(app.state.ask_lib, "ask", broken)
        html = ask(browser(app), "How many volts?")
    assert "Something went wrong; ask again" in html
    assert "hx-get" not in html and "disk" not in html


def test_keeps_the_last_20_jobs(tmp_path):
    with make_app(tmp_path) as app:
        ready(app, models=False)
        c = browser(app)
        first = start(c, "q0")
        finish(c, first)
        for n in range(1, 21):
            finish(c, start(c, f"q{n}"))
        assert len(app.state.jobs) == 20 and first not in app.state.jobs


def test_history(tmp_path):
    replies = [reply(["m:0"], "first answer"), reply(["m:0"], "second answer")]
    with make_app(tmp_path, FakeClient(replies)) as app:
        ready(app)
        c = browser(app)
        ask(c, "first?")
        ask(c, "second?")
    data = str(tmp_path / "data")
    assert main(["--data", data, "ask", "third?"], FakeClient([reply(["m:0"], "third")])) == 0

    with make_app(tmp_path) as app:  # a new app on the same folder
        c = browser(app)
        html = c.get("/history").text
        order = [html.index(q) for q in ("third?", "second?", "first?")]
        assert order == sorted(order)
        assert 'href="/pdf?name=m#page=1"' in html
        ids = [a.id for a in app.state.lib.history()]
        assert all(f'href="/source/{i}/0"' in html for i in ids) and len(ids) == 3
        form = re.search(r'<form method="post" action="/history/clear">.*?</form>', html, re.DOTALL)
        assert 'name="csrf_token"' in form.group()
        assert '<details class="confirm">' in html

        app.state.indexer.remove("m")
        app.state.indexer.wait()
        html = c.get("/history").text
        assert "second answer" in html and "/pdf?name=" not in html and "/source/" not in html
        assert "(no longer in the library)" in html

        r = c.post("/history/clear", follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (303, "/history")
        assert app.state.lib.history() == []
        assert "second answer" not in c.get("/history").text


def test_history_shows_the_newest_200(tmp_path, monkeypatch):
    with make_app(tmp_path, FakeClient([reply(["m:0"])])) as app:
        ready(app)
        c = browser(app)
        ask(c, "How many volts?")
        db = app.state.lib.db
        with db:  # 200 more copies of that answer
            db.executemany(
                "INSERT INTO history (asked_at, question, result) "
                "SELECT asked_at, question, result FROM history WHERE id = 1",
                [()] * 200,
            )
        read = []
        real = library._saved_answer
        monkeypatch.setattr(library, "_saved_answer", lambda *a: read.append(a) or real(*a))
        html = c.get("/history").text
    assert html.count('<article class="answer"') == 200
    assert "newest 200 of 201" in html
    assert len(read) == 200 and read[0][0] == 201  # the oldest is never even parsed


def test_untrusted_text_is_escaped_inside_hx_disable(tmp_path):
    hostile = '<b hx-get="/x" hx-trigger="load">'
    with make_app(tmp_path, FakeClient([reply(["m:0"], hostile)])) as app:
        ready(app)
        c = browser(app)
        pages = [ask(c, hostile), c.get("/history").text]
    for html in pages:
        assert hostile not in html and "&lt;b hx-get=" in html
        body = html[html.index('<article class="answer" hx-disable>') :]
        assert body.index("&lt;b hx-get=") < body.index("</article>")
