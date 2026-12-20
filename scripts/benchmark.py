"""Time the library at the size it is built for: about 2,000 pages in three PDFs, 6,000 chunks,
and made-up vectors of 1,024 numbers. Prints the times; a missed target fails nothing.

    python scripts/benchmark.py

Everything happens in a temporary folder; no model server is called.
"""

from __future__ import annotations

import random
import statistics
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # for this copy of manual_assistant

from manual_assistant.library import Library  # noqa: E402
from manual_assistant.pdfgen import make_pdf  # noqa: E402

MODEL = "bench-embed"
PAGES = (1750, 206, 45)  # a reference manual, DS8626 and ES0182
SECTIONS = 3  # per page, each 1,000 to 1,500 characters, so one chunk each


class FakeClient:
    """Embeddings only, seeded by the text, so a text always gets the same vector. It times
    itself, so the query embedding can be left out of the search times."""

    def __init__(self, dim: int) -> None:
        self.dim, self.seconds = dim, 0.0

    def list_models(self) -> list[str]:
        return [MODEL]

    def capabilities(self) -> dict[str, list[str]]:
        return {MODEL: ["embedding"]}

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        started = time.perf_counter()
        vectors = [
            np.random.default_rng(zlib.crc32(text.encode())).standard_normal(self.dim).tolist()
            for text in texts
        ]
        self.seconds += time.perf_counter() - started
        return vectors

    def chat(self, model, messages, response_format=None) -> str:
        raise NotImplementedError("the benchmark only searches")


def _words(rng: random.Random) -> list[str]:
    syllables = "ka lo mi ren tor vas quel dra sin po bel tri gon fe zar nu".split()
    return sorted({"".join(rng.choices(syllables, k=rng.randint(2, 4))) for _ in range(3000)})


def _pdf(rng: random.Random, words: list[str], pages: int, number: int) -> bytes:
    """Pages of numbered sections. The words vary, or the reader drops lines as running
    headers."""
    content, section = [], 0
    for _ in range(pages):
        lines = []
        for _ in range(SECTIONS):
            section += 1
            lines.append(f"{number}.{section} {' '.join(rng.sample(words, 3)).capitalize()}")
            size, target = 0, rng.randint(1000, 1400)
            while size < target:
                lines.append(" ".join(rng.choices(words, k=12)) + ".")
                size += len(lines[-1]) + 1
        content.append(lines)
    return make_pdf(content)


def _ready(folder: str, dim: str, query: str) -> int:
    """The cold start, in a fresh Python: open the library and search once."""
    lib = Library(folder, FakeClient(int(dim)))
    try:
        return 0 if lib.search(query).mode == "hybrid" else 1
    finally:
        lib.close()


def main(pages: tuple[int, ...] = PAGES, dim: int = 1024, queries: int = 50) -> int:
    rng = random.Random(7)
    words = _words(rng)
    client = FakeClient(dim)
    asked = [" ".join(rng.sample(words, rng.randint(1, 4))) for _ in range(queries - 1)]
    asked += ["no such word here"]  # a query with no keyword hit
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "library"
        files = []
        for number, count in enumerate(pages, 1):
            files.append(Path(tmp) / f"bench-{number}.pdf")
            files[-1].write_bytes(_pdf(rng, words, count, number))

        lib = Library(folder, client)
        try:
            lib.set_settings(chat_model="", embed_model=MODEL)
            started = time.perf_counter()
            for path in files:
                lib.add(path, path.name)
            if reason := lib.process():
                raise RuntimeError(reason)
            indexing = time.perf_counter() - started
            chunks = sum(d.chunks for d in lib.documents())
        finally:
            lib.close()
        print(
            f"indexed {sum(pages)} pages, {chunks} chunks in {indexing:.1f} s "
            f"(made-up vectors of {dim} numbers)"
        )

        client.seconds = 0.0
        started = time.perf_counter()
        lib = Library(folder, client)
        try:
            found = lib.search(asked[0])
            ready = time.perf_counter() - started - client.seconds
            if found.mode != "hybrid":
                raise RuntimeError(f"the first search was not hybrid: {found.note}")
            times = []
            for query in asked:
                client.seconds = 0.0
                started = time.perf_counter()
                lib.search(query)
                times.append(time.perf_counter() - started - client.seconds)
        finally:
            lib.close()

        started = time.perf_counter()
        command = [sys.executable, str(Path(__file__).resolve()), "--ready", str(folder)]
        subprocess.run([*command, str(dim), asked[0]], check=True)
        cold = time.perf_counter() - started

    # Targets: time from start to the first answer (3 s), and an interactive search (200 ms).
    print(f"ready to answer: {ready:.2f} s in process, {cold:.2f} s from a cold start (target 3 s)")
    print(
        f"search: median {statistics.median(times) * 1000:.0f} ms, slowest "
        f"{max(times) * 1000:.0f} ms (target 200 ms, query embedding not counted)"
    )
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--ready"]:
        sys.exit(_ready(*sys.argv[2:]))
    sys.exit(main())
