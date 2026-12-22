# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A local question-answering app over technical PDFs. It answers only from the loaded
documents, cites document and page, and declines when the documents do not cover the question.
Models run through a local llama.cpp server (`llama-server`). It ships as a Windows installer
(Inno Setup) around a PyInstaller one-file exe, which is also published bare, and installs with pipx or uv. The
installed copy updates itself from GitHub Releases. The README is for users and stays short (install, models, use, data,
limits); `docs/DEVELOPMENT.md` holds how it works and the published eval numbers; `CHANGELOG.md` lists what each version changed and `SECURITY.md` the
threat model.

## Commands

Development is on Windows (PowerShell); the virtual environment is `.venv`.

```powershell
pip install -e ".[dev,bundle]"        # deps, the manual-assistant command, and PyInstaller

pytest                                # needs no network, no model server, no ST files
pytest tests/test_index.py::test_plural_matches_singular
pytest -k notice

ruff check --fix .                    # CI fails on lint findings...
ruff format .                         # ...and on unformatted code (line length 100)

manual-assistant serve                # the app on 127.0.0.1:8765 (next free port), opens the browser
manual-assistant add FILE.pdf ...     # also: list, remove NAME, search QUERY, models, settings
manual-assistant ask "question"
manual-assistant settings --max-pages N   # pages read per PDF; 0 = no limit (the default)
python scripts/benchmark.py           # times 2,000 pages in a temp folder; no model server
manual-assistant settings --chat-model qwen2.5-7b   # "none" unsets a model
manual-assistant settings --ocr-model qwen4-35b-a3b # reads scans; must accept images
manual-assistant settings --server-url URL          # where llama-server answers
manual-assistant settings --update-check off        # no update check at start
manual-assistant selftest             # the app from upload to cited answer, stand-in model
manual-assistant --version
python scripts/package.py             # Windows only: exe, frozen self-test, installer (needs Inno Setup), wheel, SHA256SUMS
# --data DIR (before the command) or MANUAL_ASSISTANT_DATA picks the data folder;
# python -m manual_assistant works the same

python scripts/fetch_docs.py          # download the two pinned ST PDFs into data/docs/
python evals/run_evals.py keyword-check          # no model needed; the check CI runs
python evals/run_evals.py retrieval --embed-models qwen3-embedding-0.6b   # needs llama-server; names as in its models.ini
python evals/run_evals.py chat --model qwen2.5-7b
python evals/run_evals.py report                 # rewrites evals/results.md and comparison.md
```

## Architecture

One pipeline, six modules in `manual_assistant/`:

1. `ingest.py`: PDF bytes to `Chunk`s. Section boundaries come from the PDF outline, else from
   heading-like lines, else fixed-size overlapping splits. Contents and revision-history pages
   are dropped on purpose. Tables are read with pdfplumber in `spawn` worker processes and
   merged into pypdf's text: inside a table the cells come from pdfplumber, every other line
   stays pypdf's. `_split` repeats a table's caption and header on every piece. `read_pdf` raises
   `NoTextLayer` for a scan; `read_ocr` chunks one from the text a model read on each page, and
   both end in `_document`.
2. `index.py`: `Index` does BM25 keyword search, embedding search and their fusion. BM25 is pure
   Python; embedding search is numpy. `Cache` is the SQLite file that stores chunks per PDF and
   vectors per PDF and embedding model.
3. `answer.py`: `ask()` retrieves, prompts the chat model for JSON, and validates that every
   cited chunk id was actually retrieved. One retry, then the fixed `NOT_FOUND` answer.
4. `client.py`: the `LLMClient` protocol and `LlamaCppClient`, which speaks the OpenAI API
   that `llama-server` serves (standard library `urllib` only). A request cannot set the
   context size, and `chat` leaves thinking to the server too (`models.ini`). `capabilities`
   reads `--embeddings` from the arguments `llama-server` lists for each model, and "image" from
   its input modalities (a model that does not say is offered). `transcribe` sends a page image
   with thinking off, and returns None for a reply cut off at the token limit.
5. `library.py`: `Library` owns the per-user data folder (`%LOCALAPPDATA%\manual-assistant` on
   Windows): `library.sqlite` with `PRAGMA user_version` migrations, the PDFs stored by
   SHA-256, the settings and the question history. `add` reads a PDF; `process()` is the only
   place documents are re-read or embedded; `search` and `ask` never embed documents.
   Statuses are queued, reading, ocr, embedding, ready and failed. `chunk_vectors` is saved batch by
   batch, keyed by sha, chunker version, `model|prefix` and the first chunk of the batch, so
   an interrupted embedding resumes. The in-memory `Index` per model is cached and keyed from
   SQLite, read in one snapshot because the indexer commits batches meanwhile. Before a
   migration `library.sqlite` is copied to `backups/` (the newest `BACKUPS` = 3 are kept).
6. `ocr.py`: `draw()` renders one page of a scan as a JPEG with pdfium, in a process of its own;
   `INSTRUCTION` is what the model is asked, and `VERSION` its version. `process()` reads scans
   last, page by page, into `ocr_pages`.

Front ends reach the documents, models, settings and history only through `Library`; helpers such
as `excerpt()` and `doc_name()` they import directly. They are `manual_assistant/__main__.py`
(command line) and the app in `manual_assistant/web/`, which `manual-assistant serve` starts:

- `__init__.py`: `create_app()` opens three `Library` objects on one folder (page requests,
  the indexer, asking), so neither indexing nor a chat call holds the lock pages take.
  `serve()` binds through `bind_local()`.
- `core.py`: `Guard`, the outermost ASGI layer (Host, method, Origin, size, the CSRF header on
  uploads, and the security headers with `CSP`); `check_csrf`, the app-wide dependency for
  urlencoded forms; the Jinja templates; `Indexer`, one thread that adds, removes and embeds
  in order (any new job, and `stop()`, cut embedding at the next batch and OCR at the next
  page); `setup_state()` for the first-run panel.
- `ask_page.py` (Ask, polled job stages, History), `library_page.py` (upload, streamed to
  `uploads/` under random names; status, remove, the PDF route), `settings_page.py` (model
  pickers with Test).
- `viewer_page.py`: `GET /source/{answer_id}/{n}`, the source viewer for one citation.
- `update_page.py`: `Updater` (what the update notice shows; the download thread behind
  **Update now**), the polled notice at `GET /update`, `POST /update` and `POST /update/check`.
  `_update.html` is included by `base.html` and left out of the viewer.
- `templates/` (Jinja) and `static/`: `app.css`, the vendored `htmx.min.js` and the vendored
  PDF.js `pdf.min.mjs` and `pdf.worker.min.mjs`, whose version, source and SHA-256 are in
  `vendor.json`. `viewer.js` is our one JavaScript module; it runs only on the viewer page.

`manual_assistant/updates.py` is the only code that talks to GitHub: `latest()` reads the
newest release, `download()` saves its installer only if the size and SHA-256 match what GitHub
lists, `install()` starts it silently, and `kind()` says whether this copy is "installed",
"portable" (the bare exe) or "source".

Also in the package: `selftest.py` (`manual-assistant selftest`: a table read in a spawned
worker, a page drawn in another, then the app on a temporary folder with a built-in stand-in
model, from upload to a cited answer; it opens no data folder), and `pdfgen.py`, which builds
small PDFs in memory for the self-test and the tests. `__init__.py` holds `__version__`.

Packaging: `packaging/launch.py` is the exe's entry point (a double-click runs `serve`; on an
error it waits for Enter), `packaging/manual-assistant.spec` the PyInstaller build,
`packaging/manual-assistant.iss` the Inno Setup installer around that exe (per user, no admin
rights), and `scripts/package.py` the one build script for CI, the release and a local build. Workflows:
`.github/workflows/ci.yml` (on pull requests and main, two jobs: `ubuntu` runs lint, the tests on
Python 3.12 and the keyword-recall check on the pinned ST documents; `windows` runs the tests on
3.14 and builds the exe as a release does) and
`release.yml` (on a `v*` tag).

The library opens `library.sqlite` through `Cache` (its `docs` table holds the chunks; vectors are
in `chunk_vectors`). The evals use `Cache` and `build_index` on their own file, `data/index.sqlite`.

Tests never touch a model server: `tests/fakes.py` is a deterministic `LLMClient`, and
`manual_assistant/pdfgen.py` builds small PDFs in memory. `tests/conftest.py` points every test at a
temporary data folder and blocks network calls. `tests/web.py` runs the app on such a folder with
that fake, through FastAPI's `TestClient`. `tests/test_web_browser.py` runs the viewer in
Playwright's Chromium (`python -m playwright install chromium`; CI sets `REQUIRE_BROWSER=1`).
`tests/format1_folder/` is a data folder written by an old version; `tests/test_upgrade.py` opens a
copy of it.

## Rules that span files

**An answer without a valid citation is never shown.** This is the product's core promise;
`ask()` enforces it. Do not add a path that displays model text that cites nothing. That
covers every new path: streaming, partial output and API responses carry model text only after
`ask()` has validated its citations, so an interface may stream progress but not answer text.

**Text from a PDF or from the model is untrusted, wherever it goes.**

- In the prompt: chunk text and titles go through `_defuse` so a document cannot close its own
  `<excerpt>` tag.
- On screen: Jinja autoescape stays on, with no `|safe`, `Markup` or `{% autoescape %}`
  anywhere. Every element that holds text from a PDF, the model or llama.cpp (answers, document
  names, warnings, errors, refusals, model names) sits inside an `hx-disable` container, so
  htmx ignores any attribute in it; a polled element carries `hx-get` itself and wraps its
  content in an `hx-disable` child. `tests/test_web_hostile.py` fails if one loses either.
- On the command line: everything printed that can carry text from a PDF, the model or llama.cpp
  goes through `_plain()` in `__main__.py`, which drops control characters such as terminal
  escapes.
- On every new surface (a new page, a JSON API, an MCP tool): escape it for that surface, as
  autoescape and `hx-disable` do for the pages, and give the surface a test like
  `tests/test_web_hostile.py` that feeds it hostile text. The viewer page is in that file.

**Text read by OCR is model output that becomes document text.** It takes the same `_defuse` and
`hx-disable` paths as PDF text, and an answer that cites it carries `OCR_NOTICE`, which
`Library.ask` adds. `Chunk` has no OCR field on purpose: `tests/test_chunk_reference.py` compares
every field. Page images go only to the llama.cpp address in Settings.

**The source viewer is kept apart.** It runs under `VIEWER_CSP` (sandbox `allow-scripts
allow-same-origin`, `connect-src` only `/pdf`, `form-action 'none'`), with no CSRF token and no
htmx on the page. Every `/static/` response carries `STATIC_CSP` (`default-src 'none'`), so the
PDF.js worker, which parses untrusted PDFs, can fetch nothing. No eval, and no annotation layer,
so PDF scripting never runs. `.mjs` is served as `text/javascript`. Upgrading PDF.js means
re-checking the archive integrity, the file hashes, the eval greps in `tests/test_web_core.py`,
the text-span count guard in `viewer.js` and the browser test.

**The published eval numbers are a dated snapshot.** They were measured on 2026-12-21, through
llama.cpp, with qwen2.5-7b and qwen4-35b-a3b as chat models and qwen3-embedding-0.6b. The app
pre-selects the models named qwen2.5-7b and qwen3-embedding-0.6b when llama.cpp offers them and no
choice has been made; the user chooses others, or "(none)", in Settings. Changing the prompt,
chunking or ranking does not call for re-running the evals. `docs/DEVELOPMENT.md` says the numbers
are a snapshot, and names the two safety questions whose ratings page search now misses.

**Eval discipline.** Questions are split into a tuning set and a held-out set. Nothing may be tuned
on held-out questions. If a held-out result drives a change, say so in `docs/DEVELOPMENT.md`, as it already
does for the two existing cases. `KEYWORD_RECALL_FLOOR` in `evals/run_evals.py` (0.86, 32 of 37) is
raised when retrieval improves and never lowered to make CI pass. `evals/results.md` and
`evals/comparison.md` are generated by `report`; do not edit them by hand.

The model evals are a tool for comparing models. A build never runs them and never waits for
them.

**Cache keys.** Chunk ids are `"{doc name}:{n}"`, and the cache keeps one document per name. Bump
`CHUNKER_VERSION` in `ingest.py` whenever chunking output changes, or old chunks will be served from
the cache. A pdfplumber upgrade that changes tables needs the same bump. Vectors are keyed by sha,
chunker version, embedding model and its document prefix, and saved per batch with the batch's first
chunk. `Cache` and its `vectors` table stay for the evals. A change to the stored data ships with
the code that upgrades an existing data folder by itself or rebuilds it automatically, so the user
never has to delete anything. A schema change to `library.sqlite` is a new step appended to
`MIGRATIONS`; old steps are never edited. The same file under two names is refused. Re-chunking from
the stored PDFs after a `CHUNKER_VERSION` bump is automatic in the app; on the command line,
`manual-assistant add` with no files does it. A scan is re-chunked from `ocr_pages`, never read
again; `_drop()` therefore leaves those pages alone, and `_drop_pages()` deletes them when the
document is removed or replaced.

**Upgrades keep the library.** `migrate()` backs up `library.sqlite` to `backups/` before the first
pending step, and refuses to migrate when the backup fails. `tests/format1_folder/` is the old
format the upgrade test needs: never regenerate or edit it (its README says how it was made), and
always open a copy.

**One version, checked at release.** The version is written only in
`manual_assistant/__init__.py`; `pyproject.toml` reads it. `scripts/package.py` refuses a build
when a tag does not match it, when the installed metadata differs, or when `CHANGELOG.md` has
no `## VERSION` heading. In the release workflow, the `publish` job is the only job with write
permission, and it checks out and runs no repository code. Actions stay pinned to commit SHAs.

**Embedding search ranks exactly as the Python loop did.** `tests/test_index.py` keeps the loop
as the reference. The numpy search is an elementwise multiply and row sum in float64: BLAS `@`
splits exact ties by row position and would reorder them.

**The ST documents are never committed.** They are ST's copyright. `docs.json` pins each by
URL, revision and SHA-256; `data/` is git-ignored. The evals refuse a file that does not match
its pin, because the expected page numbers belong to the pinned revision.

**Table reading spawns processes.** Every entry point that reads PDFs keeps an
`if __name__ == "__main__":` guard, and a frozen build must call
`multiprocessing.freeze_support()`: `packaging/launch.py` does, first thing. Without it a frozen
worker fails silently and ingest reads the tables in-process, so the self-test spawns a worker
itself and requires its table row; keep that check. `ocr.draw()` has no in-process fallback: a
pdfium crash would take the app down again at every start.
The chunk reference test pins `tables=False`, and the table-free PDFs are checked with
`tables=True`.

**Dependencies.** numpy, pdfplumber, pypdfium2 and Pillow are core (the last two draw scans).
pdfplumber is pinned `<0.12`, with a pdfminer.six floor of 20251107. A new dependency is allowed
when its pull request says why it is needed and its license permits MIT distribution. Vendored
JavaScript counts, and the app serves it itself, never from a CDN. Anything heavy (an ML runtime,
or a system binary such as Tesseract) is an optional extra. Playwright is dev-only: it runs the
browser test.

**Localhost only.** Every server the app starts binds to `127.0.0.1`: `serve` takes its socket from
`bind_local()` and has no host option. A page on any site can still send requests to it, so `Guard`
refuses a Host that is not `127.0.0.1` or `localhost` and a POST whose Origin is not the app, and
every POST carries the process's CSRF token (a hidden field, or the header htmx sends). The app
makes no outbound request except to the llama.cpp address in Settings and, from `updates.py` alone,
to GitHub for the update check and the installer; `tests/test_web_outbound.py` checks it.
Nothing the app starts listens beyond 127.0.0.1.

**An update runs only a verified installer, and only when asked.** `serve()` starts the one
check (never `create_app()`, so tests and the self-test ask nothing); a failed check says
nothing. GitHub's answer is untrusted: only a version of digits, a SHA-256 and a size are read
from it, and the download address is built in `updates.py`. `download()` deletes a file whose
size or SHA-256 differs, and nothing else may start an installer. The release must carry
`manual-assistant-Setup-VERSION.exe`: `SETUP` in `updates.py`, `OutputBaseFilename` in the `.iss`
and `package.py` agree on the name, and a test checks it. The `AppId` in the `.iss` never
changes. The installer is started with `PYINSTALLER_RESET_ENVIRONMENT=1`, or the new exe would
run from the old one's unpack folder. After it starts, the app must exit by itself (the Update
path returns 0, and `launch.py` never waits for Enter after Ctrl+C): a window left open holds
the exe that Setup has to replace.

## Conventions

- Ruff does formatting and linting; the rule set and the reasons for the ignored rules are in
  `pyproject.toml`.
- Comments say why, not what, and error messages are written for the person who will read
  them, including the command that fixes the problem.
- `docs/DEVELOPMENT.md` reports results and limits plainly, misses included. Keep that tone when
  editing it, and keep the README to what a user needs.
