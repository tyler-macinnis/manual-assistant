"""Settings: the three model pickers with Test, the llama.cpp address, the page limit and
where the data lives."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from ..library import Library, LibraryError, ModelTest
from .core import locked, render, setup_state

router = APIRouter()

Field = Annotated[str, Form()]


def _values(
    chat_model, embed_model, ocr_model, server_url, max_pages, update_check
) -> dict[str, str | bool]:
    """The form's values: stored ones, or as typed so a refused save keeps them."""
    return {
        "chat_model": chat_model,
        "embed_model": embed_model,
        "ocr_model": ocr_model,
        "server_url": server_url,
        "max_pages": str(max_pages),
        "update_check": bool(update_check),  # a checkbox: "on" when ticked, absent when not
    }


def _page(
    request: Request,
    lib: Library,
    values: dict[str, str | bool],
    status_code: int = 200,
    **context,
) -> Response:
    context = {"results": {}, "error": "", "saved": False, "checked": ""} | context
    models = lib.models()
    return render(
        request,
        "settings.html",
        status_code,
        setup=setup_state(lib, models),
        models=models,
        data=str(lib.data),
        values=values,
        check_again="/settings",  # a Test answers at /settings/test, which has no GET
        **context,
    )


def _number(text: str) -> int | str:
    try:
        return int(text)
    except ValueError:
        return text


@router.get("/settings")
def settings(request: Request, saved: str = "", checked: str = "") -> Response:
    with locked(request) as lib:
        current = lib.settings()
        values = _values(
            current.chat_model,
            current.embed_model,
            current.ocr_model,
            current.server_url,
            current.max_pages,
            current.update_check,
        )
        # checked: "ok" or "failed" from Check now; the page shows its own words for each.
        return _page(request, lib, values, saved=bool(saved), checked=checked)


@router.post("/settings")
def save(
    request: Request,
    server_url: Field = "",
    chat_model: Field = "",
    embed_model: Field = "",
    ocr_model: Field = "",
    max_pages: Field = "",
    update_check: Field = "",
) -> Response:
    values = _values(chat_model, embed_model, ocr_model, server_url, max_pages, update_check)
    # Not a number: set_settings refuses it with the message that names the fix.
    pages = _number(max_pages)
    with locked(request) as lib:
        # "(none)" for a model never chosen keeps it unchosen, so an installed default can
        # still be suggested once llama.cpp answers; storing "" would rule that out for good.
        chat = None if not chat_model and lib._get("chat_model") is None else chat_model
        embed = None if not embed_model and lib._get("embed_model") is None else embed_model
        try:
            lib.set_settings(
                chat_model=chat,
                embed_model=embed,
                ocr_model=ocr_model,
                server_url=server_url,
                max_pages=pages,
                update_check=bool(update_check),
            )
        except LibraryError as exc:
            return _page(request, lib, values, 400, error=str(exc))
    # A new embedding model needs its vectors; a new page limit re-reads stored documents; a
    # new OCR model reads the scans that wait for one.
    request.app.state.indexer.process()
    return RedirectResponse("/settings?saved=1", 303)


@router.post("/settings/test")
def try_model(
    request: Request,
    test: Field = "",
    server_url: Field = "",
    chat_model: Field = "",
    embed_model: Field = "",
    ocr_model: Field = "",
    max_pages: Field = "",
    update_check: Field = "",
) -> Response:
    """One small request to the model picked in the form, which is not saved."""
    values = _values(chat_model, embed_model, ocr_model, server_url, max_pages, update_check)
    if test not in ("chat", "embed", "ocr"):
        raise HTTPException(400, "Reload this page and try again.")
    model = values[f"{test}_model"]
    word = {"chat": "a chat", "embed": "an embedding", "ocr": "an OCR"}[test]
    # shortcut: the request lock is held during the model call, so other tabs wait for it;
    # give Test its own Library if that is ever slow enough to notice.
    with locked(request) as lib:
        result = (
            lib.test_model(test, model)
            if model
            else ModelTest(False, 0.0, f"Choose {word} model first, then Test.")
        )
        return _page(request, lib, values, results={test: result})
