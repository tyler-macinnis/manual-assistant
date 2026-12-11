"""A model client for tests: deterministic embeddings and scripted chat replies."""

from __future__ import annotations

import zlib

from manual_assistant.index import tokenize

DIM = 64


class FakeClient:
    def __init__(self, replies: list[str] | None = None) -> None:
        self.replies = list(replies or [])
        self.embed_calls: list[list[str]] = []
        self.chat_calls: list[list[dict[str, str]]] = []

    def list_models(self) -> list[str]:
        return ["fake-chat", "fake-embed"]

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        """A bag of words hashed into DIM buckets: texts sharing words are close."""
        self.embed_calls.append(texts)
        vectors = []
        for text in texts:
            vector = [0.0] * DIM
            for token in tokenize(text):
                vector[zlib.crc32(token.encode()) % DIM] += 1.0
            vectors.append(vector)
        return vectors

    def chat(self, model, messages, response_format=None) -> str:
        self.chat_calls.append(messages)
        return self.replies.pop(0)
