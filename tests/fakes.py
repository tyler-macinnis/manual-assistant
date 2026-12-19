"""A model client for tests: deterministic embeddings and scripted chat replies."""

from __future__ import annotations

import zlib

from manual_assistant.client import AIError
from manual_assistant.index import tokenize

DIM = 64


class FakeClient:
    """models maps each offered name to the capabilities llama.cpp reports (None: not reported).

    Set down to make every call fail as if llama.cpp were not running, embed_fails to make only
    embedding requests fail, or chat_fails to make only chat requests fail (llama.cpp stopped
    after the question was embedded).
    """

    def __init__(
        self, replies: list[str] | None = None, models: dict[str, list[str] | None] | None = None
    ) -> None:
        self.replies = list(replies or [])
        self.models = (
            {"fake-chat": ["completion"], "fake-embed": ["embedding"]} if models is None else models
        )
        self.down = False
        self.embed_fails = False
        self.chat_fails = False
        self.embed_calls: list[list[str]] = []
        self.chat_calls: list[list[dict[str, str]]] = []

    def _check(self) -> None:
        if self.down:
            raise AIError("could not reach llama.cpp at http://fake (is llama-server running?)")

    def list_models(self) -> list[str]:
        self._check()
        return list(self.models)

    def capabilities(self, model: str) -> list[str] | None:
        self._check()
        return self.models.get(model)

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        """A bag of words hashed into DIM buckets: texts sharing words are close."""
        self._check()
        if self.embed_fails:
            raise AIError("llama.cpp returned HTTP 500: fake embedding failure")
        self.embed_calls.append(texts)
        vectors = []
        for text in texts:
            vector = [0.0] * DIM
            for token in tokenize(text):
                vector[zlib.crc32(token.encode()) % DIM] += 1.0
            vectors.append(vector)
        return vectors

    def chat(self, model, messages, response_format=None) -> str:
        self._check()
        if self.chat_fails:
            raise AIError("could not reach llama.cpp at http://fake (is llama-server running?)")
        self.chat_calls.append(messages)
        return self.replies.pop(0)
