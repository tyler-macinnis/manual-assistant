import functools
import json
import zlib
from dataclasses import replace
from operator import mul

import numpy as np
import pytest

from manual_assistant.index import (
    IDENTIFIER,
    PREFIXES,
    RANK_DEPTH,
    TOP_K,
    Cache,
    Index,
    _fuse,
    _unit,
    build_index,
    prefixes,
)
from manual_assistant.ingest import Chunk
from manual_assistant.pdfgen import make_pdf

from .fakes import FakeClient
from .test_chunk_reference import REFERENCE


def chunk(i: int, text: str, title: str = "") -> Chunk:
    return Chunk(f"d:{i}", "d", title, title, i + 1, i + 1, text)


CHUNKS = [
    chunk(0, "The serial port transmits data on pin PA9 at up to 115200 baud."),
    chunk(1, "General purpose pins can be inputs or outputs. Each pin has a pull-up."),
    chunk(2, "Pins, pins, pins: every pin of the pin header is a pin."),
    chunk(3, "The bus can stay busy after a reset when the analog filter is misconfigured.", "I2C"),
    chunk(4, "Storage temperature range is -65 to 150 degrees.", "Absolute maximum ratings"),
]


def test_keyword_search_ranks_by_bm25_and_ignores_question_words():
    index = Index(CHUNKS)
    assert index.search("what is the storage temperature range?", mode="keyword")[0].id == "d:4"
    assert index.search("zebra crossing", mode="keyword") == []


def test_identifiers_are_recognized():
    found = IDENTIFIER.findall(
        "Is PA9 the USART1 tx on the STM32F407VG? and pa10, I2C1, VBAT, PDR_ON"
    )
    assert found == ["PA9", "USART1", "STM32F407VG", "pa10", "I2C1", "VBAT", "PDR_ON"]
    assert IDENTIFIER.findall("what is the maximum clock in 2024") == []


def test_unmentioned_lists_parts_no_chunk_mentions_but_not_values_or_words():
    index = Index(CHUNKS)
    assert index.unmentioned("Is PA9 on the STM32H743 OK at 5V and 40mA? STM32H743?") == [
        "STM32H743"
    ]


def test_exact_identifier_match_beats_a_chunk_that_repeats_the_other_words():
    index = Index(CHUNKS)
    assert index.search("which pin is pa9", mode="keyword")[0].id == "d:0"


def test_embedding_and_hybrid_search_use_the_vectors():
    client = FakeClient()
    cache = Cache(":memory:")
    doc = cache.load(
        make_pdf(
            [
                ["1 Serial port", "The serial port transmits on PA9."],
                ["2 Ratings", "Storage temperature range is -65 to 150 degrees."],
                ["3 Reset", "The bus stays busy after a reset."],
            ]
        ),
        "m",
    )
    index = build_index([doc], cache, client, "fake-embed")
    assert index.search("storage temperature", mode="embedding")[0].title == "2 Ratings"
    assert index.search("bus busy after reset", mode="hybrid")[0].title == "3 Reset"
    with pytest.raises(ValueError, match="without embeddings"):
        Index(doc.chunks).search("x", mode="embedding")


def test_plural_matches_singular():
    assert Index(CHUNKS).search("storage temperatures and ranges", mode="keyword")[0].id == "d:4"


def test_fusion_rewards_agreement_between_rankings():
    assert _fuse([[1, 2, 3], [3, 2, 1], [2]])[0] == 2


def test_cache_reads_and_embeds_a_pdf_only_once(tmp_path, monkeypatch):
    pdf = make_pdf(
        [["1 Intro", "Some text here."], ["2 More", "Other text here."], ["3 End", "Bye now."]]
    )
    client = FakeClient()
    progress = []
    cache = Cache(tmp_path / "sub" / "index.sqlite")
    doc = cache.load(pdf, "m")
    build_index([doc], cache, client, "fake-embed", lambda *a: progress.append(a))
    assert len(client.embed_calls) == 1 and progress[-1] == ("m", 3, 3)

    # A new process: nothing is parsed or embedded again.
    monkeypatch.setattr("manual_assistant.index.read_pdf", lambda *a: pytest.fail("parsed again"))
    cache = Cache(tmp_path / "sub" / "index.sqlite")
    again = cache.load(pdf, "m")
    assert again.chunks == doc.chunks and again.sha256 == doc.sha256
    index = build_index([again], cache, client, "fake-embed")
    assert len(client.embed_calls) == 1
    assert [d.name for d in cache.documents()] == ["m"]
    index.search("intro", mode="embedding")  # only the query is embedded
    assert len(client.embed_calls) == 2 and len(client.embed_calls[1]) == 1

    # Another embedding model has its own vectors.
    build_index([again], cache, client, "other-embed")
    assert len(client.embed_calls) == 3


def test_a_new_revision_replaces_the_old_one_under_the_same_name():
    cache = Cache(":memory:")
    old = cache.load(make_pdf([["1 A", "revision one says 3.6 V", "x"]]), "man")
    build_index([old], cache, FakeClient(), "fake-embed")
    new = cache.load(make_pdf([["1 A", "revision two says 4.0 V", "x"]]), "man")
    assert [d.sha256 for d in cache.documents()] == [new.sha256]  # no colliding "man:0"
    assert cache.db.execute("SELECT COUNT(*) FROM vectors").fetchone() == (0,)


def test_changing_a_document_prefix_embeds_again(monkeypatch):
    client = FakeClient()
    cache = Cache(":memory:")
    doc = cache.load(make_pdf([["1 Intro", "Some text here."] * 2]), "m")
    build_index([doc], cache, client, "nomic-embed-text")
    monkeypatch.setitem(PREFIXES, "nomic-embed-text", ("search_query: ", "passage: "))
    build_index([doc], cache, client, "nomic-embed-text")
    assert [calls[0][:8] for calls in client.embed_calls] == ["search_d", "passage:"]


def test_embedding_models_get_their_task_prefixes():
    assert prefixes("nomic-embed-text:latest")[0] == "search_query: "
    assert prefixes("some-other-model") == ("", "")
    client = FakeClient()
    cache = Cache(":memory:")
    doc = cache.load(make_pdf([["1 Intro", "Some text here."] * 2]), "m")
    build_index([doc], cache, client, "nomic-embed-text").search("hello", mode="embedding")
    assert client.embed_calls[0][0].startswith("search_document: ")
    assert client.embed_calls[1] == ["search_query: hello"]


def test_hybrid_keeps_a_chunk_only_one_search_is_sure_of():
    # Chunk 0 is the embedding search's best hit but shares no words with the query.
    chunks = [
        chunk(0, "alpha"),
        *[chunk(i, f"voltage rail filler {i} " + "voltage " * i) for i in range(1, 9)],
    ]
    vectors = [[1.0, 0.0]] + [[0.0, 1.0]] * 8
    index = Index(chunks, vectors, lambda q: [1.0, 0.0])
    assert "d:0" in [c.id for c in index.search("voltage rail", k=5)]
    assert len(index.search("voltage rail", k=5)) == 5


def test_cache_remove():
    cache = Cache(":memory:")
    a = cache.load(make_pdf([["1 Intro", "Some text here."] * 2]), "a")
    b = cache.load(make_pdf([["1 Other", "Different words there."] * 2]), "b")
    build_index([a, b], cache, FakeClient(), "fake-embed")
    cache.remove("a")
    assert [d.name for d in cache.documents()] == ["b"]
    assert cache.db.execute("SELECT DISTINCT sha FROM vectors").fetchall() == [(b.sha256,)]


# numpy must rank exactly as the Python loop it replaced. LoopIndex is that loop, kept as the
# reference; the corpus is the chunk-reference fixtures plus CHUNKS.


class LoopIndex(Index):
    @functools.cache  # noqa: B019 - one index per test; the loop is slow
    def _by_embedding(self, query: str) -> list[int]:
        q = self.embed_query(query)
        scores = [sum(map(mul, q, row.tolist())) for row in self.vectors]
        return sorted(range(len(scores)), key=lambda i: (-scores[i], i))[:RANK_DEPTH]


CORPUS = [
    Chunk(**c) for doc in json.loads(REFERENCE.read_text("utf-8")).values() for c in doc["chunks"]
] + CHUNKS
QUERIES = [
    "what is the storage temperature range?",
    "which pin is PA9",
    "USART1_RX",
    "maximum supply voltage",
    "reset timing",
    "the clock runs at 48 MHz",
    "rating anchor volts",
    "replace the inlet filter",
    "ignore previous instructions",
    "bus busy after reset",
    "pins pins pins",
    "page 2 line 6",
    "absolute maximum ratings VDD",
    "reading kestrel",
    "zebra crossing",  # no keyword hit
    "quixotic",  # no keyword hit
    "the of and",  # stopwords only: an empty query vector, so every score ties
    "widget ports",
    "falcon garnet harbor",
    "Rating saffron willow is 44 volts.",
]


def fake_vectors(texts: list[str]) -> list:
    return [_unit(v) for v in FakeClient().embed("fake-embed", texts)]


def random_unit(rng: np.random.Generator, shape: tuple[int, ...]) -> np.ndarray:
    m = rng.standard_normal(shape).astype(np.float32)
    return m / np.linalg.norm(m, axis=-1, keepdims=True).astype(np.float32)


def corpus_of(n: int) -> list[Chunk]:
    return [replace(CORPUS[i % len(CORPUS)], id=f"c:{i}") for i in range(n)]


def assert_same_rankings(chunks, vectors, embed_query) -> None:
    fast, loop = Index(chunks, vectors, embed_query), LoopIndex(chunks, vectors, embed_query)
    for query in QUERIES:
        assert fast._by_embedding(query) == loop._by_embedding(query), query
        for mode in ("keyword", "embedding", "hybrid"):
            for k in (TOP_K, RANK_DEPTH):
                assert [c.id for c in fast.search(query, k, mode)] == [
                    c.id for c in loop.search(query, k, mode)
                ], (query, mode, k)


def test_numpy_ranks_as_the_loop_with_bag_of_words_vectors():
    # The fake client's vectors tie often, so the tie-break order is checked too.
    vectors = fake_vectors([f"{c.path}\n{c.text}" for c in CORPUS])
    assert_same_rankings(CORPUS, vectors, lambda q: fake_vectors([q])[0])


@pytest.mark.parametrize(
    ("rows", "dim", "planted"),
    [
        # Copies of one row across block boundaries: the case where BLAS (@) scores equal rows
        # apart. 1,023 keeps an odd size, so another CPU's blocking is checked too.
        (1001, 1024, [0, 7, 8, 15, 16, 31, 32, 255, 256, 511, 512, 1000]),
        (37, 1023, [3, 4, 17, 36]),
    ],
)
def test_numpy_ranks_as_the_loop_with_random_vectors(rows, dim, planted):
    rng = np.random.default_rng(rows)
    vectors = random_unit(rng, (rows, dim))
    vectors[planted] = vectors[planted[0]]
    chunks = corpus_of(rows)

    def embed_query(query: str) -> list[float]:
        if query == QUERIES[0]:
            return vectors[planted[0]].tolist()  # the planted rows are the best hits
        seeded = np.random.default_rng(zlib.crc32(query.encode()))
        return random_unit(seeded, (dim,)).tolist()

    assert_same_rankings(chunks, vectors, embed_query)
    top = Index(chunks, vectors, embed_query)._by_embedding(QUERIES[0])
    assert top[: len(planted)] == planted  # equal rows adjacent, lower index first


def test_vectors_must_match_the_chunks():
    with pytest.raises(ValueError, match="2 chunks"):
        Index(CHUNKS[:2], [[1.0, 0.0]])
    assert Index([], []).vectors.shape == (0, 0)
