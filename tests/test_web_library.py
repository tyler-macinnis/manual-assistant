"""The Library page: upload, refusals, progress, remove, and the PDF route."""

import hashlib
import os
import threading
import time

from manual_assistant import library
from manual_assistant.pdfgen import make_pdf
from manual_assistant.web import core

from .fakes import FakeClient
from .test_library import SECTIONS
from .web import add_doc, browser, make_app

VOLTS = make_pdf([["1 Ratings", "The widget runs at up to 12 volts."]], outline=[("1 Ratings", 0)])
TWO_PAGES = make_pdf([["Page one is about volts."], ["Page two is about amps."]])
SCAN = make_pdf([[]])


def upload(c, *files: tuple[str, bytes]):
    parts = [("files", (name, data, "application/pdf")) for name, data in files]
    return c.post("/library/upload", files=parts)


def stored(tmp_path) -> list[str]:
    return sorted(p.name for p in (tmp_path / "data" / "pdfs").iterdir())


def test_page_has_a_labelled_upload_form(tmp_path):
    with make_app(tmp_path) as app:
        html = browser(app).get("/library").text
        assert '<label class="dropzone" for="files">' in html
        assert 'id="files" name="files" multiple accept=".pdf,application/pdf"' in html
        assert 'hx-post="/library/upload"' in html and 'hx-target="#status"' in html
        assert 'role="status"' in html and "500 MB" in html
        assert "No documents yet" in html


def test_upload_lists_pages_chunks_and_warning_and_stores_by_hash(tmp_path, monkeypatch):
    core.Library(tmp_path / "data", FakeClient()).set_settings(max_pages=1)
    with make_app(tmp_path) as app:
        c = browser(app)
        r = upload(c, ("..\\..\\x<script>.pdf", TWO_PAGES))
        assert r.status_code == 200 and 'id="status"' in r.text
        app.state.indexer.wait()
        (doc,) = app.state.lib.documents()
        assert (doc.name, doc.status, doc.pages) == ("x_script", "ready", 1)
        html = c.get("/library").text
        assert "x_script" in html and "ready" in html and "keyword only" in html
        assert f'<td class="num">{doc.pages}</td><td class="num">{doc.chunks}</td>' in html
        assert "x_script has 2 pages; only the first 1 were indexed." in html
        assert "<script>" not in html.replace('<script src="/static/htmx.min.js">', "")
        assert stored(tmp_path) == [hashlib.sha256(TWO_PAGES).hexdigest() + ".pdf"]


def test_upload_is_streamed_to_a_random_file_that_the_job_deletes(tmp_path, monkeypatch):
    given = []
    original = core.Indexer.add

    def spy(self, filename, source):
        given.append((filename, source, source.read_bytes()))
        original(self, filename, source)

    monkeypatch.setattr(core.Indexer, "add", spy)
    with make_app(tmp_path) as app:
        uploads = tmp_path / "data" / "uploads"
        upload(browser(app), ("manual.pdf", VOLTS), ("other.pdf", TWO_PAGES))
        app.state.indexer.wait()
        assert [(f, p.parent, data) for f, p, data in given] == [
            ("manual.pdf", uploads, VOLTS),
            ("other.pdf", uploads, TWO_PAGES),
        ]
        assert all("manual" not in p.name and "other" not in p.name for _, p, _ in given)
        assert list(uploads.iterdir()) == []
        assert [d.name for d in app.state.lib.documents()] == ["manual", "other"]


def test_create_app_deletes_old_uploads_only(tmp_path):
    uploads = tmp_path / "data" / "uploads"
    uploads.mkdir(parents=True)
    old, recent = uploads / "old.tmp", uploads / "recent.tmp"
    for file in (old, recent):
        file.write_bytes(VOLTS)
    hours_ago = time.time() - library.ORPHAN_AGE - 60
    os.utime(old, (hours_ago, hours_ago))
    with make_app(tmp_path):
        # A recent one may be another serve's upload, still in its queue.
        assert list(uploads.iterdir()) == [recent]


def test_upload_refusals_with_their_reason(tmp_path):
    with make_app(tmp_path) as app:
        c = browser(app)
        assert upload(c, ("", b"")).status_code == 200  # Add pressed with no file chosen
        r = upload(c, ("notes.pdf", b"hello, not a pdf"))
        assert r.status_code == 200 and "notes is not a PDF" in r.text
        assert stored(tmp_path) == []

        upload(c, ("m.pdf", VOLTS), ("copy.pdf", VOLTS), ("scan.pdf", SCAN))
        app.state.indexer.wait()
        status = c.get("/library/status").text
        assert "notes is not a PDF" not in status  # each upload starts a new list
        assert "copy" in status and "already in the library as m" in status
        html = c.get("/library").text
        assert "already in the library as m" in html
        assert "failed" in html and "no text layer" in html.lower()  # the scan's own row
        assert {d.name: d.status for d in app.state.lib.documents()} == {
            "m": "ready",
            "scan": "failed",
        }


def test_upload_over_the_limit_is_refused_and_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "UPLOAD_LIMIT", 1000)
    with make_app(tmp_path) as app:
        r = upload(browser(app), ("m.pdf", VOLTS))
        assert r.status_code == 413 and "Add the files a few at a time" in r.text
        app.state.indexer.wait()
        assert app.state.lib.documents() == [] and stored(tmp_path) == []


class BlockingClient(FakeClient):
    def __init__(self) -> None:
        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()

    def embed(self, model, texts):
        self.started.set()
        self.release.wait(10)
        return super().embed(model, texts)


def test_status_polls_with_progress_while_embedding_then_stops(tmp_path):
    client = BlockingClient()
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed")
        c = browser(app)
        r = upload(c, ("m.pdf", VOLTS))
        assert 'hx-trigger="every 1s"' in r.text  # polling starts with the upload's answer
        assert client.started.wait(10)
        status = c.get("/library/status").text
        assert "Embedding m" in status
        assert "<progress" in status and 'hx-trigger="every 1s"' in status
        assert "<form" not in status
        page = c.get("/library").text  # the page answers while the indexer works
        assert "Embedding m" in page

        client.release.set()
        app.state.indexer.wait()
        r = c.get("/library/status")
        assert "hx-trigger" not in r.text and "<progress" not in r.text
        assert r.headers["hx-refresh"] == "true"  # so the table shows the result
        assert "hybrid" in c.get("/library").text


class HeldAfter(FakeClient):
    """Embedding calls pass until `free` have been made; then each waits for release."""

    def __init__(self, free: int) -> None:
        super().__init__()
        self.free = free
        self.held, self.release = threading.Event(), threading.Event()

    def embed(self, model, texts):
        if len(self.embed_calls) >= self.free:
            self.held.set()
            self.release.wait(10)
        return super().embed(model, texts)


def test_resumed_embedding_progress_counts_the_chunks_saved_before(tmp_path):
    client = HeldAfter(free=3)
    with make_app(tmp_path, client) as app:
        lib = app.state.lib
        lib.set_settings(embed_model="fake-embed")
        lib.add(SECTIONS, "m.pdf")  # 100 chunks
        lib.process(stop=lambda: len(client.embed_calls) >= 2)  # 2 batches of 16 saved
        assert lib.documents()[0].status == "embedding"

        app.state.indexer.process()  # resumes: one batch passes, then it is held
        assert client.held.wait(10)
        c = browser(app)
        status = c.get("/library/status").text
        assert "Embedding m: chunk 48 of 100" in status
        assert '<progress id="progress-1" max="100" value="48">' in status
        assert "<td>embedding</td>" in c.get("/library").text

        client.release.set()
        app.state.indexer.wait()
        assert lib.documents()[0].status == "ready"


def test_embedding_failure_note_and_try_again(tmp_path):
    client = FakeClient()
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed")
        client.embed_fails = True
        add_doc(app, "m", VOLTS)
        c = browser(app)
        html = c.get("/library").text
        assert "could not be built" in html and "use Try again" in html
        assert "run the command again" not in html
        assert 'action="/library/process"' in html and "keyword only" in html

        client.embed_fails = False
        r = c.post("/library/process", data={}, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (303, "/library")
        app.state.indexer.wait()
        html = c.get("/library").text
        assert "could not be built" not in html and "hybrid" in html


def test_remove_one_and_all_keep_history(tmp_path):
    with make_app(tmp_path) as app:
        for name in ("a", "b"):
            add_doc(app, name, make_pdf([[f"Document {name} talks about volts."]]))
        app.state.lib.ask("volts?")
        c = browser(app)
        html = c.get("/library").text
        assert html.count('<details class="confirm">') == 3  # each row, and remove all
        assert 'action="/library/remove"' in html and 'action="/library/remove-all"' in html

        r = c.post("/library/remove", data={"name": "a"}, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (303, "/library")
        app.state.indexer.wait()
        assert [d.name for d in app.state.lib.documents()] == ["b"]

        c.post("/library/remove-all", data={})
        app.state.indexer.wait()
        assert app.state.lib.documents() == [] and stored(tmp_path) == []
        assert len(app.state.lib.history()) == 1


def test_pdf_route_serves_the_stored_file_inline(tmp_path):
    with make_app(tmp_path) as app:
        add_doc(app, "m", VOLTS)
        add_doc(app, "..", TWO_PAGES)  # a name of dots, which a path would normalise away
        c = browser(app)
        r = c.get("/pdf", params={"name": "m"})
        assert r.status_code == 200 and r.content == VOLTS
        assert r.headers["content-type"] == "application/pdf"
        assert r.headers["content-disposition"].startswith("inline")
        assert c.get("/pdf", params={"name": ".."}).content == TWO_PAGES
        assert 'href="/pdf?name=m"' in c.get("/library").text
        for name in ("nope", "../library.sqlite", ""):
            assert c.get("/pdf", params={"name": name}).status_code == 404, name


class Gates(FakeClient):
    """Embedding call i waits for gate i's release, when it has a gate."""

    def __init__(self, *held: int) -> None:
        super().__init__()
        self.gates = {i: (threading.Event(), threading.Event()) for i in held}

    def embed(self, model, texts):
        if gate := self.gates.get(len(self.embed_calls)):
            gate[0].set()
            gate[1].wait(10)
        return super().embed(model, texts)


def test_an_upload_waits_visibly_and_joins_before_a_long_embedding_ends(tmp_path):
    client = Gates(0, 2)
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed")
        c = browser(app)
        upload(c, ("long.pdf", SECTIONS))  # 7 batches
        started, release = client.gates[0]
        assert started.wait(10)
        assert "Waiting short" in upload(c, ("short.pdf", VOLTS)).text
        assert "Waiting short" in c.get("/library/status").text
        release.set()

        started, release = client.gates[2]  # 0: long's first batch, 1: short, 2: long again
        assert started.wait(10)
        docs = {d.name: d.status for d in app.state.lib.documents()}
        assert docs == {"long": "embedding", "short": "ready"}
        release.set()
        app.state.indexer.wait()
        embedded = [text for call in client.embed_calls for text in call]
        assert len(client.embed_calls) == 8 and len(embedded) == len(set(embedded)) == 101
        assert {d.status for d in app.state.lib.documents()} == {"ready"}
