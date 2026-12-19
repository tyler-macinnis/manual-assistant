"""The model interface, and a client for a local Ollama server (standard library only)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Protocol

# Not "localhost": Windows tries ::1 first, and since Ollama listens on IPv4 only, every
# request would wait about a second for that refusal.
OLLAMA_URL = "http://127.0.0.1:11434"
# Chosen by the evals on the tuning split (docs/DEVELOPMENT.md, "Models and evals"). The library
# pre-selects each when it is installed and no choice has been made; the user picks others.
DEFAULT_EMBED_MODEL = "qwen3-embedding:0.6b"
DEFAULT_CHAT_MODEL = "qwen2.5:7b"

LIST_TIMEOUT = 5.0
EMBED_TIMEOUT = 300.0  # the first batch also loads the model
CHAT_TIMEOUT = 300.0
# Ollama's default context would silently cut off the retrieved excerpts.
CONTEXT_TOKENS = 8192


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would send a request to an address the user never set."""

    def redirect_request(self, *args, **kwargs):
        return None  # the 3xx surfaces as an HTTPError, then as an AIError


# No proxy, not even the system's: document text goes only to the Ollama address in Settings.
_open = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect).open


class AIError(Exception):
    """Any failure talking to the model server; the message says which."""


class LLMClient(Protocol):
    """What the rest of the package needs from a model server."""

    def list_models(self) -> list[str]: ...

    def capabilities(self, model: str) -> list[str] | None:
        """What the model can do ("completion", "embedding"), or None if not reported."""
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


class OllamaClient:
    def __init__(self, base_url: str = OLLAMA_URL, context_tokens: int = CONTEXT_TOKENS) -> None:
        self.base_url = base_url.rstrip("/")
        self.context_tokens = context_tokens

    def list_models(self) -> list[str]:
        models = self._request("/api/tags", None, LIST_TIMEOUT).get("models")
        if not isinstance(models, list):
            raise AIError("Ollama returned an unexpected model list")
        return [m["name"] for m in models if isinstance(m, dict) and isinstance(m.get("name"), str)]

    def capabilities(self, model: str) -> list[str] | None:
        # Older Ollama versions do not report capabilities; the caller then offers the model
        # for every use rather than guess from its name.
        found = self._request("/api/show", {"model": model}, LIST_TIMEOUT).get("capabilities")
        return found if isinstance(found, list) else None

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        data = self._request("/api/embed", {"model": model, "input": texts}, EMBED_TIMEOUT)
        vectors = data.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise AIError("Ollama returned an unexpected embedding response")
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
            # Thinking models otherwise reason for 5-20 s before a two-sentence answer.
            "think": False,
            "options": {"temperature": 0, "num_ctx": self.context_tokens},
        }
        if response_format:
            payload["format"] = response_format
        message = self._request("/api/chat", payload, CHAT_TIMEOUT).get("message")
        if not isinstance(message, dict):
            raise AIError("Ollama returned an unexpected chat response")
        return str(message.get("content") or "")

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
            if exc.code == 404 and payload:
                model = payload["model"]
                raise AIError(
                    f"model {model} is not installed: ollama pull {model}, "
                    "or choose another in Settings"
                ) from exc
            try:
                reason = f": {str(json.load(exc)['error'])[:500]}"  # Ollama says why; capped
            except (ValueError, KeyError, TypeError):
                reason = ""
            raise AIError(f"Ollama returned HTTP {exc.code}{reason}") from exc
        except OSError as exc:
            # A connect timeout arrives wrapped in URLError, a read timeout bare.
            if isinstance(getattr(exc, "reason", exc), TimeoutError):
                raise AIError("Ollama did not answer in time") from exc
            raise AIError(
                "could not reach Ollama at " + self.base_url + " (is it running?)"
            ) from exc
        except ValueError as exc:
            raise AIError("Ollama returned a response that is not JSON") from exc
        if not isinstance(data, dict):
            raise AIError("Ollama returned an unexpected response")
        return data
