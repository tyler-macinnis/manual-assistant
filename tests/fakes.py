"""A model client for tests: deterministic embeddings, scripted chat replies, and scans it can
read."""

from __future__ import annotations

import io
import zlib

from PIL import Image

from manual_assistant.client import AIError
from manual_assistant.index import tokenize

DIM = 64
SHADE = 12  # a scan's page n is one flat grey, n * SHADE, which survives drawing and JPEG


def make_scan(pages: int, first: int = 1) -> bytes:
    """An image-only PDF. Its pages are shaded as pages first, first + 1, ... (up to 20), so
    FakeClient can tell which page an image shows."""
    images = [Image.new("L", (170, 220), n * SHADE) for n in range(first, first + pages)]
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:], resolution=20)
    return out.getvalue()


class FakeClient:
    """models maps each offered name to the capabilities llama.cpp reports (None: not reported).

    Set down to make every call fail as if llama.cpp were not running, embed_fails to make only
    embedding requests fail, or chat_fails to make only chat requests fail (llama.cpp stopped
    after the question was embedded).

    scans holds the text of each page shade of make_scan(); None is a reply cut off, and a list
    gives one reply per request. ocr_calls records the shades read, in order.
    """

    def __init__(
        self,
        replies: list[str] | None = None,
        models: dict[str, list[str] | None] | None = None,
        scans: dict[int, str | list[str | None] | None] | None = None,
    ) -> None:
        self.replies = list(replies or [])
        self.scans = scans or {}
        self.ocr_calls: list[int] = []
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

    def capabilities(self) -> dict[str, list[str] | None]:
        self._check()
        return dict(self.models)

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

    def transcribe(self, model, instruction, jpeg) -> str | None:
        self._check()
        with Image.open(io.BytesIO(jpeg)) as image:
            assert image.format == "JPEG" and image.mode == "L"
            shade = round(image.getpixel((image.width // 2, image.height // 2)) / SHADE)
        self.ocr_calls.append(shade)
        text = self.scans.get(shade, "")
        return text.pop(0) if isinstance(text, list) else text
