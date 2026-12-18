"""The library: a per-user data folder holding the PDFs, their chunks and vectors, the
settings and the history. No interface code: the command line and the app both call this.

    <data>/library.sqlite      Cache's docs and vectors tables, plus documents, history, settings
    <data>/pdfs/<sha256>.pdf   each PDF as added, named by content
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import answer as answering
from . import index
from .client import (
    CONTEXT_TOKENS,
    DEFAULT_CHAT_MODEL,
    DEFAULT_EMBED_MODEL,
    OLLAMA_URL,
    AIError,
    LLMClient,
    OllamaClient,
)
from .index import TOP_K, Cache, Index, _unit, prefixes
from .ingest import Chunk, Document, NoTextLayer, doc_name

Progress = Callable[[str, str, int, int], None]  # (document, "reading" | "embedding", done, total)

ADD_AGAIN = "Add the file again: manual-assistant add FILE.pdf"
ORPHAN_AGE = 3600.0  # seconds: older than any add() still reading its file
PASSAGES = "These are the matching passages."
CHECK_OLLAMA = "Check Ollama, then ask again (manual-assistant models --test)."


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


# Step i takes the schema from version i to i + 1. Append steps; never edit an old one.
# Steps use execute(), not executescript(), which commits and would end migrate()'s transaction.
MIGRATIONS: list[Callable[[sqlite3.Connection], None]] = [_create_tables]


def migrate(
    db: sqlite3.Connection,
    migrations: Sequence[Callable[[sqlite3.Connection], None]] = MIGRATIONS,
) -> int:
    """Apply the pending steps, each in its own transaction; returns the version reached."""
    if db.execute("PRAGMA user_version").fetchone()[0] > len(migrations):
        raise LibraryError(
            "This data folder was written by a newer manual-assistant. Upgrade it "
            "(pip install -U manual-assistant), or use another folder with --data DIR."
        )
    for step in range(db.execute("PRAGMA user_version").fetchone()[0], len(migrations)):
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


@dataclass
class DocInfo:
    name: str
    sha256: str
    status: str  # queued | reading | embedding | ready | failed
    error: str  # the reason when failed, else ""
    pages: int  # 0 until read
    chunks: int  # 0 until read
    warnings: list[str]
    added_at: str  # ISO 8601, UTC
    embedded: bool  # has vectors for the current embedding model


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
    ollama_url: str
    context_tokens: int


@dataclass
class Models:
    chat: list[str]
    embed: list[str]
    error: str  # "" or why Ollama could not be asked (the lists are then empty)


@dataclass
class ModelTest:
    ok: bool
    seconds: float
    error: str


def _write(pdf: Path, data: bytes) -> None:
    temp = pdf.with_suffix(".tmp")
    temp.write_bytes(data)
    os.replace(temp, pdf)  # never a half-written PDF under its final name


def _age(path: Path) -> float:
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return 0.0


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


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
        (self.data / "pdfs").mkdir(parents=True, exist_ok=True)
        self.client = client
        path = self.data / "library.sqlite"
        # Migrate before Cache creates its tables, so a newer folder is refused untouched.
        db = sqlite3.connect(path)
        try:
            migrate(db)
        finally:
            db.close()
        self.cache = Cache(path)
        self.db = self.cache.db
        # Chunks from another chunker version (or a crash mid-add) are read again by process().
        with self.db:
            self.db.execute(
                "UPDATE documents SET status = 'queued' WHERE status IN ('ready', 'embedding') "
                "AND sha NOT IN (SELECT sha FROM docs WHERE version = ?)",
                (index.CHUNKER_VERSION,),
            )
            # A process killed while embedding leaves this status; process() redoes the vectors.
            self.db.execute("UPDATE documents SET status = 'ready' WHERE status = 'embedding'")

    def close(self) -> None:
        self.db.close()

    # Documents

    def add(self, data: bytes, filename: str, progress: Progress | None = None) -> DocInfo:
        """Store and read a PDF. A refused file comes back as "failed" with the reason.

        Calls no model: run process() afterwards to build its vectors.
        """
        name, sha = doc_name(filename), hashlib.sha256(data).hexdigest()
        old = self.db.execute(
            "SELECT sha, status FROM documents WHERE name = ?", (name,)
        ).fetchone()
        if old and old[0] == sha and old[1] != "failed":
            if self._stored(sha) is None:  # adding it again is how a lost copy is restored
                _write(self._pdf(sha), data)
            return self._info(name)
        other = self.db.execute(
            "SELECT name FROM documents WHERE sha = ? AND name != ? AND status != 'failed'",
            (sha, name),
        ).fetchone()
        if other:
            # Cache keeps chunks per file, so two names would share and steal them.
            reason = (
                f"This file is already in the library as {other[0]}. To keep it as {name} "
                f"instead: manual-assistant remove {other[0]}, then add it again."
            )
            return DocInfo(name, sha, "failed", reason, 0, 0, [], "", False)

        replacing = old is not None and old[1] != "failed"
        pdf = self._pdf(sha)
        if not pdf.exists():
            _write(pdf, data)
        if not replacing:
            with self.db:  # REPLACE also drops a failed row of this file under another name
                self.db.execute(
                    "INSERT OR REPLACE INTO documents VALUES (?, ?, 'reading', '', ?)",
                    (name, sha, _now()),
                )
        try:
            # Cache.load reads before it deletes, so a refused file leaves the old one intact.
            self.cache.load(data, name, _stage(progress, name, "reading"))
        except (NoTextLayer, ValueError) as exc:
            _remove_file(pdf)
            if replacing:
                return DocInfo(name, sha, "failed", str(exc), 0, 0, [], "", False)
            self._set(name, "failed", str(exc))
            return self._info(name)
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO documents VALUES (?, ?, 'ready', '', ?)",
                (name, sha, _now()),
            )
        if old and old[0] != sha:
            _remove_file(self._pdf(old[0]))
        return self._info(name)

    def process(self, progress: Progress | None = None) -> str:
        """Read what is queued and embed what has no vectors for the embedding model.

        Returns "" or why vectors could not be built; documents stay searchable by keyword.
        """
        work = self.db.execute(
            "SELECT name, sha FROM documents WHERE status IN ('queued', 'reading')"
        ).fetchall()
        for name, sha in work:
            self._set(name, "reading")
            data = self._stored(sha)
            if data is None:
                self._set(
                    name, "failed", f"The stored copy of {name} is missing or changed. {ADD_AGAIN}"
                )
                continue
            try:
                self.cache.load(data, name, _stage(progress, name, "reading"))
            except (NoTextLayer, ValueError) as exc:
                self._set(name, "failed", f"{exc} {ADD_AGAIN}")
            else:
                self._set(name, "ready")
        # A crash during a replacement can leave a file no document names. A recent one
        # may belong to an add() still reading in another process, which names it when done.
        named = {sha for (sha,) in self.db.execute("SELECT sha FROM documents")}
        for file in (self.data / "pdfs").iterdir():
            if file.stem not in named and _age(file) > ORPHAN_AGE:
                _remove_file(file)

        model = self.settings().embed_model
        if not model:
            return ""
        done = self.cache.embedded(model)
        for doc in self._searchable():
            if doc.sha256 in done or not doc.chunks:  # nothing to embed, nothing to wait for
                continue
            self._set(doc.name, "embedding")
            try:
                self.cache.vectors(
                    doc, model, self._client(), _stage(progress, doc.name, "embedding")
                )
            except AIError as exc:
                # One failed request is enough when Ollama is down: stop, do not try each one.
                return (
                    f"Vectors for {model} could not be built ({exc}), so search is by keyword "
                    "until they are. Check Ollama (manual-assistant models --test), then run "
                    "the command again."
                )
            finally:
                self._set(doc.name, "ready")
        return ""

    def documents(self) -> list[DocInfo]:
        """Every document, by name. Makes no model call."""
        model = self._get("embed_model")
        embedded = self.cache.embedded(model) if model else set()
        rows = self.db.execute(
            "SELECT d.name, d.sha, d.status, d.error, coalesce(c.pages, 0), "
            "coalesce(json_array_length(c.chunks), 0), coalesce(c.warnings, '[]'), d.added_at "
            "FROM documents d LEFT JOIN docs c ON c.sha = d.sha AND c.version = ? "
            "ORDER BY d.name",
            (index.CHUNKER_VERSION,),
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
                sha in embedded,
            )
            for name, sha, status, error, pages, chunks, warnings, added in rows
        ]

    def remove(self, name: str) -> bool:
        """Delete a document, its chunks, vectors and PDF. History is kept."""
        row = self.db.execute("SELECT sha FROM documents WHERE name = ?", (name,)).fetchone()
        if not row:
            return False
        with self.db:
            self.db.execute("DELETE FROM documents WHERE name = ?", (name,))
        self.cache.remove(name)
        _remove_file(self._pdf(row[0]))
        return True

    def reindex(self, name: str) -> None:
        """Queue a document to be read again from its stored PDF; then call process()."""
        row = self.db.execute("SELECT sha FROM documents WHERE name = ?", (name,)).fetchone()
        if not row:
            raise LibraryError(f"No document is named {name}. See the names: manual-assistant list")
        if self._stored(row[0]) is None:
            raise LibraryError(f"The stored copy of {name} is missing or changed. {ADD_AGAIN}")
        self.cache.remove(name)
        self._set(name, "queued")

    # Questions

    def search(self, query: str, k: int = TOP_K) -> SearchResult:
        """The best passages. Never raises AIError and never embeds documents."""
        found, mode, note = self._index(query, self.settings().embed_model)
        return SearchResult(found.search(query, k=k, mode=mode), mode, note)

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
        found, mode, note = self._index(question, settings.embed_model)
        result = Answer(
            question, "", [], [], [], 0.0, False, mode, note, "",
            settings.chat_model, settings.embed_model,
        )  # fmt: skip
        if not found.chunks:
            result.message = "The library is empty. Add a PDF: manual-assistant add FILE.pdf"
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
        if reason:
            result.retrieved = found.search(question, mode=mode)
            result.message = f"{reason} {CHECK_OLLAMA}"
        result.seconds = time.perf_counter() - started
        result.asked_at = _now()
        with self.db:
            row = self.db.execute(
                "INSERT INTO history (asked_at, question, result) VALUES (?, ?, ?)",
                (result.asked_at, question, json.dumps(asdict(result))),
            )
        result.id = row.lastrowid or 0
        return result

    def history(self) -> list[Answer]:
        """Every saved answer, newest first, with its chunks in full."""
        answers = []
        for id_, result in self.db.execute("SELECT id, result FROM history ORDER BY id DESC"):
            saved = json.loads(result)
            saved["citations"] = [Chunk(**c) for c in saved["citations"]]
            saved["retrieved"] = [Chunk(**c) for c in saved["retrieved"]]
            answers.append(Answer(**{**saved, "id": id_}))
        return answers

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
        return Settings(chosen["chat_model"] or "", chosen["embed_model"] or "", *self._server())

    def set_settings(
        self,
        *,
        chat_model: str | None = None,
        embed_model: str | None = None,
        ollama_url: str | None = None,
        context_tokens: int | None = None,
    ) -> Settings:
        """None leaves a value as it is; "" unsets a model. Nothing is stored if one is bad.

        A new embedding model has no vectors yet: call process() to build them.
        """
        # urllib would also open file: and ftp: addresses.
        if ollama_url is not None and not ollama_url.startswith(("http://", "https://")):
            raise LibraryError(
                "The Ollama address must start with http:// or https://, for example: "
                f"manual-assistant settings --ollama-url {OLLAMA_URL}"
            )
        if context_tokens is not None and (
            not isinstance(context_tokens, int) or context_tokens < 1
        ):
            raise LibraryError(
                "The context size is a whole number of tokens, at least 1, for example: "
                f"manual-assistant settings --context-tokens {CONTEXT_TOKENS}"
            )
        changes = {
            "chat_model": chat_model,
            "embed_model": embed_model,
            "ollama_url": ollama_url,
            "context_tokens": context_tokens,
        }
        with self.db:
            for key, value in changes.items():
                if value is not None:
                    self.db.execute(
                        "INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value))
                    )
        return self.settings()

    def models(self) -> Models:
        """The installed models each picker offers, by what Ollama reports they can do."""
        client = self._client()
        try:
            names = client.list_models()
        except AIError as exc:
            return Models([], [], str(exc))
        reported = {}
        for name in names:
            try:
                reported[name] = client.capabilities(name)
            except AIError:
                reported[name] = None
        return Models(
            [n for n in names if reported[n] is None or "completion" in reported[n]],
            [n for n in names if reported[n] is None or "embedding" in reported[n]],
            "",
        )

    def test_model(self, kind: str, model: str | None = None) -> ModelTest:
        """Send one small request to a model ("chat" or "embed"). Never raises."""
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
            else:
                client.chat(model, [{"role": "user", "content": "Reply with OK."}])
        except AIError as exc:
            return ModelTest(False, time.perf_counter() - started, str(exc))
        return ModelTest(True, time.perf_counter() - started, "")

    # Internals

    def _index(self, query: str, model: str) -> tuple[Index, str, str]:
        """The index to search, its mode, and why it is keyword only."""
        docs = self._searchable()
        chunks = [c for doc in docs for c in doc.chunks]
        if not chunks:
            return Index([]), "keyword", ""
        if not model:
            return (
                Index(chunks),
                "keyword",
                ("No embedding model is chosen, so search is by keyword only."),
            )
        done = self.cache.embedded(model)
        missing = sum(doc.sha256 not in done for doc in docs if doc.chunks)
        if missing:
            return (
                Index(chunks),
                "keyword",
                (
                    f"{missing} of {len(docs)} documents have no vectors for {model} yet, "
                    "so search is by keyword only."
                ),
            )
        client = self._client()
        # Embedded here, once, so answer.ask() cannot meet an embedding error later.
        try:
            query_vector = _unit(client.embed(model, [prefixes(model)[0] + query])[0])
        except AIError as exc:
            return (
                Index(chunks),
                "keyword",
                (f"The embedding request failed ({exc}), so search is by keyword only."),
            )
        vectors = [v for doc in docs for v in self.cache.vectors(doc, model, client)]
        return Index(chunks, vectors, lambda _q: query_vector), "hybrid", ""

    def _searchable(self) -> list[Document]:
        current = set(
            self.db.execute(
                "SELECT name, sha FROM documents WHERE status IN ('ready', 'embedding')"
            ).fetchall()
        )
        return [d for d in self.cache.documents() if (d.name, d.sha256) in current]

    def _info(self, name: str) -> DocInfo:
        return next(d for d in self.documents() if d.name == name)

    def _set(self, name: str, status: str, error: str = "") -> None:
        with self.db:
            self.db.execute(
                "UPDATE documents SET status = ?, error = ? WHERE name = ?", (status, error, name)
            )

    def _pdf(self, sha: str) -> Path:
        return self.data / "pdfs" / f"{sha}.pdf"

    def _stored(self, sha: str) -> bytes | None:
        """The stored PDF, or None if it is missing or no longer matches its hash."""
        try:
            data = self._pdf(sha).read_bytes()
        except OSError:
            return None
        return data if hashlib.sha256(data).hexdigest() == sha else None

    def _get(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def _put(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))

    def _server(self) -> tuple[str, int]:
        return self._get("ollama_url") or OLLAMA_URL, int(
            self._get("context_tokens") or CONTEXT_TOKENS
        )

    def _client(self) -> LLMClient:
        # Built per call, so a changed address or context size applies at once.
        return self.client or OllamaClient(*self._server())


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


def _stage(progress: Progress | None, name: str, stage: str) -> Callable[[int, int], None] | None:
    return (lambda done, total: progress(name, stage, done, total)) if progress else None


def _remove_file(path: Path) -> None:
    # A file open in another program cannot be deleted on Windows; process() retries.
    with contextlib.suppress(PermissionError):
        path.unlink(missing_ok=True)
