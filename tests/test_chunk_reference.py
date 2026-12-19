"""Chunking must not change: fixed fixtures give exactly the chunks recorded in
chunk_reference.json, which was written by chunker version 2, the 0.1.0 chunker, before table
reading and before the page limit became a setting. That holds both ways: with table reading
off, and with it on, since none of these PDFs has a ruled table ("outlined" has a "Table 1."
caption, so pdfplumber does look at it).

Run `python -m tests.test_chunk_reference` to write the reference again. Do that only when
chunking is meant to change, and bump CHUNKER_VERSION in the same commit.
"""

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from manual_assistant.ingest import read_pdf
from manual_assistant.pdfgen import make_pdf

REFERENCE = Path(__file__).with_name("chunk_reference.json")
WORDS = (
    "anchor beacon copper delta ember falcon garnet harbor indigo jasper kestrel lumen "
    "marble nickel onyx pepper quartz raven saffron timber umber violet willow xenon "
    "yarrow zephyr"
).split()


def structured() -> bytes:
    """Heading lines, a contents page, a revision history, running headers and footers, and
    one section longer than WHOLE_CHARS, so it is split with overlap."""
    contents = ["Contents", *[f"{n} Section {WORDS[n]} ........ {n + 1}" for n in range(1, 6)]]
    body = [
        ["1 Introduction", "The widget reads sensors and reports them.", "It has two ports."],
        [
            "2 Electrical ratings",
            *[f"Rating {WORDS[n % 26]} {WORDS[(n * 7) % 26]} is {n} volts." for n in range(90)],
        ],
        ["3 Pin description", "PA9 is USART1_TX.", "PA10 is USART1_RX."],
        ["4 Timing", "The clock runs at 48 MHz.", "4.1 Reset timing", "Reset takes 2 ms."],
        ["5 Revision history", "Rev 1: first release.", "Rev 2: added timing."],
    ]
    pages = [contents, *body]
    return make_pdf(
        [
            [f"ACME widget manual page {p}/{len(pages)}", *lines, f"Confidential rev 3 {p}"]
            for p, lines in enumerate(pages, 1)
        ]
    )


def outlined() -> bytes:
    return make_pdf(
        [
            ["Widget manual", "1 Overview", "The widget has two ports."],
            ["2 Ratings", "Table 1. Absolute maximum ratings", "VDD max 4.0 V", "TSTG 150 C"],
        ],
        outline=[("1 Overview", 0), ("2 Ratings", 1), ("Table 1. Absolute maximum ratings", 1)],
    )


def plain() -> bytes:
    return make_pdf([[f"page {p} line {n} " + "x" * 60 for n in range(30)] for p in (1, 2, 3)])


def long() -> bytes:
    """320 pages, one line each; the words vary, so no line looks like a running header."""
    return make_pdf(
        [
            [f"{WORDS[p % 26]} {WORDS[(p // 26) % 26]} {WORDS[(p * 5) % 26]} reading {p}"]
            for p in range(320)
        ]
    )


FIXTURES = {
    "injection": lambda: (Path(__file__).parents[1] / "evals/fixtures/injection.pdf").read_bytes(),
    "structured": structured,
    "outlined": outlined,
    "plain": plain,
    "long": long,
}
# Keyword arguments for read_pdf, per fixture.
OPTIONS: dict[str, dict] = {"long": {"max_pages": 300}}  # the old default cap


def chunked(name: str, source: bytes | Path | None = None, tables: bool = False) -> dict:
    doc = read_pdf(source or FIXTURES[name](), name, tables=tables, **OPTIONS.get(name, {}))
    return {
        "pages": doc.pages,
        "warnings": doc.warnings,
        "chunks": [asdict(c) for c in doc.chunks],
    }


@pytest.mark.parametrize("tables", [False, True])
@pytest.mark.parametrize("name", FIXTURES)
def test_chunks_match_the_reference(name, tables, tmp_path):
    expected = json.loads(REFERENCE.read_text(encoding="utf-8"))[name]
    assert chunked(name, tables=tables) == expected
    path = tmp_path / f"{name}.pdf"
    path.write_bytes(FIXTURES[name]())
    assert chunked(name, path, tables) == expected


if __name__ == "__main__":
    REFERENCE.write_text(
        json.dumps({name: chunked(name) for name in FIXTURES}, indent=1) + "\n", encoding="utf-8"
    )
