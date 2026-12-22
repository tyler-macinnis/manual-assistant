"""The library: a per-user data folder holding the PDFs, their chunks and vectors, the
settings and the history. No interface code: the command line and the app both call this.

    <data>/library.sqlite      Cache's docs table (chunks), chunk_vectors (saved batch by
                               batch), ocr_pages (the text of scans, saved page by page),
                               documents, history, settings, and Cache's empty vectors
                               table (only the evals' own file uses it)
    <data>/pdfs/<sha256>.pdf   each PDF as added, named by content
    <data>/backups/            library.sqlite as it was before each of the last migrations
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import time
from array import array
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from . import answer as answering
from . import index, ocr
from .client import (
    DEFAULT_CHAT_MODEL,
    DEFAULT_EMBED_MODEL,
    SERVER_URL,
    AIError,
    LlamaCppClient,
    LLMClient,
)
from .index import EMBED_BATCH, TOP_K, Cache, Index, _unit, prefixes
from .ingest import Chunk, Document, NoTextLayer, doc_name, page_count, read_ocr, read_pdf

# (document, "reading" | "ocr" | "embedding", done, total)
Progress = Callable[[str, str, int, int], None]

ADD_AGAIN = "Add the file again: manual-assistant add FILE.pdf"
EMPTY = "The library is empty. Add a PDF: manual-assistant add FILE.pdf"
# The statuses of a document not yet searchable. "ocr" is a scan with pages still to read.
WORKING = ("queued", "reading", "ocr", "embedding")
ORPHAN_AGE = 3600.0  # seconds: older than any add() still reading its file
MAX_PAGE_LIMIT = 1_000_000  # no PDF is longer; a huge limit overflowed SQLite's integers
GENERATION = "vector_generation"  # settings key: counts deletions of chunk_vectors
PASSAGES = "These are the matching passages."
CHECK_SERVER = "Check llama.cpp, then ask again (manual-assistant models --test)."
TURN_ON_OCR = (
    "A model that accepts images can read it: manual-assistant settings --ocr-model NAME (see "
    "manual-assistant models), then add the file again."
)
BACKUPS = 3  # copies of library.sqlite kept from before the latest migrations
INDEXING = (
    "Your documents are still being indexed. Ask again when the Library page shows them "
    "ready (manual-assistant list)."
)


class LibraryError(Exception):
    """A request the library cannot carry out; the message says how to fix it."""


def default_data_dir() -> Path:
    """MANUAL_ASSISTANT_DATA, else the per-user folder for this platform. Creates nothing."""
    if os.environ.get("MANUAL_ASSISTANT_DATA"):
        return Path(os.environ["MANUAL_ASSISTANT_DATA"])
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path.home() / ".local" / "share"
    return base / "manual-assistant"


def _create_tables(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE documents (name TEXT PRIMARY KEY, sha TEXT NOT NULL UNIQUE, "
        "status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', added_at TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT, asked_at TEXT NOT NULL, "
        "question TEXT NOT NULL, result TEXT NOT NULL)"
    )
    db.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


def _vector_batches(db: sqlite3.Connection) -> None:
    """Vectors saved batch by batch, so indexing resumes; and the page limit each document was
    read with, so a new limit can be applied to it."""
    db.execute(
        "CREATE TABLE chunk_vectors (sha TEXT NOT NULL, version INTEGER NOT NULL, "
        "model TEXT NOT NULL, start INTEGER NOT NULL, count INTEGER NOT NULL, "
        "dim INTEGER NOT NULL, data BLOB NOT NULL, PRIMARY KEY (sha, version, model, start))"
    )
    db.execute("ALTER TABLE documents ADD COLUMN max_pages INTEGER NOT NULL DEFAULT 0")
    db.execute("UPDATE documents SET max_pages = 300")  # the cap every document was read with
    tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master")}
    if {"docs", "vectors"} <= tables:  # a folder Cache has written to
        # Each whole-document set becomes one batch, so nothing is embedded again.
        db.execute(
            "INSERT INTO chunk_vectors SELECT v.sha, v.version, v.model, 0, "
            "length(v.data) / (4 * v.dim), v.dim, v.data "
            "FROM vectors v JOIN docs d ON d.sha = v.sha AND d.version = v.version "
            "WHERE v.dim > 0 AND length(v.data) = json_array_length(d.chunks) * v.dim * 4"
        )
        db.execute("DELETE FROM vectors")


def _drop_misplaced_vectors(db: sqlite3.Connection) -> None:
    """Before 0.5.1 two processes embedding one file could leave batches that do not run on
    from chunk 0 without a gap, some of them on the wrong chunks. Such a set is deleted and
    embedded again by the next process()."""
    ends: dict[tuple, int] = {}  # (sha, version, model) -> where its batches reach; -1: broken
    for sha, version, model, start, count in db.execute(
        "SELECT sha, version, model, start, count FROM chunk_vectors "
        "ORDER BY sha, version, model, start"
    ).fetchall():
        end = ends.get((sha, version, model), 0)
        ends[sha, version, model] = end + count if start == end else -1
    for (sha, version, model), end in ends.items():
        if end < 0:
            db.execute(
                "DELETE FROM chunk_vectors WHERE sha = ? AND version = ? AND model = ?",
                (sha, version, model),
            )


def _ocr_pages(db: sqlite3.Connection) -> None:
    """The text a model read on each page of a scan, saved as it arrives. NULL: a page it could
    not read, which is not tried again."""
    db.execute(
        "CREATE TABLE ocr_pages (sha TEXT NOT NULL, page INTEGER NOT NULL, model TEXT NOT NULL, "
        "version INTEGER NOT NULL, text TEXT, PRIMARY KEY (sha, page, model, version))"
    )


# Step i takes the schema from version i to i + 1. Append steps; never edit an old one.
# Steps use execute(), not executescript(), which commits and would end migrate()'s transaction.
MIGRATIONS: list[Callable[[sqlite3.Connection], None]] = [
    _create_tables,
    _vector_batches,
    _drop_misplaced_vectors,
    _ocr_pages,
]


def migrate(
    db: sqlite3.Connection,
    migrations: Sequence[Callable[[sqlite3.Connection], None]] = MIGRATIONS,
    backups: Path | None = None,
) -> int:
    """Apply the pending steps, each in its own transaction; returns the version reached.
    With backups, a database that has tables is copied there before the first step."""
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > len(migrations):
        raise LibraryError(
            "This data folder was written by a newer version of Manual assistant. Use that "
            "version or a later one (the latest exe, or the developer install), or another data "
            "folder: set MANUAL_ASSISTANT_DATA (or --data DIR on the command line)."
        )
    if (
        backups
        and version < len(migrations)
        and db.execute("SELECT 1 FROM sqlite_master").fetchone()
    ):
        _back_up(db, backups, version)
    for step in range(version, len(migrations)):
        db.execute("BEGIN IMMEDIATE")
        try:
            # Another process may have applied this step while this one waited for the lock.
            if db.execute("PRAGMA user_version").fetchone()[0] == step:
                migrations[step](db)
                db.execute(f"PRAGMA user_version = {step + 1}")
        except BaseException:
            db.rollback()
            raise
        db.commit()
    return db.execute("PRAGMA user_version").fetchone()[0]


def _unwritable(exc: Exception) -> bool:
    """An error that means the folder cannot be written (8 is SQLITE_READONLY, 14 CANTOPEN)."""
    if isinstance(exc, sqlite3.OperationalError):
        return getattr(exc, "sqlite_errorcode", 0) & 0xFF in (8, 14)
    return isinstance(exc, OSError)


def _back_up(db: sqlite3.Connection, backups: Path, version: int) -> None:
    """Copy the database before it is migrated, so a bad upgrade can be undone by hand."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")  # first, so names sort by time
    dest = backups / f"library-{stamp}-v{version}.sqlite"
    try:
        backups.mkdir(exist_ok=True)
        target = sqlite3.connect(dest)
        try:
            db.backup(target)
        finally:
            target.close()
    except (OSError, sqlite3.Error) as exc:
        with contextlib.suppress(OSError):
            dest.unlink(missing_ok=True)  # a partial copy would pass for a good one
        if _unwritable(exc):
            raise  # Library() turns it into the read-only message
        raise LibraryError(
            f"Could not back up the library in {backups.parent} before upgrading it ({exc}), so "
            "it was left as it was. Free some disk space, then open the library again."
        ) from exc
    for old in sorted(backups.glob("library-*.sqlite"))[:-BACKUPS]:
        with contextlib.suppress(OSError):
            old.unlink()


@dataclass
class DocInfo:
    name: str
    sha256: str
    status: str  # queued | reading | ocr | embedding | ready | failed
    error: str  # the reason when failed, or why OCR waits, else ""
    pages: int  # 0 until read
    chunks: int  # 0 until read
    warnings: list[str]
    added_at: str  # ISO 8601, UTC
    embedded: bool  # has vectors for the current embedding model
    ocr: bool = False  # a scan: its text was read by a model


@dataclass
class SearchResult:
    chunks: list[Chunk]
    mode: str  # "hybrid" | "keyword"
    note: str  # why search was keyword only, else ""


@dataclass
class Answer:
    question: str
    answer: str  # validated model text or NOT_FOUND; "" when no model answered
    citations: list[Chunk]
    notices: list[str]
    retrieved: list[Chunk]
    seconds: float
    retried: bool
    mode: str  # as SearchResult
    note: str  # as SearchResult
    message: str  # why there is no answer and how to get one, else ""
    chat_model: str
    embed_model: str
    id: int = 0  # history row; 0 when not saved
    asked_at: str = ""


@dataclass(frozen=True)
class Settings:
    chat_model: str  # "" = none
    embed_model: str  # "" = none
    server_url: str
    max_pages: int = 0  # pages read per document; 0 = every page
    update_check: bool = True  # ask GitHub for a newer version when the app starts
    ocr_model: str = ""  # reads scans; "" = none, and then a scan is refused


@dataclass
class Models:
    chat: list[str]
    embed: list[str]
    ocr: list[str]  # those that accept images, or do not say
    error: str  # "" or why llama.cpp could not be asked (the lists are then empty)


@dataclass
class ModelTest:
    ok: bool
    seconds: float
    error: str


def _age(path: Path) -> float:
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return 0.0


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _saved_answer(id_: int, result: str) -> Answer:
    saved = json.loads(result)
    saved["citations"] = [Chunk(**c) for c in saved["citations"]]
    saved["retrieved"] = [Chunk(**c) for c in saved["retrieved"]]
    return Answer(**{**saved, "id": id_})


class Library:
    """One data folder. One object may serve several threads, but only one at a time: the web
    app keeps three on the same folder (requests, the indexer, asking), each behind its own
    lock or thread, so a chat call or an indexing run never blocks the pages.

    shortcut: no cross-process job claim, so two processes on one folder may do the same
    work twice; add one when the server and the command line index at once. The orphan
    sweep in process() leaves recent files alone so it cannot delete another process's add.
    """

    def __init__(self, data: str | Path | None = None, client: LLMClient | None = None) -> None:
        self.data = Path(data) if data else default_data_dir()
        self.client = client
        try:
            self._open()
        except (OSError, sqlite3.OperationalError) as exc:
            if not _unwritable(exc):
                raise
            raise LibraryError(
                f"The data folder {self.data} cannot be written, so the library cannot open. "
                "Make it writable, or use another folder: set MANUAL_ASSISTANT_DATA (or --data "
                "DIR on the command line)."
            ) from exc
        # The index _index() keeps in memory, and the keys it was built for.
        self._base, self._sizes, self._keyword_key = Index([]), {}, None
        self._matrix: np.ndarray | None = None
        self._vectors_key: tuple | None = None

    def _open(self) -> None:
        (self.data / "pdfs").mkdir(parents=True, exist_ok=True)
        # The folder itself may refuse new files while library.sqlite can still be written;
        # SQLite would then fail at the first write, so find out now.
        tempfile.TemporaryFile(dir=self.data).close()
        path = self.data / "library.sqlite"
        # Migrate before Cache creates its tables, so a newer folder is refused untouched.
        db = sqlite3.connect(path)
        try:
            migrate(db, backups=self.data / "backups")
        finally:
            db.close()
        self.cache = Cache(path)
        self.db = self.cache.db
        # Chunks from another chunker version (or a crash mid-add) are read again by process().
        # A document left "embedding" by a kill keeps that status: process() resumes it.
        try:
            with self.db:
                self.db.execute(
                    "UPDATE documents SET status = 'queued' WHERE status IN ('ready', 'embedding') "
                    "AND sha NOT IN (SELECT sha FROM docs WHERE version = ?)",
                    (index.CHUNKER_VERSION,),
                )
        except BaseException:
            self.db.close()  # a read-only file fails here; leave no handle open on it
            raise

    def close(self) -> None:
        self.db.close()

    # Documents

    def add(self, source: bytes | Path, filename: str, progress: Progress | None = None) -> DocInfo:
        """Store and read a PDF, given as bytes or a path. A refused file comes back as "failed"
        with the reason; a path that cannot be read raises OSError.

        Calls no model: the document joins search when process() has embedded it, and, for a
        scan, had a model read its pages first. While a new revision of a document is read
        here, the old one stays searchable.
        """
        name = doc_name(filename)
        sha, temp = self._copy(source)
        try:
            old = self.db.execute(
                "SELECT sha, status FROM documents WHERE name = ?", (name,)
            ).fetchone()
            if old and old[0] == sha and old[1] != "failed":
                self._place(temp, sha)  # adding it again is how a lost copy is restored
                return self._info(name)
            other = self.db.execute(
                "SELECT name FROM documents WHERE sha = ? AND name != ? AND status != 'failed'",
                (sha, name),
            ).fetchone()
            if other:
                # Chunks are kept per file, so two names would share and steal them.
                reason = (
                    f"This file is already in the library as {other[0]}. To keep it as {name} "
                    f"instead: manual-assistant remove {other[0]}, then add it again."
                )
                return DocInfo(name, sha, "failed", reason, 0, 0, [], "", False)
            self._place(temp, sha)
        finally:
            temp.unlink(missing_ok=True)

        replacing = old is not None and old[1] != "failed"
        cap = self._max_pages()
        if not replacing:
            with self.db:  # REPLACE also drops a failed row of this file under another name
                self.db.execute(
                    "INSERT OR REPLACE INTO documents (name, sha, status, error, added_at, "
                    "max_pages) VALUES (?, ?, 'reading', '', ?, ?)",
                    (name, sha, _now(), cap),
                )
        try:
            # Read before anything is deleted, so a refused file leaves the old one intact.
            doc = read_pdf(self._pdf(sha), name, _stage(progress, name, "reading"), cap)
        except (NoTextLayer, ValueError) as exc:
            scan = isinstance(exc, NoTextLayer)
            if not (scan and self._get("ocr_model")):
                reason = f"{exc} {TURN_ON_OCR}" if scan else str(exc)
                _remove_file(self._pdf(sha))
                if replacing:
                    return DocInfo(name, sha, "failed", reason, 0, 0, [], "", False)
                self._set(name, "failed", reason)
                return self._info(name)
            doc = None  # process() has the model read it
        with self.db:
            if old and old[0] != sha:
                self._drop(old[0])  # one revision per name: their chunk ids would collide
                self._drop_pages(old[0])
            if doc:
                self._save(doc, sha)
                self._drop_pages(sha)
            self.db.execute(
                "INSERT OR REPLACE INTO documents (name, sha, status, error, added_at, max_pages) "
                "VALUES (?, ?, ?, '', ?, ?)",
                (name, sha, "embedding" if doc else "ocr", _now(), cap),
            )
        if old and old[0] != sha:
            _remove_file(self._pdf(old[0]))
        return self._info(name)

    def process(
        self, progress: Progress | None = None, stop: Callable[[], bool] | None = None
    ) -> str:
        """Read what is queued, embed what lacks vectors for the embedding model, one batch at a
        time, and last have the OCR model read the scans, one page at a time. A document joins
        search when it is done.

        Each batch and page is saved as it arrives, so a call stopped by stop() (checked before
        each), by a change of model, or by a kill, resumes where it was.
        Returns "" or what went wrong: why vectors could not be built (documents are then
        searchable by keyword), and why a scan is still waiting.
        """
        cap = self._max_pages()
        with self.db:
            # A new page limit applies to the documents it would change: they are read again.
            self.db.execute(
                "UPDATE documents SET status = 'queued' WHERE status IN ('ready', 'embedding') "
                "AND max_pages != ? AND sha IN (SELECT sha FROM docs WHERE version = ? "
                "AND (pages = documents.max_pages OR (? > 0 AND pages > ?)))",
                (cap, index.CHUNKER_VERSION, cap, cap),
            )
        work = self.db.execute(
            "SELECT name, sha FROM documents WHERE status IN ('queued', 'reading')"
        ).fetchall()
        for name, sha in work:
            self._set(name, "reading")
            if not self._intact(sha):
                self._set(
                    name, "failed", f"The stored copy of {name} is missing or changed. {ADD_AGAIN}"
                )
                continue
            try:
                doc = read_pdf(self._pdf(sha), name, _stage(progress, name, "reading"), cap)
            except NoTextLayer as exc:
                # Pages already read are used even when no OCR model is chosen any more.
                if self._get("ocr_model") or self._has_pages(sha):
                    self._set(name, "ocr")
                else:
                    self._set(name, "failed", f"{exc} {TURN_ON_OCR}")
                continue
            except ValueError as exc:
                self._set(name, "failed", f"{exc} {ADD_AGAIN}")
                continue
            with self.db:
                self._save(doc, sha)
                self._drop_pages(sha)  # a new page limit can reach text in a former scan
                # Only if still "reading": another Library may have queued it again meanwhile.
                self.db.execute(
                    "UPDATE documents SET status = 'embedding', max_pages = ? "
                    "WHERE name = ? AND sha = ? AND status = 'reading'",
                    (cap, name, sha),
                )
        # A crash during a replacement can leave a file no document names. A recent one
        # may belong to an add() still reading in another process, which names it when done.
        named = {sha for (sha,) in self.db.execute("SELECT sha FROM documents")}
        for file in (self.data / "pdfs").iterdir():
            if file.stem not in named and _age(file) > ORPHAN_AGE:
                _remove_file(file)

        notes = [self._embed_all(progress, stop)]
        if notes[0] is None:
            return ""
        scans = self.db.execute(
            "SELECT name, sha FROM documents WHERE status = 'ocr' ORDER BY added_at, name"
        ).fetchall()
        for name, sha in scans:  # last: a scan can take hours, and nothing else waits for it
            try:
                finished = self._read_scan(name, sha, cap, progress, stop)
            except Exception as exc:  # noqa: BLE001 - whatever it was, the pages read are kept
                self._ocr_waits(name, sha, f"OCR stopped: {exc}")
                notes.append(
                    f"OCR of {name} stopped ({exc}). The pages already read are kept. Check "
                    "llama.cpp (manual-assistant models --test), then run the command again."
                )
                continue  # the next scan may still work
            embedded = self._embed_all(progress, stop) if finished else None
            if embedded is None:
                break  # stopped: the next process() resumes
            notes.append(embedded)
        return " ".join(dict.fromkeys(note for note in notes if note))

    def _embed_all(self, progress: Progress | None, stop: Callable[[], bool] | None) -> str | None:
        """Embed every document that lacks vectors; "" or why it failed, None if stopped."""
        model = self.settings().embed_model
        if not model:
            self._finish()
            return ""
        # New documents first, so they join search; then ready ones lacking this model's vectors.
        # Fewest chunks left first: a short upload need not wait for a long manual.
        work = self.db.execute(
            "SELECT name, sha FROM (SELECT d.name, d.sha, d.status, json_array_length(c.chunks) - "
            "(SELECT coalesce(sum(v.count), 0) FROM chunk_vectors v "
            "WHERE v.sha = d.sha AND v.version = c.version AND v.model = ?) AS todo "
            "FROM documents d JOIN docs c ON c.sha = d.sha AND c.version = ?) "
            "WHERE status = 'embedding' OR (status = 'ready' AND todo > 0) "
            "ORDER BY status = 'ready', todo, name",
            (_key(model), index.CHUNKER_VERSION),
        ).fetchall()
        try:
            for name, sha in work:
                if not self._embed(name, sha, model, progress, stop):
                    return None  # stopped: the next process() resumes
                self._finish(name, sha)
        except Exception as exc:  # noqa: BLE001 - whatever it was, no document may stay hidden
            self._finish()
            return (
                f"Vectors for {model} could not be built ({exc}), so search is by keyword "
                "until they are. Check llama.cpp (manual-assistant models --test), then run "
                "the command again."
            )
        return ""

    def documents(self) -> list[DocInfo]:
        """Every document, by name. Makes no model call."""
        model = self._get("embed_model")
        rows = self.db.execute(
            "SELECT d.name, d.sha, d.status, d.error, coalesce(c.pages, 0), "
            "coalesce(json_array_length(c.chunks), 0), coalesce(c.warnings, '[]'), d.added_at, "
            "(SELECT coalesce(sum(v.count), 0) FROM chunk_vectors v "
            "WHERE v.sha = d.sha AND v.version = ? AND v.model = ?), "
            "EXISTS (SELECT 1 FROM ocr_pages p WHERE p.sha = d.sha) "
            "FROM documents d LEFT JOIN docs c ON c.sha = d.sha AND c.version = ? "
            "ORDER BY d.name",
            (index.CHUNKER_VERSION, _key(model) if model else "", index.CHUNKER_VERSION),
        ).fetchall()
        return [
            DocInfo(
                name,
                sha,
                status,
                error,
                pages,
                chunks,
                json.loads(warnings),
                added,
                0 < chunks == vectors,
                bool(scan),
            )
            for name, sha, status, error, pages, chunks, warnings, added, vectors, scan in rows
        ]

    def remove(self, name: str) -> bool:
        """Delete a document, its chunks, vectors, OCR text and PDF. History is kept."""
        row = self.db.execute("SELECT sha FROM documents WHERE name = ?", (name,)).fetchone()
        if not row:
            return False
        with self.db:
            self.db.execute("DELETE FROM documents WHERE name = ?", (name,))
            self.db.execute("DELETE FROM docs WHERE name = ?", (name,))
            self._drop(row[0])
            self._drop_pages(row[0])
        _remove_file(self._pdf(row[0]))
        return True

    # Questions

    def search(self, query: str, k: int = TOP_K) -> SearchResult:
        """The best passages. Never raises AIError and never embeds documents."""
        found, mode, note = self._index(query, self.settings().embed_model)
        return SearchResult(found.search(query, k=k, mode=mode), mode, self._indexing(note))

    def ask(self, question: str, on_stage: Callable[[str], None] | None = None) -> Answer:
        """An answer with validated citations, or the matching passages and how to get one.

        on_stage gets "searching", then "reading" and "checking" around each chat call: stage
        names only, so nothing the model wrote is seen before its citations are validated.
        Never raises AIError. Saved to history unless the library is empty.
        """
        stage = on_stage or (lambda _name: None)
        stage("searching")
        started = time.perf_counter()
        settings = self.settings()
        scans = {d.name for d in self.documents() if d.ocr}  # now: one can be removed meanwhile
        found, mode, note = self._index(question, settings.embed_model)
        result = Answer(
            question, "", [], [], [], 0.0, False, mode, self._indexing(note), "",
            settings.chat_model, settings.embed_model,
        )  # fmt: skip
        if not found.chunks:
            pending = self.db.execute(
                f"SELECT 1 FROM documents WHERE status IN {WORKING}"
            ).fetchone()
            result.message = INDEXING if pending else EMPTY
            return result

        reason = ""
        if not settings.chat_model:
            reason = (
                f"No chat model is chosen. {PASSAGES} To get an answer: manual-assistant "
                "settings --chat-model NAME (see manual-assistant models)."
            )
        else:
            try:
                asked = answering.ask(
                    question,
                    found,
                    _Staged(self._client(), stage),
                    chat_model=settings.chat_model,
                    mode=mode,
                )
            except AIError as exc:
                reason = f"{exc}. {PASSAGES}"
            else:
                # The only model text kept is what answer.ask() validated, or NOT_FOUND.
                result.answer, result.citations = asked.answer, asked.citations
                result.notices, result.retrieved = asked.notices, asked.retrieved
                result.retried = asked.retried
                if any(c.doc in scans for c in asked.citations):
                    result.notices.append(answering.OCR_NOTICE)
        if reason:
            result.retrieved = found.search(question, mode=mode)
            result.message = f"{reason} {CHECK_SERVER}"
        result.seconds = time.perf_counter() - started
        result.asked_at = _now()
        with self.db:
            row = self.db.execute(
                "INSERT INTO history (asked_at, question, result) VALUES (?, ?, ?)",
                (result.asked_at, question, json.dumps(asdict(result))),
            )
        result.id = row.lastrowid or 0
        return result

    def history(self, limit: int | None = None) -> list[Answer]:
        """The saved answers, newest first, with their chunks in full: all, or the newest
        `limit`. Only those are read, since every answer keeps its excerpts."""
        rows = self.db.execute(
            "SELECT id, result FROM history ORDER BY id DESC LIMIT ?",
            (-1 if limit is None else limit,),  # -1: no limit
        )
        return [_saved_answer(id_, result) for id_, result in rows]

    def history_count(self) -> int:
        return self.db.execute("SELECT count(*) FROM history").fetchone()[0]

    def answer(self, answer_id: int) -> Answer | None:
        """One saved answer, or None once it has left the history."""
        row = self.db.execute(
            "SELECT id, result FROM history WHERE id = ?", (answer_id,)
        ).fetchone()
        return _saved_answer(*row) if row else None

    def pdf_path(self, name: str) -> Path:
        """The stored PDF of a document, looked up by name: never a path built from input."""
        row = self.db.execute("SELECT sha FROM documents WHERE name = ?", (name,)).fetchone()
        if not row:
            raise LibraryError(f"No document is named {name}. See the names: manual-assistant list")
        path = self._pdf(row[0])
        if not path.is_file():
            raise LibraryError(f"The stored copy of {name} is missing. {ADD_AGAIN}")
        return path

    def clear_history(self) -> None:
        with self.db:
            self.db.execute("DELETE FROM history")

    # Settings and models

    def settings(self) -> Settings:
        """The stored settings. A model never chosen gets the suggested default if installed."""
        chosen = {"chat_model": self._get("chat_model"), "embed_model": self._get("embed_model")}
        if None in chosen.values():
            try:
                installed = self._client().list_models()
            except AIError:
                installed = []
            for key, default in (
                ("chat_model", DEFAULT_CHAT_MODEL),
                ("embed_model", DEFAULT_EMBED_MODEL),
            ):
                if chosen[key] is None and default in installed:
                    self._put(key, default)
                    chosen[key] = default
        return Settings(
            chosen["chat_model"] or "",
            chosen["embed_model"] or "",
            self._address(),
            self._max_pages(),
            self._update_check(),
            self._get("ocr_model") or "",  # never suggested: reading a scan takes long
        )

    def set_settings(
        self,
        *,
        chat_model: str | None = None,
        embed_model: str | None = None,
        server_url: str | None = None,
        max_pages: int | None = None,
        update_check: bool | None = None,
        ocr_model: str | None = None,
    ) -> Settings:
        """None leaves a value as it is; "" unsets a model. Nothing is stored if one is bad.
        update_check is whether the app asks GitHub for a newer version when it starts.

        A new embedding model has no vectors yet, and a new page limit applies to stored
        documents when they are read again: call process() for both, and for a new OCR model,
        which then reads the scans that are waiting (one refused earlier has to be added again).
        """
        # urllib would also open file: and ftp: addresses.
        if server_url is not None and not server_url.startswith(("http://", "https://")):
            raise LibraryError(
                "The server address must start with http:// or https://, for example: "
                f"manual-assistant settings --server-url {SERVER_URL}"
            )
        if max_pages is not None and (
            not isinstance(max_pages, int)
            or isinstance(max_pages, bool)
            or not 0 <= max_pages <= MAX_PAGE_LIMIT
        ):
            raise LibraryError(
                "The page limit is a whole number of pages, or 0 for no limit, for example: "
                "manual-assistant settings --max-pages 0"
            )
        changes = {
            "chat_model": chat_model,
            "embed_model": embed_model,
            "ocr_model": ocr_model,
            "server_url": server_url,
            "max_pages": max_pages,
            "update_check": None if update_check is None else "on" if update_check else "off",
        }
        with self.db:
            for key, value in changes.items():
                if value is not None:
                    self.db.execute(
                        "INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value))
                    )
        return self.settings()

    def models(self) -> Models:
        """The models each picker offers, by what the server reports they can do."""
        try:
            reported = self._client().capabilities()  # one request for every model
        except AIError as exc:
            return Models([], [], [], str(exc))
        names = list(reported)
        return Models(
            [n for n in names if reported[n] is None or "completion" in reported[n]],
            [n for n in names if reported[n] is None or "embedding" in reported[n]],
            [n for n in names if reported[n] is None or "image" in reported[n]],
            "",
        )

    def test_model(self, kind: str, model: str | None = None) -> ModelTest:
        """Send one small request to a model ("chat", "embed" or "ocr"). Never raises."""
        model = model or getattr(self.settings(), f"{kind}_model")
        if not model:
            return ModelTest(
                False,
                0.0,
                f"No {kind} model is chosen. Choose one: manual-assistant settings "
                f"--{kind}-model NAME (see manual-assistant models)",
            )
        client = self._client()
        started = time.perf_counter()
        try:
            if kind == "embed":
                client.embed(model, ["test"])
            elif kind == "ocr":
                client.transcribe(model, ocr.INSTRUCTION, ocr.blank())
            else:
                client.chat(model, [{"role": "user", "content": "Reply with OK."}])
        except AIError as exc:
            return ModelTest(False, time.perf_counter() - started, str(exc))
        return ModelTest(True, time.perf_counter() - started, "")

    # Internals

    def _index(self, query: str, model: str) -> tuple[Index, str, str]:
        """The index to search, its mode, and why it is keyword only.

        Built only when what SQLite holds for it changes, then kept in memory. The keys are read
        from SQLite on every search, so work another Library commits is seen at once.
        """
        version, key = index.CHUNKER_VERSION, _key(model)
        self.db.execute("BEGIN")  # one snapshot: the indexer may commit a batch between reads
        try:
            rows = tuple(
                self.db.execute(
                    "SELECT d.name, d.sha, c.pages FROM documents d "
                    "JOIN docs c ON c.sha = d.sha AND c.version = ? "
                    "WHERE d.status = 'ready' ORDER BY d.name",
                    (version,),
                )
            )
            if (version, rows) != self._keyword_key:
                chunks, self._sizes = [], {}
                for _name, sha, _pages in rows:
                    (data,) = self.db.execute(
                        "SELECT chunks FROM docs WHERE sha = ?", (sha,)
                    ).fetchone()
                    loaded = [Chunk(**c) for c in json.loads(data)]
                    chunks += loaded
                    self._sizes[sha] = len(loaded)
                self._base, self._keyword_key = Index(chunks), (version, rows)
                self._vectors_key = None
            base = self._base
            if not base.chunks:
                return base, "keyword", ""
            if not model:
                return (
                    base,
                    "keyword",
                    "No embedding model is chosen, so search is by keyword only.",
                )
            stored = {
                sha: (count, low, high)
                for sha, count, low, high in self.db.execute(
                    "SELECT sha, sum(count), min(dim), max(dim) FROM chunk_vectors "
                    "WHERE version = ? AND model = ? GROUP BY sha",
                    (version, key),
                )
            }
            embedded = [sha for _name, sha, _pages in rows if self._sizes[sha]]
            missing = sum(stored.get(sha, (0,))[0] != self._sizes[sha] for sha in embedded)
            if missing:
                return (
                    base,
                    "keyword",
                    (
                        f"{missing} of {len(rows)} documents have no vectors for {model} yet, "
                        "so search is by keyword only."
                    ),
                )
            dims = {dim for sha in embedded for dim in stored[sha][1:]}
            if len(dims) != 1:
                return base, "keyword", _resized(model)
            vectors_key = (self._keyword_key, key, self._get(GENERATION))
            if vectors_key != self._vectors_key:
                blobs = [
                    blob
                    for sha in embedded
                    for (blob,) in self.db.execute(
                        "SELECT data FROM chunk_vectors WHERE sha = ? AND version = ? "
                        "AND model = ? ORDER BY start",
                        (sha, version, key),
                    )
                ]
                matrix = np.frombuffer(b"".join(blobs), dtype=np.float32)
                if matrix.size != len(base.chunks) * min(dims):
                    return base, "keyword", _resized(model)
                self._matrix = matrix.reshape(len(base.chunks), min(dims))
                self._vectors_key = vectors_key
        finally:
            self.db.commit()

        # Embedded here, once, so answer.ask() cannot meet an embedding error later.
        try:
            query_vector = _unit(self._client().embed(model, [prefixes(model)[0] + query])[0])
        except AIError as exc:
            return (
                base,
                "keyword",
                f"The embedding request failed ({exc}), so search is by keyword only.",
            )
        if len(query_vector) != self._matrix.shape[1]:
            return base, "keyword", _resized(model)
        found = copy.copy(base)
        found.vectors, found.embed_query = self._matrix, lambda _q: query_vector
        return found, "hybrid", ""

    def _indexing(self, note: str) -> str:
        """The note, plus the documents a search left out because they are not ready yet."""
        names = [
            name
            for (name,) in self.db.execute(
                f"SELECT name FROM documents WHERE status IN {WORKING} ORDER BY name"
            )
        ]
        if names:
            note = f"{note} Not searched yet, still being indexed: {', '.join(names)}.".strip()
        return note

    def _read_scan(
        self,
        name: str,
        sha: str,
        cap: int,
        progress: Progress | None,
        stop: Callable[[], bool] | None,
    ) -> bool:
        """Have the OCR model read and save the pages a scan still lacks, then chunk it; False
        if stopped before a page. Pages read by two models are never mixed in one document."""
        path = self._pdf(sha)
        if not self._intact(sha):
            self._set(
                name, "failed", f"The stored copy of {name} is missing or changed. {ADD_AGAIN}"
            )
            return True
        count, model = page_count(path, cap), self._get("ocr_model") or ""
        # A model and instruction that read every page: a document once read is not read again
        # after a new chunker version, a new instruction or another choice of model.
        key = self.db.execute(
            "SELECT model, version FROM ocr_pages WHERE sha = ? AND page <= ? "
            "GROUP BY model, version HAVING count(*) = ? "
            "ORDER BY model = ? DESC, version DESC, max(rowid) DESC",
            (sha, count, count, model),
        ).fetchone()
        if not key and not model:
            self._ocr_waits(
                name,
                sha,
                "Waiting for an OCR model. Choose one: manual-assistant settings --ocr-model "
                "NAME (see manual-assistant models)",
            )
            return True
        if not key:
            key = (model, ocr.VERSION)
            done = set(self._pages(sha, key))
            missing = [page for page in range(1, count + 1) if page not in done]
            for read, page in enumerate(missing, count - len(missing)):
                if (stop and stop()) or self._get("ocr_model") != model:
                    return False
                self._ocr_waits(name, sha, "")  # a reason left by an earlier failure
                if progress:
                    progress(name, "ocr", read, count)
                text = self._read_page(path, page, model)
                with self.db:
                    # Only if it is still waiting: another Library may have removed it.
                    saved = self.db.execute(
                        "INSERT OR REPLACE INTO ocr_pages SELECT ?, ?, ?, ?, ? FROM documents "
                        "WHERE name = ? AND sha = ? AND status = 'ocr'",
                        (sha, page, *key, text, name, sha),
                    ).rowcount
                if not saved:
                    return True
            if progress:
                progress(name, "ocr", count, count)
        pages = self._pages(sha, key)
        texts = [pages[page] for page in range(1, count + 1)]
        if not any(text is not None for text in texts):
            with self.db:
                self._drop_pages(sha)  # so that adding it again tries again
            self._set(name, "failed", f"{key[0]} could not read any page of {name}. {ADD_AGAIN}")
            return True
        doc = read_ocr(path, name, sha, texts)
        with self.db:
            changed = self.db.execute(
                "UPDATE documents SET status = 'embedding', error = '', max_pages = ? "
                "WHERE name = ? AND sha = ? AND status = 'ocr'",
                (cap, name, sha),
            ).rowcount
            if changed:
                self._save(doc, sha)
        return True

    def _read_page(self, path: Path, page: int, model: str) -> str | None:
        """What the model reads on a page, or None when neither of two tries gave all of it: the
        reply was cut off (it often repeats one line then), or the page cannot be drawn."""
        for _ in range(2):
            try:
                image = ocr.draw(path, page - 1)
            except ocr.PageError:
                continue
            text = self._client().transcribe(model, ocr.INSTRUCTION, image)
            if text is not None:
                return text
        return None

    def _pages(self, sha: str, key: tuple[str, int]) -> dict[int, str | None]:
        return dict(
            self.db.execute(
                "SELECT page, text FROM ocr_pages WHERE sha = ? AND model = ? AND version = ?",
                (sha, *key),
            )
        )

    def _has_pages(self, sha: str) -> bool:
        return bool(self.db.execute("SELECT 1 FROM ocr_pages WHERE sha = ?", (sha,)).fetchone())

    def _drop_pages(self, sha: str) -> None:
        """Not part of _drop(): chunks are rebuilt from these pages."""
        self.db.execute("DELETE FROM ocr_pages WHERE sha = ?", (sha,))

    def _ocr_waits(self, name: str, sha: str, reason: str) -> None:
        with self.db:
            self.db.execute(
                "UPDATE documents SET error = ? WHERE name = ? AND sha = ? AND status = 'ocr'",
                (reason, name, sha),
            )

    def _embed(
        self,
        name: str,
        sha: str,
        model: str,
        progress: Progress | None,
        stop: Callable[[], bool] | None,
    ) -> bool:
        """Embed and save the batches a document still lacks; False if stopped before one."""
        version, key = index.CHUNKER_VERSION, _key(model)
        row = self.db.execute(
            "SELECT chunks FROM docs WHERE sha = ? AND version = ?", (sha, version)
        ).fetchone()
        chunks = json.loads(row[0]) if row else []
        # Resume where the batches saved from chunk 0 stop. Another process re-reading this file
        # can delete them while this one saves later ones; resuming after such a gap would put
        # vectors on the wrong chunks, so what lies past it is embedded again.
        done = 0
        for start, count in self.db.execute(
            "SELECT start, count FROM chunk_vectors WHERE sha = ? AND version = ? AND model = ? "
            "ORDER BY start",
            (sha, version, key),
        ).fetchall():
            if start != done:
                break
            done += count
        with self.db:
            past_gap = self.db.execute(
                "DELETE FROM chunk_vectors WHERE sha = ? AND version = ? AND model = ? "
                "AND start >= ?",
                (sha, version, key, done),
            ).rowcount
            if past_gap:
                self._stale()
        prefix = prefixes(model)[1]
        client = self._client()
        for start in range(done, len(chunks), EMBED_BATCH):
            if (stop and stop()) or self._get("embed_model") != model:
                return False
            # The text Cache.vectors embeds, so vectors stored before batches agree with these.
            batch = chunks[start : start + EMBED_BATCH]
            texts = [f"{prefix}{c['path']}\n{c['text']}" for c in batch]
            vectors = client.embed(model, texts)
            if len(vectors) != len(texts) or len({len(v) for v in vectors}) != 1 or not vectors[0]:
                raise AIError(
                    f"llama.cpp returned {len(vectors)} vectors for {len(texts)} texts, "
                    "or vectors of different sizes"
                )
            flat = array("f")
            for vector in vectors:
                flat.extend(_unit(vector))
            with self.db:
                self.db.execute(
                    "INSERT OR IGNORE INTO chunk_vectors VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (sha, version, key, start, len(texts), len(vectors[0]), flat.tobytes()),
                )
            if progress:
                progress(name, "embedding", start + len(texts), len(chunks))
        return True

    def _finish(self, name: str | None = None, sha: str | None = None) -> None:
        """A document still being indexed joins search: the one named, or all of them."""
        with self.db:
            if name:
                # Only if still "embedding": another Library may have queued it again meanwhile.
                self.db.execute(
                    "UPDATE documents SET status = 'ready' "
                    "WHERE name = ? AND sha = ? AND status = 'embedding'",
                    (name, sha),
                )
            else:
                self.db.execute("UPDATE documents SET status = 'ready' WHERE status = 'embedding'")

    def _save(self, doc: Document, sha: str) -> None:
        """Store a document's chunks, inside the caller's transaction. Vectors made from its
        earlier chunks go with them."""
        self._drop(sha)
        self.db.execute(
            "INSERT INTO docs VALUES (?, ?, ?, ?, ?, ?)",
            (
                sha,
                index.CHUNKER_VERSION,
                doc.name,
                doc.pages,
                json.dumps(doc.warnings),
                json.dumps([asdict(c) for c in doc.chunks]),
            ),
        )

    def _drop(self, sha: str) -> None:
        self.db.execute("DELETE FROM docs WHERE sha = ?", (sha,))
        self.db.execute("DELETE FROM chunk_vectors WHERE sha = ?", (sha,))
        self._stale()

    def _stale(self) -> None:
        # Vectors rebuilt under the same name, sha and pages leave every other key as it was,
        # so this is what tells another Library its matrix is stale.
        self.db.execute(
            "INSERT INTO settings VALUES (?, '1') "
            "ON CONFLICT (key) DO UPDATE SET value = CAST(value AS INTEGER) + 1",
            (GENERATION,),
        )

    def _info(self, name: str) -> DocInfo:
        return next(d for d in self.documents() if d.name == name)

    def _set(self, name: str, status: str, error: str = "") -> None:
        with self.db:
            self.db.execute(
                "UPDATE documents SET status = ?, error = ? WHERE name = ?", (status, error, name)
            )

    def _pdf(self, sha: str) -> Path:
        return self.data / "pdfs" / f"{sha}.pdf"

    def _intact(self, sha: str) -> bool:
        """Whether the stored PDF is there and still matches its hash."""
        try:
            with self._pdf(sha).open("rb") as file:
                return hashlib.file_digest(file, "sha256").hexdigest() == sha
        except OSError:
            return False

    def _copy(self, source: bytes | Path) -> tuple[str, Path]:
        """Copy a PDF into pdfs/ under a temporary name, hashing it on the way: one read, and
        the hash is of exactly what was stored. The caller places or deletes the copy."""
        fd, name = tempfile.mkstemp(suffix=".tmp", dir=self.data / "pdfs")
        temp, digest = Path(name), hashlib.sha256()
        try:
            with (
                os.fdopen(fd, "wb") as out,
                io.BytesIO(source) if isinstance(source, bytes) else open(source, "rb") as src,
            ):
                while block := src.read(1 << 20):
                    digest.update(block)
                    out.write(block)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        return digest.hexdigest(), temp

    def _place(self, temp: Path, sha: str) -> None:
        if not self._intact(sha):
            os.replace(temp, self._pdf(sha))  # never a half-written PDF under its final name

    def _get(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def _put(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))

    def _max_pages(self) -> int:
        return int(self._get("max_pages") or 0)

    def _update_check(self) -> bool:
        return self._get("update_check") != "off"

    def _address(self) -> str:
        # The "ollama_url" and "context_tokens" an older version stored stay unread: Ollama's
        # address is not llama.cpp's, and llama.cpp takes no context size from a request.
        return self._get("server_url") or SERVER_URL

    def _client(self) -> LLMClient:
        # Built per call, so a changed address applies at once.
        return self.client or LlamaCppClient(self._address())


class _Staged:
    """The client, naming the stage around each chat call; answer.py stays unchanged."""

    def __init__(self, client: LLMClient, stage: Callable[[str], None]) -> None:
        self.client, self.stage = client, stage

    def __getattr__(self, name: str):
        return getattr(self.client, name)

    def chat(self, *args, **kwargs) -> str:
        self.stage("reading")
        reply = self.client.chat(*args, **kwargs)
        self.stage("checking")
        return reply


def _key(model: str) -> str:
    """How vectors are stored: a changed document prefix must not reuse old vectors."""
    return f"{model}|{prefixes(model)[1]}"


def _resized(model: str) -> str:
    return (
        f"The vectors for {model} differ in size (was the model replaced?), so search is by "
        "keyword only. Choose another embedding model (manual-assistant settings --embed-model "
        "NAME), or remove the documents and add them again."
    )


def _stage(progress: Progress | None, name: str, stage: str) -> Callable[[int, int], None] | None:
    return (lambda done, total: progress(name, stage, done, total)) if progress else None


def _remove_file(path: Path) -> None:
    # A file open in another program cannot be deleted on Windows; process() retries.
    with contextlib.suppress(PermissionError):
        path.unlink(missing_ok=True)
