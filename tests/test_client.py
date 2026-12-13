import io
import urllib.error

import pytest

from manual_assistant import client
from manual_assistant.client import AIError, OllamaClient


def http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://x", code, "", None, io.BytesIO(body))


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (http_error(404, b'{"error":"model not found"}'), "'m' is not installed"),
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

    monkeypatch.setattr(client.urllib.request, "urlopen", fail)
    with pytest.raises(AIError, match=message):
        OllamaClient().embed("m", ["text"])


def test_a_reply_that_is_not_json_is_an_error(monkeypatch):
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"<html>"))
    with pytest.raises(AIError, match="not JSON"):
        OllamaClient().list_models()
