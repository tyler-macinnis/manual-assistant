"""The library service, with a fake model client and a temporary data folder."""

import json
import os
import sqlite3
from pathlib import Path

import pytest

from manual_assistant import library
from manual_assistant.answer import NOT_FOUND, excerpt
from manual_assistant.client import DEFAULT_CHAT_MODEL, DEFAULT_EMBED_MODEL, OllamaClient
from manual_assistant.ingest import read_pdf
from manual_assistant.library import (
    Library,
    LibraryError,
    Models,
    Settings,
    default_data_dir,
    migrate,
)

from .fakes import FakeClient
from .pdfgen import make_pdf

VOLTS = make_pdf(
    [["1 Ratings", "The widget runs at up to 12 volts.", "Caution: the case gets hot."]],
    outline=[("1 Ratings", 0)],
)
AMPS = make_pdf([["1 Current", "The gadget draws 3 amps at most."]], outline=[("1 Current", 0)])
SCAN = make_pdf([[]])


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
    assert lib.add(VOLTS, "widget.pdf").status == "ready"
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
    assert new.status == "ready" and new.sha256 != old.sha256
    assert [d.sha256 for d in lib.documents()] == [new.sha256]
    assert pdfs(tmp_path) == [f"{new.sha256}.pdf"]
    assert count(lib, "vectors") == 0
    hits = lib.search("12 volts").chunks
    assert [c.id for c in hits] == ["widget:0"] and "24 volts" in hits[0].text


def test_same_file_twice_changes_nothing(tmp_path, monkeypatch):
    fake = FakeClient()
    lib = open_library(tmp_path, fake)
    first = lib.add(VOLTS, "widget.pdf")
    lib.process()
    embeds = len(fake.embed_calls)
    monkeypatch.setattr("manual_assistant.index.read_pdf", lambda *a: pytest.fail("read again"))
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
    assert count(lib, "vectors") == 1
    assert lib.remove("widget") and not lib.remove("widget")
    assert [count(lib, t) for t in ("docs", "vectors", "documents", "history")] == [0, 0, 0, 1]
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
    with pytest.raises(LibraryError, match="newer manual-assistant"):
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


def test_reindex_rebuilds_from_stored_pdf(tmp_path, monkeypatch):
    lib = open_library(tmp_path)
    doc = lib.add(VOLTS, "widget.pdf")
    lib.process()
    reads = []
    monkeypatch.setattr(
        "manual_assistant.index.read_pdf", lambda *a: reads.append(a[1]) or read_pdf(*a)
    )
    lib.reindex("widget")
    assert [d.status for d in lib.documents()] == ["queued"]
    lib.process()
    assert reads == ["widget"] and [d.status for d in lib.documents()] == ["ready"]
    assert lib.search("volts").chunks

    with pytest.raises(LibraryError, match="manual-assistant list"):
        lib.reindex("nothing")
    (tmp_path / "pdfs" / f"{doc.sha256}.pdf").unlink()
    with pytest.raises(LibraryError, match="manual-assistant add"):
        lib.reindex("widget")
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
        }
    )
    lib = Library(tmp_path, fake)
    assert lib.models() == Models(
        ["chatty", "unknown", "my-embed-chat"], ["embedder", "unknown"], ""
    )
    fake.down = True
    models = lib.models()
    assert models.chat == models.embed == [] and "could not reach Ollama" in models.error


def test_test_action(tmp_path):
    fake = FakeClient(["OK"])
    lib = open_library(tmp_path, fake)
    chat = lib.test_model("chat")
    assert chat.ok and chat.seconds >= 0 and chat.error == ""
    assert lib.test_model("embed", "other-embed").ok and fake.embed_calls[-1] == ["test"]
    fake.down = True
    down = lib.test_model("embed")
    assert not down.ok and "could not reach Ollama" in down.error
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

    lib.add(AMPS, "gadget.pdf")
    result = lib.search("volts")
    assert result.mode == "keyword" and "1 of 2 documents" in result.note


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


def test_ollama_down_returns_passages(tmp_path):
    fake = FakeClient()
    lib = open_library(tmp_path, fake)
    lib.add(VOLTS, "widget.pdf")
    lib.process()
    fake.down = True
    answer = lib.ask("How many volts?")
    assert answer.answer == "" and answer.retrieved and answer.mode == "keyword"
    assert "could not reach Ollama" in answer.message
    assert answer.message.endswith("Check Ollama, then ask again (manual-assistant models --test).")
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
    settings = lib.set_settings(
        chat_model="fake-chat", ollama_url="http://box:11434", context_tokens=4096
    )
    assert settings == Settings("fake-chat", "", "http://box:11434", 4096)
    for bad in ({"ollama_url": "file:///x"}, {"context_tokens": 0}):
        with pytest.raises(LibraryError, match="manual-assistant settings"):
            lib.set_settings(chat_model="other", **bad)
    lib.close()
    assert Library(tmp_path, FakeClient()).settings() == settings

    # Without an injected client, each call uses the stored address and context size.
    plain = Library(tmp_path)
    plain.set_settings(embed_model="")
    client = plain._client()
    assert isinstance(client, OllamaClient)
    assert (client.base_url, client.context_tokens) == ("http://box:11434", 4096)


def test_adding_again_restores_a_lost_stored_copy(tmp_path):
    lib = open_library(tmp_path)
    doc = lib.add(VOLTS, "widget.pdf")
    (tmp_path / "pdfs" / f"{doc.sha256}.pdf").unlink()
    with pytest.raises(LibraryError, match="Add the file again"):
        lib.reindex("widget")
    assert lib.add(VOLTS, "widget.pdf").status == "ready"
    lib.reindex("widget")  # the stored copy is back
    assert pdfs(tmp_path) == [f"{doc.sha256}.pdf"]


def test_orphan_sweep_spares_an_add_still_reading_in_another_process(tmp_path, monkeypatch):
    lib = open_library(tmp_path)
    lib.add(VOLTS, "widget.pdf")
    other = open_library(tmp_path)
    real_load = lib.cache.load

    def load_while_other_processes(data, name, progress=None):
        other.process()  # the new PDF is on disk, but no row names it yet
        return real_load(data, name, progress)

    monkeypatch.setattr(lib.cache, "load", load_while_other_processes)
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
