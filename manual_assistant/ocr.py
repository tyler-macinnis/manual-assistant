"""Draw the pages of a scanned PDF as images, and what a model is asked to do with them."""

from __future__ import annotations

import io
import signal
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import get_context
from pathlib import Path

DPI = 200
MAX_SIDE = 4000  # pixels: a page of any size is drawn in 16 MB or less
JPEG_QUALITY = 70

VERSION = 1  # of INSTRUCTION: bump it when the wording changes; finished scans keep their text
INSTRUCTION = """\
Transcribe all the text on this scanned page, in reading order. Finish the left column before \
the right one.
Rules:
- Plain text only: no LaTeX, no HTML, no Markdown headings or bold. Write subscripts and \
superscripts inline: VDD, 10(1), I2C.
- Put a table's caption on its own line, then the header row, then one line per row, with cells \
separated by " | ". Every row has the same number of cells as the header.
- When a cell spans several rows or columns, repeat its text in each of them. Write "-" for a \
dash and leave an empty cell empty.
- Copy numbers, signs and units exactly. If something cannot be read, write [illegible]. Never \
guess.
Output only the transcription."""


class PageError(Exception):
    """This page cannot be drawn, now or on another try."""


def draw(path: Path, index: int) -> bytes:
    """One page (counted from 0) as a greyscale JPEG. Raises PageError when the page is to blame.

    In a process of its own: pdfium is native code reading an untrusted file. A crash there
    would end the app, which would meet the same page again at every start.
    """
    with ProcessPoolExecutor(
        1,
        mp_context=get_context("spawn"),
        # Ctrl+C reaches every process in the console window; only the parent acts on it.
        initializer=signal.signal,
        initargs=(signal.SIGINT, signal.SIG_IGN),
    ) as pool:
        pool.submit(int).result()  # a worker that cannot start is not the page's fault
        try:
            return pool.submit(_draw, path, index).result()
        except (MemoryError, ImportError, OSError):
            raise  # nor is a file that cannot be opened just now
        except BrokenProcessPool as exc:
            raise PageError("the PDF renderer crashed") from exc
        except Exception as exc:
            raise PageError(str(exc)) from exc


def _draw(path: Path, index: int) -> bytes:
    import pypdfium2  # here, not at the top: only a scan needs it

    with pypdfium2.PdfDocument(path) as pdf:
        page = pdf[index]
        scale = min(DPI / 72, MAX_SIDE / max(page.get_size()))
        return _jpeg(page.render(scale=scale, grayscale=True).to_pil())


def blank() -> bytes:
    """A small empty page, to test that a model accepts images."""
    from PIL import Image

    return _jpeg(Image.new("L", (256, 256), 255))


def _jpeg(image) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=JPEG_QUALITY)
    return out.getvalue()
