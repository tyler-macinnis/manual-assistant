"""The model interface, and a client for llama.cpp's llama-server (standard library only)."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from typing import Any, Protocol

# Not "localhost": Windows tries ::1 first, and since llama-server listens on IPv4 only, every
# request would wait about a second for that refusal.
SERVER_URL = "http://127.0.0.1:8080"
# Chosen by the evals on the tuning split (docs/DEVELOPMENT.md, "Models and evals"). The library
# pre-selects each when the server offers that name and no choice has been made.
DEFAULT_EMBED_MODEL = "qwen3-embedding-0.6b"
DEFAULT_CHAT_MODEL = "qwen2.5-7b"

LIST_TIMEOUT = 5.0
EMBED_TIMEOUT = 300.0  # the first batch also loads the model
CHAT_TIMEOUT = 300.0
OCR_TIMEOUT = 1800.0  # a dense page on a slow computer
# The longest transcription of one page, about four times a dense one: a model that repeats
# itself stops here, and the reply counts as cut off.
OCR_TOKENS = 8192
# What the pages tell the user to start llama-server with (-c): a request cannot set it, and
# the question with its retrieved excerpts needs this much.
CONTEXT_TOKENS = 8192


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would send a request to an address the user never set."""

    def redirect_request(self, *args, **kwargs):
        return None  # the 3xx surfaces as an HTTPError, then as an AIError


# No proxy, not even the system's: document text goes only to the server address in Settings.
_open = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect).open


class AIError(Exception):
    """Any failure talking to the model server; the message says which."""


class LLMClient(Protocol):
    """What the rest of the package needs from a model server."""

    def list_models(self) -> list[str]: ...

    def capabilities(self) -> dict[str, list[str] | None]:
        """Each offered model and what it can do ("completion", "embedding", and "image" when it
        accepts images or does not say), or None if nothing is reported."""
        ...

    def embed(self, model: str, texts: list[str]) -> list[list[float]]: ...

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        response_format: dict[str, Any] | None = None,
    ) -> str:
        """The assistant's reply text. response_format is a JSON schema."""
        ...

    def transcribe(self, model: str, instruction: str, jpeg: bytes) -> str | None:
        """The text the model reads in an image, or None if its reply was cut off."""
        ...


class LlamaCppClient:
    """llama.cpp's llama-server, through the OpenAI API it serves.

    The server fixes its context size when it starts, and whether a model thinks before it
    answers a question is the server's setting too: chat() sends neither.
    """

    def __init__(self, base_url: str = SERVER_URL) -> None:
        self.base_url = base_url.rstrip("/")

    def list_models(self) -> list[str]:
        return [m["id"] for m in self._models()]

    def capabilities(self) -> dict[str, list[str] | None]:
        # The API has no field for this. A llama-server that serves several models lists how
        # it starts each one, and --embeddings makes a model answer embedding requests only
        # (asked to chat, it replies with noise, not an error). A server that lists no
        # arguments leaves it open, and both pickers offer the model. Which inputs a model
        # accepts has a field; when it is missing, the OCR picker offers the model too.
        found: dict[str, list[str] | None] = {}
        for listed in self._models():
            status = listed.get("status")
            args = status.get("args") if isinstance(status, dict) else None
            about = listed.get("architecture")
            inputs = about.get("input_modalities") if isinstance(about, dict) else None
            can = None
            if isinstance(args, list):
                embeds = "--embeddings" in args or "--embedding" in args
                can = ["embedding"] if embeds else ["completion"]
            elif isinstance(inputs, list):
                can = ["completion", "embedding"]
            if can and "completion" in can and (not isinstance(inputs, list) or "image" in inputs):
                can.append("image")
            found.setdefault(listed["id"], can)
        return found

    def _models(self) -> list[dict[str, Any]]:
        models = self._request("/v1/models", None, LIST_TIMEOUT).get("data")
        if not isinstance(models, list):
            raise AIError("llama.cpp returned an unexpected model list")
        return [m for m in models if isinstance(m, dict) and isinstance(m.get("id"), str)]

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        data = self._request("/v1/embeddings", {"model": model, "input": texts}, EMBED_TIMEOUT)
        try:
            # The API numbers each vector; it does not promise them in the order sent.
            items = sorted(data["data"], key=lambda item: item["index"])
            vectors = [item["embedding"] for item in items]
        except (KeyError, TypeError):
            vectors = []
        if len(vectors) != len(texts) or not all(isinstance(v, list) for v in vectors):
            raise AIError("llama.cpp returned an unexpected embedding response")
        return vectors

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        response_format: dict[str, Any] | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "temperature": 0,
        }
        if response_format:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": response_format},
            }
        return self._reply(payload, CHAT_TIMEOUT)[0]

    def transcribe(self, model: str, instruction: str, jpeg: bytes) -> str | None:
        url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        content = [
            {"type": "text", "text": instruction},
            {"type": "image_url", "image_url": {"url": url}},
        ]
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": content}],
            "stream": False,
            "temperature": 0,
            "max_tokens": OCR_TOKENS,
            # Thinking would use up the reply; a model without the switch ignores this.
            "chat_template_kwargs": {"enable_thinking": False},
        }
        text, finish = self._reply(payload, OCR_TIMEOUT)
        return None if finish == "length" else text

    def _reply(self, payload: dict[str, Any], timeout: float) -> tuple[str, Any]:
        """The reply's text and why it ended ("length" when it was cut off)."""
        data = self._request("/v1/chat/completions", payload, timeout)
        try:
            choice = data["choices"][0]
            return str(choice["message"]["content"] or ""), choice.get("finish_reason")
        except (KeyError, IndexError, TypeError, AttributeError):
            raise AIError("llama.cpp returned an unexpected chat response") from None

    def _request(self, path: str, payload: dict[str, Any] | None, timeout: float) -> dict:
        """POST the payload as JSON, or GET when there is none."""
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode("utf-8") if payload else None,
            headers={"Content-Type": "application/json"},
        )
        try:
            with _open(request, timeout=timeout) as response:
                data = json.load(response)
        except urllib.error.HTTPError as exc:  # before OSError: it is a subclass
            try:
                reason = f": {str(json.load(exc)['error']['message'])[:500]}"  # capped
            except (ValueError, KeyError, TypeError):
                reason = ""
            raise AIError(f"llama.cpp returned HTTP {exc.code}{reason}") from exc
        except OSError as exc:
            # A connect timeout arrives wrapped in URLError, a read timeout bare.
            if isinstance(getattr(exc, "reason", exc), TimeoutError):
                raise AIError("llama.cpp did not answer in time") from exc
            raise AIError(
                "could not reach llama.cpp at " + self.base_url + " (is llama-server running?)"
            ) from exc
        except ValueError as exc:
            raise AIError("llama.cpp returned a response that is not JSON") from exc
        if not isinstance(data, dict):
            raise AIError("llama.cpp returned an unexpected response")
        return data
