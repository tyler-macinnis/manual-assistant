import urllib.request

import pytest


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """Keep every test away from the user's data folder, from any model server and GitHub."""
    monkeypatch.setenv("MANUAL_ASSISTANT_DATA", str(tmp_path / "data"))

    def refuse(*args, **kwargs):
        pytest.fail("tests must not call a model server or GitHub; use tests/fakes.py")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr("manual_assistant.client._open", refuse)
    monkeypatch.setattr("manual_assistant.updates._open", refuse)
    # serve() starts the update check on a thread, which could outlive the test and its patches.
    monkeypatch.setattr(
        "manual_assistant.web.update_page.Updater.check_in_background", lambda self: None
    )
