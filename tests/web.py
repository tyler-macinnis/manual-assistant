"""Helpers for the app's tests: an app on a temporary folder, and a browser for it."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient

from manual_assistant.web import close, create_app

from .fakes import FakeClient

BASE = "http://127.0.0.1:8765"


@contextmanager
def make_app(tmp_path, client: FakeClient | None = None) -> Iterator[FastAPI]:
    """The app on tmp_path / "data", the folder the command line uses in tests too."""
    app = create_app(tmp_path / "data", client or FakeClient())
    try:
        app.state.indexer.wait()  # the startup process(), so tests start from a quiet app
        yield app
    finally:
        close(app)


def browser(app: FastAPI) -> TestClient:
    """A client that passes the Host, Origin and CSRF checks, as the app's own pages do."""
    return TestClient(app, base_url=BASE, headers={"Origin": BASE, "X-CSRF-Token": app.state.csrf})


def add_doc(app: FastAPI, name: str, pdf: bytes) -> None:
    """Add a PDF through the indexer, as an upload does, and wait until it is indexed."""
    app.state.indexer.add(f"{name}.pdf", pdf)
    app.state.indexer.wait()


def ask(c: TestClient, question: str, timeout: float = 10) -> str:
    """Ask on the Ask page and poll the job until it stops polling; the final HTML."""
    r = c.post("/ask", data={"question": question}, follow_redirects=False)
    location = r.headers.get("location", "")
    if "job=" not in location:  # no job started, e.g. an empty library
        return c.get(location).text if location else r.text
    job = location.split("job=", 1)[1]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        html = c.get(f"/ask/{job}").text
        if 'hx-get="/ask/' not in html:
            return html
        time.sleep(0.02)
    raise TimeoutError(f"The answer to {question!r} did not arrive in {timeout} s.")
