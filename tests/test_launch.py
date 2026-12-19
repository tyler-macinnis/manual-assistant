"""The exe's launcher: a failed double-click keeps its window open; a command line never waits."""

import builtins
import runpy
import sys
from pathlib import Path

import pytest

import manual_assistant.__main__ as cli

LAUNCH = Path(__file__).resolve().parent.parent / "packaging" / "launch.py"


def _launch(monkeypatch, argv: list[str], main) -> tuple[int, list[str], list[list[str]]]:
    """Run launch.py as the frozen exe would; returns the exit code, the prompts and main's argv."""
    calls: list[list[str]] = []
    prompts: list[str] = []

    def fake_main(args):
        calls.append(args)
        return main()

    monkeypatch.setattr(cli, "main", fake_main)
    monkeypatch.setattr(builtins, "input", lambda prompt="": prompts.append(prompt) or "")
    monkeypatch.setattr(sys, "argv", ["manual-assistant.exe", *argv])
    with pytest.raises(SystemExit) as exit_:
        runpy.run_path(str(LAUNCH), run_name="__main__")
    return exit_.value.code, prompts, calls


def test_double_click_serves_and_waits_after_a_failure(monkeypatch):
    code, prompts, calls = _launch(monkeypatch, [], lambda: 1)
    assert (code, calls) == (1, [["serve"]])
    assert prompts == ["Press Enter to close this window."]


def test_double_click_that_ends_well_does_not_wait(monkeypatch):
    code, prompts, _ = _launch(monkeypatch, [], lambda: 0)
    assert (code, prompts) == (0, [])


def test_double_click_stopped_by_ctrl_c_does_not_wait(monkeypatch):
    # Windows sends Ctrl+C to close the app when the installer updates it.
    code, prompts, _ = _launch(monkeypatch, [], lambda: 130)
    assert (code, prompts) == (130, [])


def test_command_line_never_waits(monkeypatch):
    code, prompts, calls = _launch(monkeypatch, ["list"], lambda: 1)
    assert (code, prompts, calls) == (1, [], [["list"]])


def test_command_line_exception_is_not_swallowed(monkeypatch):
    def boom():
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        _launch(monkeypatch, ["list"], boom)


def test_double_click_exception_is_printed_plain_and_waits(monkeypatch, capsys):
    def boom():
        raise RuntimeError("boom \x1b[31mred")  # text from a PDF could carry a terminal escape

    code, prompts, _ = _launch(monkeypatch, [], boom)
    err = capsys.readouterr().err
    assert code == 1 and prompts == ["Press Enter to close this window."]
    assert "RuntimeError: boom" in err and "\x1b" not in err  # it went through say()
