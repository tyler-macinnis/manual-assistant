"""The model interface, and a client for llama.cpp's llama-server (standard library only)."""

from __future__ import annotations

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
        """Each offered model and what it can do ("completion", "embedding"), or None if not
        reported."""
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


class LlamaCppClient:
    """llama.cpp's llama-server, through the OpenAI API it serves.

    The server fixes its context size when it starts, and whether a model thinks before it
    answers is the server's setting too: this client sends neither.
    """

    def __init__(self, base_url: str = SERVER_URL) -> None:
        self.base_url = base_url.rstrip("/")

    def list_models(self) -> list[str]:
        return [m["id"] for m in self._models()]

    def capabilities(self) -> dict[str, list[str] | None]:
        # The API has no field for this. A llama-server that serves several models lists how
        # it starts each one, and --embeddings makes a model answer embedding requests only
        # (asked to chat, it replies with noise, not an error). A server that lists no
        # arguments gets None, and both pickers offer the model.
        found: dict[str, list[str] | None] = {}
        for listed in self._models():
            status = listed.get("status")
            args = status.get("args") if isinstance(status, dict) else None
            can = None
            if isinstance(args, list):
                embeds = "--embeddings" in args or "--embedding" in args
                can = ["embedding"] if embeds else ["completion"]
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
        data = self._request("/v1/chat/completions", payload, CHAT_TIMEOUT)
        try:
            return str(data["choices"][0]["message"]["content"] or "")
        except (KeyError, IndexError, TypeError):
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
