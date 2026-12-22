"""The library service, with a fake model client and a temporary data folder."""

import hashlib
import json
import os
import sqlite3
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from manual_assistant import library
from manual_assistant.answer import NOT_FOUND, excerpt
from manual_assistant.client import (
    DEFAULT_CHAT_MODEL,
    DEFAULT_EMBED_MODEL,
    SERVER_URL,
    LlamaCppClient,
)
from manual_assistant.index import Cache, _unit
from manual_assistant.ingest import Chunk, read_pdf
from manual_assistant.library import (
    Library,
    LibraryError,
    Models,
    Settings,
    default_data_dir,
    migrate,
)
from manual_assistant.pdfgen import make_pdf

from .fakes import FakeClient
from .test_chunk_reference import WORDS

VOLTS = make_pdf(
    [["1 Ratings", "The widget runs at up to 12 volts.", "Caution: the case gets hot."]],
    outline=[("1 Ratings", 0)],
)
AMPS = make_pdf([["1 Current", "The gadget draws 3 amps at most."]], outline=[("1 Current", 0)])
SCAN = make_pdf([[]])
# 100 sections of one chunk each: 7 batches of EMBED_BATCH (16).
SECTIONS = make_pdf(
    [
        [
            line
            for i in range(100)
            for line in (
                f"{i + 1} Topic {WORDS[i % 26]} {WORDS[i // 26]}",
                f"Section {i + 1} is about {WORDS[(i * 7) % 26]}.",
            )
        ]
    ]
)


def book(pages: int, special: dict[int, str] | None = None) -> bytes:
    """One line per page; the words vary, so no line looks like a running header."""
    return make_pdf(
        [
            [
                (special or {}).get(
                    p, f"{WORDS[p % 26]} {WORDS[(p // 26) % 26]} {WORDS[(p * 5) % 26]} reading {p}"
                )
            ]
            for p in range(1, pages + 1)
        ]
    )


def reply(ids: list[str], answer: str = "12 volts.") -> str:
    return json.dumps({"answer": answer, "chunk_ids": ids})


def open_library(path: Path, client: FakeClient | None = None, **settings: str) -> Library:
    lib = Library(path, client or FakeClient())
    lib.set_settings(**{"chat_model": "fake-chat", "embed_model": "fake-embed", **settings})
    return lib


def pdfs(path: Path) -> list[str]:
    return sorted(p.name for p in (path / "pdfs").iterdir())


def count(lib: Library, table: str) -> int:
    return lib.cache.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_added_pdf_survives_restart(tmp_path):
    lib = open_library(tmp_path)
    assert lib.add(VOLTS, "widget.pdf").status == "embedding"
    assert lib.process() == ""
    lib.close()

    again = Library(tmp_path, FakeClient([reply(["widget:0"])]))
    [doc] = again.documents()
    assert (doc.name, doc.status, doc.pages, doc.chunks, doc.embedded) == (
        "widget",
        "ready",
        1,
        1,
        True,
    )
    assert again.search("volts").mode == "hybrid"
    answer = again.ask("How many volts?")
    assert answer.answer == "12 volts." and [c.id for c in answer.citations] == ["widget:0"]


def test_same_name_different_content_replaces(tmp_path):
    lib = open_library(tmp_path)
    old = lib.add(VOLTS, "widget.pdf")
    lib.process()
    new = lib.add(make_pdf([["1 Ratings", "The widget now takes 24 volts."]]), "widget.pdf")
    assert new.status == "embedding" and new.sha256 != old.sha256
    assert [d.sha256 for d in lib.documents()] == [new.sha256]
    assert pdfs(tmp_path) == [f"{new.sha256}.pdf"]
    assert count(lib, "chunk_vectors") == 0
    lib.process()
    hits = lib.search("12 volts").chunks
    assert [c.id for c in hits] == ["widget:0"] and "24 volts" in hits[0].text


def test_same_file_twice_changes_nothing(tmp_path, monkeypatch):
    fake = FakeClient()
    lib = open_library(tmp_path, fake)
    first = lib.add(VOLTS, "widget.pdf")
    lib.process()
    embeds = len(fake.embed_calls)
    monkeypatch.setattr(library, "read_pdf", lambda *a: pytest.fail("read again"))
    second = lib.add(VOLTS, "widget.pdf")
    assert lib.process() == ""
    assert (second.sha256, second.added_at) == (first.sha256, first.added_at)
    assert len(lib.documents()) == 1 and len(fake.embed_calls) == embeds


def test_unreadable_file_does_not_replace_a_good_document(tmp_path):
    lib = open_library(tmp_path, FakeClient([reply(["widget:0"])]))
    good = lib.add(VOLTS, "widget.pdf")
    lib.process()
    refused = lib.add(SCAN, "widget.pdf")
    assert refused.status == "failed" and "no text layer" in refused.error
    assert [(d.sha256, d.status) for d in lib.documents()] == [(good.sha256, "ready")]
    assert lib.ask("How many volts?").answer == "12 volts."
    assert pdfs(tmp_path) == [f"{good.sha256}.pdf"]

    # A new name stays listed as failed, with the reason, until it is removed.
    scan = lib.add(SCAN, "scan.pdf")
    assert scan.status == "failed" and "no text layer" in scan.error
    assert [(d.name, d.status) for d in lib.documents()] == [
        ("scan", "failed"),
        ("widget", "ready"),
    ]
    assert pdfs(tmp_path) == [f"{good.sha256}.pdf"]
    assert lib.remove("scan") and [d.name for d in lib.documents()] == ["widget"]


def test_same_file_under_another_name_is_refused(tmp_path):
    lib = open_library(tmp_path)
    lib.add(VOLTS, "widget.pdf")
    copy = lib.add(VOLTS, "copy.pdf")
    assert copy.status == "failed" and "manual-assistant remove widget" in copy.error
    assert [d.name for d in lib.documents()] == ["widget"]


def test_remove_deletes_chunks_vectors_and_file(tmp_path):
    lib = open_library(tmp_path, FakeClient([reply(["widget:0"])]))
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    lib.ask("How many volts?")
    assert count(lib, "chunk_vectors") == 1
    assert lib.remove("widget") and not lib.remove("widget")
    tables = ("docs", "chunk_vectors", "documents", "history")
    assert [count(lib, t) for t in tables] == [0, 0, 0, 1]
    assert pdfs(tmp_path) == []


def test_migrations_apply_in_order(tmp_path):
    steps = [
        lambda db: db.execute("CREATE TABLE t (a)"),
        lambda db: db.execute("ALTER TABLE t ADD COLUMN b"),  # needs step one first
    ]
    db = sqlite3.connect(tmp_path / "m.sqlite")
    assert migrate(db, steps) == 2
    assert migrate(db, steps) == 2  # nothing left; step one again would fail
    assert [row[1] for row in db.execute("PRAGMA table_info(t)")] == ["a", "b"]

    older = sqlite3.connect(tmp_path / "older.sqlite")
    assert migrate(older, steps[:1]) == 1
    assert migrate(older, steps) == 2  # only step two
    assert [row[1] for row in older.execute("PRAGMA table_info(t)")] == ["a", "b"]


def test_failed_migration_keeps_previous_version(tmp_path):
    def broken(db):
        db.execute("CREATE TABLE half (a)")
        raise RuntimeError("step two broke")

    db = sqlite3.connect(tmp_path / "m.sqlite")
    with pytest.raises(RuntimeError, match="step two broke"):
        migrate(db, [lambda db: db.execute("CREATE TABLE t (a)"), broken])
    assert db.execute("PRAGMA user_version").fetchone() == (1,)
    tables = db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    assert tables == [("t",)]


def test_newer_data_folder_is_refused(tmp_path):
    Library(tmp_path, FakeClient()).close()
    db = sqlite3.connect(tmp_path / "library.sqlite")
    db.execute(f"PRAGMA user_version = {len(library.MIGRATIONS) + 1}")
    db.close()
    before = (tmp_path / "library.sqlite").read_bytes()
    with pytest.raises(LibraryError, match="newer version of Manual assistant"):
        Library(tmp_path, FakeClient())
    assert (tmp_path / "library.sqlite").read_bytes() == before


def test_history_after_document_removed(tmp_path):
    lib = open_library(tmp_path, FakeClient([reply(["widget:0"], "12 volts; the case gets hot.")]))
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    asked = lib.ask("How many volts?")
    assert asked.id and asked.notices and asked.citations
    lib.remove("widget")
    lib.close()

    again = Library(tmp_path, FakeClient())
    [old] = again.history()
    assert old == asked
    assert old.citations[0].citation == "widget p. 1 · Ratings"
    assert excerpt(old.citations[0], old.answer) == excerpt(asked.citations[0], asked.answer)
    again.clear_history()
    assert again.history() == []


def test_answer_by_id(tmp_path):
    lib = open_library(tmp_path, FakeClient([reply(["widget:0"])]))
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    asked = lib.ask("How many volts?")
    lib.close()

    again = Library(tmp_path, FakeClient())
    found = again.answer(asked.id)
    assert found == asked and isinstance(found.citations[0], Chunk)
    assert again.answer(asked.id + 1) is None
    again.clear_history()
    assert again.answer(asked.id) is None


def test_rechunks_when_chunker_version_changes(tmp_path, monkeypatch):
    fake = FakeClient()
    lib = open_library(tmp_path, fake)
    doc = lib.add(VOLTS, "widget.pdf")
    lib.process()
    lib.close()

    monkeypatch.setattr("manual_assistant.index.CHUNKER_VERSION", 99)
    lib = Library(tmp_path, fake)
    assert [d.status for d in lib.documents()] == ["queued"]
    embeds = len(fake.embed_calls)
    assert lib.process() == ""
    [again] = lib.documents()
    assert (again.status, again.chunks, again.embedded) == ("ready", 1, True)
    assert len(fake.embed_calls) == embeds + 1
    assert lib.search("volts").mode == "hybrid"
    lib.close()

    monkeypatch.setattr("manual_assistant.index.CHUNKER_VERSION", 100)
    (tmp_path / "pdfs" / f"{doc.sha256}.pdf").unlink()
    lib = Library(tmp_path, fake)
    lib.process()
    [gone] = lib.documents()
    assert gone.status == "failed" and "manual-assistant add" in gone.error


def test_interrupted_read_is_finished(tmp_path):
    lib = open_library(tmp_path)
    lib.add(VOLTS, "widget.pdf")
    with lib.cache.db:
        lib.cache.db.execute("UPDATE documents SET status = 'reading'")
    lib.process()
    assert [d.status for d in lib.documents()] == ["ready"]


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("win32", Path("local", "manual-assistant")),
        ("darwin", Path("home", "Library", "Application Support", "manual-assistant")),
        ("linux", Path("home", ".local", "share", "manual-assistant")),
    ],
)
def test_data_dir(tmp_path, monkeypatch, platform, expected):
    monkeypatch.delenv("MANUAL_ASSISTANT_DATA")
    monkeypatch.setattr(library.sys, "platform", platform)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    assert default_data_dir() == tmp_path / expected
    assert not default_data_dir().exists()

    monkeypatch.setenv("MANUAL_ASSISTANT_DATA", str(tmp_path / "mine"))
    assert default_data_dir() == tmp_path / "mine"
    Library(client=FakeClient()).close()
    assert (tmp_path / "mine" / "library.sqlite").exists()


def test_defaults_suggested_only_when_installed(tmp_path):
    installed = {DEFAULT_CHAT_MODEL: ["completion"], DEFAULT_EMBED_MODEL: ["embedding"]}
    fake = FakeClient(models=dict(installed))
    lib = Library(tmp_path / "a", fake)
    settings = lib.settings()
    assert (settings.chat_model, settings.embed_model) == (DEFAULT_CHAT_MODEL, DEFAULT_EMBED_MODEL)
    fake.models = {}
    assert lib.settings().chat_model == DEFAULT_CHAT_MODEL  # stored when first seen
    lib.set_settings(chat_model="")
    fake.models = dict(installed)
    assert lib.settings().chat_model == ""  # the user's "none" is never overridden

    missing = FakeClient()
    lib = Library(tmp_path / "b", missing)
    assert (lib.settings().chat_model, lib.settings().embed_model) == ("", "")
    lib.add(VOLTS, "widget.pdf")
    assert lib.process() == ""
    assert lib.search("volts").chunks and lib.ask("How many volts?").retrieved
    assert missing.embed_calls == [] and missing.chat_calls == []

    down = FakeClient()
    down.down = True
    assert Library(tmp_path / "c", down).settings().chat_model == ""


def test_pickers_use_reported_capabilities(tmp_path):
    fake = FakeClient(
        models={
            "chatty": ["completion"],
            "embedder": ["embedding"],
            "unknown": None,
            "my-embed-chat": ["completion"],
            "eyes": ["completion", "image"],
        }
    )
    lib = Library(tmp_path, fake)
    assert lib.models() == Models(
        ["chatty", "unknown", "my-embed-chat", "eyes"],
        ["embedder", "unknown"],
        ["unknown", "eyes"],
        "",
    )
    fake.down = True
    models = lib.models()
    assert models.chat == models.embed == [] and "could not reach llama.cpp" in models.error


def test_test_action(tmp_path):
    fake = FakeClient(["OK"])
    lib = open_library(tmp_path, fake)
    chat = lib.test_model("chat")
    assert chat.ok and chat.seconds >= 0 and chat.error == ""
    assert lib.test_model("embed", "other-embed").ok and fake.embed_calls[-1] == ["test"]
    fake.down = True
    down = lib.test_model("embed")
    assert not down.ok and "could not reach llama.cpp" in down.error
    lib.set_settings(chat_model="")
    unset = lib.test_model("chat")
    assert not unset.ok and "manual-assistant settings --chat-model" in unset.error


def test_no_embedding_model_is_keyword_only(tmp_path):
    fake = FakeClient()
    lib = open_library(tmp_path, fake, embed_model="")
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    result = lib.search("volts")
    assert result.chunks and result.mode == "keyword" and "No embedding model" in result.note
    assert fake.embed_calls == []


def test_failing_embedding_is_keyword_only(tmp_path):
    fake = FakeClient()
    lib = open_library(tmp_path, fake)
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    fake.embed_fails = True
    result = lib.search("volts")
    assert result.chunks and result.mode == "keyword" and "fake embedding failure" in result.note

    lib.add(AMPS, "gadget.pdf")
    assert "fake embedding failure" in lib.process()
    gadget = next(d for d in lib.documents() if d.name == "gadget")
    assert (gadget.status, gadget.embedded) == ("ready", False)


def test_embedding_model_change(tmp_path):
    fake = FakeClient()
    lib = open_library(tmp_path, fake)
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    assert lib.search("volts").mode == "hybrid"

    lib.set_settings(embed_model="other-embed")
    embeds = len(fake.embed_calls)
    result = lib.search("volts")
    assert result.mode == "keyword" and "1 of 1 documents have no vectors for other-embed" in (
        result.note
    )
    assert len(fake.embed_calls) == embeds  # search never embeds documents
    lib.process()
    assert lib.search("volts").mode == "hybrid"

    lib.add(AMPS, "gadget.pdf")  # still being indexed, so not searched yet
    assert lib.search("volts").mode == "hybrid"


def test_old_vectors_kept_on_switch_back(tmp_path):
    fake = FakeClient()
    lib = open_library(tmp_path, fake)
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    lib.set_settings(embed_model="other-embed")
    lib.process()
    lib.set_settings(embed_model="fake-embed")
    embeds = len(fake.embed_calls)
    assert lib.process() == "" and len(fake.embed_calls) == embeds
    assert lib.search("volts").mode == "hybrid"


def test_unknown_model_gets_no_prefix(tmp_path):
    fake = FakeClient()
    lib = open_library(tmp_path, fake, embed_model="mystery-embed")
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    [hit] = lib.search("volts").chunks
    assert fake.embed_calls[0] == [f"{hit.path}\n{hit.text}"]
    assert fake.embed_calls[-1] == ["volts"]


def test_no_chat_model_returns_passages(tmp_path):
    fake = FakeClient()
    lib = open_library(tmp_path, fake, chat_model="")
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    answer = lib.ask("How many volts?")
    assert answer.answer == "" and answer.retrieved
    assert "manual-assistant settings --chat-model" in answer.message
    assert fake.chat_calls == [] and answer.id and [h.id for h in lib.history()] == [answer.id]


def test_llama_cpp_down_returns_passages(tmp_path):
    fake = FakeClient()
    lib = open_library(tmp_path, fake)
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    fake.down = True
    answer = lib.ask("How many volts?")
    assert answer.answer == "" and answer.retrieved and answer.mode == "keyword"
    assert "could not reach llama.cpp" in answer.message
    assert answer.message.endswith(
        "Check llama.cpp, then ask again (manual-assistant models --test)."
    )
    assert "embedding request failed" in answer.note


def test_empty_library_asks_nothing(tmp_path):
    fake = FakeClient()
    lib = open_library(tmp_path, fake)
    answer = lib.ask("How many volts?")
    assert "manual-assistant add" in answer.message and answer.id == 0
    assert lib.search("volts").chunks == [] and lib.history() == []
    assert fake.chat_calls == [] and fake.embed_calls == []


def test_bad_citations_twice_is_not_found(tmp_path):
    lib = open_library(tmp_path, FakeClient([reply(["nope:1"]), reply(["nope:2"])]))
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    answer = lib.ask("How many volts?")
    assert (answer.answer, answer.citations, answer.retried) == (NOT_FOUND, [], True)
    assert lib.history()[0].answer == NOT_FOUND


def test_settings_roundtrip_and_validation(tmp_path):
    lib = Library(tmp_path, FakeClient())
    assert lib.settings().server_url == SERVER_URL
    settings = lib.set_settings(chat_model="fake-chat", server_url="http://box:8080")
    assert settings == Settings("fake-chat", "", "http://box:8080")
    with pytest.raises(LibraryError, match="manual-assistant settings --server-url"):
        lib.set_settings(chat_model="other", server_url="file:///x")
    lib.close()
    assert Library(tmp_path, FakeClient()).settings() == settings

    # Without an injected client, each call uses the stored address.
    plain = Library(tmp_path)
    plain.set_settings(embed_model="")
    client = plain._client()
    assert isinstance(client, LlamaCppClient) and client.base_url == "http://box:8080"


def test_a_library_that_used_ollama_now_asks_llama_cpp(tmp_path):
    # What 0.4.0 stored. Ollama's address is not llama.cpp's, so it is not carried over;
    # the chosen models are, so vectors stored under the embedding model's name are kept.
    lib = Library(tmp_path, FakeClient())
    for key, value in (
        ("ollama_url", "http://box:11434"),
        ("context_tokens", "4096"),
        ("chat_model", "fake-chat"),
        ("embed_model", "fake-embed"),
    ):
        lib._put(key, value)
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    lib.close()

    lib = Library(tmp_path)
    client = lib._client()
    assert isinstance(client, LlamaCppClient) and client.base_url == SERVER_URL
    assert (lib._get("chat_model"), lib._get("embed_model")) == ("fake-chat", "fake-embed")
    assert [(d.name, d.status, d.embedded) for d in lib.documents()] == [("widget", "ready", True)]


def test_adding_again_restores_a_lost_stored_copy(tmp_path):
    lib = open_library(tmp_path)
    doc = lib.add(VOLTS, "widget.pdf")
    lib.process()
    (tmp_path / "pdfs" / f"{doc.sha256}.pdf").unlink()
    with pytest.raises(LibraryError, match="Add the file again"):
        lib.pdf_path("widget")
    assert lib.add(VOLTS, "widget.pdf").status == "ready"
    assert lib.pdf_path("widget").read_bytes() == VOLTS  # the stored copy is back
    assert pdfs(tmp_path) == [f"{doc.sha256}.pdf"]


def test_orphan_sweep_spares_an_add_still_reading_in_another_process(tmp_path, monkeypatch):
    lib = open_library(tmp_path)
    lib.add(VOLTS, "widget.pdf")
    other = open_library(tmp_path)
    real_read = library.read_pdf

    def read_while_other_processes(*args):
        other.process()  # the new PDF is on disk, but no row names it yet
        return real_read(*args)

    monkeypatch.setattr(library, "read_pdf", read_while_other_processes)
    new = lib.add(make_pdf([["1 Ratings", "The widget now takes 24 volts."]]), "widget.pdf")
    assert pdfs(tmp_path) == [f"{new.sha256}.pdf"]

    stray = tmp_path / "pdfs" / ("0" * 64 + ".pdf")
    stray.write_bytes(b"left by a crash")
    os.utime(stray, (0, 0))  # long ago
    lib.process()
    assert pdfs(tmp_path) == [f"{new.sha256}.pdf"]


def test_status_left_embedding_by_a_kill_is_reset(tmp_path):
    lib = open_library(tmp_path)
    lib.add(VOLTS, "widget.pdf")
    lib._set("widget", "embedding")  # as if the process died mid-embedding
    lib.close()
    lib = Library(tmp_path, FakeClient())
    lib.set_settings(embed_model="")
    lib.process()
    assert lib.documents()[0].status == "ready"


def test_document_without_chunks_does_not_turn_off_hybrid_search(tmp_path):
    lib = open_library(tmp_path)
    history_only = make_pdf(
        [["Revision history", "Rev 1, first release of the widget manual."]],
        outline=[("Revision history", 0)],
    )
    assert lib.add(history_only, "history.pdf").chunks == 0
    lib.add(VOLTS, "widget.pdf")
    assert lib.process() == ""
    assert lib.search("volts").mode == "hybrid"


def test_ask_names_each_stage_and_never_model_text(tmp_path):
    lib = open_library(tmp_path, FakeClient([reply(["widget:0"])]))
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    stages = []
    assert lib.ask("How many volts?", on_stage=stages.append).answer == "12 volts."
    assert stages == ["searching", "reading", "checking"]

    lib.client = FakeClient([reply(["nope:1"]), reply(["widget:0"])])
    stages.clear()
    assert lib.ask("How many volts?", on_stage=stages.append).retried
    assert stages == ["searching", "reading", "checking", "reading", "checking"]

    lib.set_settings(chat_model="")
    stages.clear()
    lib.ask("How many volts?", on_stage=stages.append)
    assert stages == ["searching"]


def test_pdf_path(tmp_path):
    lib = open_library(tmp_path)
    doc = lib.add(VOLTS, "widget.pdf")
    path = lib.pdf_path("widget")
    assert path == tmp_path / "pdfs" / f"{doc.sha256}.pdf" and path.read_bytes() == VOLTS
    with pytest.raises(LibraryError, match="manual-assistant list"):
        lib.pdf_path("nope")
    path.unlink()
    with pytest.raises(LibraryError, match="Add the file again"):
        lib.pdf_path("widget")


# Long documents, background indexing that resumes, and the in-memory index.


def test_page_limit_setting(tmp_path):
    lib = Library(tmp_path, FakeClient())
    assert lib.settings().max_pages == 0  # no limit
    assert lib.set_settings(max_pages=300).max_pages == 300
    for bad in (-1, "300", True, 2.5, 1_000_001, 10**18):
        with pytest.raises(LibraryError, match="manual-assistant settings --max-pages 0"):
            lib.set_settings(max_pages=bad)
    assert lib.settings().max_pages == 300
    assert lib.set_settings(max_pages=1_000_000).max_pages == 1_000_000


def test_reads_1800_pages_and_a_new_page_limit_applies_to_stored_documents(tmp_path):
    lib = open_library(tmp_path)
    lib.add(book(1800, {1500: "zirconium bolts hold the lid on this page"}), "big.pdf")
    assert lib.process() == ""
    [doc] = lib.documents()
    assert (doc.status, doc.pages, doc.warnings, doc.embedded) == ("ready", 1800, [], True)
    [(chunks,)] = lib.db.execute("SELECT chunks FROM docs").fetchall()
    assert max(c["page_end"] for c in json.loads(chunks)) == 1800
    [hit] = lib.search("zirconium", k=1).chunks
    assert hit.page_start <= 1500 <= hit.page_end and "zirconium" in hit.text

    lib.set_settings(max_pages=300)
    assert lib.documents()[0].status == "ready"  # re-read by process(), not by the setting
    lib.process()
    [doc] = lib.documents()
    assert (doc.status, doc.pages, doc.embedded) == ("ready", 300, True)
    assert doc.warnings == ["big has 1800 pages; only the first 300 were indexed."]
    assert all("zirconium" not in c.text for c in lib.search("zirconium").chunks)

    lib.set_settings(max_pages=0)
    lib.process()
    [doc] = lib.documents()
    assert (doc.status, doc.pages, doc.warnings) == ("ready", 1800, [])


def test_a_format_1_folder_with_whole_document_vectors_is_migrated(tmp_path):
    db = sqlite3.connect(tmp_path / "library.sqlite")
    migrate(db, library.MIGRATIONS[:1])
    db.executemany(
        "INSERT INTO settings VALUES (?, ?)",
        [("chat_model", "fake-chat"), ("embed_model", "fake-embed")],
    )
    db.commit()
    db.close()
    cache = Cache(tmp_path / "library.sqlite")
    (tmp_path / "pdfs").mkdir()
    for name, pdf in (("widget", VOLTS), ("capped", book(5))):
        doc = cache.load(pdf, name)
        cache.vectors(doc, "fake-embed", FakeClient())
        cache.db.execute(
            "INSERT INTO documents VALUES (?, ?, 'ready', '', '2026-12-01T00:00:00+00:00')",
            (name, doc.sha256),
        )
        (tmp_path / "pdfs" / f"{doc.sha256}.pdf").write_bytes(pdf)
    # As if read under the old 300-page cap.
    cache.db.execute("UPDATE docs SET pages = 300 WHERE name = 'capped'")
    cache.db.commit()
    cache.db.close()

    fake = FakeClient()
    lib = Library(tmp_path, fake)
    assert lib.db.execute("PRAGMA user_version").fetchone() == (len(library.MIGRATIONS),)
    assert (count(lib, "vectors"), count(lib, "chunk_vectors")) == (0, 2)
    assert [(d.name, d.status, d.embedded) for d in lib.documents()] == [
        ("capped", "ready", True),
        ("widget", "ready", True),
    ]
    assert lib.search("volts").mode == "hybrid" and fake.embed_calls == [["volts"]]

    lib.process()  # reads the capped document again, in full, and embeds only that one
    assert [(d.name, d.status, d.pages, d.embedded) for d in lib.documents()] == [
        ("capped", "ready", 5, True),
        ("widget", "ready", 1, True),
    ]
    assert not any("volts" in text for call in fake.embed_calls[1:] for text in call)


def test_a_new_document_joins_search_when_its_indexing_finishes(tmp_path):
    lib = open_library(tmp_path)
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    assert lib.add(AMPS, "gadget.pdf").status == "embedding"
    result = lib.search("amps volts")
    assert result.mode == "hybrid" and [c.doc for c in result.chunks] == ["widget"]
    assert lib.process() == ""
    assert "gadget" in [c.doc for c in lib.search("amps").chunks]

    only_pending = open_library(tmp_path / "b")
    only_pending.add(VOLTS, "widget.pdf")
    answer = only_pending.ask("How many volts?")
    assert "still being indexed" in answer.message and "manual-assistant list" in answer.message
    assert answer.id == 0


def test_the_old_revision_stays_searchable_while_its_replacement_is_read(tmp_path, monkeypatch):
    lib = open_library(tmp_path)
    old = lib.add(VOLTS, "widget.pdf")
    lib.process()
    other = open_library(tmp_path)
    seen = []
    real_read = library.read_pdf

    def read_while_searching(*args):
        seen.extend(c.text for c in other.search("volts").chunks)
        return real_read(*args)

    monkeypatch.setattr(library, "read_pdf", read_while_searching)
    new = lib.add(make_pdf([["1 Ratings", "The widget now takes 24 volts."]]), "widget.pdf")
    assert len(seen) == 1 and "12 volts" in seen[0]
    assert new.status == "embedding" and pdfs(tmp_path) == [f"{new.sha256}.pdf"]
    assert count(lib, "docs") == 1 and count(lib, "chunk_vectors") == 0
    assert other.search("volts").chunks == []  # the new revision joins when it is embedded
    lib.process()
    [hit] = other.search("volts").chunks
    assert hit.id == "widget:0" and "24 volts" in hit.text and old.sha256 != new.sha256


def test_stopped_indexing_resumes_without_embedding_a_batch_twice(tmp_path):
    first = FakeClient()
    lib = open_library(tmp_path, first)
    assert lib.add(SECTIONS, "sections.pdf").chunks == 100
    progress = []
    stop = lambda: len(first.embed_calls) >= 3  # noqa: E731
    assert lib.process(lambda *a: progress.append(a), stop) == ""
    assert progress[-1] == ("sections", "embedding", 48, 100)
    assert lib.documents()[0].status == "embedding" and count(lib, "chunk_vectors") == 3
    assert lib.search("topic").chunks == []
    lib.close()

    again = FakeClient()
    lib = Library(tmp_path, again)
    assert lib.process() == ""
    assert len(again.embed_calls) == 4
    embedded = Counter(text for c in (first, again) for call in c.embed_calls for text in call)
    assert len(embedded) == 100 and set(embedded.values()) == {1}
    [doc] = lib.documents()
    assert (doc.status, doc.embedded) == ("ready", True)
    assert lib.search("topic").mode == "hybrid"


def test_indexing_killed_mid_batch_resumes_at_that_batch(tmp_path):
    class Killed(FakeClient):
        def embed(self, model, texts):
            if len(self.embed_calls) == 3:
                raise KeyboardInterrupt  # not an Exception: the process dies here
            return super().embed(model, texts)

    lib = open_library(tmp_path, Killed())
    lib.add(SECTIONS, "sections.pdf")
    with pytest.raises(KeyboardInterrupt):
        lib.process()
    lib.close()
    again = FakeClient()
    lib = Library(tmp_path, again)
    assert lib.process() == "" and len(again.embed_calls) == 4
    assert lib.documents()[0].status == "ready"


def aligned(lib: Library) -> bool:
    """Whether the matrix hybrid search uses has each chunk's own vector."""
    found, mode, _note = lib._index("topic", "fake-embed")
    texts = [f"{c.path}\n{c.text}" for c in found.chunks]
    expected = np.array([_unit(v) for v in FakeClient().embed("m", texts)], dtype=np.float32)
    return mode == "hybrid" and np.array_equal(found.vectors, expected)


def test_vectors_stay_on_their_chunks_when_another_library_reads_the_file_again(tmp_path):
    # Two processes on one folder: B finishes reading the file while A embeds it, which
    # deletes A's first batches. Resuming after that gap put vectors on the wrong chunks.
    a = open_library(tmp_path)
    b = Library(tmp_path, FakeClient())
    sha = a.add(SECTIONS, "sections.pdf").sha256
    batches = []

    def progress(*_args):
        batches.append(_args)
        if len(batches) == 2:
            with b.db:
                b._save(read_pdf(b._pdf(sha), "sections"), sha)

    assert a.process(progress) == "" and b.process() == ""
    starts = [s for (s,) in a.db.execute("SELECT start FROM chunk_vectors ORDER BY start")]
    assert starts == list(range(0, 100, 16))
    assert aligned(a)


def test_an_upgrade_drops_vectors_saved_out_of_order_and_embeds_them_again(tmp_path):
    lib = open_library(tmp_path)
    lib.add(SECTIONS, "sections.pdf")
    lib.process()
    good = count(lib, "chunk_vectors")
    with lib.db:  # what 0.5.0 could leave: batches from 32, one of them overlapping
        lib.db.execute("DELETE FROM chunk_vectors WHERE start < 32")
        lib.db.execute(
            "INSERT INTO chunk_vectors SELECT sha, version, model, 68, count, dim, data "
            "FROM chunk_vectors WHERE start = 64"
        )
        # Back to before that step; the steps after it run again too.
        lib.db.execute("DROP TABLE ocr_pages")
        step = library.MIGRATIONS.index(library._drop_misplaced_vectors)
        lib.db.execute(f"PRAGMA user_version = {step}")
    lib.close()

    lib = Library(tmp_path, FakeClient())
    assert count(lib, "chunk_vectors") == 0
    assert lib.search("topic").mode == "keyword"  # until they are embedded again
    assert lib.process() == "" and count(lib, "chunk_vectors") == good
    assert aligned(lib)


def test_model_change_mid_embedding_stops_and_switching_back_resumes(tmp_path):
    client = FakeClient()
    lib = open_library(tmp_path, client, embed_model="first-embed")
    lib.add(SECTIONS, "sections.pdf")
    real_embed = client.embed

    def embed_then_switch(model, texts):
        if len(client.embed_calls) == 1:
            lib.set_settings(embed_model="second-embed")
        return real_embed(model, texts)

    client.embed = embed_then_switch
    assert lib.process() == ""
    assert len(client.embed_calls) == 2 and lib.documents()[0].status == "embedding"
    client.embed = real_embed
    lib.process()
    assert len(client.embed_calls) == 9 and lib.documents()[0].status == "ready"
    lib.set_settings(embed_model="first-embed")
    assert lib.search("topic").mode == "keyword"  # 2 of 7 batches so far
    lib.process()
    assert len(client.embed_calls) == 14  # the 5 batches first-embed still lacked
    models = lib.db.execute("SELECT model, COUNT(*) FROM chunk_vectors GROUP BY model").fetchall()
    assert models == [("first-embed|", 7), ("second-embed|", 7)]
    assert lib.search("topic").mode == "hybrid"


@pytest.mark.parametrize("error", [RuntimeError("the reply was not JSON"), None])
def test_any_error_while_embedding_finishes_documents_keyword_only(tmp_path, error):
    class Broken(FakeClient):
        def embed(self, model, texts):
            if error:
                raise error
            return super().embed(model, texts)[:-1]  # one vector fewer than texts

    lib = open_library(tmp_path, Broken())
    lib.add(VOLTS, "widget.pdf")
    reason = lib.process()
    assert "could not be built" in reason and "manual-assistant models --test" in reason
    [doc] = lib.documents()
    assert (doc.status, doc.embedded) == ("ready", False)
    result = lib.search("volts")
    assert result.chunks and result.mode == "keyword" and "1 of 1 documents" in result.note


def test_index_is_kept_in_memory_and_follows_another_library(tmp_path, monkeypatch):
    built = []

    class Counted(library.Index):
        def __init__(self, *args, **kwargs):
            built.append(1)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(library, "Index", Counted)
    lib = open_library(tmp_path, FakeClient([reply(["widget:0"])]))
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    assert lib.search("volts").mode == "hybrid"
    before = len(built)
    lib.search("volts")
    lib.ask("How many volts?")
    assert len(built) == before  # nothing changed, so nothing is built

    other = open_library(tmp_path)
    other.add(AMPS, "gadget.pdf")
    assert [c.doc for c in lib.search("amps").chunks] == ["widget"]  # gadget is being indexed
    other.process()
    assert [c.doc for c in lib.search("amps").chunks] == ["gadget", "widget"]
    other.remove("gadget")
    assert [c.doc for c in lib.search("amps").chunks] == ["widget"]
    other.set_settings(embed_model="other-embed")
    result = lib.search("volts")
    assert result.mode == "keyword" and "no vectors for other-embed" in result.note
    other.process()
    assert lib.search("volts").mode == "hybrid"
    monkeypatch.setattr("manual_assistant.index.CHUNKER_VERSION", 99)
    assert lib.search("volts").chunks == []  # waiting to be read again


def test_vectors_of_another_size_fall_back_to_keyword(tmp_path):
    lib = open_library(tmp_path)
    lib.add(VOLTS, "widget.pdf")
    gadget = lib.add(AMPS, "gadget.pdf")
    lib.process()
    assert lib.search("volts").mode == "hybrid"

    class Narrow(FakeClient):
        def embed(self, model, texts):
            return [v[:32] for v in super().embed(model, texts)]

    lib.client = Narrow()  # the model was pulled again with another vector size
    result = lib.search("volts")
    assert result.chunks and result.mode == "keyword"
    assert "manual-assistant settings --embed-model" in result.note

    lib.client = FakeClient()
    with lib.db:
        lib.db.execute(
            "UPDATE chunk_vectors SET dim = 32, data = substr(data, 1, count * 128) WHERE sha = ?",
            (gadget.sha256,),
        )
    result = lib.search("volts")
    assert result.chunks and result.mode == "keyword"
    assert "manual-assistant settings --embed-model" in result.note


def test_add_from_a_path(tmp_path):
    source = tmp_path / "in" / "widget.pdf"
    source.parent.mkdir()
    source.write_bytes(VOLTS)
    lib = open_library(tmp_path / "lib")
    doc = lib.add(source, "widget.pdf")
    assert doc.sha256 == hashlib.sha256(VOLTS).hexdigest() and doc.chunks == 1
    assert pdfs(tmp_path / "lib") == [f"{doc.sha256}.pdf"]
    with pytest.raises(FileNotFoundError):
        lib.add(tmp_path / "in" / "missing.pdf", "missing.pdf")
    assert pdfs(tmp_path / "lib") == [f"{doc.sha256}.pdf"]  # no temporary file left
    assert [d.name for d in lib.documents()] == ["widget"]


@pytest.mark.parametrize("dim", [64, 32])
def test_vectors_rebuilt_between_two_searches_are_used(tmp_path, dim):
    class Other(FakeClient):
        def embed(self, model, texts):
            return [list(reversed(v))[:dim] for v in super().embed(model, texts)]

    a = open_library(tmp_path)
    a.add(VOLTS, "widget.pdf")
    a.process()
    assert a.search("volts").mode == "hybrid"

    b = open_library(tmp_path, Other())
    b.remove("widget")
    b.add(VOLTS, "widget.pdf")  # the same name, file and pages: only the vectors differ
    b.process()
    a.client = Other()
    result = a.search("volts")
    assert result.mode == "hybrid" and result.note == ""
    (data,) = b.db.execute("SELECT data FROM chunk_vectors").fetchone()
    assert a._matrix.tobytes() == data


def test_search_and_ask_name_the_documents_still_being_indexed(tmp_path):
    lib = open_library(tmp_path, FakeClient([reply(["widget:0"])]))
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    lib.add(AMPS, "gadget.pdf")
    note = "Not searched yet, still being indexed: gadget."
    assert lib.search("volts").note == note
    assert lib.ask("How many volts?").note == note
    lib.set_settings(embed_model="other-embed")
    result = lib.search("volts")
    keyword = "1 of 1 documents have no vectors for other-embed yet, so search is by keyword only."
    assert result.note == f"{keyword} {note}"
    lib.process()
    assert lib.search("volts").note == ""
