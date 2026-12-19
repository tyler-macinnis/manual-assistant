import http.server
import io
import json
import threading
import urllib.error
import urllib.request

import pytest

from manual_assistant import client
from manual_assistant.client import AIError, LlamaCppClient

REAL_OPEN = client._open  # taken before conftest blocks it


def http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://x", code, "", None, io.BytesIO(body))


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (
            http_error(400, b'{"error":{"code":400,"message":"model not found","type":"x"}}'),
            "^llama.cpp returned HTTP 400: model not found$",
        ),
        (http_error(501, b'{"error":"no embeddings"}'), "llama.cpp returned HTTP 501$"),
        (http_error(500, b"<html>"), "llama.cpp returned HTTP 500$"),
        (urllib.error.URLError(TimeoutError()), "did not answer in time"),
        (TimeoutError(), "did not answer in time"),
        (
            urllib.error.URLError(ConnectionRefusedError()),
            r"could not reach llama.cpp at http://127.0.0.1:8080 \(is llama-server running\?\)",
        ),
    ],
)
def test_each_failure_gets_a_message_that_says_what_to_do(monkeypatch, failure, message):
    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(client, "_open", fail)
    with pytest.raises(AIError, match=message):
        LlamaCppClient().embed("m", ["text"])


def test_a_reply_that_is_not_json_is_an_error(monkeypatch):
    monkeypatch.setattr(client, "_open", lambda *a, **k: io.BytesIO(b"<html>"))
    with pytest.raises(AIError, match="not JSON"):
        LlamaCppClient().list_models()


def replying(monkeypatch, reply) -> list[tuple[str, dict | None]]:
    """Answer every request with reply; returns the (url, payload) of each request sent."""
    sent = []

    def open_(request, timeout):
        sent.append((request.full_url, json.loads(request.data) if request.data else None))
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(client, "_open", open_)
    return sent


def test_models_are_listed_by_id_with_what_their_arguments_say_they_do(monkeypatch):
    models = [
        {"id": "chat", "status": {"value": "unloaded", "args": ["llama-server", "--jinja"]}},
        {"id": "embed", "status": {"value": "loaded", "args": ["llama-server", "--embeddings"]}},
        {"id": "alone"},  # a server with one model lists no arguments
        7,
    ]
    sent = replying(monkeypatch, {"object": "list", "data": models})
    llama = LlamaCppClient("http://box:1/")
    assert llama.list_models() == ["chat", "embed", "alone"]
    assert llama.capabilities("chat") == ["completion"]
    assert llama.capabilities("embed") == ["embedding"]
    assert llama.capabilities("alone") is None  # not reported: offered in both pickers
    assert llama.capabilities("other") is None
    assert {url for url, _ in sent} == {"http://box:1/v1/models"}
    replying(monkeypatch, {"models": []})
    with pytest.raises(AIError, match="unexpected model list"):
        llama.list_models()


def test_embed_returns_the_vectors_in_the_order_sent(monkeypatch):
    data = [{"index": 1, "embedding": [0.0, 1.0]}, {"index": 0, "embedding": [1.0, 0.0]}]
    sent = replying(monkeypatch, {"data": data})
    assert LlamaCppClient().embed("m", ["a", "b"]) == [[1.0, 0.0], [0.0, 1.0]]
    assert sent == [("http://127.0.0.1:8080/v1/embeddings", {"model": "m", "input": ["a", "b"]})]
    for bad in ({"data": data[:1]}, {"data": [{"index": 0}, {"index": 1}]}, {"embeddings": []}):
        replying(monkeypatch, bad)
        with pytest.raises(AIError, match="unexpected embedding response"):
            LlamaCppClient().embed("m", ["a", "b"])


def test_chat_sends_the_schema_and_temperature_zero(monkeypatch):
    schema = {"type": "object", "properties": {"answer": {"type": "string"}}}
    sent = replying(monkeypatch, {"choices": [{"message": {"role": "assistant", "content": "OK"}}]})
    messages = [{"role": "user", "content": "hi"}]
    assert LlamaCppClient().chat("m", messages, schema) == "OK"
    assert LlamaCppClient().chat("m", messages) == "OK"
    (url, with_schema), (_, plain) = sent
    assert url == "http://127.0.0.1:8080/v1/chat/completions"
    assert plain == {"model": "m", "messages": messages, "stream": False, "temperature": 0}
    assert with_schema == plain | {
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "answer", "strict": True, "schema": schema},
        }
    }
    # Nothing a request cannot set on such a server: no context size, no thinking switch.

    replying(monkeypatch, {"choices": [{"message": {"content": None}}]})
    assert LlamaCppClient().chat("m", messages) == ""  # a reply with no text cites nothing
    for bad in ({"choices": []}, {"message": {"content": "OK"}}):
        replying(monkeypatch, bad)
        with pytest.raises(AIError, match="unexpected chat response"):
            LlamaCppClient().chat("m", messages)


def test_a_system_proxy_never_sees_a_request(monkeypatch):
    # Document text goes to the llama.cpp address in Settings and nowhere else.
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    hosts = []

    def do_open(self, connection, request, **kwargs):
        hosts.append(request.host)
        raise urllib.error.URLError(ConnectionRefusedError())

    monkeypatch.setattr(urllib.request.HTTPHandler, "do_open", do_open)
    monkeypatch.setattr(client, "_open", REAL_OPEN)
    with pytest.raises(AIError, match=r"could not reach llama\.cpp"):
        LlamaCppClient("http://llama.test:8080").list_models()
    assert hosts == ["llama.test:8080"]


def test_a_redirect_is_refused_not_followed(monkeypatch):
    # A 3xx from the llama.cpp address must not send a request anywhere else.
    seen = []

    class Elsewhere(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", "12")
            self.end_headers()
            self.wfile.write(b'{"data": []}')

    other = http.server.HTTPServer(("127.0.0.1", 0), Elsewhere)

    class Llama(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{other.server_port}/v1/models")
            self.send_header("Content-Length", "0")
            self.end_headers()

    first = http.server.HTTPServer(("127.0.0.1", 0), Llama)
    for server in (first, other):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(client, "_open", REAL_OPEN)
    try:
        with pytest.raises(AIError, match="HTTP 302"):
            LlamaCppClient(f"http://127.0.0.1:{first.server_port}").list_models()
    finally:
        for server in (first, other):
            server.shutdown()
            server.server_close()
    assert seen == []
