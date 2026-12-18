# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A local question-answering prototype over technical PDFs. It answers only from the loaded
documents, cites document and page, and declines when the documents do not cover the question.
Models run through a local Ollama server. The README is the user-facing description and holds
the published eval numbers.

## Roadmap

It is becoming an application. [docs/ROADMAP.md](docs/ROADMAP.md) holds the target, the
decisions, the phases with their exit checks, and the baseline: read it before planning a
phase or adding a dependency.

One phase per branch and pull request. Show the user a plan before writing code.

## Commands

Development is on Windows (PowerShell); the virtual environment is `.venv`.

```powershell
pip install -e ".[ui,dev]"            # pypdf, streamlit, pytest, ruff

pytest                                # needs no network, no Ollama, no ST files
pytest tests/test_index.py::test_plural_matches_singular
pytest -k notice

ruff check --fix .                    # CI fails on lint findings...
ruff format .                         # ...and on unformatted code (line length 100)

streamlit run app.py                  # the UI; needs Ollama running
python -m manual_assistant index FILE.pdf ...
python -m manual_assistant ask "question"

python scripts/fetch_docs.py          # download the two pinned ST PDFs into data/docs/
python evals/run_evals.py keyword-check          # no model needed; the check CI runs
python evals/run_evals.py retrieval              # needs Ollama and the embedding models
python evals/run_evals.py chat --model qwen2.5:7b
python evals/run_evals.py report                 # rewrites evals/results.md and comparison.md
```

## Architecture

One pipeline, four modules in `manual_assistant/`:

1. `ingest.py`: PDF bytes to `Chunk`s. Section boundaries come from the PDF outline, else from
   heading-like lines, else fixed-size overlapping splits. Contents and revision-history pages
   are dropped on purpose.
2. `index.py`: `Index` does BM25 keyword search, embedding search and their fusion, all in pure
   Python. `Cache` is the SQLite file (`data/index.sqlite`) that stores chunks per PDF and
   vectors per PDF and embedding model.
3. `answer.py`: `ask()` retrieves, prompts the chat model for JSON, and validates that every
   cited chunk id was actually retrieved. One retry, then the fixed `NOT_FOUND` answer.
4. `client.py`: the `LLMClient` protocol and `OllamaClient` (standard library `urllib` only).

Two front ends call that pipeline: `app.py` (Streamlit) and `manual_assistant/__main__.py`
(command line). They share the same cache file, and so do the evals, so a document loaded in
one is visible to the others.

Tests never touch Ollama: `tests/fakes.py` is a deterministic `LLMClient`, and
`tests/pdfgen.py` builds small PDFs in memory. `tests/test_app.py` runs the real Streamlit
page headlessly with that fake.

## Rules that span files

**An answer without a valid citation is never shown.** This is the product's core promise;
`ask()` enforces it. Do not add a path that displays model text that cites nothing. That
covers every new path: streaming, partial output and API responses carry model text only after
`ask()` has validated its citations, so an interface may stream progress but not answer text.

**Text from a PDF or from the model is untrusted, wherever it goes.**

- In the prompt: chunk text and titles go through `_defuse` so a document cannot close its own
  `<excerpt>` tag.
- On screen: Streamlit renders Markdown, and a Markdown image is fetched from any address. In
  `app.py`, anything derived from a PDF or the model must go through `plain()` before
  `st.write`, `st.warning`, an expander label, or any other Markdown call. `st.text` is safe.
  `tests/test_app.py` fails if one of the existing call sites loses it.
- On every new surface (HTML templates, the JSON API, an MCP tool): escape it for that
  surface, as `plain()` does for Markdown in `app.py`, and give the surface a test like
  `tests/test_app.py` that feeds it hostile text.

**The published eval numbers describe specific code.** Changing any of these makes the numbers
in the README and `evals/*.md` stale until the evals are re-run:

- `SYSTEM_PROMPT` or the bytes of the question message in `answer.py`. The prompt deliberately
  shows the model only a chunk's first page (`_question_message`), while the reader sees the
  page range, so that display changes do not alter the prompt.
- Chunking in `ingest.py`, or `tokenize`, `STOPWORDS`, and the ranking constants in `index.py`.

A pull request that changes any of these re-runs the evals and updates the README.

**Eval discipline.** Questions are split into a tuning set and a held-out set. Nothing may be
tuned on held-out questions. If a held-out result drives a change, say so in the README, as
it already does for the two existing cases. `KEYWORD_RECALL_FLOOR` in `evals/run_evals.py` is
raised when retrieval improves and never lowered to make CI pass. `evals/results.md` and
`evals/comparison.md` are generated by `report`; do not edit them by hand.

Model evals need Ollama and the pinned documents in `docs.json`. In a session that has
neither, finish what the tests can cover, then give the user the exact commands to run and the
result that would pass. Every number reported comes from a run made for it: never estimate one
or carry one over.

**Cache keys.** Chunk ids are `"{doc name}:{n}"`, and the cache keeps one document per name.
Bump `CHUNKER_VERSION` in `ingest.py` whenever chunking output changes, or old chunks will be
served from the cache. Vectors are keyed by embedding model and its document prefix. A change
to the stored data ships with the code that upgrades an existing data folder by itself or
rebuilds it automatically, so the user never has to delete anything.

**The ST documents are never committed.** They are ST's copyright. `docs.json` pins each by
URL, revision and SHA-256; `data/` is git-ignored. The evals refuse a file that does not match
its pin, because the expected page numbers belong to the pinned revision.

**Dependencies.** A new dependency is allowed when its pull request says why it is needed and
its license permits MIT distribution. Vendored JavaScript counts, and the app serves it itself,
never from a CDN. Anything heavy (an ML runtime, or a system binary such as Tesseract) is an
optional extra.

**Localhost only.** Every server the app starts binds to `localhost`, as Streamlit does in
`.streamlit/config.toml`. Only the optional team server (roadmap Phase 9) may listen wider, and
only with authentication on.

## Conventions

- Ruff does formatting and linting; the rule set and the reasons for the ignored rules are in
  `pyproject.toml`.
- Comments say why, not what, and error messages are written for the person who will read
  them, including the command that fixes the problem.
- The README reports results and limits plainly, misses included. Keep that tone when editing
  it.
