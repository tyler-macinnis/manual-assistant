import urllib.request

import pytest


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """Keep every test away from the user's data folder and from any model server."""
    monkeypatch.setenv("MANUAL_ASSISTANT_DATA", str(tmp_path / "data"))

    def refuse(*args, **kwargs):
        pytest.fail("tests must not call a model server; use tests/fakes.py")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr("manual_assistant.client._open", refuse)
