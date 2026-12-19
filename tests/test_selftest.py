"""The packaged self-test, run from the command line as the exe's build runs it."""

import pytest

from manual_assistant import __version__
from manual_assistant.__main__ import main


def test_selftest_passes_without_touching_a_data_folder(tmp_path, capsys):
    # conftest points MANUAL_ASSISTANT_DATA at tmp_path / "data"; --data names another.
    assert main(["--data", str(tmp_path / "given"), "selftest"]) == 0
    assert f"Self-test passed: manual-assistant {__version__}, " in capsys.readouterr().out
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "given").exists()


def test_version(capsys):
    with pytest.raises(SystemExit) as exit_:
        main(["--version"])
    assert exit_.value.code == 0
    assert capsys.readouterr().out.strip() == f"manual-assistant {__version__}"
