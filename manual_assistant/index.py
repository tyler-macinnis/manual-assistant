"""Hybrid retrieval over chunks, and the SQLite cache that keeps an index between runs."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from array import array
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path

import numpy as np

from .client import LLMClient
from .ingest import CHUNKER_VERSION, Chunk, Document, Progress, read_pdf

DEFAULT_DB = Path("data") / "index.sqlite"
TOP_K = 5
RANK_DEPTH = 50  # how far down each ranking the fusion looks
SURE_HITS = 2  # each search's top hits always reach the answer step
RRF_K = 60  # the constant from the reciprocal rank fusion paper
BM25_K1, BM25_B = 1.5, 0.75
IDENTIFIER_BOOST = 2.0  # weight of a part number, pin or peripheral name in the query
EMBED_BATCH = 16

TOKEN = re.compile(r"[a-z0-9]+")
# Question words are rare in datasheets, so BM25 would otherwise treat them as important.
STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i in is it my of on or that the "
    "this to what when where which why will with after during into than then there "
    "should would could if not no any about has have".split()
)
# Part numbers, pins and peripherals: all-caps words (VBAT, PDR_ON) and anything
# mixing letters with digits (STM32F407VG, PA9, usart1, I2C1).
IDENTIFIER = re.compile(
    r"\b(?:[A-Z][A-Z0-9_]+|(?=[A-Za-z_]*\d)(?=[\d_]*[A-Za-z])[A-Za-z0-9_]{2,})\b"
)

# The task prefixes each embedding model was trained with: (query, document).
PREFIXES = {
    "nomic-embed-text": ("search_query: ", "search_document: "),
    "embeddinggemma": ("task: search result | query: ", "title: none | text: "),
    "qwen3-embedding": (
        (
            "Instruct: Given a question about a technical document, retrieve the "
            "passages that answer it\nQuery: "
        ),
        "",
    ),
}


def prefixes(model: str) -> tuple[str, str]:
    return next((p for name, p in PREFIXES.items() if model.startswith(name)), ("", ""))


def tokenize(text: str) -> list[str]:
    """Lowercase words without stopwords; a plural matches its singular."""
    return [
        t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t
        for t in TOKEN.findall(text.lower())
        if t not in STOPWORDS
    ]


def _unit(vector: Sequence[float]) -> array:
    length = math.sqrt(sum(x * x for x in vector)) or 1.0
    return array("f", (x / length for x in vector))


class Index:
    """Searches chunks by keyword, by embedding, or both fused.

    Without vectors only keyword search is available, and "hybrid" means keyword.
    vectors is one unit vector per chunk: a float32 matrix, or rows of numbers.
    """

    def __init__(
        self,
        chunks: list[Chunk],
        vectors: np.ndarray | Sequence[Sequence[float]] | None = None,
        embed_query: Callable[[str], Sequence[float]] | None = None,
    ) -> None:
        self.chunks = chunks
        self.vectors = None
        if vectors is not None:
            matrix = np.asarray(vectors, dtype=np.float32)
            if matrix.size == 0 and not chunks:
                matrix = matrix.reshape(0, 0)
            if matrix.ndim != 2 or len(matrix) != len(chunks):
                raise ValueError(f"{len(chunks)} chunks need one vector each, not {matrix.shape}")
            self.vectors = matrix
        self.embed_query = embed_query
        self._text = [f"{c.path}\n{c.text}" for c in chunks]
        counts = [Counter(tokenize(text)) for text in self._text]
        self._lengths = [sum(c.values()) for c in counts]
        self._average = sum(self._lengths) / len(counts) if counts else 0.0
        self._postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, count in enumerate(counts):
            for term, tf in count.items():
                self._postings[term].append((i, tf))

    def search(self, query: str, k: int = TOP_K, mode: str = "hybrid") -> list[Chunk]:
        """The k best chunks. mode is "keyword", "embedding" or "hybrid"."""
        if mode == "embedding":
            ranked = self._by_embedding(query)
        elif mode == "hybrid" and self.vectors is not None:
            rankings = [self._by_keyword(query), self._by_embedding(query)]
            fused = _fuse(rankings)
            # A chunk one search is sure of keeps its place even when the other
            # search ranks it low; fusion alone would let that veto it.
            sure = {i for ranking in rankings for i in ranking[:SURE_HITS]}
            rest = [i for i in fused if i not in sure][: max(0, k - len(sure))]
            ranked = [i for i in fused if i in sure or i in rest]
        else:
            ranked = self._by_keyword(query)
        return [self.chunks[i] for i in ranked[:k]]

    def unmentioned(self, query: str) -> list[str]:
        """Part numbers, pins and peripherals in the query that no chunk mentions.

        Only names that start with a letter and contain a digit count: "OK" is
        not a part, and "5V" or "40mA" is a value the documents write as "5 V".
        """
        return [
            name
            for name in dict.fromkeys(IDENTIFIER.findall(query))
            if name[0].isalpha()
            and any(ch.isdigit() for ch in name)
            and any(t not in self._postings for t in tokenize(name))
        ]

    def _by_keyword(self, query: str) -> list[int]:
        """BM25, with the query's identifiers counting for more.

        The boost lifts a chunk that names "PA9" above ones that are merely
        about pins. Text is split at punctuation, so PA9 also matches inside
        "USART1_TX/PA9".
        """
        identifiers = {t for name in IDENTIFIER.findall(query) for t in tokenize(name)}
        scores: dict[int, float] = defaultdict(float)
        for term in set(tokenize(query)):
            postings = self._postings.get(term, [])
            idf = math.log(1 + (len(self.chunks) - len(postings) + 0.5) / (len(postings) + 0.5))
            if term in identifiers:
                idf *= IDENTIFIER_BOOST
            for i, tf in postings:
                norm = BM25_K1 * (1 - BM25_B + BM25_B * self._lengths[i] / self._average)
                scores[i] += idf * tf * (BM25_K1 + 1) / (tf + norm)
        return sorted(scores, key=lambda i: (-scores[i], i))[:RANK_DEPTH]

    def _by_embedding(self, query: str) -> list[int]:
        if self.vectors is None or self.embed_query is None:
            raise ValueError("this index was built without embeddings")
        q = np.asarray(self.embed_query(query), dtype=np.float64)
        # Not a matrix product: BLAS sums a row differently depending on where it sits, so equal
        # rows (the same notice page in two documents) could score apart. Each float32 product is
        # exact in float64, so this ranks as the Python loop did. Vectors are unit length.
        scores = (self.vectors * q).sum(axis=1)
        return np.argsort(-scores, kind="stable")[:RANK_DEPTH].tolist()  # ties: lower index first


def _fuse(rankings: list[list[int]]) -> list[int]:
    """Reciprocal rank fusion."""
    scores: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, i in enumerate(ranking):
            scores[i] += 1 / (RRF_K + rank + 1)
    return sorted(scores, key=lambda i: (-scores[i], i))


class Cache:
    """Chunks per PDF (by SHA-256) and vectors per PDF and embedding model."""

    def __init__(self, path: str | Path = DEFAULT_DB) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # The web app uses each Library from several threads, one at a time behind a lock.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS docs (
                sha TEXT PRIMARY KEY, version INTEGER, name TEXT, pages INTEGER,
                warnings TEXT, chunks TEXT);
            CREATE TABLE IF NOT EXISTS vectors (
                sha TEXT, model TEXT, version INTEGER, dim INTEGER, data BLOB,
                PRIMARY KEY (sha, model));
            """
        )

    def load(self, data: bytes, name: str, progress: Progress | None = None) -> Document:
        """The chunked document, read from the PDF only the first time."""
        sha = hashlib.sha256(data).hexdigest()
        row = self.db.execute(
            "SELECT pages, warnings, chunks FROM docs WHERE sha = ? AND version = ? AND name = ?",
            (sha, CHUNKER_VERSION, name),
        ).fetchone()
        if row:
            return _document(name, sha, *row)
        doc = read_pdf(data, name, progress)
        with self.db:
            # One document per name: a new revision replaces the old one, whose
            # chunk ids would otherwise collide with the new ones.
            self.db.execute("DELETE FROM docs WHERE name = ?", (name,))
            self.db.execute(
                "INSERT OR REPLACE INTO docs VALUES (?, ?, ?, ?, ?, ?)",
                (
                    sha,
                    CHUNKER_VERSION,
                    name,
                    doc.pages,
                    json.dumps(doc.warnings),
                    json.dumps([asdict(c) for c in doc.chunks]),
                ),
            )
            self.db.execute("DELETE FROM vectors WHERE sha NOT IN (SELECT sha FROM docs)")
        return doc

    def documents(self) -> list[Document]:
        """Every document indexed so far."""
        rows = self.db.execute(
            "SELECT name, sha, pages, warnings, chunks FROM docs WHERE version = ? ORDER BY name",
            (CHUNKER_VERSION,),
        ).fetchall()
        return [_document(*row) for row in rows]

    def remove(self, name: str) -> None:
        """Forget a document: its chunks, and the vectors no remaining document uses."""
        with self.db:
            self.db.execute("DELETE FROM docs WHERE name = ?", (name,))
            self.db.execute("DELETE FROM vectors WHERE sha NOT IN (SELECT sha FROM docs)")

    def vectors(
        self, doc: Document, model: str, client: LLMClient, progress: Progress | None = None
    ) -> list[array]:
        """One unit vector per chunk, embedded only the first time."""
        total = len(doc.chunks)
        prefix = prefixes(model)[1]
        key = f"{model}|{prefix}"  # editing a prefix must not reuse vectors made with the old one
        row = self.db.execute(
            "SELECT dim, data FROM vectors WHERE sha = ? AND model = ? AND version = ?",
            (doc.sha256, key, CHUNKER_VERSION),
        ).fetchone()
        if row and row[0] and len(row[1]) == total * row[0] * 4:
            flat = array("f")
            flat.frombytes(row[1])
            if progress:
                progress(total, total)
            return [flat[i * row[0] : (i + 1) * row[0]] for i in range(total)]

        vectors: list[array] = []
        for start in range(0, total, EMBED_BATCH):
            batch = doc.chunks[start : start + EMBED_BATCH]
            texts = [f"{prefix}{c.path}\n{c.text}" for c in batch]
            vectors += [_unit(v) for v in client.embed(model, texts)]
            if progress:
                progress(len(vectors), total)
        flat = array("f")
        for vector in vectors:
            flat.extend(vector)
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO vectors VALUES (?, ?, ?, ?, ?)",
                (
                    doc.sha256,
                    key,
                    CHUNKER_VERSION,
                    len(vectors[0]) if vectors else 0,
                    flat.tobytes(),
                ),
            )
        return vectors


def _document(name: str, sha: str, pages: int, warnings: str, chunks: str) -> Document:
    return Document(
        name, sha, pages, [Chunk(**c) for c in json.loads(chunks)], json.loads(warnings)
    )


def build_index(
    docs: list[Document],
    cache: Cache,
    client: LLMClient | None = None,
    embed_model: str | None = None,
    progress: Callable[[str, int, int], None] | None = None,
) -> Index:
    """An index over several documents. Without embed_model it is keyword-only."""
    chunks = [c for doc in docs for c in doc.chunks]
    if not (client and embed_model):
        return Index(chunks)
    vectors: list[array] = []
    for doc in docs:
        report = (
            (lambda done, total, name=doc.name: progress(name, done, total)) if progress else None
        )
        vectors += cache.vectors(doc, embed_model, client, report)
    query_prefix = prefixes(embed_model)[0]
    return Index(chunks, vectors, lambda q: _unit(client.embed(embed_model, [query_prefix + q])[0]))
