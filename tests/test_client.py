import http.server
import io
import json
import threading
import urllib.error
import urllib.request

import pytest

from manual_assistant import client
from manual_assistant.client import AIError, OllamaClient

REAL_OPEN = client._open  # taken before conftest blocks it


def http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://x", code, "", None, io.BytesIO(body))


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (
            http_error(404, b'{"error":"model not found"}'),
            "^model m is not installed: ollama pull m, or choose another in Settings$",
        ),
        (http_error(400, b'{"error":"invalid input type"}'), "HTTP 400: invalid input type"),
        (http_error(500, b"<html>"), "Ollama returned HTTP 500$"),
        (urllib.error.URLError(TimeoutError()), "did not answer in time"),
        (TimeoutError(), "did not answer in time"),
        (urllib.error.URLError(ConnectionRefusedError()), "could not reach Ollama"),
    ],
)
def test_each_failure_gets_a_message_that_says_what_to_do(monkeypatch, failure, message):
    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(client, "_open", fail)
    with pytest.raises(AIError, match=message):
        OllamaClient().embed("m", ["text"])


def test_a_reply_that_is_not_json_is_an_error(monkeypatch):
    monkeypatch.setattr(client, "_open", lambda *a, **k: io.BytesIO(b"<html>"))
    with pytest.raises(AIError, match="not JSON"):
        OllamaClient().list_models()


def replying(monkeypatch, body: bytes) -> list[tuple[str, dict]]:
    """Answer every request with body; returns the (url, payload) of each request sent."""
    sent = []

    def open_(request, timeout):
        sent.append((request.full_url, json.loads(request.data)))
        return io.BytesIO(body)

    monkeypatch.setattr(client, "_open", open_)
    return sent


def test_capabilities_parsing(monkeypatch):
    sent = replying(monkeypatch, b'{"capabilities": ["completion", "tools"]}')
    assert OllamaClient("http://box:1/").capabilities("m") == ["completion", "tools"]
    assert sent == [("http://box:1/api/show", {"model": "m"})]
    for body in (b'{"details": {}}', b'{"capabilities": "completion"}'):
        replying(monkeypatch, body)
        assert OllamaClient().capabilities("m") is None  # not reported: offered in both pickers


def test_context_size_reaches_ollama(monkeypatch):
    sent = replying(monkeypatch, b'{"message": {"content": "OK"}}')
    OllamaClient(context_tokens=4096).chat("m", [])
    OllamaClient().chat("m", [])
    assert [payload["options"]["num_ctx"] for _, payload in sent] == [4096, 8192]


def test_a_system_proxy_never_sees_a_request(monkeypatch):
    # Document text goes to the Ollama address in Settings and nowhere else.
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    hosts = []

    def do_open(self, connection, request, **kwargs):
        hosts.append(request.host)
        raise urllib.error.URLError(ConnectionRefusedError())

    monkeypatch.setattr(urllib.request.HTTPHandler, "do_open", do_open)
    monkeypatch.setattr(client, "_open", REAL_OPEN)
    with pytest.raises(AIError, match="could not reach Ollama"):
        OllamaClient("http://ollama.test:11434").list_models()
    assert hosts == ["ollama.test:11434"]


def test_a_redirect_is_refused_not_followed(monkeypatch):
    # A 3xx from the Ollama address must not send a request anywhere else.
    seen = []

    class Elsewhere(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", "14")
            self.end_headers()
            self.wfile.write(b'{"models": []}')

    other = http.server.HTTPServer(("127.0.0.1", 0), Elsewhere)

    class Ollama(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{other.server_port}/api/tags")
            self.send_header("Content-Length", "0")
            self.end_headers()

    first = http.server.HTTPServer(("127.0.0.1", 0), Ollama)
    for server in (first, other):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(client, "_open", REAL_OPEN)
    try:
        with pytest.raises(AIError, match="HTTP 302"):
            OllamaClient(f"http://127.0.0.1:{first.server_port}").list_models()
    finally:
        for server in (first, other):
            server.shutdown()
            server.server_close()
    assert seen == []
