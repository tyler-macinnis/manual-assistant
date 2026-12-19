import pytest

from manual_assistant import ingest
from manual_assistant.ingest import Chunk, NoTextLayer, doc_name, read_pdf

from .pdfgen import make_pdf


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
