# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A local question-answering prototype over technical PDFs. It answers only from the loaded
documents, cites document and page, and declines when the documents do not cover the question.
Models run through a local Ollama server. The README is the user-facing description and holds
the published eval numbers.

## Roadmap

The application is being built from `docs/PLAN.md`, one stage per branch and pull request.
`docs/PLAN.md` overrides `docs/ROADMAP.md`.

## Commands

Development is on Windows (PowerShell); the virtual environment is `.venv`.

```powershell
pip install -e ".[dev]"               # deps, plus the manual-assistant command

pytest                                # needs no network, no Ollama, no ST files
pytest tests/test_index.py::test_plural_matches_singular
pytest -k notice

ruff check --fix .                    # CI fails on lint findings...
ruff format .                         # ...and on unformatted code (line length 100)

manual-assistant serve                # the app on 127.0.0.1:8765 (next free port), opens the browser
manual-assistant add FILE.pdf ...     # also: list, remove NAME, search QUERY, models, settings
manual-assistant ask "question"
manual-assistant settings --max-pages N   # pages read per PDF; 0 = no limit (the default)
python scripts/benchmark.py           # times 2,000 pages in a temp folder; no model server
manual-assistant settings --chat-model qwen2.5:7b   # "none" unsets a model
# --data DIR (before the command) or MANUAL_ASSISTANT_DATA picks the data folder;
# python -m manual_assistant works the same

python scripts/fetch_docs.py          # download the two pinned ST PDFs into data/docs/
python evals/run_evals.py keyword-check          # no model needed; the check CI runs
python evals/run_evals.py retrieval              # needs Ollama and the embedding models
python evals/run_evals.py chat --model qwen2.5:7b
python evals/run_evals.py report                 # rewrites evals/results.md and comparison.md
```

## Architecture

One pipeline, five modules in `manual_assistant/`:

1. `ingest.py`: PDF bytes to `Chunk`s. Section boundaries come from the PDF outline, else from
   heading-like lines, else fixed-size overlapping splits. Contents and revision-history pages
   are dropped on purpose. Tables are read with pdfplumber in `spawn` worker processes and
   merged into pypdf's text: inside a table the cells come from pdfplumber, every other line
   stays pypdf's. `_split` repeats a table's caption and header on every piece.
2. `index.py`: `Index` does BM25 keyword search, embedding search and their fusion. BM25 is pure
   Python; embedding search is numpy. `Cache` is the SQLite file that stores chunks per PDF and vectors per PDF and
   embedding model.
3. `answer.py`: `ask()` retrieves, prompts the chat model for JSON, and validates that every
   cited chunk id was actually retrieved. One retry, then the fixed `NOT_FOUND` answer.
4. `client.py`: the `LLMClient` protocol and `OllamaClient` (standard library `urllib` only).
5. `library.py`: `Library` owns the per-user data folder (`%LOCALAPPDATA%\manual-assistant` on
   Windows): `library.sqlite` with `PRAGMA user_version` migrations, the PDFs stored by
   SHA-256, the settings and the question history. `add` reads a PDF; `process()` is the only
   place documents are re-read or embedded; `search` and `ask` never embed documents.
   Statuses are queued, reading, embedding, ready and failed. `chunk_vectors` is saved batch by
   batch, keyed by sha, chunker version, `model|prefix` and the first chunk of the batch, so
   an interrupted embedding resumes. The in-memory `Index` per model is cached and keyed from
   SQLite, read in one snapshot because the indexer commits batches meanwhile.

Front ends call only `Library`: `manual_assistant/__main__.py` (command line) and the app in
`manual_assistant/web/`, which `manual-assistant serve` starts:

- `__init__.py`: `create_app()` opens three `Library` objects on one folder (page requests,
  the indexer, asking), so neither indexing nor a chat call holds the lock pages take.
  `serve()` binds through `bind_local()`.
- `core.py`: `Guard`, the outermost ASGI layer (Host, method, Origin, size, the CSRF header on
  uploads, and the security headers with `CSP`); `check_csrf`, the app-wide dependency for
  urlencoded forms; the Jinja templates; `Indexer`, one thread that adds, removes and embeds
  in order (`remove()` and `stop()` cut embedding at the next batch; uploads are streamed to
  `uploads/` under random names); `setup_state()` for the first-run panel.
- `ask_page.py` (Ask, polled job stages, History), `library_page.py` (upload, status, remove,
  the PDF route), `settings_page.py` (model pickers with Test).
- `viewer_page.py`: `GET /source/{answer_id}/{n}`, the source viewer for one citation.
- `templates/` (Jinja) and `static/`: `app.css`, the vendored `htmx.min.js` and the vendored
  PDF.js `pdf.min.mjs` and `pdf.worker.min.mjs`, whose version, source and SHA-256 are in
  `vendor.json`. `viewer.js` is our one JavaScript module; it runs only on the viewer page.

The evals still use `Cache` and `build_index` on `data/index.sqlite`, a separate cache that
the library does not import.

Tests never touch Ollama: `tests/fakes.py` is a deterministic `LLMClient`, and
`tests/pdfgen.py` builds small PDFs in memory. `tests/conftest.py` points every test at a
temporary data folder and blocks network calls. `tests/web.py` runs the app on such a folder
with that fake, through FastAPI's `TestClient`. `tests/test_web_browser.py` runs the viewer in
Playwright's Chromium (`python -m playwright install chromium`; CI sets `REQUIRE_BROWSER=1`).

## Rules that span files

**An answer without a valid citation is never shown.** This is the product's core promise;
`ask()` enforces it. Do not add a path that displays model text that cites nothing. That
covers every new path: streaming, partial output and API responses carry model text only after
`ask()` has validated its citations, so an interface may stream progress but not answer text.

**Text from a PDF or from the model is untrusted, wherever it goes.**

- In the prompt: chunk text and titles go through `_defuse` so a document cannot close its own
  `<excerpt>` tag.
- On screen: Jinja autoescape stays on, with no `|safe`, `Markup` or `{% autoescape %}`
  anywhere. Every element that holds text from a PDF, the model or Ollama (answers, document
  names, warnings, errors, refusals, model names) sits inside an `hx-disable` container, so
  htmx ignores any attribute in it; a polled element carries `hx-get` itself and wraps its
  content in an `hx-disable` child. `tests/test_web_hostile.py` fails if one loses either.
- On the command line: everything printed goes through `_plain()` in `__main__.py`, which drops
  control characters such as terminal escapes.
- On every new surface (a new page, a JSON API, an MCP tool): escape it for that surface, as
  autoescape and `hx-disable` do for the pages, and give the surface a test like
  `tests/test_web_hostile.py` that feeds it hostile text. The viewer page is in that file.

**The source viewer is kept apart.** It runs under `VIEWER_CSP` (sandbox `allow-scripts
allow-same-origin`, `connect-src` only `/pdf`, `form-action 'none'`), with no CSRF token and no
htmx on the page. Every `/static/` response carries `STATIC_CSP` (`default-src 'none'`), so the
PDF.js worker, which parses untrusted PDFs, can fetch nothing. No eval, and no annotation layer,
so PDF scripting never runs. `.mjs` is served as `text/javascript`. Upgrading PDF.js means
re-checking the archive integrity, the file hashes, the eval greps in `tests/test_web_core.py`,
the text-span count guard in `viewer.js` and the browser test.

**The published eval numbers are a dated snapshot.** They were measured on 2026-12-11 with
the models named beside them. The app does not recommend a model: the user picks one in
Settings. Changing the prompt, chunking or ranking does not call for re-running the evals. The
README says the numbers are a snapshot and lists what has changed since.

**Eval discipline.** Questions are split into a tuning set and a held-out set. Nothing may be
tuned on held-out questions. If a held-out result drives a change, say so in the README, as
it already does for the two existing cases. `KEYWORD_RECALL_FLOOR` in `evals/run_evals.py`
(0.86, 32 of 37) is raised when retrieval improves and never lowered to make CI pass. `evals/results.md` and
`evals/comparison.md` are generated by `report`; do not edit them by hand.

The model evals are a tool for comparing models. A build never runs them and never waits for
them.

**Cache keys.** Chunk ids are `"{doc name}:{n}"`, and the cache keeps one document per name.
Bump `CHUNKER_VERSION` in `ingest.py` whenever chunking output changes, or old chunks will be
served from the cache. A pdfplumber upgrade that changes tables needs the same bump. Vectors are keyed by sha, chunker version, embedding model and its document prefix, and
saved per batch with the batch's first chunk. `Cache` and its `vectors` table stay for the
evals. A change
to the stored data ships with the code that upgrades an existing data folder by itself or
rebuilds it automatically, so the user never has to delete anything. A schema change to
`library.sqlite` is a new step appended to `MIGRATIONS`; old steps are never edited. The same
file under two names is refused. Re-chunking from the stored PDFs after a `CHUNKER_VERSION`
bump is automatic in the app; on the command line, `manual-assistant add` with no files does it.

**Embedding search ranks exactly as the Python loop did.** `tests/test_index.py` keeps the loop
as the reference. The numpy search is an elementwise multiply and row sum in float64: BLAS `@`
splits exact ties by row position and would reorder them.

**The ST documents are never committed.** They are ST's copyright. `docs.json` pins each by
URL, revision and SHA-256; `data/` is git-ignored. The evals refuse a file that does not match
its pin, because the expected page numbers belong to the pinned revision.

**Table reading spawns processes.** Every entry point that reads PDFs keeps an
`if __name__ == "__main__":` guard, and a frozen build must call `multiprocessing.freeze_support()`.
The chunk reference test pins `tables=False`, and the table-free PDFs are checked with
`tables=True`.

**Dependencies.** numpy and pdfplumber are core. pdfplumber is pinned `<0.12`, with a
pdfminer.six floor of 20251107. A new dependency is allowed when its pull request says why it is needed and
its license permits MIT distribution. Vendored JavaScript counts, and the app serves it itself,
never from a CDN. Anything heavy (an ML runtime, or a system binary such as Tesseract) is an
optional extra. Playwright is dev-only: it runs the browser test.

**Localhost only.** Every server the app starts binds to `127.0.0.1`: `serve` takes its socket
from `bind_local()` and has no host option. A page on any site can still send requests to it,
so `Guard` refuses a Host that is not `127.0.0.1` or `localhost` and a POST whose Origin is not
the app, and every POST carries the process's CSRF token (a hidden field, or the header htmx
sends). The app makes no outbound request except to the Ollama address in Settings;
`tests/test_web_outbound.py` checks it. Only the optional team server (roadmap Phase 9) may
listen wider, and only with authentication on.

## Conventions

- Ruff does formatting and linting; the rule set and the reasons for the ignored rules are in
  `pyproject.toml`.
- Comments say why, not what, and error messages are written for the person who will read
  them, including the command that fixes the problem.
- The README reports results and limits plainly, misses included. Keep that tone when editing
  it.
