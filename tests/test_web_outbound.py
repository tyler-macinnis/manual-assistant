"""The app sends nothing anywhere but the Ollama address and, for the update check, GitHub:
no telemetry, no CDN. The pages and what they do contact only Ollama; the update check is one
GET of the latest release, and the installer is downloaded only when Update is pressed."""

import time
import urllib.error
import urllib.request

from manual_assistant import updates
from manual_assistant.client import OLLAMA_URL
from manual_assistant.pdfgen import make_pdf
from manual_assistant.web import close, create_app

from .fakes import FakeClient
from .web import browser, make_app

VOLTS = make_pdf([["1 Ratings", "The widget runs at up to 12 volts."]], outline=[("1 Ratings", 0)])


def test_only_the_ollama_address_is_ever_contacted(tmp_path, monkeypatch):
    attempts = []

    def record(request, *args, **kwargs):
        attempts.append(getattr(request, "full_url", request))
        raise urllib.error.URLError("refused by the test")  # as if Ollama were not running

    monkeypatch.setattr("manual_assistant.client._open", record)
    monkeypatch.setattr("manual_assistant.updates._open", record)
    monkeypatch.setattr(urllib.request, "urlopen", record)
    app = create_app(tmp_path / "data")  # no client given: the real OllamaClient
    try:
        assert not app._native_telemetry.enabled()
        app.state.indexer.wait()
        c = browser(app)
        for path in ("/", "/library", "/library/status", "/history", "/settings"):
            assert c.get(path).status_code == 200, path

        c.post("/library/upload", files=[("files", ("m.pdf", VOLTS, "application/pdf"))])
        app.state.indexer.wait()
        assert c.get("/pdf", params={"name": "m"}).status_code == 200

        r = c.post("/ask", data={"question": "How many volts?"}, follow_redirects=False)
        job_id = r.headers["location"].split("job=", 1)[1]
        job, deadline = app.state.jobs[job_id], time.monotonic() + 10
        while job.answer is None and not job.error and time.monotonic() < deadline:
            time.sleep(0.02)
        assert job.answer is not None
        assert c.get(f"/?job={job_id}").status_code == 200
        assert c.get("/history").status_code == 200

        form = {"chat_model": "some-chat", "embed_model": "some-embed"}
        form |= {"ollama_url": OLLAMA_URL, "context_tokens": "8192"}
        for kind in ("chat", "embed"):
            assert c.post("/settings/test", data={**form, "test": kind}).status_code == 200
        for path in ("/", "/settings"):  # Check again: a plain GET of the page
            assert c.get(path).status_code == 200
    finally:
        close(app)

    assert attempts  # the recorder saw the requests, so nothing went around it
    assert all(url.startswith(OLLAMA_URL + "/") for url in attempts), attempts


def test_the_update_check_contacts_only_github_and_only_when_asked(tmp_path, monkeypatch):
    attempts = []

    def record(request, *args, **kwargs):
        attempts.append((request.full_url, request.data))
        raise urllib.error.URLError("refused by the test")

    for seam in ("manual_assistant.client._open", "manual_assistant.updates._open"):
        monkeypatch.setattr(seam, record)
    monkeypatch.setattr(urllib.request, "urlopen", record)
    with make_app(tmp_path, FakeClient()) as app:
        c = browser(app)
        for path in ("/", "/library", "/history", "/settings"):
            assert c.get(path).status_code == 200, path
        assert attempts == []  # showing pages asks GitHub nothing; only serve's check does

        c.post("/update/check")  # Check now, on Settings
        assert attempts == [(updates.LATEST, None)]  # one GET, with no body
        assert updates.LATEST.startswith("https://api.github.com/repos/")

        # Update, with a newer version found: the installer's address on GitHub and no other.
        monkeypatch.setattr(updates, "kind", lambda: "installed")
        url = updates.DOWNLOADS + "/v9.9.9/manual-assistant-Setup-9.9.9.exe"
        app.state.updates.release = updates.Release("9.9.9", url, "0" * 64, 1)
        c.post("/update")
        deadline = time.monotonic() + 10
        while app.state.updates.stage == "downloading" and time.monotonic() < deadline:
            time.sleep(0.01)
        assert app.state.updates.stage == "failed"
        assert attempts[1:] == [(url, None)]
        assert url.startswith("https://github.com/tyler-macinnis/manual-assistant/releases/")
