"""The Ask page and History. A question runs as a job on its own thread and Library; the
page polls the job for its stage, then shows the answer."""

from __future__ import annotations

import logging
import secrets
import threading
from dataclasses import dataclass, field

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from starlette.datastructures import State
from starlette.responses import Response

from ..answer import excerpt
from ..library import Answer, Library
from .core import Setup, locked, render, setup_state, templates
from .library_page import WORKING

router = APIRouter()
log = logging.getLogger(__name__)

KEEP_JOBS = 20
HISTORY_SHOWN = 200  # shortcut: older answers are not shown; add paging if anyone needs them
# The only stage text a page shows: a job holds a stage name from Library.ask, mapped here.
STAGES = {
    "searching": "Searching",
    "reading": "Reading the excerpts",
    "checking": "Checking citations",
}
templates.env.globals.update(excerpt=excerpt, STAGES=STAGES)


@dataclass
class Job:
    """One question. Holds only a stage name until Library.ask returns, so no model text can
    reach a page before its citations are validated. Everything the job page needs is set
    when the job starts, so that page never waits for a Library."""

    question: str
    setup: Setup
    chat_model: str
    stage: str = "searching"
    answer: Answer | None = None
    names: set[str] = field(default_factory=set)  # documents in the library when answered
    error: bool = False

    def set_stage(self, name: str) -> None:
        self.stage = name


def _empty(lib: Library) -> str:
    """What the page says instead of asking: "indexing" or "empty"; or "" when a document
    can be searched. Only ready ones are: a document joins search when it is indexed."""
    docs = lib.documents()
    if any(d.chunks for d in docs if d.status == "ready"):
        return ""
    return "indexing" if any(d.status in WORKING for d in docs) else "empty"


def _answer(state: State, job: Job) -> None:
    try:
        with state.ask_lock:  # one question at a time; page requests never wait for it
            answer = state.ask_lib.ask(job.question, on_stage=job.set_stage)
            job.names = {d.name for d in state.ask_lib.documents()}
        job.answer = answer  # last, so the page never sees an answer without its names
    except Exception:
        log.exception("Answering a question failed")
        job.error = True


@router.get("/")
def ask_page(request: Request, job: str | None = None) -> Response:
    if job is not None:
        found = request.app.state.jobs.get(job)
        setup = found.setup if found else None
        return render(request, "ask.html", job=found, job_id=job, setup=setup, empty="")
    with locked(request) as lib:
        setup, empty = setup_state(lib), _empty(lib)
    return render(request, "ask.html", job=None, job_id="", setup=setup, empty=empty)


@router.post("/ask")
def start(request: Request, question: str = Form("")) -> Response:
    question = question.strip()
    if not question:
        return RedirectResponse("/", 303)
    state = request.app.state
    with locked(request) as lib:
        setup, empty, chat_model = setup_state(lib), _empty(lib), lib.settings().chat_model
        if not empty:
            job_id = secrets.token_urlsafe(16)
            state.jobs[job_id] = job = Job(question, setup, chat_model)
            while len(state.jobs) > KEEP_JOBS:
                del state.jobs[next(iter(state.jobs))]  # the oldest; dicts keep order
    if empty:
        return render(request, "ask.html", job=None, job_id="", setup=setup, empty=empty)
    threading.Thread(target=_answer, args=(state, job), name="ask", daemon=True).start()
    return RedirectResponse(f"/?job={job_id}", 303)


@router.get("/ask/{job_id}")
def poll(request: Request, job_id: str) -> Response:
    return render(request, "_stages.html", job=request.app.state.jobs.get(job_id), job_id=job_id)


@router.get("/history")
def history(request: Request) -> Response:
    with locked(request) as lib:
        answers, names = lib.history(), {d.name for d in lib.documents()}
    return render(
        request, "history.html", answers=answers[:HISTORY_SHOWN], total=len(answers), names=names
    )


@router.post("/history/clear")
def clear_history(request: Request) -> Response:
    with locked(request) as lib:
        lib.clear_history()
    return RedirectResponse("/history", 303)
