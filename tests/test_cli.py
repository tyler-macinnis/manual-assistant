"""The command line, through main(), with a fake model client and a temporary data folder."""

import json
import sqlite3
import subprocess
import sys

import pytest

from manual_assistant import __version__
from manual_assistant.__main__ import main
from manual_assistant.library import Library
from manual_assistant.pdfgen import make_pdf

from .fakes import FakeClient

VOLTS = make_pdf([["1 Ratings", "The widget runs at up to 12 volts."]], outline=[("1 Ratings", 0)])
CITATION = "[widget_manual p. 1 · Ratings]"


def reply(answer: str = "12 volts.") -> str:
    return json.dumps({"answer": answer, "chunk_ids": ["widget_manual:0"]})


@pytest.fixture
def pdf(tmp_path):
    path = tmp_path / "widget manual.pdf"
    path.write_bytes(VOLTS)
    return path


def run(capsys, *argv: str, client: FakeClient | None = None) -> tuple[int, str]:
    code = main(list(argv), client or FakeClient())
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def test_cli_add_list_ask_from_another_directory(tmp_path, pdf, capsys, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for data in (["--data", str(tmp_path / "lib")], []):
        folder = tmp_path / "lib" if data else tmp_path / "data"  # conftest's variable
        client = FakeClient([reply()])
        monkeypatch.chdir(tmp_path)
        code, out = run(capsys, *data, "add", str(pdf), client=client)
        assert code == 0 and "widget_manual: added" in out and "1 pages, 1 chunks" in out
        assert run(capsys, *data, "settings", "--chat-model", "fake-chat", client=client)[0] == 0

        monkeypatch.chdir(elsewhere)
        code, out = run(capsys, *data, "list", client=client)
        assert code == 0 and "widget_manual" in out and "ready" in out and str(folder) in out
        code, out = run(capsys, *data, "ask", "How many volts?", client=client)
        assert code == 0 and "12 volts." in out and CITATION in out

        assert run(capsys, *data, "remove", "widget_manual", client=client)[0] == 0
        assert "widget_manual" not in run(capsys, *data, "list", client=client)[1]
        assert list((folder / "pdfs").iterdir()) == []


def test_cli_add_reports_unchanged_replaced_and_refused(tmp_path, pdf, capsys):
    assert run(capsys, "add", str(pdf))[0] == 0
    assert "widget_manual: unchanged" in run(capsys, "add", str(pdf))[1]
    pdf.write_bytes(make_pdf([["1 Ratings", "The widget now takes 24 volts."]]))
    assert "widget_manual: replaced" in run(capsys, "add", str(pdf))[1]
    scan = tmp_path / "scan.pdf"
    scan.write_bytes(make_pdf([[]]))
    code, out = run(capsys, "add", str(scan), str(pdf))
    assert code == 0 and "scan: refused:" in out and "no text layer" in out


def test_cli_and_service_share_history(tmp_path, pdf, capsys):
    client = FakeClient([reply()])
    main(["add", str(pdf)], client)
    main(["settings", "--chat-model", "fake-chat"], client)
    assert main(["ask", "How many volts?"], client) == 0
    lib = Library(tmp_path / "data", client)
    assert [a.question for a in lib.history()] == ["How many volts?"]
    lib.close()


def test_cli_data_beats_the_environment_variable(tmp_path, pdf, capsys):
    assert main(["--data", str(tmp_path / "chosen"), "add", str(pdf)], FakeClient()) == 0
    assert (tmp_path / "chosen" / "library.sqlite").exists()
    assert not (tmp_path / "data").exists()


def test_cli_ask_without_chat_model_exits_zero(pdf, capsys):
    client = FakeClient()
    run(capsys, "add", str(pdf), client=client)
    code, out = run(capsys, "ask", "How many volts?", client=client)
    assert code == 0 and "No chat model is chosen" in out and "settings --chat-model" in out
    assert CITATION in out and "12 volts" in out and client.chat_calls == []

    run(capsys, "settings", "--chat-model", "fake-chat", client=client)
    client.down = True
    code, out = run(capsys, "ask", "How many volts?", client=client)
    assert code == 0 and "llama.cpp" in out and CITATION in out


def test_cli_models_and_settings(capsys):
    client = FakeClient()
    code, out = run(capsys, "settings", "--chat-model", "fake-chat", client=client)
    assert code == 0 and "fake-chat" in out
    assert "Chat model: fake-chat" in run(capsys, "settings", client=client)[1]
    run(capsys, "settings", "--chat-model", "none", client=client)
    assert "Chat model: (none)" in run(capsys, "settings", client=client)[1]

    run(capsys, "settings", "--chat-model", "fake-chat", "--embed-model", "fake-embed")
    code, out = run(capsys, "models", client=client)
    assert code == 0 and "fake-chat" in out and "fake-embed" in out
    client.replies.append("OK")
    code, out = run(capsys, "models", "--test", client=client)
    assert code == 0 and out.count(" s\n") == 2

    client.down = True
    code, out = run(capsys, "models", client=client)
    assert code == 1 and "is llama-server running?" in out
    code, out = run(capsys, "settings", "--server-url", "file:///x", client=client)
    assert code == 1 and "manual-assistant settings --server-url" in out
    out = run(capsys, "settings", client=client)[1]
    assert "llama.cpp: http://127.0.0.1:8080" in out
    assert "Context: set when llama-server starts (-c 8192 or more)" in out


def test_cli_search(pdf, capsys):
    run(capsys, "add", str(pdf))
    code, out = run(capsys, "search", "volts", "-k", "3")
    assert code == 0 and CITATION in out and "12 volts" in out
    assert "search is by keyword only" in out


def test_cli_output_strips_control_characters(tmp_path, capsys):
    hostile = tmp_path / "widget manual.pdf"
    hostile.write_bytes(
        make_pdf([["1 Ratings", "The widget runs at 12 volts.\x1b[2J\x9b"]], [("1 Ratings", 0)])
    )
    client = FakeClient([reply("12 volts.\x1b[2J\x9b\x7f")])
    run(capsys, "add", str(hostile), client=client)
    run(capsys, "settings", "--chat-model", "fake-chat", client=client)
    code, out = run(capsys, "ask", "How many volts?", client=client)
    assert code == 0 and "12 volts." in out and CITATION in out
    assert not {"\x1b", "\x9b", "\x7f"} & set(out)
    code, out = run(capsys, "search", "volts", client=client)
    assert code == 0 and "12 volts." in out and "\x1b" not in out and "\x9b" not in out


def test_cli_exit_codes(tmp_path, pdf, capsys):
    code, out = run(capsys, "ask", "How many volts?")
    assert code == 1 and "manual-assistant add FILE.pdf" in out
    assert run(capsys, "search", "volts")[0] == 1
    code, out = run(capsys, "remove", "nothing")
    assert code == 1 and "manual-assistant list" in out
    scan = tmp_path / "scan.pdf"
    scan.write_bytes(make_pdf([[]]))
    assert run(capsys, "add", str(scan), str(tmp_path / "missing.pdf"))[0] == 1


def test_cli_add_passes_a_path_and_reports_progress(tmp_path, pdf, capsys, monkeypatch):
    seen = []
    original = Library.add
    monkeypatch.setattr(
        Library,
        "add",
        lambda self, source, *rest: seen.append(source) or original(self, source, *rest),
    )
    run(capsys, "settings", "--embed-model", "fake-embed")
    assert main(["add", str(pdf)], FakeClient()) == 0
    err = capsys.readouterr().err
    assert seen == [pdf] and "widget_manual: reading 1/1" in err
    assert "widget_manual: embedding 1/1" in err

    code, out = run(capsys, "add", str(tmp_path))  # a folder cannot be read as a file
    assert code == 1 and "refused:" in out and "Check the path." in out


def test_cli_settings_max_pages(tmp_path, capsys):
    pages = [[f"Page {n} says the widget {word} at once."] for n, word in enumerate("abc", 1)]
    pdf = tmp_path / "three.pdf"
    pdf.write_bytes(make_pdf(pages))
    run(capsys, "add", str(pdf))
    assert "Page limit: none" in run(capsys, "settings")[1]

    code, out = run(capsys, "settings", "--max-pages", "2")
    assert code == 0 and "Page limit: 2 pages" in out
    assert "three  ready  2 pages" in run(capsys, "list")[1]  # read again under the limit

    code, out = run(capsys, "settings", "--max-pages", "0")
    assert code == 0 and "Page limit: none" in out
    assert "three  ready  3 pages" in run(capsys, "list")[1]

    code, out = run(capsys, "settings", "--max-pages", "-1")
    assert code == 1 and "manual-assistant settings --max-pages 0" in out


def test_cli_ask_and_search_do_not_index(tmp_path, pdf, capsys):
    client = FakeClient([reply()])
    lib = Library(tmp_path / "data", client)
    lib.set_settings(chat_model="fake-chat", embed_model="fake-embed")
    lib.add(pdf, pdf.name)  # read, but not embedded: not searchable yet
    lib.close()

    code, out = run(capsys, "search", "volts", client=client)
    assert "still being indexed" in out and "manual-assistant add" in out
    assert "Try other words" not in out
    code, out = run(capsys, "ask", "How many volts?", client=client)
    assert code == 1 and "still being indexed" in out and "manual-assistant add" in out
    assert client.embed_calls == [] and client.chat_calls == []
    assert "embedding" in run(capsys, "list", client=client)[1]

    assert "widget_manual: unchanged" in run(capsys, "add", str(pdf), client=client)[1]
    code, out = run(capsys, "ask", "How many volts?", client=client)
    assert code == 0 and "12 volts." in out and "still being indexed" not in out


@pytest.fixture
def server(monkeypatch):
    """serve() up to the point it would run: the uvicorn config and the browser it opens."""
    seen = {"opened": []}

    def run(self, sockets=None):
        seen["config"], seen["port"] = self.config, sockets[0].getsockname()[1]

    monkeypatch.setattr("uvicorn.Server.run", run)
    monkeypatch.setattr("webbrowser.open", seen["opened"].append)
    return seen


def test_cli_serve_prints_and_opens_its_address(server, capsys, tmp_path):
    code, out = run(capsys, "serve")
    url = f"http://127.0.0.1:{server['port']}"
    assert code == 0 and out == (
        f"Manual assistant {__version__}\n\n"
        f"  Open      {url}\n"
        f"  Library   {tmp_path / 'data'}\n"
        "  Stop      Ctrl+C, or close this window\n\n"
        "Stopped.\n"
    )
    assert server["opened"] == [url]
    config = server["config"]
    assert (config.host, config.port) == ("127.0.0.1", server["port"])
    assert not config.access_log and not config.proxy_headers and not config.server_header


def test_cli_serve_no_browser(server, capsys):
    assert run(capsys, "serve", "--no-browser")[0] == 0
    assert server["opened"] == []


def test_cli_serve_stops_on_ctrl_c_with_one_line(server, capsys, monkeypatch):
    def interrupted(self, sockets=None):
        raise KeyboardInterrupt  # what uvicorn does once Ctrl+C has shut it down

    monkeypatch.setattr("uvicorn.Server.run", interrupted)
    code, out = run(capsys, "serve", "--no-browser")
    assert code == 0 and out.endswith("\nStopped.\n")
    assert "Traceback" not in out


def test_cli_ctrl_c_stops_a_command_without_a_traceback(pdf, capsys, monkeypatch):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(Library, "add", interrupted)
    code, out = run(capsys, "add", str(pdf))
    assert code == 130 and out == "\nStopped.\n"


def test_cli_serve_refuses_a_newer_data_folder(tmp_path, server, capsys):
    folder = tmp_path / "newer"
    Library(folder).close()
    db = sqlite3.connect(folder / "library.sqlite")
    db.execute("PRAGMA user_version = 999")
    db.close()
    code, out = run(capsys, "--data", str(folder), "serve")
    assert code == 1 and "newer version of Manual assistant" in out
    assert "config" not in server and server["opened"] == []


def test_cli_loads_no_web_code_for_other_commands():
    code = "import sys, manual_assistant.__main__; print('fastapi' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_cli_add_with_no_files_reads_again_after_a_chunker_change(pdf, capsys, monkeypatch):
    run(capsys, "settings", "--embed-model", "fake-embed")
    run(capsys, "add", str(pdf))
    monkeypatch.setattr("manual_assistant.index.CHUNKER_VERSION", 99)
    for command in (("search", "volts"), ("ask", "How many volts?")):
        out = run(capsys, *command)[1]
        assert "Not searched yet, still being indexed: widget_manual." in out
        assert "manual-assistant add\n" in out and "FILE.pdf" not in out

    code, out = run(capsys, "add")
    assert code == 0 and "widget_manual: reading 1/1" in out
    out = run(capsys, "search", "volts")[1]
    assert (
        CITATION in out and "still being indexed" not in out and "manual-assistant add" not in out
    )


def test_cli_add_with_no_files_builds_the_vectors_that_failed(pdf, capsys):
    client = FakeClient()
    run(capsys, "settings", "--embed-model", "fake-embed", client=client)
    client.embed_fails = True
    assert "could not be built" in run(capsys, "add", str(pdf), client=client)[1]
    client.embed_fails = False
    out = run(capsys, "search", "volts", client=client)[1]
    assert "no vectors for fake-embed" in out and "manual-assistant add\n" in out

    assert run(capsys, "add", client=client)[0] == 0
    out = run(capsys, "search", "volts", client=client)[1]
    assert CITATION in out and "no vectors" not in out and "manual-assistant add" not in out
