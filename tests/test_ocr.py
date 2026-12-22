"""Scanned PDFs, read page by page by a model: from an image-only PDF to a cited answer, and
everything that can interrupt it. No page image reaches a server: FakeClient tells the pages
apart by their shade (make_scan)."""

import io
import json
import shutil
import threading
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pytest
from PIL import Image

from manual_assistant import index, ingest, library, ocr
from manual_assistant.__main__ import main
from manual_assistant.answer import OCR_NOTICE
from manual_assistant.library import Library
from manual_assistant.pdfgen import make_pdf

from .fakes import FakeClient, make_scan
from .web import add_doc, ask, browser, make_app

VOLTS = make_pdf([["1 Ratings", "The widget runs at up to 12 volts."]], outline=[("1 Ratings", 0)])
PAGES = {
    1: "Widget manual\nThis manual describes the widget.",
    2: "The storage temperature is -65 to +150 °C.",
    3: "The flash endurance is 10 kcycles.",
}
SCAN = make_scan(3)
draw = ocr.draw  # the real one, in a worker process


@pytest.fixture(autouse=True)
def _draw_here(monkeypatch):
    """Draw in this process: a worker for each page would take most of the tests' time."""
    monkeypatch.setattr(ocr, "draw", ocr._draw)


def open_library(path: Path, client: FakeClient, **settings: str) -> Library:
    lib = Library(path, client)
    chosen = {"chat_model": "fake-chat", "embed_model": "fake-embed", "ocr_model": "eyes"}
    lib.set_settings(**{**chosen, **settings})
    return lib


def status(lib: Library) -> dict[str, str]:
    return {d.name: d.status for d in lib.documents()}


def saved_pages(lib: Library) -> int:
    return lib.db.execute("SELECT count(*) FROM ocr_pages").fetchone()[0]


def after(pages: int, client: FakeClient):
    """A stop() that says stop once that many pages have been read."""
    return lambda: len(client.ocr_calls) >= pages


# Refusal


def test_a_scan_is_refused_without_an_ocr_model_and_says_how_to_turn_it_on(tmp_path):
    client = FakeClient(scans=PAGES)
    lib = open_library(tmp_path, client, ocr_model="")
    info = lib.add(SCAN, "scan.pdf")
    assert info.status == "failed" and "no text layer" in info.error
    assert "manual-assistant settings --ocr-model NAME" in info.error
    assert list((tmp_path / "pdfs").iterdir()) == []

    # Choosing a model later does not bring it back; adding it again does.
    lib.set_settings(ocr_model="eyes")
    assert lib.process() == "" and status(lib) == {"scan": "failed"} and client.ocr_calls == []
    assert lib.add(SCAN, "scan.pdf").status == "ocr"


def test_an_ocr_model_is_never_suggested(tmp_path):
    lib = Library(tmp_path, FakeClient(models={"eyes": ["completion", "image"]}))
    assert lib.models().ocr == ["eyes"] and lib.settings().ocr_model == ""
    assert "No ocr model is chosen" in lib.test_model("ocr").error
    assert lib.test_model("ocr", "eyes").ok


# Reading


def test_a_scan_is_read_indexed_and_cited_on_its_page(tmp_path):
    pages = {p: f"{p} Topic {'abc'[p - 1]}\n{text}" for p, text in PAGES.items()}
    answer = json.dumps({"answer": "-65 to +150 °C", "chunk_ids": ["scan:1"]})
    client = FakeClient([answer], scans=pages)
    lib = open_library(tmp_path, client)
    assert lib.add(SCAN, "scan.pdf").status == "ocr" and client.ocr_calls == []  # add: no model
    seen = []
    assert lib.process(lambda *step: seen.append(step)) == ""
    assert client.ocr_calls == [1, 2, 3]
    assert [s[2:] for s in seen if s[1] == "ocr"] == [(0, 3), (1, 3), (2, 3), (3, 3)]

    [doc] = lib.documents()
    assert (doc.status, doc.pages, doc.ocr, doc.embedded) == ("ready", 3, True, True)
    result = lib.ask("What is the storage temperature?")
    assert [c.pages for c in result.citations] == ["scan p. 2"]
    assert OCR_NOTICE in result.notices and OCR_NOTICE in lib.history()[0].notices


def test_an_answer_from_a_text_pdf_has_no_ocr_notice(tmp_path):
    client = FakeClient([json.dumps({"answer": "12 V", "chunk_ids": ["m:0"]})], scans=PAGES)
    lib = open_library(tmp_path, client)
    lib.add(SCAN, "scan.pdf")
    lib.add(VOLTS, "m.pdf")
    lib.process()
    assert {d.name: d.ocr for d in lib.documents()} == {"m": False, "scan": True}
    result = lib.ask("How many volts does the widget run at?")
    assert result.answer == "12 V" and OCR_NOTICE not in result.notices


def test_a_scan_is_read_without_an_embedding_model(tmp_path):
    lib = open_library(tmp_path, FakeClient(scans=PAGES), embed_model="")
    lib.add(SCAN, "scan.pdf")
    assert lib.process() == "" and status(lib) == {"scan": "ready"}
    assert "kcycles" in lib.search("flash endurance").chunks[0].text


def test_a_normal_pdf_is_finished_before_a_queued_scan(tmp_path):
    client = FakeClient(scans=PAGES)
    lib = open_library(tmp_path, client)
    lib.add(SCAN, "a-scan.pdf")
    lib.add(VOLTS, "manual.pdf")
    at_first_page = {}

    def progress(name, stage, done, total):
        if stage == "ocr" and not at_first_page:
            at_first_page.update(status(lib))

    lib.process(progress)
    assert at_first_page == {"a-scan": "ocr", "manual": "ready"}
    assert status(lib) == {"a-scan": "ready", "manual": "ready"}


def test_the_page_limit_applies_and_raising_it_reads_only_the_new_pages(tmp_path):
    client = FakeClient(scans=PAGES)
    lib = open_library(tmp_path, client)
    lib.set_settings(max_pages=2)
    lib.add(SCAN, "scan.pdf")
    lib.process()
    [doc] = lib.documents()
    assert doc.pages == 2 and "only the first 2 were indexed" in doc.warnings[0]
    lib.set_settings(max_pages=0)
    lib.process()
    assert client.ocr_calls == [1, 2, 3] and lib.documents()[0].pages == 3


# Interruptions


def test_a_stopped_scan_resumes_at_the_next_page(tmp_path):
    client = FakeClient(scans=PAGES)
    lib = open_library(tmp_path, client)
    lib.add(SCAN, "scan.pdf")
    assert lib.process(stop=after(2, client)) == ""
    assert status(lib) == {"scan": "ocr"} and lib.search("storage").chunks == []
    lib.close()

    lib = Library(tmp_path, client)  # as after a restart
    seen = []
    assert lib.process(lambda *step: seen.append(step)) == ""
    assert client.ocr_calls == [1, 2, 3] and status(lib) == {"scan": "ready"}
    assert seen[0] == ("scan", "ocr", 2, 3)


def test_a_server_failure_keeps_the_pages_and_says_why(tmp_path):
    client = FakeClient(scans=PAGES)
    lib = open_library(tmp_path, client)
    lib.add(SCAN, "scan.pdf")

    def progress(name, stage, done, total):
        client.down = done == 1

    note = lib.process(progress)
    assert "could not reach llama.cpp" in note and "already read are kept" in note
    [doc] = lib.documents()
    assert doc.status == "ocr" and "could not reach llama.cpp" in doc.error and doc.chunks == 0
    assert saved_pages(lib) == 1

    client.down = False
    assert lib.process() == "" and client.ocr_calls == [1, 2, 3]
    [doc] = lib.documents()
    assert (doc.status, doc.error) == ("ready", "")


def test_one_scan_that_fails_does_not_hold_up_the_next(tmp_path):
    class Picky(FakeClient):
        def transcribe(self, model, instruction, jpeg):
            text = super().transcribe(model, instruction, jpeg)
            if text == "bad":
                raise library.AIError("llama.cpp returned HTTP 500: image refused")
            return text

    lib = open_library(tmp_path, Picky(scans={1: "bad", 5: "Good page about the gearbox."}))
    lib.add(make_scan(1), "a.pdf")
    lib.add(make_scan(1, first=5), "b.pdf")
    note = lib.process()
    assert status(lib) == {"a": "ocr", "b": "ready"} and "OCR of a stopped" in note


def test_a_cut_off_reply_is_tried_twice_then_reported_and_never_indexed(tmp_path):
    client = FakeClient(scans=PAGES | {1: [None, PAGES[1]], 2: None})
    lib = open_library(tmp_path, client)
    lib.add(SCAN, "scan.pdf")
    assert lib.process() == ""
    assert client.ocr_calls == [1, 1, 2, 2, 3]
    [doc] = lib.documents()
    assert doc.status == "ready" and doc.pages == 3
    [warning] = doc.warnings
    assert "OCR could not read page(s) 2 of scan" in warning
    [chunk] = lib.search("flash endurance widget").chunks
    assert "Widget manual" in chunk.text and "kcycles" in chunk.text  # pages 1 and 3
    lib.process()
    assert len(client.ocr_calls) == 5  # a failed page is not tried at every start


def test_a_scan_with_no_readable_page_fails_and_can_be_added_again(tmp_path):
    client = FakeClient(scans={1: [None, None, "Now it reads."]})
    lib = open_library(tmp_path, client)
    lib.add(make_scan(1), "scan.pdf")
    lib.process()
    [doc] = lib.documents()
    assert doc.status == "failed" and "could not read any page" in doc.error
    lib.add(make_scan(1), "scan.pdf")
    lib.process()
    assert status(lib) == {"scan": "ready"}


def test_a_new_chunker_version_uses_the_saved_pages_even_with_ocr_off(tmp_path, monkeypatch):
    client = FakeClient(scans=PAGES)
    lib = open_library(tmp_path, client)
    lib.add(SCAN, "scan.pdf")
    lib.process()
    lib.set_settings(ocr_model="")
    lib.close()
    monkeypatch.setattr(index, "CHUNKER_VERSION", index.CHUNKER_VERSION + 1)
    monkeypatch.setattr(ocr, "VERSION", ocr.VERSION + 1)  # a new instruction does not either
    lib = Library(tmp_path, client)
    assert status(lib) == {"scan": "queued"}
    assert lib.process() == "" and status(lib) == {"scan": "ready"}
    assert client.ocr_calls == [1, 2, 3]


def test_another_model_starts_an_unfinished_scan_again_and_never_mixes(tmp_path):
    client = FakeClient(scans=PAGES)
    lib = open_library(tmp_path, client)
    lib.add(SCAN, "scan.pdf")
    lib.process(stop=after(2, client))
    lib.set_settings(ocr_model="other-eyes")
    lib.process(stop=after(3, client))
    lib.set_settings(ocr_model="")
    assert lib.process() == ""
    assert "Waiting for an OCR model" in lib.documents()[0].error
    lib.set_settings(ocr_model="eyes")
    lib.process()
    assert client.ocr_calls == [1, 2, 1, 3] and status(lib) == {"scan": "ready"}


def test_removing_or_replacing_a_scan_deletes_its_pages(tmp_path):
    lib = open_library(tmp_path, FakeClient(scans=PAGES))
    lib.add(SCAN, "scan.pdf")
    lib.process()
    assert saved_pages(lib) == 3
    lib.add(VOLTS, "scan.pdf")
    assert saved_pages(lib) == 0
    lib.remove("scan")
    lib.add(SCAN, "scan.pdf")
    lib.process()
    lib.remove("scan")
    assert saved_pages(lib) == 0


def test_a_scan_removed_by_another_process_leaves_nothing_behind(tmp_path):
    client = FakeClient(scans=PAGES)
    lib, other = open_library(tmp_path, client), Library(tmp_path, client)
    lib.add(SCAN, "scan.pdf")
    lib.process(lambda _n, _s, done, _t: done == 1 and other.remove("scan"))
    assert client.ocr_calls == [1] and saved_pages(lib) == 0 and lib.documents() == []


def test_a_scan_removed_while_its_page_is_read_saves_nothing(tmp_path):
    class Removing(FakeClient):
        def transcribe(self, model, instruction, jpeg):
            other.remove("scan")
            return super().transcribe(model, instruction, jpeg)

    client = Removing(scans=PAGES)
    lib, other = open_library(tmp_path, client), Library(tmp_path, client)
    lib.add(SCAN, "scan.pdf")
    assert lib.process() == "" and client.ocr_calls == [1] and saved_pages(lib) == 0


def test_a_new_job_cuts_ocr_at_the_next_page(tmp_path):
    started, release = threading.Event(), threading.Event()

    class Gated(FakeClient):
        def transcribe(self, model, instruction, jpeg):
            started.set()
            release.wait(10)
            return super().transcribe(model, instruction, jpeg)

    client = Gated(scans=PAGES)
    with make_app(tmp_path, client) as app:
        app.state.lib.set_settings(embed_model="fake-embed", ocr_model="eyes")
        indexer, c = app.state.indexer, browser(app)
        indexer.add("scan.pdf", SCAN)
        assert started.wait(10)
        html = c.get("/library/status").text
        assert "Reading by OCR scan: page 0 of 3" in html
        indexer.remove("scan")
        release.set()
        indexer.wait()
        assert client.ocr_calls == [1] and app.state.lib.documents() == []


# Drawing


def test_a_page_is_drawn_in_a_worker_at_200_dpi_and_a_huge_one_is_capped(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(make_pdf([["Letter"]]))
    with Image.open(io.BytesIO(draw(path, 0))) as image:
        assert (image.format, image.mode, image.size) == ("JPEG", "L", (1700, 2200))
    with pytest.raises(ocr.PageError):
        draw(path, 7)

    Image.new("L", (100, 50)).save(path, "PDF", resolution=0.01)  # 720,000 points wide
    with Image.open(io.BytesIO(ocr._draw(path, 0))) as image:
        assert max(image.size) <= ocr.MAX_SIDE + 1


def test_a_page_that_crashes_the_renderer_is_reported_and_the_rest_is_read(tmp_path, monkeypatch):
    def crash_on_two(path, page):
        if page == 1:
            raise ocr.PageError("the PDF renderer crashed")
        return ocr._draw(path, page)

    monkeypatch.setattr(ocr, "draw", crash_on_two)
    lib = open_library(tmp_path, FakeClient(scans=PAGES))
    lib.add(SCAN, "scan.pdf")
    lib.process()
    [doc] = lib.documents()
    assert doc.status == "ready" and "page(s) 2 of scan" in doc.warnings[0]


def test_a_worker_that_cannot_start_leaves_the_scan_waiting(tmp_path, monkeypatch):
    def broken(path, page):
        raise BrokenProcessPool("no worker")

    monkeypatch.setattr(ocr, "draw", broken)
    lib = open_library(tmp_path, FakeClient(scans=PAGES))
    lib.add(SCAN, "scan.pdf")
    assert "no worker" in lib.process()
    assert status(lib) == {"scan": "ocr"} and saved_pages(lib) == 0


# Tables


def read(tmp_path, *texts: str) -> ingest.Document:
    path = tmp_path / "scan.pdf"
    path.write_bytes(make_scan(len(texts)))
    return ingest.read_ocr(path, "scan", "sha", list(texts))


def test_a_long_table_repeats_its_caption_and_header(tmp_path):
    rows = [f"P{i} | signal number {i} of the port | {i} mA" for i in range(120)]
    page = ["Table 7. Pins", "Pin | Name | Current", *rows, "56/206 | DS8626 Rev 12"]
    chunks = read(tmp_path, "\n".join(page)).chunks
    assert len(chunks) > 2
    for chunk in chunks:
        assert chunk.text.splitlines()[:2] == ["Table 7. Pins", "Pin | Name | Current"]
    text = "\n".join(c.text for c in chunks)
    assert all(row in text for row in rows)


@pytest.mark.parametrize(
    ("lines", "header", "rows"),
    [
        (["A | B", "1 | 2", "3 | 4"], "A | B", ["1 | 2", "3 | 4"]),
        # Two header rows: a span over columns is repeated beside itself, one over rows below.
        (
            ["Symbol | Value | Value", "Symbol | Min | Max", "VDD | 1.8 | 3.6"],
            "Symbol | Value Min | Value Max",
            ["VDD | 1.8 | 3.6"],
        ),
        # The span written once, on a line of its own, as qwen4-35b-a3b does on DS8626 p. 56.
        (["Pin number", "LQFP64 | LQFP100", "37 | 63"], "LQFP64 | LQFP100", ["37 | 63"]),
        # Cells of several lines, which qwen4-35b-a3b breaks the row for (DS8626 p. 112).
        (
            [
                "Symbol | Conditions | Value",
                "Min | Unit",
                "tME | TA = 0 to 40",
                "VDD = 3.3 V",
                "VPP = 8.5 V | 6.9 | s",
                "VPP | - | 7 | V",
            ],
            "Symbol | Conditions | Value Min | Unit",
            ["tME | TA = 0 to 40 VDD = 3.3 V VPP = 8.5 V | 6.9 | s", "VPP | - | 7 | V"],
        ),
        # The last cell's second line, and a row that no joining makes whole, stay as they are.
        (
            ["A | B | C", "1 | 2 | three", "more", "4 | 5", "6 | 7 | 8"],
            "A | B | C",
            ["1 | 2 | three", "more", "4 | 5", "6 | 7 | 8"],
        ),
        # Empty cells at both ends, and a footer after the last row.
        (["A | B | C", "| 2 |", "1 | | 3", "Rev 12 | 7"], "A | B | C", ["| 2 |", "1 | | 3"]),
    ],
    ids=["plain", "two-rows", "span-on-its-own", "broken-rows", "loose-line", "empty-and-footer"],
)
def test_ocr_tables(lines, header, rows):
    text, tables = ingest._ocr_tables("\n".join(["Table 1. T", *lines, "after"]))
    assert tables == [("Table 1. T", header, rows)]
    kept = text.splitlines()
    assert header in kept and kept[-1] == "after" and all(row in kept for row in rows)


@pytest.mark.parametrize(
    "text",
    [
        "Some prose.\n56/206 | DS8626 Rev 12",  # a footer
        "Table 5. Caption\n56/206 | DS8626 Rev 12",  # a caption with nothing but a footer
        "A | B\n1 | 2",  # no caption
        "Table 5. Caption\none\ntwo\nthree\nA | B\n1 | 2",  # too far from the caption
    ],
)
def test_stray_bars_are_not_a_table(text):
    assert ingest._ocr_tables(text) == (text, [])


def test_text_after_a_table_is_not_part_of_it():
    text = "Table 1. T\nA | B\n1 | 2\n\n1. A footnote.\n\n6.3 Next\nx | y"
    assert ingest._ocr_tables(text)[1] == [("Table 1. T", "A | B", ["1 | 2"])]


def test_a_long_table_of_broken_rows_repeats_its_header(tmp_path):
    rows = [f"P{i} | TA = 25 C\nVDD = 3.3 V\nVPP = {i} V | {i} | mA" for i in range(80)]
    chunks = read(tmp_path, "\n".join(["Table 7. Pins", "Pin | When | Max | Unit", *rows])).chunks
    assert len(chunks) > 2
    assert all(c.text.splitlines()[1] == "Pin | When | Max | Unit" for c in chunks)
    assert "P9 | TA = 25 C VDD = 3.3 V VPP = 9 V | 9 | mA" in "\n".join(c.text for c in chunks)


# The interfaces


def test_the_pages_say_what_was_read_by_ocr(tmp_path):
    reply = json.dumps({"answer": "-65 to +150 °C", "chunk_ids": ["scan:0"]})
    client = FakeClient(
        [reply], models={"eyes": ["completion", "image"], "blind": ["completion"]}, scans=PAGES
    )
    with make_app(tmp_path, client) as app:
        c = browser(app)
        add_doc(app, "scan", SCAN)
        html = c.get("/library").text
        assert "A model that accepts images can read it: choose one in Settings" in html
        form = {"chat_model": "blind", "server_url": "http://127.0.0.1:8080", "max_pages": "0"}
        assert "Choose an OCR model" in c.post("/settings/test", data=form | {"test": "ocr"}).text
        form["ocr_model"] = "eyes"
        assert "OCR model: OK in" in c.post("/settings/test", data=form | {"test": "ocr"}).text
        c.post("/settings", data=form)
        assert app.state.lib.settings().ocr_model == "eyes"

        client.ocr_calls.clear()
        add_doc(app, "scan", SCAN)
        assert client.ocr_calls == [1, 2, 3]
        assert "(read by OCR)" in c.get("/library").text
        assert OCR_NOTICE in ask(c, "What is the storage temperature?")
        [answer] = app.state.lib.history()
        assert " data-scan>" in c.get(f"/source/{answer.id}/0").text

        client.down = True
        add_doc(app, "more", make_scan(1, first=5))
        html = c.get("/library").text
        assert "OCR not finished" in html and "could not reach llama.cpp" in html
        assert "Try again" in html and "manual-assistant" not in html


def test_the_command_line_reads_a_scan(tmp_path, capsys):
    client = FakeClient(models={"eyes": ["completion", "image"]}, scans=PAGES)
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(SCAN)

    def run(*args: str) -> str:
        main(list(args), client)
        said = capsys.readouterr()
        return said.out + said.err

    assert "settings --ocr-model NAME" in run("add", str(pdf))
    assert "OCR model: eyes" in run("settings", "--ocr-model", "eyes")
    assert "eyes  (chosen)" in run("models").split("OCR models:")[1]
    out = run("add", str(pdf))
    assert "added, a scan" in out and "ocr 3/3" in out
    assert "ready  3 pages" in (listed := run("list")) and "read by OCR" in listed
    assert "ocr model eyes: ok" in run("models", "--test")
    assert "OCR model: (none)" in run("settings", "--ocr-model", "none")


def test_an_upgraded_format_1_folder_reads_a_scan(tmp_path):
    folder = tmp_path / "format1"
    source = Path(__file__).parent / "format1_folder"  # never opened in place
    shutil.copytree(source, folder, ignore=shutil.ignore_patterns("README.md"))
    lib = open_library(folder, FakeClient(scans=PAGES))
    assert lib.db.execute("PRAGMA user_version").fetchone() == (len(library.MIGRATIONS),)
    lib.add(SCAN, "scan.pdf")
    assert lib.process() == "" and status(lib) == {"scan": "ready", "tiny": "ready"}
    assert {d.name: d.ocr for d in lib.documents()} == {"scan": True, "tiny": False}
