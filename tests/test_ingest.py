import pytest

from manual_assistant import ingest
from manual_assistant.ingest import Chunk, NoTextLayer, doc_name, read_pdf

from .pdfgen import make_pdf, ruled_table
from .test_chunk_reference import WORDS


def test_outline_gives_sections_with_pages_and_citations():
    pdf = make_pdf(
        [
            ["Widget manual", "1 Overview", "The widget has two ports."],
            ["2 Ratings", "Table 1. Absolute maximum ratings", "VDD max 4.0 V", "TSTG max 150 C"],
        ],
        outline=[("1 Overview", 0), ("2 Ratings", 1), ("Table 1. Absolute maximum ratings", 1)],
    )
    doc = read_pdf(pdf, "widget")
    by_title = {c.title: c for c in doc.chunks}
    assert by_title["1 Overview"].page_start == 1
    assert "two ports" in by_title["1 Overview"].text
    table = by_title["Table 1. Absolute maximum ratings"]
    assert (table.page_start, table.doc) == (2, "widget")
    assert "VDD max 4.0 V" in table.text and "TSTG" in table.text  # table kept together
    assert table.citation == "widget p. 2 · Table 1. Absolute maximum ratings"
    assert by_title["1 Overview"].citation == "widget p. 1 · Overview"
    assert "2 Ratings" not in by_title  # only a heading: no chunk of its own
    assert doc.pages == 2 and len({c.id for c in doc.chunks}) == len(doc.chunks)


def test_outline_listing_a_table_before_the_heading_that_precedes_it_in_the_text():
    pdf = make_pdf(
        [
            [
                "1 Serial",
                "Serial text.",
                "2 Audio",
                "Audio text.",
                "Table 1. Serial features",
                "Row a",
                "Row b",
            ]
        ],
        outline=[("1 Serial", 0), ("Table 1. Serial features", 0), ("2 Audio", 0)],
    )
    chunks = read_pdf(pdf, "m").chunks
    assert [c.title for c in chunks] == ["1 Serial", "2 Audio", "Table 1. Serial features"]
    assert chunks[1].text == "2 Audio\nAudio text."


def test_heading_lines_are_used_when_there_is_no_outline():
    pdf = make_pdf(
        [
            ["1 Introduction", "This is the intro."],
            ["2 Installation", "Bolt it down.", "3 Operation", "Press the button."],
        ]
    )
    doc = read_pdf(pdf, "m")
    assert [(c.title, c.page_start) for c in doc.chunks] == [
        ("1 Introduction", 1),
        ("2 Installation", 2),
        ("3 Operation", 2),
    ]


def test_falls_back_to_overlapping_chunks_that_keep_page_numbers():
    pages = [[f"page {p} line {n} " + "x" * 60 for n in range(30)] for p in (1, 2)]
    doc = read_pdf(make_pdf(pages), "plain")
    assert len(doc.chunks) > 2
    assert all(c.title == "" for c in doc.chunks)
    assert doc.chunks[0].citation == "plain p. 1"
    assert doc.chunks[-1].page_end == 2
    first, second = doc.chunks[0].text.splitlines(), doc.chunks[1].text.splitlines()
    assert first[-ingest.OVERLAP_LINES :] == second[: ingest.OVERLAP_LINES]
    joined = "\n".join(c.text for c in doc.chunks)
    assert all(line in joined for page in pages for line in page)  # nothing dropped


def test_running_headers_do_not_stretch_a_section_onto_the_next_page():
    names = ["Alpha", "Bravo", "Charlie", "Delta"]
    pages = [
        [
            f"ACME manual page {p}/4",
            f"{p} {name} section",
            *[f"{name} body line {chr(97 + n)}." for n in range(6)],
        ]
        for p, name in enumerate(names, 1)
    ]
    doc = read_pdf(make_pdf(pages), "m")
    assert [(c.page_start, c.page_end) for c in doc.chunks] == [(1, 1), (2, 2), (3, 3), (4, 4)]
    assert "ACME" not in "".join(c.text for c in doc.chunks)


def test_scanned_pdf_is_refused_clearly():
    with pytest.raises(NoTextLayer, match=r"no text layer.*OCR is out of scope"):
        read_pdf(make_pdf([[], []]), "scan")


def test_page_cap_indexes_the_first_pages_and_says_so():
    pdf = make_pdf([[f"text on page {p} is long enough"] for p in range(4)])
    doc = read_pdf(pdf, "big", max_pages=2)
    assert doc.pages == 2
    assert doc.warnings == ["big has 4 pages; only the first 2 were indexed."]
    assert max(c.page_end for c in doc.chunks) == 2
    whole = read_pdf(pdf, "big")  # the default, 0, is no limit
    assert (whole.pages, whole.warnings) == (4, [])
    assert read_pdf(pdf, "big", max_pages=4).warnings == []


def test_reads_a_path_as_it_reads_bytes(tmp_path):
    pdf = make_pdf([["1 Ratings", "The widget runs at up to 12 volts."]] * 2)
    path = tmp_path / "widget.pdf"
    path.write_bytes(pdf)
    assert read_pdf(path, "widget") == read_pdf(pdf, "widget")
    with pytest.raises(ValueError, match="could not be read"):
        read_pdf(tmp_path / "missing.pdf", "missing")


def test_not_a_pdf_is_a_value_error():
    with pytest.raises(ValueError, match="could not be read"):
        read_pdf(b"hello", "x")


def test_progress_reports_each_page():
    seen = []
    read_pdf(
        make_pdf([["some text on this page"]] * 3), "p", progress=lambda a, b: seen.append((a, b))
    )
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_citation_names_every_page_the_chunk_spans():
    assert (
        Chunk("d:0", "d", "5.2 Ratings", "5.2 Ratings", 80, 81, "x").citation
        == "d p. 80-81 · Ratings"
    )


def test_doc_name():
    assert doc_name("C:\\docs\\my manual (v2).PDF") == "my_manual_v2"
    assert doc_name("DS8626.pdf") == "DS8626"


HEADER = ["Pin", "Function", "Alternate", "Notes"]
WIDTHS = [8, 24, 14, 18]


def pin_rows(first: int, count: int) -> list[list[str]]:
    return [
        [
            f"PA{n}",
            f"{WORDS[n % 26]} {WORDS[(n * 7) % 26]} {WORDS[(n * 3) % 26]}",
            f"USART{n}_TX",
            f"{WORDS[(n * 5) % 26]} {n}",
        ]
        for n in range(first, first + count)
    ]


def long_table_pdf() -> bytes:
    lines, grid = ruled_table("Table 3. Pin functions", [HEADER, *pin_rows(0, 55)], WIDTHS, 1)
    return make_pdf([["The pins are listed below.", *lines]], rules={0: grid}, font="Courier")


def holding_rows(doc) -> list[list[str]]:
    """The lines of every chunk that holds a table row."""
    chunks = [c.text.splitlines() for c in doc.chunks]
    return [lines for lines in chunks if any(line.startswith("PA") for line in lines)]


def assert_caption_and_header_before_rows(doc) -> None:
    header = " | ".join(HEADER)
    for lines in holding_rows(doc):
        first = next(i for i, line in enumerate(lines) if line.startswith("PA"))
        assert any(line.startswith("Table 3. Pin functions") for line in lines[:first])
        assert header in lines[:first]


def test_a_ruled_table_too_long_for_one_chunk_keeps_caption_and_header_in_every_piece():
    doc = read_pdf(long_table_pdf(), "pins")
    assert len(holding_rows(doc)) >= 2
    assert_caption_and_header_before_rows(doc)
    lines = {line for c in doc.chunks for line in c.text.splitlines()}
    assert all(" | ".join(row) in lines for row in pin_rows(0, 55))
    assert all(" | " in line for line in lines if line.startswith("PA"))  # no pypdf rows left
    # The old reading cuts the table into pieces that lose the header: the check sees that.
    old = holding_rows(read_pdf(long_table_pdf(), "pins", tables=False))
    assert any(not any("Function" in line for line in lines) for lines in old)


def test_a_table_continued_over_pages_keeps_caption_and_header_in_every_piece():
    pages, rules = [["ACME pin guide page 1", "The pins are listed in table 3."]], {}
    for k in range(3):
        caption = "Table 3. Pin functions" + (" (continued)" if k else "")
        lines, rules[k + 1] = ruled_table(caption, [HEADER, *pin_rows(25 * k, 25)], WIDTHS, 1)
        pages.append([f"ACME pin guide page {k + 2}", *lines])
    pages += [[f"ACME pin guide page {p}", f"Closing words number {p}."] for p in (5, 6)]
    doc = read_pdf(make_pdf(pages, rules=rules, font="Courier"), "guide")
    assert_caption_and_header_before_rows(doc)
    text = "\n".join(c.text for c in doc.chunks)
    assert all(" | ".join(row) in text for row in pin_rows(0, 75))
    # Repeated on two pages, the caption looks like a running header; it must stay.
    assert "Table 3. Pin functions (continued)" in text
    assert "ACME" not in text  # the real running header is still removed


def twenty_pages() -> bytes:
    pages, rules = [], {}
    for p in range(20):
        if p % 5:
            pages.append([f"Prose about {WORDS[p]} on page {p + 1}.", f"More {WORDS[p + 1]}."])
        else:
            lines, rules[p] = ruled_table(f"Table {p}. Pins", [HEADER, *pin_rows(p, 4)], WIDTHS)
            pages.append(lines)
    return make_pdf(pages, rules=rules, font="Courier")


def _no_worker(source):
    raise RuntimeError("this worker cannot start")


def test_pool_and_in_process_table_reading_agree(monkeypatch):
    pdf = twenty_pages()
    monkeypatch.setattr(ingest, "TABLE_WORKERS", 0)
    alone = read_pdf(pdf, "twenty")
    assert "PA0 | " in alone.chunks[0].text
    monkeypatch.setattr(ingest, "TABLE_WORKERS", 2)
    assert read_pdf(pdf, "twenty") == alone
    # A pool that breaks is not the document's fault: its pages are read in this process.
    monkeypatch.setattr(ingest, "_open_tables", _no_worker)
    assert read_pdf(pdf, "twenty") == alone


def test_a_table_that_cannot_be_read_keeps_the_text_and_warns(monkeypatch):
    def broken(pdf, index):
        raise RuntimeError("bad table")

    # Workers would not see the patch, so read in this process.
    monkeypatch.setattr(ingest, "TABLE_WORKERS", 0)
    monkeypatch.setattr(ingest, "_page_tables", broken)
    doc = read_pdf(long_table_pdf(), "pins")
    assert doc.chunks == read_pdf(long_table_pdf(), "pins", tables=False).chunks
    assert len(doc.warnings) == 1
    assert "pins" in doc.warnings[0] and "bad table" in doc.warnings[0]
    assert "remove it and add it again" in doc.warnings[0]


def test_merge_joins_a_merged_header_and_moves_the_caption_to_the_table():
    table = [
        ["Pin number", None, "Pin name", "Notes"],
        ["LQFP64", "WLCSP90", "", None],
        ["1", "A1", "VBAT", "-"],
        ["2", "B2", "PC13", "x"],
    ]
    # pypdf put two rows first and the caption and header after them, as on DS8626 p. 51.
    text = "Intro.\n1 A1 VBAT -\nSee the notes.\n2 B2 PC13 x\nTable 7. Pin definitions\n"
    text += "Pin number Pin name Notes\nLQFP64 WLCSP90\nAfter."
    caption, header = (
        "Table 7. Pin definitions",
        "Pin number LQFP64 | Pin number WLCSP90 | Pin name | Notes",
    )
    rows = ["1 | A1 | VBAT | -", "2 | B2 | PC13 | x"]
    assert ingest._merge(text, [table]) == (
        "\n".join(["Intro.", caption, header, *rows, "See the notes.", "After."]),
        [(caption, header, rows)],
    )
    assert ingest._merge("a b\nc d", [[["a b"], ["c d"]]]) == ("a b\nc d", [])  # one column
    assert ingest.CAPTION.match("Table 2-1. Pin attributes")
    assert not ingest.CAPTION.match("Table 5 shows the pins")
