"""Read PDFs into chunks that keep the document name, page and section title."""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import signal
from collections import Counter
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from itertools import islice, pairwise
from multiprocessing import get_context
from pathlib import Path

from pypdf import PdfReader

# pypdf warns about fonts it cannot fully decode on nearly every page.
logging.getLogger("pypdf").setLevel(logging.ERROR)
logging.getLogger("pdfminer").setLevel(logging.ERROR)  # pdfplumber's parser, the same

CHUNK_CHARS = 1500  # target size when a section has to be split
WHOLE_CHARS = 2400  # a section (often a table) up to this size stays in one chunk
OVERLAP_LINES = 2
MIN_HEADINGS = 3  # fewer heading-like lines than this is not a structure
CHUNKER_VERSION = 4  # bump when chunking changes, so cached chunks are rebuilt
TABLE_WORKERS = min(4, os.cpu_count() or 1)  # processes that find tables; 0 = this process
POOL_PAGES = 16  # a shorter document is read in this process: starting workers costs more

# "5.3.2 Operating conditions", but not a sentence or a contents line with a page number.
HEADING = re.compile(r"^\d+(\.\d+){0,3}\s+[A-Z][^.]{2,70}(?<!\d)$")
CONTENTS_LINE = re.compile(r"(\.\s?){5,}\s*\d+$")  # "2.1 Core ........ 5"
# ST's "Table 7. Pin definitions", TI's "Table 2-1. Pin attributes"; not "Table 5 shows".
CAPTION = re.compile(r"^Table\s+\d+(?:-\d+)?\.\s")

Line = tuple[int, str]  # (1-based page number, text)
Progress = Callable[[int, int], None]
Table = tuple[str, str, list[str]]  # caption ("" if none), header, rows; cells joined by " | "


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
    source: bytes | Path,
    name: str,
    progress: Progress | None = None,
    max_pages: int = 0,
    tables: bool = True,
) -> Document:
    """Split a PDF, given as bytes or a path, into chunks. Reads only the first max_pages
    pages when that is above 0. With tables, ruled tables on pages with a "Table N." caption
    are read with pdfplumber, one row per line; pypdf reads all other text.

    Raises NoTextLayer for a scan (see read_ocr) and ValueError for a file pypdf cannot read.
    """
    pool: ProcessPoolExecutor | None = None
    pending: dict[int, Future | None] = {}  # page index -> its tables; None: find them here
    queue: list[int] = []  # caption pages not yet handed to the pool
    try:
        try:
            if isinstance(source, bytes):
                sha = hashlib.sha256(source).hexdigest()
                reader = PdfReader(io.BytesIO(source))
            else:
                with open(source, "rb") as file:
                    sha = hashlib.file_digest(file, "sha256").hexdigest()
                reader = PdfReader(source)
            count = _count(reader, max_pages)
            pages = []
            for i in range(count):
                pages.append(reader.pages[i].extract_text() or "")
                if tables and any(CAPTION.match(line.strip()) for line in pages[i].splitlines()):
                    if pool is None and TABLE_WORKERS and count > POOL_PAGES:
                        # spawn, not fork, on every OS: the app reads on a thread.
                        pool = ProcessPoolExecutor(
                            TABLE_WORKERS,
                            mp_context=get_context("spawn"),
                            initializer=_open_tables,
                            initargs=(source,),
                        )
                    queue.append(i)
                _feed(pool, queue, pending)  # every page: workers find tables while pypdf reads
                if progress:
                    progress(i + 1, count)
        except Exception as exc:  # pypdf raises many types for damaged or encrypted files
            raise ValueError(f"{name} could not be read as a PDF: {exc}") from exc

        warnings = _limited(reader, name, count)
        if sum(len(p.strip()) for p in pages) < 20 * len(pages):
            raise NoTextLayer(
                f"{name} has no text layer (it looks like a scan), so its text cannot be read."
            )
        found, errors = _find_tables(source, pool, queue, pending)
    finally:
        if pool:
            pool.shutdown(wait=True, cancel_futures=True)

    if errors:
        first = min(errors)
        warnings.append(
            f"Tables on {len(errors)} page(s) of {name}, from page {first + 1}, could not be "
            f"read ({errors[first]}); that text is indexed without them. A newer version may "
            "read them: after updating, remove it and add it again."
        )
    merged = list(pages)
    page_tables: dict[int, list[Table]] = {}  # page number -> its tables as merged
    for i, raw in sorted(found.items()):
        merged[i], page_tables[i + 1] = _merge(pages[i], raw)
    return _document(reader, name, sha, pages, merged, page_tables, warnings)


def page_count(source: Path, max_pages: int = 0) -> int:
    """How many pages of a PDF are to be read under the page limit."""
    return _count(PdfReader(source), max_pages)


def read_ocr(source: Path, name: str, sha: str, texts: list[str | None]) -> Document:
    """Split a scan into chunks, given the text a model read on each of its pages; None is a
    page it could not read. The PDF is opened for its outline only."""
    reader = PdfReader(source)
    warnings = _limited(reader, name, len(texts))
    if missed := [str(i) for i, text in enumerate(texts, 1) if text is None]:
        warnings.append(
            f"OCR could not read page(s) {', '.join(missed)} of {name}, so what they say is not "
            "searched. To try again, remove it and add it again."
        )
    pages = [text or "" for text in texts]
    read = [_ocr_tables(text) for text in pages]
    page_tables = {number: tables for number, (_, tables) in enumerate(read, 1) if tables}
    return _document(reader, name, sha, pages, [text for text, _ in read], page_tables, warnings)


def _count(reader: PdfReader, max_pages: int) -> int:
    total = len(reader.pages)
    return min(total, max_pages) if max_pages > 0 else total


def _limited(reader: PdfReader, name: str, count: int) -> list[str]:
    total = len(reader.pages)
    if count == total:
        return []
    return [f"{name} has {total} pages; only the first {count} were indexed."]


def _document(
    reader: PdfReader,
    name: str,
    sha: str,
    pages: list[str],
    merged: list[str],
    page_tables: dict[int, list[Table]],
    warnings: list[str],
) -> Document:
    """The chunks of the pages' text, however it was read. `merged` is the pages with their
    tables, one row per line; page_tables holds those tables by page number."""
    keep = {
        (page, line)
        for page, merged_tables in page_tables.items()
        for caption, header, rows in merged_tables
        for line in (caption, header, *rows)
    }
    lines = _body_lines(pages, merged, keep)
    repeat = _table_heads(lines, page_tables)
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
        table_heads = {i - start: repeat[i] for i in range(start, end) if i in repeat}
        for part in _split(section, table_heads):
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
    return Document(name, sha, len(pages), chunks, warnings)


def _body_lines(
    pages: list[str], merged: list[str] | None = None, keep: set[Line] | frozenset = frozenset()
) -> list[Line]:
    """Every non-empty line with its page, minus running headers and footers.

    A header left in would end the previous section one page late, since it
    comes before the next page's first heading. Running headers are found in the pages as
    pypdf read them; the lines returned are from `merged` (the pages with their tables) when
    given, and a line in `keep`, such as a table caption repeated on each page, is never
    dropped.
    """

    def split(texts: list[str]) -> list[list[str]]:
        return [[line.strip() for line in text.splitlines() if line.strip()] for text in texts]

    def edges(rows: list[str]) -> set[int]:
        return set(range(min(3, len(rows)))) | set(range(max(0, len(rows) - 2), len(rows)))

    def key(line: str) -> str:
        return re.sub(r"\d+", "#", line)  # "DS8626 Rev 12 14/206" on every page

    seen = Counter(key(rows[i]) for rows in split(pages) for i in edges(rows))
    repeated = {k for k, n in seen.items() if len(pages) >= 4 and n >= 0.3 * len(pages)}
    return [
        (number, line)
        for number, rows in enumerate(split(merged or pages), 1)
        for i, line in enumerate(rows)
        if (number, line) in keep or not (i in edges(rows) and key(line) in repeated)
    ]


_worker_pdf = None  # the PDF a table worker process opened, once


def _open_tables(source: bytes | Path) -> None:
    """Start a table worker: it opens the PDF once for all the pages it is given."""
    global _worker_pdf
    # Ctrl+C reaches every process in the console window. Only the parent acts on it, and it
    # shuts this pool down; otherwise each worker prints its own traceback.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    import pdfplumber  # here, not at the top: it adds about 0.3 s to every command start

    _worker_pdf = pdfplumber.open(io.BytesIO(source) if isinstance(source, bytes) else source)


def _worker_tables(index: int) -> list[list[list[str | None]]]:
    return _page_tables(_worker_pdf, index)


def _feed(pool: ProcessPoolExecutor | None, queue: list[int], pending: dict) -> None:
    """Hand queued pages to the pool, two per worker at a time: closing the app waits for the
    pages in flight, so it must not be every caption page of a long document."""
    recent = islice(reversed(pending.values()), 2 * TABLE_WORKERS)  # older ones finished first
    busy = sum(future is not None and not future.done() for future in recent)
    while queue and (pool is None or busy < 2 * TABLE_WORKERS):
        index = queue.pop(0)
        pending[index] = _submit(pool, index)
        busy += 1


def _submit(pool: ProcessPoolExecutor | None, index: int) -> Future | None:
    if pool is None:
        return None
    try:
        return pool.submit(_worker_tables, index)
    except (RuntimeError, OSError):  # BrokenProcessPool is a RuntimeError
        # A worker failed to start, or Python is shutting down: this process reads the page.
        return None


def _page_tables(pdf, index: int) -> list[list[list[str | None]]]:
    """The rows of each table pdfplumber finds on one page; a merged cell is None."""
    page = pdf.pages[index]
    try:
        # Rotated header text comes out reversed ("epyt niP") unless read bottom to top.
        return [table.extract(char_dir_rotated="btt") for table in page.find_tables()]
    finally:
        page.close()  # frees the page's parsed objects, or a long document keeps them all


def _find_tables(
    source: bytes | Path,
    pool: ProcessPoolExecutor | None,
    queue: list[int],
    pending: dict[int, Future | None],
) -> tuple[dict[int, list], dict[int, Exception]]:
    """Each page's tables, and the error for each page whose tables could not be read.

    A worker that dies is not the page's fault, so its pages are read here instead. Running
    out of memory or a missing pdfplumber stops the reading: the document can be read again.
    """
    found: dict[int, list] = {}
    errors: dict[int, Exception] = {}
    here = []
    for index in [*pending, *queue]:
        _feed(pool, queue, pending)  # a page is done: give its worker the next one
        future = pending[index]
        if future is None:
            here.append(index)
            continue
        try:
            found[index] = future.result()
        except BrokenProcessPool:
            here.append(index)
        except Exception as exc:  # noqa: BLE001  pdfplumber failed on this page
            errors[index] = _page_error(exc)
    if not here:
        return found, errors
    import pdfplumber  # here, not at the top: it adds about 0.3 s to every command start

    try:
        with pdfplumber.open(io.BytesIO(source) if isinstance(source, bytes) else source) as pdf:
            for index in here:
                try:
                    found[index] = _page_tables(pdf, index)
                except Exception as exc:  # noqa: BLE001
                    errors[index] = _page_error(exc)
    except Exception as exc:  # noqa: BLE001  pdfplumber cannot open what pypdf read
        errors.update(dict.fromkeys(set(here) - found.keys() - errors.keys(), _page_error(exc)))
    return found, errors


def _page_error(exc: Exception) -> Exception:
    if isinstance(exc, (MemoryError, ImportError)):
        raise exc
    return exc


def _merge(text: str, tables: list[list[list[str | None]]]) -> tuple[str, list[Table]]:
    """A page's text with each table pdfplumber found in place of pypdf's reading of it.

    A pypdf line fits a table when its letters and digits all occur in the table's cells. The
    table's reading is the longest unbroken run of fitting lines; it is replaced by the
    caption, the header and one line per row. A table that matches fewer than two lines is
    left out. Lines outside the run stay pypdf's.
    """
    found = []
    for table in tables:
        rows = [row for row in table if any(_cell(c) for c in row)]
        if len(rows) >= 2 and len(rows[0]) >= 2:  # else a boxed note or a figure frame
            found.append(rows)
    lines = [(line.strip(), False) for line in text.splitlines() if line.strip()]  # (text, ours)
    merged: list[Table] = []
    for rows in found:
        cells = _norm("".join(c or "" for row in rows for c in row))
        letters = [_norm(line) for line, _ in lines]
        fits = [not ours and n in cells for n, (_, ours) in zip(letters, lines, strict=True)]
        covered = [fit and bool(n) for fit, n in zip(fits, letters, strict=True)]
        # Runs of fitting lines of 4 or more characters, so a stray match elsewhere on the
        # page, or another table sharing a row, is not taken. "-" fits any table: no break.
        runs: list[list[int]] = [[]]
        for i, n in enumerate(letters):
            if not fits[i]:
                runs.append([])
            elif len(n) >= 4:
                runs[-1].append(i)
        strong = max(runs, key=len)
        if len(strong) < 2:
            continue
        first, last = strong[0], strong[-1]
        captions = [i for i, (line, ours) in enumerate(lines) if not ours and CAPTION.match(line)]
        cap = next((i for i in reversed(captions) if i < first), -1)
        if cap < 0 and captions and len(found) == 1:
            cap = captions[0]  # pypdf can put the caption after the rows (DS8626 p. 51)
        caption = lines[cap][0] if cap >= 0 else ""
        header, body = _header(rows)
        block = [(line, True) for line in [caption, header, *body] if line]
        lines = (
            [line for i, line in enumerate(lines[:first]) if i != cap]
            + block
            + [
                line
                for i, line in enumerate(lines)
                if first <= i <= last and not covered[i] and i != cap
            ]
            + [line for i, line in enumerate(lines) if i > last and i != cap]
        )
        merged.append((caption, header, body))
    return ("\n".join(line for line, _ in lines) if merged else text), merged


def _cell(cell: str | None) -> str:
    return " ".join((cell or "").split())


def _header(rows: list[list[str | None]]) -> tuple[str, list[str]]:
    """The header line and the data rows. A first row with merged cells (None) spans the
    columns below it, so it is filled from the left and joined with the second row."""
    top, rest = [_cell(c) for c in rows[0]], rows[1:]
    if None in rows[0]:
        for i, c in enumerate(rows[0]):
            if c is None and i:
                top[i] = top[i - 1]
        top = [f"{a} {_cell(b)}".strip() for a, b in zip(top, rest[0], strict=True)]
        rest = rest[1:]
    # Stripped as the page's lines are, or an empty first or last cell leaves a space.
    return " | ".join(top).strip(), [" | ".join(_cell(c) for c in row).strip() for row in rest]


def _cells(line: str) -> list[str]:
    """The cells of a transcribed table row; an empty one at either end has lost its space."""
    return [cell.strip() for cell in re.split(r"\s\|(?=\s)", f" {line} ")]


def _ocr_tables(text: str) -> tuple[str, list[Table]]:
    """A transcribed page and its tables: a "Table N." caption followed by " | " rows. A header
    of two rows is joined into one line, as _header does for pdfplumber's tables.

    Up to two lines may stand between the caption and the rows: a caption that wraps, or a
    heading over several columns that the model wrote once, on its own.
    """
    stripped = [line.strip() for line in text.splitlines()]
    lines = [line for line in stripped if line]
    after_blank = [not before for before, line in pairwise(["", *stripped]) if line]
    tables: list[Table] = []
    out: list[str] = []
    caption, gap = "", 0
    i = 0
    while i < len(lines):
        if len(_cells(lines[i])) == 1:
            if CAPTION.match(lines[i]):
                caption, gap = lines[i], 0
            else:
                gap += 1
            out.append(lines[i])
            i += 1
            continue
        # The rows, and the lines without a cell border among them: parts of a cell.
        end = last = i
        while end < len(lines) and not CAPTION.match(lines[end]):
            if len(_cells(lines[end])) > 1:
                last = end
            elif after_blank[end]:
                break
            end += 1
        end = last + 1
        rows = _whole_rows(lines[i:end])
        cells = [_cells(row) for row in rows]
        # A page footer with a " | " in it can follow the last row: it has other cells.
        size = len(rows) - (len(cells[-1]) != max(map(len, cells)))
        if caption and gap <= 2 and size > 1:
            head = 2 if size > 2 and _two_row_header(cells[0], cells[1]) else 1
            header = rows[0]
            if head == 2:
                pairs = zip(cells[0], cells[1], strict=True)
                header = " | ".join(a if a == b else f"{a} {b}".strip() for a, b in pairs).strip()
            tables.append((caption, header, rows[head:size]))
            out += [header, *rows[head:]]
        else:
            out += lines[i:end]
        caption, i = "", end
    return "\n".join(out), tables


def _whole_rows(lines: list[str]) -> list[str]:
    """The rows of a transcribed table, one line each. A cell of several lines breaks its row:
    a row that is short of cells takes the lines after it when that makes it exactly whole."""
    counts = [len(_cells(line)) for line in lines]
    width = max(counts)
    rows: list[str] = []
    i = 0
    while i < len(lines):
        end, cells = i + 1, counts[i]
        # The first and last cells that meet at a line break are one cell. Eight lines at most,
        # so a long run of broken rows stays cheap.
        while 1 < cells < width and end < min(len(lines), i + 8):
            cells += counts[end] - 1
            end += 1
        if cells != width:
            end = i + 1
        rows.append(" ".join(lines[i:end]))
        i = end
    return rows


def _two_row_header(top: list[str], second: list[str]) -> bool:
    """A cell that spans is repeated: beside itself in the top row when it spans columns, below
    itself when it spans both rows. A header of one row has neither."""
    if len(top) != len(second):
        return False
    repeats = [*pairwise(top), *zip(top, second, strict=True)]
    return any(a == b and _norm(a) for a, b in repeats)


def _table_heads(lines: list[Line], tables: dict[int, list[Table]]) -> dict[int, list[Line]]:
    """For each line that is a table row: its table's caption and header, to repeat at the
    top of a piece that starts with that row."""
    todo = {page: list(page_tables) for page, page_tables in tables.items()}
    repeat: dict[int, list[Line]] = {}
    head: list[Line] = []
    rows: list[Line] = []  # the current table's rows still to find, in order
    for i, line in enumerate(lines):
        if rows and line == rows[0]:
            repeat[i] = head
            rows = rows[1:]
            continue
        rows = []
        page, text = line
        for table in todo.get(page, []):
            caption, header, body = table
            if text == header:
                todo[page].remove(table)
                head = [(page, caption)] * bool(caption) + [line]
                rows = [(page, row) for row in body]
                break
    return repeat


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


def _split(lines: list[Line], repeat: dict[int, list[Line]] | None = None) -> list[list[Line]]:
    """Keep a small section whole; cut a long one at line ends, with overlap.

    A piece that holds table rows starts with the table's caption and header: `repeat` maps
    the index of each row to those lines.
    """
    if sum(len(text) + 1 for _, text in lines) <= WHOLE_CHARS:
        return [lines]
    repeat = repeat or {}

    def head(start: int, overlap: list[Line]) -> list[Line]:
        """The caption and header of the first row among the overlap and the next line."""
        rows = range(start - len(overlap), start + 1)
        marked = next((repeat[i] for i in rows if i in repeat), [])
        return [line for line in marked if line not in overlap]

    parts: list[list[Line]] = []
    current = head(0, [])
    extra = len(current)  # repeated lines at the top of the piece
    size = sum(len(text) + 1 for _, text in current)
    for index, line in enumerate(lines):
        current.append(line)
        size += len(line[1]) + 1
        if size >= CHUNK_CHARS:
            parts.append(current)
            overlap = current[-OVERLAP_LINES:]
            added = head(index + 1, overlap)
            current, extra = added + overlap, len(added)
            size = sum(len(text) + 1 for _, text in current)
    if len(current) - extra > OVERLAP_LINES:
        parts.append(current)
    return parts
