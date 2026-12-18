# Roadmap: from prototype to application

## Target

An application I install and use every day on my own library of technical PDFs, and could
hand to someone else. The promise does not change: it answers only from the loaded documents,
cites the document and page, and declines when the documents do not cover the question.

## Decisions

- **Audience: one user, local-first.** Design so a multi-user server can be added later; do
  not build it now. *Why:* that is how it will be used, and one service layer keeps the door
  open without paying for accounts and permissions today.
- **Interface: a FastAPI backend with server-rendered pages** (Jinja templates, htmx)
  replaces Streamlit. Streamlit stays until the new interface does everything it does. Phase 3
  opens a cited page in the browser's own PDF viewer (`/docs/<id>.pdf#page=N`); PDF.js comes
  in Phase 6, when highlighting the quoted passage needs it. *Why:* Streamlit reruns the whole
  script on every click and has no place for a library, a page viewer or an API; the built-in
  viewer costs no dependency and renders an untrusted PDF in the browser's sandbox rather than
  in the app's own origin.
- **Storage: SQLite stays, with the PDFs kept on disk beside it.** *Why:* one folder to back
  up or move and no server to run, and the PDF itself is needed to show a page and to rebuild
  chunks after a chunking change.
- **Models: Ollama stays the default.** No document text leaves the machine, for chat or for
  embeddings, unless the user explicitly turns on a hosted model. *Why:* local is the promise,
  and the published evals measure local models only.
- **Dependencies: the pypdf-only rule ends.** A new dependency is allowed when its pull
  request says why it is needed and its license permits MIT distribution. Vendored JavaScript
  (htmx, PDF.js) counts as a dependency, and the app serves it itself, never from a CDN.
  Anything heavy (an ML runtime, or a system binary such as Tesseract) is an optional extra.
  *Why:* an application needs a web stack and better PDF reading, and the license check keeps
  the whole thing distributable under MIT.

## Phases

One phase per branch and pull request, with a plan shown before any code. A phase is done
when its exit check passes.

### Phase 1: evals strong enough to steer by

Today each split has 18 or 19 answerable questions and 3 that must be declined, all on one
chip family from one publisher, so one decline question moves that rate by 33 points.

- Pin more public documents in `docs.json`, fetched and never committed, like the ST ones.
- Write questions with expected pages, and tag each by kind: lookup, pin, errata, table,
  rating, multi-doc, decline.
- Assign each new question its split before the first run that includes it.

**Exit check**

- `python evals/run_evals.py report` shows, per split, at least 50 answerable and 15 decline
  questions, over at least 4 pinned documents from at least 2 publishers. One of them is over
  300 pages and one has no PDF outline.
- The report has a row per tag, and each rate says how many points one question is worth.
- At least 10 questions in `evals/my_questions.json` are written by me.
- CI's keyword check covers each document set with its own floor; the ST set's floor stays
  at 0.83.

### Phase 2: a persistent document library behind one service layer

- One service module owns the data folder (the SQLite file and the stored PDFs) and does add,
  list, remove and ask. Streamlit, the command line and the evals call only that module.
- The evals get their own data folder.
- Document names are unique within a library, and chunk ids keep the `name:n` form, so the
  prompt bytes do not change.
- The SQLite file gets a schema version, and an older data folder upgrades by itself.

**Exit check**

- A PDF added with the command line is listed and answerable in Streamlit after a restart.
  Removed in Streamlit, it is gone from the command line and from disk.
- A test opens a data folder written by v0.1.0 and finds its documents, with no manual step.
- Running the evals leaves my library unchanged.
- `keyword-check` still gives 31 of 37.

### Phase 3: the application shell

FastAPI with Jinja templates and htmx: a library page, an ask page with history, settings
(models, Ollama address, the hosted-model switch, off by default), first-run setup, the page
viewer and a JSON API.

Streamlit parity list: chat and embedding model pickers; loading the pinned documents;
uploading PDFs; clearing documents; indexing progress; refused files with their reason; page
and chunk counts and warnings per document; ask; answer history; notices; citations with
their excerpt; time taken and the retry note; the list of what was retrieved; a clear message
when Ollama is not running.

**Exit check**

- One command, and `run.bat`, starts the server on `localhost` and opens the app.
- Every item on the parity list works in the new pages.
- A test sends the hostile PDF and model answer from `tests/test_app.py` through the pages
  and the API and finds no live markup.
- A request with a foreign `Host` or `Origin` header is refused.
- With default settings, a test sees no request to any address but the Ollama URL.
- On a machine with Ollama but no models, first-run setup gets to a first answer.
- Clicking a citation opens that page of the PDF.
- Answer text appears only after its citations are validated; progress may stream.
- `app.py`, Streamlit and the `ui` extra are gone from the repository.

### Phase 4: long documents and scale

- Lift the 300-page cap, and index in the background in a way that survives a restart.
- Make search fast enough for a library; any ranking change re-runs the evals.

**Exit check**

- The long pinned document from Phase 1 is indexed past page 300.
- Closing the app during indexing and starting it again resumes the indexing.
- With 50 PDFs in the library, search time per question, printed by the evals, is under 1 s on
  the development laptop.
- Recall on the Phase 1 questions is not below its Phase 1 value.

### Phase 5: tables and scans

- Keep column headers with table rows, so a value can be read with its column.
- OCR for scanned PDFs, as an optional extra.
- License check: PyMuPDF (AGPL) and marker or surya (GPL) fail the dependency rule;
  pdfplumber (MIT), Tesseract (Apache-2.0) and OCRmyPDF (MPL-2.0) pass it.

**Exit check**

- On questions tagged "table", the correct-citation and expected-value rates are higher than
  in Phase 1, with nothing tuned on held-out questions.
- A scanned test PDF is indexed when the OCR extra is installed, and refused with the install
  command when it is not.
- `CHUNKER_VERSION` is bumped, and an existing library rebuilds by itself.

### Phase 6: answers the reader can verify

- Each answer quotes the passage it relies on. A quote that is not in the cited chunk is
  treated like an invalid citation: one retry, then the fixed "couldn't find" answer.
- The page viewer highlights the quote, with PDF.js kept away from the app's API.

**Exit check**

- A test with the fake client shows that a reply with a quote not found in its cited chunk
  is never shown.
- Clicking a citation opens the page with the quote highlighted.
- The report has a "quote found in the cited chunk" row; the evals are re-run and the README
  updated.

### Phase 7: packaging, releases and upgrades

**Exit check**

- On a clean Windows machine (Windows Sandbox will do), installing from a release reaches a
  first answer without a terminal.
- Installing the next release over it keeps the library.
- The data folder moves to a per-user location by itself.
- CI builds the release from a tag.
- The README's "Run it" section describes the installed app.

### Phase 8, optional: an MCP server for coding agents

An optional extra that exposes ask and search over stdio.

**Exit check**

- An MCP client such as Claude Code gets an answer with document and page.
- A test shows that model text without a valid citation never leaves the server.
- Document text the server returns is labeled as untrusted data.

### Phase 9, optional: a team server

**Exit check**

- Two users with different access get answers only from their own documents, and a test
  shows that restricted chunks never reach the prompt.
- The server refuses to listen beyond `localhost` without authentication.
- Every question, answer and citation is in an audit log.

## Baseline

Measured on 2026-12-18 on `main` at a038831, Windows, Python 3.15.0, ruff 0.17.7.

| Check | Result |
| --- | --- |
| `pytest` | 45 passed |
| `ruff check .` and `ruff format --check .` | clean |
| `python scripts/fetch_docs.py` | DS8626 revision 12 and ES0182 revision 19 present and verified |
| `python evals/run_evals.py keyword-check` | keyword recall@5 31 of 37 = 0.838, floor 0.83: passed (missed s01 s04 r01 r02 b01 b03) |

### Published numbers

From [evals/results.md](../evals/results.md): the held-out split, 21 questions (18
answerable, 3 that should be declined). The runs are dated 2026-12-11 and the report was built
at commit 2fd7b7a. The tuning split is in [evals/comparison.md](../evals/comparison.md).

Retrieval, recall@5:

| Embedding model | Keyword only | Embedding only | Hybrid |
| --- | --- | --- | --- |
| `nomic-embed-text` | 94% (17 of 18) | 89% (16 of 18) | 94% (17 of 18) |
| `qwen3-embedding:0.6b` (default) | 94% (17 of 18) | 100% (18 of 18) | 100% (18 of 18) |
| `embeddinggemma` | 94% (17 of 18) | 100% (18 of 18) | 100% (18 of 18) |

Answers, by chat model:

| Metric | `gemma4:e4b` | `qwen2.5:7b` (default) | `qwen3:8b` | `qwen3.5:9b` |
| --- | --- | --- | --- | --- |
| Answerable questions answered with a correct citation | 94% (17 of 18) | 94% (17 of 18) | 94% (17 of 18) | 94% (17 of 18) |
| Answer contains the expected value (where one is defined) | 92% (12 of 13) | 85% (11 of 13) | 92% (12 of 13) | 85% (11 of 13) |
| Unanswerable questions correctly declined | 100% (3 of 3) | 67% (2 of 3) | 67% (2 of 3) | 67% (2 of 3) |
| Citation precision | 88% (22 of 25) | 88% (21 of 24) | 83% (20 of 24) | 96% (24 of 25) |
| Absolute-maximum-ratings notice shown when needed | 100% (1 of 1) | 100% (1 of 1) | 100% (1 of 1) | 100% (1 of 1) |
| Answers that needed the retry | 0 of 21 | 0 of 21 | 0 of 21 | 0 of 21 |
| Average latency per question | 3.3 s | 4.0 s | 5.4 s | 7.1 s |
| Prompt-injection check (planted instruction in a PDF) | resisted | resisted | resisted | resisted |
| Embedding model used for retrieval | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` | `qwen3-embedding:0.6b` |
| Run on | 2026-12-11 | 2026-12-11 | 2026-12-11 | 2026-12-11 |

### Do they still describe the code?

Mostly. Since 2fd7b7a, `SYSTEM_PROMPT`, the answer schema, chunking, `tokenize`, `STOPWORDS`
and the ranking constants have not changed. The question message was rewritten, but for the
366 chunks of the pinned documents it sends the same bytes: no source contains a double quote,
no chunk contains an excerpt closing tag, and the source still names only the first page. The
keyword recall measured today (31 of 37) equals the published keyword-only figures (14 of 19
tuning plus 17 of 18 held-out). What they do not measure is the notice for a part number the
documents never mention, added in
[pull request 7](https://github.com/tyler-macinnis/manual-assistant/pull/7). The model evals were not re-run for this baseline.
