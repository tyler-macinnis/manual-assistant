"""Make small text PDFs with pypdf, for the self-test, the tests, the benchmark and the evals."""

from __future__ import annotations

import io

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

Segment = tuple[float, float, float, float]  # x0, y0, x1, y1


def make_pdf(
    pages: list[list[str]],
    outline: list[tuple[str, int]] | None = None,
    metadata: dict[str, str] | None = None,
    rules: dict[int, list[Segment]] | None = None,
    font: str = "Helvetica",
) -> bytes:
    """A PDF with one text line per string; outline entries are (title, page index), rules are
    line segments drawn on a page, by page index."""
    writer = PdfWriter()
    font_object = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject(f"/{font}"),
        }
    )
    for n, lines in enumerate(pages):
        page = writer.add_blank_page(612, 792)
        ops = ["BT /F1 10 Tf 12 TL 40 760 Td"]
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"({escaped}) Tj T*")
        ops.append("ET")
        if segments := (rules or {}).get(n):
            ops += ["0.5 w", *(f"{a} {b} m {c} {d} l S" for a, b, c, d in segments)]
        stream = DecodedStreamObject()
        stream.set_data("\n".join(ops).encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_object})}
        )
    for title, index in outline or []:
        writer.add_outline_item(title=title, page_number=index)
    if metadata:
        writer.add_metadata(metadata)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def ruled_table(
    caption: str, rows: list[list[str]], widths: list[int], line: int = 0
) -> tuple[list[str], list[Segment]]:
    """The text lines and the grid of a ruled table, for make_pdf(..., font="Courier").

    Courier 10 pt is 6 pt per character with make_pdf's 12 pt leading from (40, 760), so
    space-padded rows line up with the grid. `line` is the caption's line index on the page.
    """
    assert all(len(cell) < width for row in rows for cell, width in zip(row, widths, strict=True))
    padded = ("".join(c.ljust(w) for c, w in zip(row, widths, strict=True)) for row in rows)
    text = [caption, *(line.rstrip() for line in padded)]
    xs = [40 + 6 * sum(widths[:i]) - 2 for i in range(len(widths) + 1)]
    # Each row's box runs from 3 pt below the line above it to 3 pt below its own baseline.
    ys = [760 - 12 * (line + i) + 9 for i in range(1, len(rows) + 2)]
    grid = [(xs[0], y, xs[-1], y) for y in ys] + [(x, ys[0], x, ys[-1]) for x in xs]
    return text, grid
