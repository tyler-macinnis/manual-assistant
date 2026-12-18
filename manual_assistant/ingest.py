"""Read PDFs into chunks that keep the document name, page and section title."""

from __future__ import annotations

import hashlib
import io
import logging
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

from pypdf import PdfReader

# pypdf warns about fonts it cannot fully decode on nearly every page.
logging.getLogger("pypdf").setLevel(logging.ERROR)

CHUNK_CHARS = 1500  # target size when a section has to be split
WHOLE_CHARS = 2400  # a section (often a table) up to this size stays in one chunk
OVERLAP_LINES = 2
MIN_HEADINGS = 3  # fewer heading-like lines than this is not a structure
CHUNKER_VERSION = 2  # bump when chunking changes, so cached chunks are rebuilt

# "5.3.2 Operating conditions", but not a sentence or a contents line with a page number.
HEADING = re.compile(r"^\d+(\.\d+){0,3}\s+[A-Z][^.]{2,70}(?<!\d)$")
CONTENTS_LINE = re.compile(r"(\.\s?){5,}\s*\d+$")  # "2.1 Core ........ 5"

Line = tuple[int, str]  # (1-based page number, text)
Progress = Callable[[int, int], None]


class NoTextLayer(Exception):
    """The PDF is a scan: there is no text to index."""


@dataclass(frozen=True)
class Chunk:
    id: str
    doc: str
    title: str  # the nearest heading, "" when the document has no structure
    path: str  # that heading with its parents, searched along with the text
    page_start: int
    page_end: int
    text: str

    @property
    def pages(self) -> str:
        # A plain hyphen, so any console can print the range.
        last = f"-{self.page_end}" if self.page_end > self.page_start else ""
        return f"{self.doc} p. {self.page_start}{last}"

    @property
    def citation(self) -> str:
        title = re.sub(r"^\d+(\.\d+)*\s+", "", self.title)
        return self.pages + (f" · {title}" if title else "")


@dataclass
class Document:
    name: str
    sha256: str
    pages: int
    chunks: list[Chunk]
    warnings: list[str] = field(default_factory=list)


def doc_name(filename: str) -> str:
    """A short name safe to use inside chunk ids: "my manual.pdf" -> "my_manual"."""
    stem = re.sub(
        r"\.pdf$", "", filename.replace("\\", "/").rsplit("/", 1)[-1], flags=re.IGNORECASE
    )
    return re.sub(r"[^A-Za-z0-9.-]+", "_", stem).strip("_") or "document"


def read_pdf(
    source: bytes | Path, name: str, progress: Progress | None = None, max_pages: int = 0
) -> Document:
    """Split a PDF, given as bytes or a path, into chunks. Reads only the first max_pages
    pages when that is above 0.

    Raises NoTextLayer for a scan and ValueError for a file pypdf cannot read.
    """
    try:
        if isinstance(source, bytes):
            sha = hashlib.sha256(source).hexdigest()
            reader = PdfReader(io.BytesIO(source))
        else:
            with open(source, "rb") as file:
                sha = hashlib.file_digest(file, "sha256").hexdigest()
            reader = PdfReader(source)
        total = len(reader.pages)
        count = min(total, max_pages) if max_pages > 0 else total
        pages = []
        for i in range(count):
            pages.append(reader.pages[i].extract_text() or "")
            if progress:
                progress(i + 1, count)
    except Exception as exc:  # pypdf raises many types for damaged or encrypted files
        raise ValueError(f"{name} could not be read as a PDF: {exc}") from exc

    warnings = []
    if count < total:
        warnings.append(f"{name} has {total} pages; only the first {count} were indexed.")
    if sum(len(p.strip()) for p in pages) < 20 * len(pages):
        raise NoTextLayer(
            f"{name} has no text layer (it looks like a scan), so it cannot be "
            "indexed. OCR is out of scope."
        )

    lines = _body_lines(pages)
    first_line: dict[int, int] = {}  # page -> index of its first line
    for index, (page, _) in enumerate(lines):
        first_line.setdefault(page, index)
    heads = _outline_heads(reader, lines, first_line) or _heading_heads(lines)
    if not heads or heads[0][0] > 0:
        heads.insert(0, (0, "", ""))  # text before the first heading, or all of it

    chunks: list[Chunk] = []

    for (start, title, path), (end, _, _) in pairwise([*heads, (len(lines), "", "")]):
        section = lines[start:end]
        # A line or two at the top of the next page, before its first heading, is
        # usually a running header: it must not add that page to the section.
        last = end - 1
        while (
            end < len(lines)
            and last > start
            and lines[last][0] == lines[end][0]
            and last - first_line[lines[end][0]] < 3
        ):
            last -= 1
        last_page = lines[last][0] if section else 0
        if len(section) < 2 and title:
            continue  # a heading directly followed by its first subsection
        if "revision history" in path.lower():
            continue  # it names every section that ever changed, so it matches every search
        for part in _split(section):
            # A contents page repeats every heading, so it would match every search.
            if sum(bool(CONTENTS_LINE.search(text)) for _, text in part) * 2 >= len(part):
                continue
            chunks.append(
                Chunk(
                    id=f"{name}:{len(chunks)}",
                    doc=name,
                    title=title,
                    path=path,
                    page_start=part[0][0],
                    page_end=max(part[0][0], min(part[-1][0], last_page)),
                    text="\n".join(text for _, text in part),
                )
            )
    return Document(name, sha, count, chunks, warnings)


def _body_lines(pages: list[str]) -> list[Line]:
    """Every non-empty line with its page, minus running headers and footers.

    A header left in would end the previous section one page late, since it
    comes before the next page's first heading.
    """
    per_page = [[line.strip() for line in text.splitlines() if line.strip()] for text in pages]

    def edges(rows: list[str]) -> set[int]:
        return set(range(min(3, len(rows)))) | set(range(max(0, len(rows) - 2), len(rows)))

    def key(line: str) -> str:
        return re.sub(r"\d+", "#", line)  # "DS8626 Rev 12 14/206" on every page

    seen = Counter(key(rows[i]) for rows in per_page for i in edges(rows))
    repeated = {k for k, n in seen.items() if len(pages) >= 4 and n >= 0.3 * len(pages)}
    return [
        (number, line)
        for number, rows in enumerate(per_page, 1)
        for i, line in enumerate(rows)
        if not (i in edges(rows) and key(line) in repeated)
    ]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _outline_heads(
    reader: PdfReader, lines: list[Line], first_line: dict[int, int]
) -> list[tuple[int, str, str]]:
    """(line index, title, path) for each PDF outline entry found in the text."""
    entries: list[tuple[int, str, str]] = []  # (page, title, path)

    def walk(items: list, parents: list[str]) -> None:
        last = ""
        for item in items:
            if isinstance(item, list):
                walk(item, [*parents, last] if last else parents)
                continue
            last = str(item.title).strip()
            try:
                page = reader.get_destination_page_number(item) + 1
            except Exception:  # noqa: BLE001
                continue  # an entry that points nowhere
            # A figure's text is scattered labels: leave it in its section.
            if last and not last.startswith("Figure"):
                entries.append((page, last, " > ".join([*parents, last])))

    try:
        walk(reader.outline, [])
    except Exception:  # noqa: BLE001
        return []  # a damaged outline: fall back to heading-like lines

    # The outline's order is not the text's: a table listed under its section
    # can sit after the next heading. So look over the whole page, then sort.
    found: dict[int, tuple[int, str, str]] = {}
    for page, title, path in entries:
        if page not in first_line:
            continue  # past the page cap, or a page with no text
        wanted = _norm(title)
        index = first_line[page]  # heading text not found: the section starts with the page
        for i in range(first_line[page], len(lines)):
            if lines[i][0] != page:
                break
            if i not in found and _starts(wanted, _norm(lines[i][1])):
                index = i
                break
        found.setdefault(index, (index, title, path))
    return sorted(found.values())


def _starts(title: str, line: str) -> bool:
    """Whether a line is the heading, or the first line of one that wraps."""
    return len(line) >= min(len(title), 6) and (title.startswith(line) or line.startswith(title))


def _heading_heads(lines: list[Line]) -> list[tuple[int, str, str]]:
    heads = [(i, text, text) for i, (_, text) in enumerate(lines) if HEADING.match(text)]
    return heads if len(heads) >= MIN_HEADINGS else []


def _split(lines: list[Line]) -> list[list[Line]]:
    """Keep a small section whole; cut a long one at line ends, with overlap."""
    if sum(len(text) + 1 for _, text in lines) <= WHOLE_CHARS:
        return [lines]
    parts: list[list[Line]] = []
    current: list[Line] = []
    size = 0
    for line in lines:
        current.append(line)
        size += len(line[1]) + 1
        if size >= CHUNK_CHARS:
            parts.append(current)
            current = current[-OVERLAP_LINES:]
            size = sum(len(text) + 1 for _, text in current)
    if len(current) > OVERLAP_LINES:
        parts.append(current)
    return parts
