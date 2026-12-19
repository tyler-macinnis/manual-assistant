"""Upgrading a data folder: the format 1 fixture, the backup taken before a migration, and the
message for a folder that cannot be written."""

import os
import shutil
import sqlite3
import stat
import sys
from pathlib import Path

import pytest

from manual_assistant import library
from manual_assistant.__main__ import main
from manual_assistant.library import Library, LibraryError

from .fakes import FakeClient

FIXTURE = Path(__file__).parent / "format1_folder"  # see its README.md; never open it in place
UNWRITABLE = "cannot be written, so the library cannot open"


@pytest.fixture
def folder(tmp_path):
    copy = tmp_path / "format1"
    shutil.copytree(FIXTURE, copy, ignore=shutil.ignore_patterns("README.md"))
    return copy


def query(path: Path, sql: str) -> list[tuple]:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return db.execute(sql).fetchall()
    finally:
        db.close()


def tables(path: Path) -> set[str]:
    return {name for (name,) in query(path, "SELECT name FROM sqlite_master WHERE type='table'")}


def backups(folder: Path) -> list[str]:
    return sorted(p.name for p in (folder / "backups").glob("*"))


def test_the_fixture_is_a_format_1_folder():
    assert query(FIXTURE / "library.sqlite", "PRAGMA user_version") == [(1,)]
    assert "chunk_vectors" not in tables(FIXTURE / "library.sqlite")
    assert not [p for p in FIXTURE.iterdir() if p.name.endswith(("-wal", "-shm", "-journal"))]


def test_a_format_1_folder_opens_with_its_documents(folder):
    lib = Library(folder, FakeClient())
    try:
        # The migration carried the format 1 vectors over before anything was read again.
        assert lib.db.execute("SELECT count(*) FROM chunk_vectors").fetchone()[0] >= 1
        assert [d.name for d in lib.documents()] == ["tiny"]
        assert lib.process() == ""
        [doc] = lib.documents()
        assert (doc.status, doc.pages) == ("ready", 2)
        assert "HSI oscillator" in lib.search("HSI").chunks[0].text
        [asked] = lib.history()
        assert asked.answer == "The HSI oscillator runs at 16 MHz."
        assert [c.id for c in asked.citations] == ["tiny:0"]
        settings = lib.settings()
        assert (settings.chat_model, settings.embed_model) == ("fake-chat", "fake-embed")
        assert lib.pdf_path("tiny").read_bytes()[:5] == b"%PDF-"
    finally:
        lib.close()

    [name] = backups(folder)
    assert name.startswith("library-") and name.endswith("-v1.sqlite")
    saved = folder / "backups" / name
    assert query(saved, "PRAGMA user_version") == [(1,)]
    assert query(saved, "SELECT name, status FROM documents") == [("tiny", "ready")]

    Library(folder, FakeClient()).close()  # nothing left to migrate, so no new backup
    assert backups(folder) == [name]


def test_a_new_folder_gets_no_backup(tmp_path):
    Library(tmp_path, FakeClient()).close()
    assert not (tmp_path / "backups").exists()


def test_only_the_newest_three_backups_are_kept(folder):
    old = folder / "backups"
    old.mkdir()
    for day in range(1, 5):
        (old / f"library-2026010{day}T000000Z-v1.sqlite").write_bytes(b"old")
    (old / "my-copy.sqlite").write_bytes(b"mine")

    Library(folder, FakeClient()).close()
    kept = backups(folder)
    assert len(kept) == 4 and "my-copy.sqlite" in kept
    assert kept[:2] == ["library-20260103T000000Z-v1.sqlite", "library-20260104T000000Z-v1.sqlite"]
    assert kept[2].endswith("-v1.sqlite") and kept[2] > kept[1]


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (sqlite3.OperationalError("database or disk is full"), "Could not back up"),
        (PermissionError("access denied"), UNWRITABLE),
    ],
)
def test_a_failed_backup_changes_nothing(folder, monkeypatch, error, message):
    connect = sqlite3.connect

    def failing(path, *args, **kwargs):
        if Path(path).parent.name == "backups":
            Path(path).write_bytes(b"partial")
            raise error
        return connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", failing)
    with pytest.raises(LibraryError, match=message):
        Library(folder, FakeClient())
    monkeypatch.undo()
    assert query(folder / "library.sqlite", "PRAGMA user_version") == [(1,)]
    assert backups(folder) == []


def unwritable(out: str, folder: Path) -> bool:
    return UNWRITABLE in out and str(folder) in out and "MANUAL_ASSISTANT_DATA" in out


def test_a_read_only_library_gives_a_clear_message(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("uvicorn.Server.run", lambda *a, **k: pytest.fail("serve started"))
    folder = tmp_path / "ro"
    Library(folder, FakeClient()).close()
    db = folder / "library.sqlite"
    os.chmod(db, stat.S_IREAD)
    try:
        if os.access(db, os.W_OK):
            pytest.skip("this user can write a read-only file (root)")
        for command in (["list"], ["serve", "--no-browser"]):
            assert main(["--data", str(folder), *command], FakeClient()) == 1
            out = capsys.readouterr()
            assert unwritable(out.err, folder) and "Traceback" not in out.err + out.out
    finally:
        os.chmod(db, stat.S_IREAD | stat.S_IWRITE)


def test_a_folder_that_refuses_new_files_gives_a_clear_message(tmp_path, capsys, monkeypatch):
    # The file stays writable but the folder does not: SQLite would fail only at the first
    # write, mid-command, so the library must find out when it opens.
    monkeypatch.setattr("uvicorn.Server.run", lambda *a, **k: pytest.fail("serve started"))
    folder = tmp_path / "ro"
    Library(folder, FakeClient()).close()
    real = library.tempfile.TemporaryFile

    def refuse(*args, dir=None, **kwargs):
        if dir is not None and Path(dir) == folder:
            raise PermissionError("access denied")
        return real(*args, dir=dir, **kwargs)

    monkeypatch.setattr(library.tempfile, "TemporaryFile", refuse)
    for command in (["settings", "--max-pages", "5"], ["serve", "--no-browser"]):
        assert main(["--data", str(folder), *command], FakeClient()) == 1
        out = capsys.readouterr()
        assert unwritable(out.err, folder) and "Traceback" not in out.err + out.out


@pytest.mark.skipif(sys.platform == "win32", reason="a folder's write bit is POSIX")
def test_a_read_only_folder_on_posix_gives_a_clear_message(tmp_path, capsys):
    folder = tmp_path / "ro"
    Library(folder, FakeClient()).close()
    os.chmod(folder, 0o555)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("this user can write a read-only folder (root)")
        assert main(["--data", str(folder), "settings", "--max-pages", "5"], FakeClient()) == 1
        assert unwritable(capsys.readouterr().err, folder)
    finally:
        os.chmod(folder, 0o755)


def test_a_folder_that_cannot_be_made_gives_a_clear_message(tmp_path, capsys, monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(Path, "mkdir", refuse)
    folder = tmp_path / "nowhere"
    assert main(["--data", str(folder), "list"], FakeClient()) == 1
    assert unwritable(capsys.readouterr().err, folder)


def test_migrate_without_a_backup_folder_takes_no_backup(tmp_path):
    db = sqlite3.connect(tmp_path / "m.sqlite")
    library.migrate(db, library.MIGRATIONS[:1])
    assert library.migrate(db) == len(library.MIGRATIONS)
    db.close()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["m.sqlite"]
