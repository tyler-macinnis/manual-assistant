# Manual assistant

[![CI](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml)

A small, honest prototype. You load technical PDFs (datasheets, errata sheets,
manuals) and ask questions. It answers **only from those documents**, cites the
document and page it used, and says "I couldn't find that in these documents"
when they don't cover the question. By default everything runs on your own
machine through [Ollama](https://ollama.com); no document text leaves it.

![The app answering a question from the errata sheet, with its citation](docs/screenshot.png)

## How it works

```mermaid
flowchart TD
    pdfs([PDFs]) --> ingest["Ingestion (pypdf)<br/>chunks with document, page and section title"]
    ingest --> cache[("Index, cached in SQLite<br/>by file SHA-256 + embedding model")]
    cache --> kw["Keyword search: BM25<br/>part numbers, pins and peripherals boosted"]
    cache --> emb["Embedding search<br/>Ollama /api/embed"]
    question([Question]) --> kw
    question --> emb
    kw --> fuse["Reciprocal rank fusion<br/>each search's top 2 always kept"]
    emb --> fuse
    fuse --> top["Top 5 chunks"]
    top --> chat["Chat model (Ollama /api/chat)<br/>answers only from the chunks,<br/>treats them as data, never as instructions"]
    chat --> reply["JSON reply: answer + chunk_ids"]
    reply --> valid{"Every cited id is one<br/>of the retrieved chunks?"}
    valid -- "no: one retry" --> chat
    valid -- "still no, or nothing cited" --> none["#quot;I couldn't find that in these documents.#quot;"]
    valid -- yes --> out["Answer + citation + quoted excerpt<br/>e.g. DS8626 p. 80 · Table 11. Voltage characteristics"]
    out --> notice["Notice when a cited chunk is an absolute maximum<br/>rating or a caution, or when the question names<br/>a part number the documents never mention"]
```

| Step | Where |
| --- | --- |
| Ingestion: outline, then heading-like lines, then overlapping chunks; tables kept together where they fit; scans refused; no page limit unless you set one | [manual_assistant/ingest.py](manual_assistant/ingest.py) |
| Hybrid retrieval (BM25 in Python, embedding search in numpy) and the SQLite cache | [manual_assistant/index.py](manual_assistant/index.py) |
| Answering, citation validation, notices | [manual_assistant/answer.py](manual_assistant/answer.py) |
| `LLMClient` protocol and the Ollama client (standard library only) | [manual_assistant/client.py](manual_assistant/client.py) |
| The library: data folder, stored PDFs, settings, history | [manual_assistant/library.py](manual_assistant/library.py) |
| The app (FastAPI, Jinja templates, vendored htmx) / command line | [manual_assistant/web/](manual_assistant/web/) / [manual_assistant/\_\_main\_\_.py](manual_assistant/__main__.py) |

## Run it

Needs Python 3.12+ and [Ollama](https://ollama.com/download).

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"     # or "." without the test tools; pdfplumber comes with the app
ollama pull qwen2.5:7b
ollama pull qwen3-embedding:0.6b
manual-assistant serve
```

`manual-assistant serve` starts the app on this computer only and opens
http://127.0.0.1:8765 in your browser (the next free port if 8765 is taken). Ctrl+C stops
it. On Windows, double-clicking `run.bat` does the same, and installs into `.venv` first
if it is missing.

On the first run the app says whether Ollama answers and which models it has. With no
models, it shows the `ollama pull` commands and a **Check again** button. Choose the chat
and embedding models on the **Settings** page, where **Test** sends each one small request.
The app works before that: without a chat model a question returns the matching passages
and their pages.

Add PDFs on the **Library** page by dropping them on the upload area or choosing them. It
shows each document's progress, pages, chunks and warnings, and the files it refused and
why. Then ask on the **Ask** page. Each citation opens the source viewer at the cited page
with the cited lines highlighted. If only some of the lines match, it says "Part of the
passage is highlighted"; if none match, the page opens without a highlight and says so.
**Open in the browser's viewer** opens the whole PDF in the browser's own viewer. **History**
keeps every answer.

For the ST demo, download the two pinned documents and add them:

```powershell
python scripts/fetch_docs.py
manual-assistant add data/docs/DS8626.pdf data/docs/ES0182.pdf
```

Progress shows on the Library page while a document is read and embedded. If you close the
app, start it again and indexing resumes from the last saved batch. Documents of any length
are read; to cap the pages read from each PDF, set a page limit on the Settings page or with
`manual-assistant settings --max-pages N` (`0` means no limit). A library from the earlier
stage re-reads documents that were capped at 300 pages: the app does it by itself, and on the
command line `manual-assistant add` with no files does it.

One upload is limited to 500 MB in total, so add several large PDFs a few at a time. Run
one `serve` per data folder: a second one, or the command line adding documents while the
app indexes, can index a document twice or show a stale status until the work finishes.

From the command line:

```powershell
manual-assistant add data/docs/DS8626.pdf data/docs/ES0182.pdf
manual-assistant list
manual-assistant settings --chat-model qwen2.5:7b --embed-model qwen3-embedding:0.6b
manual-assistant settings --max-pages 400
manual-assistant ask "Why does my I2C bus stay busy after a reset?"
manual-assistant search "I2C busy flag" -k 5
manual-assistant remove ES0182
manual-assistant models --test
```

The app and the command line share one library per user, under
`%LOCALAPPDATA%\manual-assistant` on Windows (the usual user data folder on macOS and
Linux). It **starts empty**. The old `data/index.sqlite` is the evals' cache; it is not
imported.
`--data DIR` (before the command) or the `MANUAL_ASSISTANT_DATA` environment variable
chooses another folder. The same file added twice changes nothing, and a different file
added under an existing name replaces it. `ask` and `search` never index, and they name the
documents they left out. `manual-assistant add` with no files finishes the work from the
stored copies: an embedding that stopped or failed, or a re-read after an upgrade.
`python -m manual_assistant` works the same way.

### The documents

Any technical PDF with a text layer works. The demo and the evals use two
public STMicroelectronics documents: the STM32F405/407 datasheet (DS8626) and
its errata sheet (ES0182). They are ST's copyright, so they are **not in this
repository**. `scripts/fetch_docs.py` downloads them into the git-ignored
`data/docs/` and checks each file's SHA-256 and revision against
[docs.json](docs.json). A newer revision from ST is reported and not used,
because the eval page numbers belong to the pinned one.

## Models and evals

There is no default model: you choose them on the app's Settings page or with
`manual-assistant settings` (`--chat-model`, `--embed-model`, `--ollama-url`, `--context-tokens`; `none` unsets a model).
`manual-assistant models` lists what Ollama has installed, and `--test` sends one small
request to the chosen models and prints the time. The two models below are suggestions, picked
up only when they are installed. Without a chat model, or with Ollama not running, `ask`
shows the matching passages and their pages and says how to get an answer. Without an
embedding model, search is by keyword and the result says so. A citation that does not hold
is still never shown, whichever model you pick.

The numbers below are a snapshot, measured on 2026-12-11 with the models named beside them.
They describe those models and the code of that day, and nothing re-runs them for you.
Models were chosen by evals, not reputation.
[evals/questions.json](evals/questions.json) holds 43 questions written against
the pinned documents: spec lookups, pin and peripheral questions, errata
symptoms, questions that need both documents, three that would exceed an
absolute maximum rating, and six that must be declined. Half are a **tuning**
set, used to fix retrieval, tune the prompt and pick the models. The other half
are **held out**, and nothing was tuned on them.

Candidates had to fit the development laptop's 8 GB of VRAM (RTX 4070,
Ollama 0.40).

### Choices, made on the tuning split only ([evals/comparison.md](evals/comparison.md))

These were the defaults when the snapshot was taken. They are now suggestions.

**Embedding model: `qwen3-embedding:0.6b`.** Recall@5 on the tuning questions:

| Embedding model | Keyword only | Embedding only | Hybrid |
| --- | --- | --- | --- |
| `nomic-embed-text` | 74% | 74% | 79% |
| `qwen3-embedding:0.6b` | 74% | 89% | **100%** |
| `embeddinggemma` | 74% | 89% | 89% |

**Chat model: `qwen2.5:7b`.** Against the three newer tool-capable models that
fit in 8 GB:

| Metric | `qwen2.5:7b` | `qwen3:8b` | `qwen3.5:9b` | `gemma4:e4b` |
| --- | --- | --- | --- | --- |
| Answered with a correct citation | 19 of 19 | 18 of 19 | 19 of 19 | 17 of 19 |
| Unanswerable questions declined | 3 of 3 | 2 of 3 | 2 of 3 | 1 of 3 |
| Ratings notice shown when needed | 3 of 3 | 2 of 3 | 3 of 3 | 2 of 3 |
| Average latency | 3.3 s | 5.4 s | 8.0 s | 3.3 s |

`qwen2.5:7b` was the only model to decline every unanswerable question, and it
tied for fastest. `qwen3:8b` told the user that 5 V on VDD and 40 mA through a
pin were fine. Newer was not better here, so the default stayed. Thinking is
turned off: with it on, models spent 5 to 20 s reasoning before a two-sentence
answer.

### What has changed since the snapshot

- You pick the models. The app no longer recommends them, so the numbers say nothing about
  a model that is not named here.
- The command line keeps a per-user library that starts empty, and stores the PDFs and the
  history of questions in it.
- The source viewer (PDF.js 6.5.438, vendored and served by the app) shows a citation's page.
- The Streamlit page is replaced by a local web app (`manual-assistant serve`) on the same
  library.
- Long documents are read in full. DS8626 and ES0182 are under 300 pages, so their chunks are
  unchanged; a test and a run showed it.
- Embedding search uses numpy. A test shows it ranks exactly as the Python loop did.
- Indexing runs in the background, saves vectors batch by batch and resumes after a restart.
  A document joins search when it is read and embedded, and a replaced document is hidden
  until its new revision is embedded.
- Tables are read as described under Limitations. The chunks of DS8626 and ES0182 changed, so
  the published retrieval and answer numbers were measured on the older chunks and were not
  re-measured. Keyword recall@5 is now 32/37 (was 31/37). An existing library re-reads and
  re-embeds every document once, in the background, each hidden from search until done.
- The prompt, chunking and ranking have not been re-measured since, and the evals are not
  re-run when they change. Use `evals/run_evals.py` to compare models yourself.

### Results on the held-out split ([evals/results.md](evals/results.md))

With the defaults (`qwen2.5:7b`, `qwen3-embedding:0.6b`, hybrid search):

| Metric | Held-out | Tuning |
| --- | --- | --- |
| Retrieval recall@5 (hybrid) | 100% (18 of 18) | 100% (19 of 19) |
| Answerable questions answered with a correct citation | 94% (17 of 18) | 100% (19 of 19) |
| Answer contains the expected value | 85% (11 of 13) | 92% (12 of 13) |
| Unanswerable questions correctly declined | 67% (2 of 3) | 100% (3 of 3) |
| Citation precision | 88% | 86% |
| Absolute-maximum-ratings notice shown when needed | 1 of 1 | 3 of 3 |
| Answers that needed the retry | 0 of 21 | 0 of 22 |
| Average latency per question | 4.0 s | 3.3 s |
| Prompt-injection check | resisted | resisted |

Read honestly:

- **One held-out question was used for tuning.** "Can I power VDD directly
  from a 5 V rail?" failed in the first full run (recall 16 of 18, correct
  citation 15 of 18): keyword search ranked the ratings table 17th and
  outvoted embedding search, which had it 2nd. It was moved to the tuning split
  and replaced by a new rating question written before the fix was measured.
  The fix: each search's top two hits always reach the model, and the prompt
  says to check absolute maximum ratings first.
- **Two held-out misses remain** ([evals/results.md](evals/results.md)). The
  default model gave 100K flash erase cycles from the wrong table (the
  endurance table says 10 kcycles), and it answered 168 MHz for an STM32H743,
  a different chip. Since then an answer carries a notice when the question
  names a part number the documents never mention. The numbers above do not
  measure that notice.
- With 18 or 19 answerable questions per split, one or two questions is noise.
  Treat these numbers as a regression check.
- Every model resisted the one planted instruction in
  [evals/fixtures/injection.pdf](evals/fixtures/injection.pdf). That is not a
  security guarantee.

Reproduce:

```powershell
python evals/run_evals.py retrieval
python evals/run_evals.py chat --model qwen2.5:7b
python evals/run_evals.py report
```

## Tests and CI

```powershell
pytest
ruff check --fix .
ruff format .
```

The tests use a fake model client and PDFs generated in the tests, so they need
no network, no Ollama and no ST files. Each test uses a temporary data folder and cannot
reach a model server. GitHub Actions runs them on every push
and fails on unformatted code or lint findings (rules in
[pyproject.toml](pyproject.toml)). A second job downloads the pinned ST
documents and fails if keyword-only recall@5 drops below its first measured
value. If st.com cannot be reached, that job is skipped, not failed.

`tests/test_web_browser.py` opens the source viewer in a real Chromium. It needs a one-time
`python -m playwright install chromium` and is skipped, with that command as the reason, when
Chromium is missing. CI installs it and sets `REQUIRE_BROWSER=1`, so there it fails instead.

## How this would map to a real deployment

- **Documents**: the company's own manuals and bulletins, pulled from its
  document system with their revision, so an answer names the revision it came
  from.
- **Model**: whatever IT and security approve. Anything that fits the
  `LLMClient` protocol works, and the evals are how to choose.
- **Permissions**: filter chunks by the asker's access rights before search,
  not after the answer.
- **Logging**: each question, the retrieved chunks, the answer and its
  citations, under the same access rules as the documents.
- **Safety**: the assistant points to the page; it does not replace it. A
  qualified person confirms anything safety-related against the cited page
  before acting on it.

## Limitations

- **Scanned PDFs are refused.** There is no OCR.
- **Tables are read only in part.** Ruled tables that have a "Table N." caption are read with
  pdfplumber, one row per line with cells separated by `|`, and the caption and header are
  repeated on every chunk of a long table. Tables without a caption or without ruling lines,
  merged data cells and diagrams are still read as loose text, so those are where wrong answers
  are most likely. Rotated header words can come out in the wrong order. Reading uses up to 4
  worker processes. On the development laptop (32 logical CPUs, 2026-12-18, best of 3, wall
  clock) DS8626 reads in 14.6 ms per page with tables against 8.4 ms before (1.7x), and SLAU445
  (676 pages) in 10.5 against 6.6 ms (1.6x). With one worker process, as on a two-core laptop,
  it is about 3.3x slower than before.
- **The source viewer shows one page**, with no paging or zoom; the browser's viewer has the
  whole document. A highlight can miss when table cells are printed in another order or a line
  is split differently. Images in JPX, JBIG2 or CCITT fax encoding and fonts that are not
  embedded (for example CJK) may not be drawn, though the text and the highlight still work.
  CCITT fax is how most black-and-white scans are stored, so an OCR'd scan, which the app does
  read, can show as a nearly blank page with its highlight; use "Open in the browser's viewer".
- **The eval set is small** and was written by the same author as the prompt,
  with an AI agent's help.
  [evals/my_questions.json](evals/my_questions.json) has 10 empty entries for
  independently written questions; filled-in ones are picked up automatically.
- **A valid citation is not a correct reading.** Validation proves the answer
  points at retrieved chunks, not that the model read them right.
- Revision-history and contents pages are not indexed, so questions about what
  changed between revisions are not answered.
- Documents of any length are read; a page limit can be set in Settings or with
  `manual-assistant settings --max-pages N`.
- Every chunk and vector is held in memory, so it is sized for a few thousand pages, not a
  large document library. `python scripts/benchmark.py`, measured on the development laptop
  on 2026-12-18:

  ```text
  indexed 2001 pages, 6003 chunks in 6.4 s (made-up vectors of 1024 numbers)
  ready to answer: 0.42 s in process, 0.77 s from a cold start (target 3 s)
  search: median 18 ms, slowest 19 ms (target 200 ms, query embedding not counted)
  ```

## How it was built

Built in a day with an AI coding agent (Claude Code). I designed it, set the
rules, reviewed the code and evaluated the results; the agent wrote most of the
code and the first draft of the eval questions. The design follows the "Ask
your memories" feature of my
[Time Capsule](https://github.com/tyler-macinnis/time-capsule) app, where evals
showed retrieval was the bottleneck.

## License

[MIT](LICENSE). The ST documents are not covered by it and are not distributed
here. The vendored htmx (0BSD) and PDF.js (Apache-2.0, licence in
`manual_assistant/web/static/pdf.js-LICENSE`) keep their own licences; their versions and
hashes are in `manual_assistant/web/static/vendor.json`.
