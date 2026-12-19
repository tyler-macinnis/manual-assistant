"""The Library page: add PDFs, watch them being indexed, remove them, open them."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response

from ..ingest import doc_name
from ..library import LibraryError
from . import core
from .core import locked, render

router = APIRouter()


WORKING = ("queued", "reading", "embedding")
READ_ONLY = (
    "cannot be written. Make it writable, or use another folder: set MANUAL_ASSISTANT_DATA "
    "and start the app again."
)


def _status(request: Request) -> dict:
    """What the status region shows: name -> (stage, done, total), and the refusals."""
    indexer = request.app.state.indexer
    busy, working = indexer.busy, {}
    if busy:
        # Unfinished counts only: a finished one is stale once the job moves on.
        working = {n: p for n, p in dict(indexer.progress).items() if p[1] < p[2]}
        with locked(request) as lib:
            docs = [d for d in lib.documents() if d.status in WORKING]
        for doc in docs:
            # The counts arrive after the first page or batch; until then the stored
            # status is the truth, shown without counts.
            if working.get(doc.name, ("",))[0] != doc.status:
                working[doc.name] = (doc.status, None, None)
        for name in list(indexer.queued):  # uploads waiting for their turn
            working.setdefault(name, ("queued", None, None))
    return {"busy": busy, "working": working, "refused": list(indexer.refused)}


@router.get("/library")
def library(request: Request) -> Response:
    status = _status(request)  # before the table: a job ending in between leaves it polling
    with locked(request) as lib:
        docs = lib.documents()
    return render(
        request,
        "library.html",
        docs=docs,
        note=request.app.state.indexer.note,
        limit_mb=core.UPLOAD_LIMIT // (1024 * 1024),
        **status,
    )


@router.get("/library/status")
def status(request: Request) -> Response:
    """The polled region: progress and refusals, never a form, so a poll cannot replace
    one under the user's hand. Polled only while the indexer is busy."""
    context = _status(request)
    response = render(request, "_status.html", **context)
    if not context["busy"]:
        # Done: reload the page so the documents table, outside this region, is current.
        response.headers["HX-Refresh"] = "true"
    return response


@router.post("/library/upload")
def upload(
    request: Request, files: Annotated[list[UploadFile | str] | None, File()] = None
) -> Response:
    """htmx posts here and swaps the answer into the status region. Each PDF is streamed to
    its own file in uploads/, so a large one is never held in memory."""
    indexer = request.app.state.indexer
    refused, good = [], []
    # A str is the empty part a browser sends when no file was chosen.
    for file in (f for f in files or [] if not isinstance(f, str)):
        name = doc_name(file.filename or "")  # the uploaded name goes no further than this
        if file.file.read(5) != b"%PDF-":
            refused.append((name, f"{name} is not a PDF."))
            continue
        file.file.seek(0)
        try:
            # A random name: the uploaded one is untrusted.
            fd, path = tempfile.mkstemp(suffix=".pdf", dir=request.app.state.uploads)
        except OSError:
            data = request.app.state.lib.data
            refused.append((name, f"{name} was not added: the data folder {data} {READ_ONLY}"))
            continue
        with os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(file.file, out, 1 << 20)
        good.append((name, Path(path)))
    indexer.refused = refused  # each upload starts a new list
    for name, path in good:
        indexer.add(f"{name}.pdf", path)
    return render(request, "_status.html", **_status(request))


@router.post("/library/remove")
def remove(request: Request, name: str = Form()) -> Response:
    request.app.state.indexer.remove(name)
    return RedirectResponse("/library", 303)


@router.post("/library/remove-all")
def remove_all(request: Request) -> Response:
    request.app.state.indexer.remove(None)  # history is kept
    return RedirectResponse("/library", 303)


@router.post("/library/process")
def process(request: Request) -> Response:
    request.app.state.indexer.process()
    return RedirectResponse("/library", 303)


@router.get("/pdf")
def pdf(request: Request, name: str = "") -> Response:
    """The stored PDF, shown inline by the browser's own viewer. A query parameter, not a
    path, so a name made of dots reaches the lookup instead of being normalised away."""
    with locked(request) as lib:
        try:
            path = lib.pdf_path(name)
        except LibraryError:
            text = "That document is not in the library. Add it again on the Library page."
            return PlainTextResponse(text, 404)
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"{name}.pdf",
        content_disposition_type="inline",
    )
