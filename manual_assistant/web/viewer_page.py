"""The source viewer: a cited page drawn by PDF.js, with the cited lines highlighted."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Request
from fastapi.responses import PlainTextResponse, Response

from ..answer import excerpt
from ..library import LibraryError
from . import core
from .core import locked, render

router = APIRouter()

# A non-negative SQLite integer: anything else is the app's fixed 400, never an index from
# the end of a list or an integer too large for SQLite.
Id = Annotated[int, Path(ge=0, le=2**63 - 1)]


@router.get("/source/{answer_id}/{n}")
def source(request: Request, answer_id: Id, n: Id) -> Response:
    """Citation n of a saved answer. The URL holds only numbers: the passage is looked up
    here, so neither document nor model text ever travels in a link."""
    with locked(request) as lib:
        answer = lib.answer(answer_id)
        if answer is None:
            return PlainTextResponse("That answer is no longer in History.", 404)
        if n >= len(answer.citations):
            return PlainTextResponse("That source is not in this answer.", 404)
        cited = answer.citations[n]
        try:
            lib.pdf_path(cited.doc)
        except LibraryError:
            text = "That document is not in the library. Add it again on the Library page."
            return PlainTextResponse(text, 404)
        scan = any(d.name == cited.doc and d.ocr for d in lib.documents())
    passage = excerpt(cited, answer.answer)
    response = render(request, "viewer.html", c=cited, passage=passage, scan=scan)
    response.headers["content-security-policy"] = core.VIEWER_CSP.format(
        host=request.headers["host"]
    )
    return response
