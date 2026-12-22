"""Check that this install works: table reading and page drawing in spawned workers, then the
app on a temporary folder with a stand-in model, from upload to a cited answer. It touches no
data folder and no model server. A failure raises, so the traceback names a missing module."""

from __future__ import annotations

import http.client
import json
import re
import tempfile
import threading
import time
import urllib.parse
import uuid
import zlib
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import uvicorn

from . import __version__, ingest, ocr
from .index import tokenize
from .pdfgen import make_pdf, ruled_table

CHAT, EMBED = "selftest-chat", "selftest-embed"
QUESTION = "What is the VBAT supply range?"
ANSWER = "VBAT is 1.65 V to 3.6 V."
ROW = ["VBAT", "1.65", "3.6"]
TABLE_PAGE = 12
PAGES = 20  # more than ingest.POOL_PAGES, so the app reads the table in a spawned worker
STATIC = ("htmx.min.js", "pdf.min.mjs", "pdf.worker.min.mjs", "viewer.js", "app.css")


class _StandIn:
    """The model, here and not from tests/fakes.py, because tests/ is not shipped."""

    def list_models(self) -> list[str]:
        return [CHAT, EMBED]

    def capabilities(self) -> dict[str, list[str]]:
        return {CHAT: ["completion"], EMBED: ["embedding"]}

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:  # a bag of words hashed into 64 buckets
            vector = [0.0] * 64
            for token in tokenize(text):
                vector[zlib.crc32(token.encode()) % 64] += 1.0
            vectors.append(vector)
        return vectors

    def chat(self, model: str, messages: list[dict[str, str]], response_format=None) -> str:
        prompt = "\n".join(m["content"] for m in messages)
        excerpts = re.findall(r'<excerpt id="([^"]+)"[^>]*>(.*?)</excerpt>', prompt, re.DOTALL)
        ids = [i for i, text in excerpts if "VBAT" in text][:1]
        return json.dumps({"answer": ANSWER, "chunk_ids": ids})


def _pdf() -> bytes:
    rows = [["Supply", "Min", "Max"], ["VDD", "1.7", "3.6"], ROW]
    lines, grid = ruled_table("Table 1. Supply voltages", rows, [8, 6, 6])
    pages = [[f"Page {n + 1} describes part {n + 1} of the board."] for n in range(PAGES)]
    pages[TABLE_PAGE] = lines
    return make_pdf(pages, rules={TABLE_PAGE: grid}, font="Courier")


def _spawn_check(pdf: bytes) -> None:
    """The app falls back to reading tables in-process when workers cannot start, silently,
    so a frozen build without freeze_support() would pass every other step."""
    with ProcessPoolExecutor(
        1, mp_context=get_context("spawn"), initializer=ingest._open_tables, initargs=(pdf,)
    ) as pool:
        tables = pool.submit(ingest._worker_tables, TABLE_PAGE).result(timeout=60)
    if ROW not in [row for table in tables for row in table]:
        raise RuntimeError(f"A spawned worker did not read the table row {ROW}: {tables}")


def _draw_check(pdf: bytes, folder: Path) -> None:
    """A scan is drawn with pdfium and Pillow, which nothing else in the app loads, so a build
    without one of them would pass every other step."""
    path = folder / "draw.pdf"
    path.write_bytes(pdf)
    if not ocr.draw(path, 0).startswith(b"\xff\xd8"):
        raise RuntimeError("A page was not drawn as a JPEG.")


def _fetch(base: str, method: str, path: str, body: bytes = b"", headers=None, status=200):
    """The response's headers and text. http.client, not urllib: the tests block urllib."""
    conn = http.client.HTTPConnection(base.removeprefix("http://"), timeout=30)
    try:
        conn.request(method, path, body or None, headers or {})
        response = conn.getresponse()
        text = response.read().decode("utf-8", "replace")
    finally:
        conn.close()
    if response.status != status:
        raise RuntimeError(f"{method} {path} returned {response.status}: {text[:300]}")
    return response, text


def _check_app(app, base: str, pdf: bytes) -> None:
    for path in ("/", "/library", "/settings", "/history", *(f"/static/{f}" for f in STATIC)):
        _fetch(base, "GET", path)
    post = {"Origin": base, "X-CSRF-Token": app.state.csrf}

    boundary = uuid.uuid4().hex
    body = b"".join(
        [
            f"--{boundary}\r\nContent-Disposition: form-data; "
            'name="files"; filename="selftest.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n".encode(),
            pdf,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    content_type = f"multipart/form-data; boundary={boundary}"
    _fetch(base, "POST", "/library/upload", body, {**post, "Content-Type": content_type})
    app.state.indexer.wait(120)
    with app.state.lock:
        docs = app.state.lib.documents()
        found = app.state.lib.search("VBAT")
    if [(d.name, d.status, d.warnings, d.embedded) for d in docs] != [
        ("selftest", "ready", [], True)
    ]:
        raise RuntimeError(f"The uploaded PDF was not indexed: {docs}")
    if not any("VBAT | 1.65 | 3.6" in c.text for c in found.chunks):
        raise RuntimeError(f"The table row is not in the index: {found.chunks}")

    form = {**post, "Content-Type": "application/x-www-form-urlencoded"}
    question = urllib.parse.urlencode({"question": QUESTION}).encode()
    response, _ = _fetch(base, "POST", "/ask", question, form, status=303)
    job = response.getheader("location", "").partition("job=")[2]
    deadline = time.monotonic() + 60
    while 'hx-get="/ask/' in (html := _fetch(base, "GET", f"/ask/{job}")[1]):
        if time.monotonic() > deadline:
            raise RuntimeError("The answer did not arrive in 60 s.")
        time.sleep(0.05)
    cited = re.search(r'href="/source/(\d+)/0"', html)
    if ANSWER not in html or not cited:
        raise RuntimeError(f"The answer or its citation is missing: {html}")
    _fetch(base, "GET", f"/source/{cited[1]}/0")


def run() -> int:
    from .web import _config, bind_local, close, create_app  # the web code loads here

    start = time.monotonic()
    pdf = _pdf()
    _spawn_check(pdf)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        _draw_check(pdf, Path(tmp))
        # An explicit folder, so --data and MANUAL_ASSISTANT_DATA are never opened.
        app = create_app(Path(tmp) / "data", _StandIn())
        try:
            app.state.indexer.wait(120)
            with app.state.lock:
                app.state.lib.set_settings(chat_model=CHAT, embed_model=EMBED)
            sock = bind_local(0, 1)  # port 0: the system picks a free one
            server = uvicorn.Server(_config(app, sock.getsockname()[1]))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 30
                while not server.started:
                    if not thread.is_alive() or time.monotonic() > deadline:
                        raise RuntimeError("The server did not start; see the log above.")
                    time.sleep(0.02)
                _check_app(app, f"http://127.0.0.1:{sock.getsockname()[1]}", pdf)
            finally:
                server.should_exit = True
                thread.join(10)
                sock.close()
        finally:
            close(app)
    print(f"Self-test passed: manual-assistant {__version__}, {time.monotonic() - start:.0f} s")
    return 0
