# Development

How the app works, how it was evaluated, and how to test and release it. The
[README](../README.md) is for people who use the app.

## From a clone

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
manual-assistant serve
```

## The data folder

The `MANUAL_ASSISTANT_DATA` environment variable, or `--data DIR` before a command, picks
another folder. The library starts empty. [SECURITY.md](../SECURITY.md) says what is stored there.

- **Updating:** the installed app updates itself from the notice on its pages (see "Updates"
  below). For the single exe: close the app, download the new exe, start it, and delete the
  old one. The library is in the data folder, not beside the exe, so it stays.
- **Backups:** before an upgrade changes the format of `library.sqlite`, the app copies it to
  `backups\` in the data folder, named by time and old format version, and keeps the newest 3.
  To go back: close the app, copy a backup over `library.sqlite`, and start the older version.
- **Removing the app:** uninstall it from Windows' installed apps, or delete the single exe
  (or `pipx uninstall manual-assistant`). That leaves the data folder,
  `%LOCALAPPDATA%\manual-assistant` on Windows; delete it to remove the library too.

## The command line

```powershell
manual-assistant add DS8626.pdf ES0182.pdf   # with no files: finish indexing the stored copies
manual-assistant list                        # the documents and the data folder
manual-assistant remove ES0182
manual-assistant search "I2C busy flag" -k 5
manual-assistant ask "Why does my I2C bus stay busy after a reset?"
manual-assistant models --test               # llama.cpp's models; --test tries the chosen ones
manual-assistant settings --chat-model qwen2.5-7b --embed-model qwen3-embedding-0.6b
manual-assistant settings --ocr-model qwen4-35b-a3b            # reads scans; none by default
manual-assistant settings --server-url http://127.0.0.1:8080   # where llama-server answers
manual-assistant settings --max-pages 400    # 0 = no limit; "none" unsets a model
manual-assistant selftest
manual-assistant --version
```

`ask` and `search` never index, and they name the documents they left out. Run one app per
data folder: a second one, or the command line adding documents while the app indexes, can
index a document twice or show a stale status until the work finishes.

## Limitations in detail

- **Scanned PDFs are read by a model, or refused.** A PDF with almost no text (under 20
  characters per page on average) counts as a scan. Without an OCR model it is refused.
  - A PDF that mixes scanned and text pages is not handled: with enough text it is read as a
    text PDF and its scanned pages are skipped without a warning; with too little, every page
    goes to the model.
  - The model can misread or invent text, so an answer that cites a scan carries a notice.
    `qwen4-35b-a3b` did well in our tests; `gemma4-e4b-it-qat` invented table rows.
  - Handwriting is not tested. The source viewer cannot highlight a scan.
  - A page whose reply is cut off, or that cannot be drawn, is tried twice, then left out with a
    warning on the document.
- **Tables are read only in part.** Ruled tables that have a "Table N." caption are read with
  pdfplumber, one row per line with cells separated by `|`, and the caption and header are
  repeated on every chunk of a long table. Tables without a caption or without ruling lines,
  merged data cells and diagrams are still read as loose text, so those are where wrong answers
  are most likely. Rotated header words can come out in the wrong order. Reading uses up to 4
  worker processes. On the development laptop (32 logical CPUs, 2026-12-18, best of 3, wall
  clock) DS8626 reads in 14.6 ms per page with tables against 8.4 ms without table reading
  (1.7x), and SLAU445
  (a 676-page TI user's guide, used only as a long test document) in 10.5 against 6.6 ms
  (1.6x). With one worker process (a single-CPU machine) it is about 3.3x slower than before.
- **The source viewer shows one page**, with no paging or zoom; the browser's viewer has the
  whole document. A highlight can miss when table cells are printed in another order or a line
  is split differently. Images in JPX, JBIG2 or CCITT fax encoding and fonts that are not
  embedded (for example CJK) may not be drawn, though the text and the highlight still work.
  CCITT fax is how most black-and-white scans are stored, so an OCR'd scan, which the app does
  read, can show as a nearly blank page with its highlight; use "Open in the browser's viewer".
- **The eval set is small** and was written by the same author as the prompt,
  with an AI agent's help.
  [evals/my_questions.json](../evals/my_questions.json) has 10 empty entries for
  independently written questions; filled-in ones are picked up automatically.
- **A valid citation is not a correct reading.** Validation proves the answer
  points at retrieved chunks, not that the model read them right.
- Revision-history and contents pages are not indexed, so questions about what
  changed between revisions are not answered.
- Every chunk and vector is held in memory, so it is sized for a few thousand pages, not a
  large document library. `python scripts/benchmark.py`, measured on the development laptop
  on 2026-12-18:

  ```text
  indexed 2001 pages, 6003 chunks in 6.4 s (made-up vectors of 1024 numbers)
  ready to answer: 0.42 s in process, 0.77 s from a cold start (target 3 s: start to first answer)
  search: median 18 ms, slowest 19 ms (target 200 ms, an interactive search; query embedding
  not counted)
  ```

- **The installer and the exe are Windows only and not code-signed**, so SmartScreen warns
  and Smart App Control may block them. On macOS and Linux, use the developer route.
- **Only the installed copy updates itself.** The single exe and a pipx install are told that
  a newer version exists and where to get it.
- Closing the console window stops the app at once. Nothing saved is lost: indexing resumes
  from its last saved batch, and a question in flight is simply not answered.

## How it works

```mermaid
flowchart TD
    pdfs([PDFs]) --> ingest["Ingestion (pypdf, pdfplumber for tables;<br/>scans: page images read by the OCR model)<br/>chunks with document, page and section title"]
    ingest --> cache[("Library, in SQLite<br/>chunks by file SHA-256, vectors by embedding model")]
    cache --> kw["Keyword search: BM25<br/>part numbers, pins and peripherals boosted"]
    cache --> emb["Embedding search<br/>llama.cpp /v1/embeddings"]
    question([Question]) --> kw
    question --> emb
    kw --> fuse["Reciprocal rank fusion<br/>each search's top 2 always kept"]
    emb --> fuse
    fuse --> top["Top 5 chunks"]
    top --> chat["Chat model (llama.cpp /v1/chat/completions)<br/>answers only from the chunks,<br/>treats them as data, never as instructions"]
    chat --> reply["JSON reply: answer + chunk_ids"]
    reply --> valid{"Every cited id is one<br/>of the retrieved chunks?"}
    valid -- "no: one retry" --> chat
    valid -- "still no, or nothing cited" --> none["#quot;I couldn't find that in these documents.#quot;"]
    valid -- yes --> out["Answer + citation + quoted excerpt<br/>e.g. DS8626 p. 80 · Table 11. Voltage characteristics"]
    out --> notice["Notice when a cited chunk is an absolute maximum<br/>rating or a caution, or when the question names<br/>a part number the documents never mention"]
```

| Step | Where |
| --- | --- |
| Ingestion: outline, then heading-like lines, then overlapping chunks; tables read with pdfplumber | [manual_assistant/ingest.py](../manual_assistant/ingest.py) |
| Scans: drawing a page, and the instruction the OCR model gets | [manual_assistant/ocr.py](../manual_assistant/ocr.py) |
| Hybrid retrieval (BM25 in Python, embedding search in numpy) | [manual_assistant/index.py](../manual_assistant/index.py) |
| Answering, citation validation, notices | [manual_assistant/answer.py](../manual_assistant/answer.py) |
| `LLMClient` protocol and the llama.cpp client (standard library only) | [manual_assistant/client.py](../manual_assistant/client.py) |
| The library: data folder, stored PDFs, settings, history, backups | [manual_assistant/library.py](../manual_assistant/library.py) |
| The app (FastAPI, Jinja templates, vendored htmx and PDF.js) / command line | [manual_assistant/web/](../manual_assistant/web/) / [manual_assistant/\_\_main\_\_.py](../manual_assistant/__main__.py) |
| The update check and the installer's download / the notice and the Update button | [manual_assistant/updates.py](../manual_assistant/updates.py) / [manual_assistant/web/update_page.py](../manual_assistant/web/update_page.py) |
| The self-test / the Windows build and installer | [manual_assistant/selftest.py](../manual_assistant/selftest.py) / [packaging/](../packaging/), [scripts/package.py](../scripts/package.py) |

### Scans

`Library.add()` calls no model, so a scan is stored with the status `ocr`. `process()` reads
scans last, one page at a time: `ocr.draw()` draws the page with pdfium at 200 dpi, in grey, as
a JPEG; the model transcribes it; and the text is saved in `ocr_pages`, keyed by file, page,
model and instruction version. A new upload, a removal, a saved setting or a stop interrupts it
before the next page, and the next run goes on from there. When every page is there, `read_ocr()`
turns "Table N." captions with " | " rows into tables, and the rest is the same code as for a
text PDF.

A finished scan is never read again: a new chunker version, instruction or OCR model uses the
saved pages. An unfinished one starts again under another model, so that no document mixes two.

Tried on 2026-12-21 on the development laptop, with `qwen4-35b-a3b` for OCR, `qwen2.5-7b` for
answers and a `llama-server` that keeps two models loaded: DS8626 pages 1, 56, 81, 112 and 185
as an image-only PDF took 59 to 111 s per page, the first with the model's load. Four questions
about values in its tables were answered correctly. A question asked while a page was being
read took 13 to 15 s, against 2 s with nothing else running, and the page still finished.
That is one small test, not an eval.

### The documents

Any technical PDF with a text layer works, and a scan when an OCR model is chosen. The evals use two
public STMicroelectronics documents: the STM32F405/407 datasheet (DS8626) and
its errata sheet (ES0182). They are ST's copyright, so they are **not in this
repository**. From a clone, `python scripts/fetch_docs.py` downloads them into the git-ignored
`data/docs/` and checks each file's SHA-256 and revision against
[docs.json](../docs.json). A newer revision from ST is reported and not used,
because the eval page numbers belong to the pinned one.

## Models and evals

The numbers below are a snapshot, measured on 2026-12-11 with the models named beside them.
They describe those models and the code of that day, and nothing re-runs them for you.
Models were chosen by evals, not reputation.
[evals/questions.json](../evals/questions.json) holds 43 questions written against
the pinned documents: spec lookups, pin and peripheral questions, errata
symptoms, questions that need both documents, three that would exceed an
absolute maximum rating, and six that must be declined. Half are a **tuning**
set, used to fix retrieval, tune the prompt and pick the models. The other half
are **held out**, and nothing was tuned on them.

Candidates had to fit the development laptop's 8 GB of VRAM (RTX 4070,
Ollama 0.40).

### Choices, made on the tuning split only ([evals/comparison.md](../evals/comparison.md))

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

- The app talks to llama.cpp's `llama-server`, through its OpenAI API, and no longer to
  Ollama. The numbers were measured through Ollama, with its builds `qwen2.5:7b` and
  `qwen3-embedding:0.6b`, and were not re-measured. With llama.cpp the server, not the app,
  sets the context size and whether a model thinks, and a passage longer than the embedding
  model's context is refused where Ollama cut it short.
- You pick the models; the app only pre-selects the ones named `qwen2.5-7b` and
  `qwen3-embedding-0.6b` when llama.cpp offers them (the README sets them up under those
  names). The numbers say nothing about a model that is not named here.
- The command line keeps a per-user library that starts empty, and stores the PDFs and the
  history of questions in it.
- The source viewer (PDF.js 6.5.438, vendored and served by the app) shows a citation's page.
- The Streamlit page is replaced by a local web app (`manual-assistant serve`) on the same
  library.
- Long documents are read in full. Version 0.1.0 read at most 300 pages of a PDF. DS8626 and
  ES0182 are under 300 pages, so their chunks are unchanged; a test and a run showed it.
- Embedding search uses numpy. A test shows it ranks exactly as the Python loop did.
- Indexing runs in the background, saves vectors batch by batch and resumes after a restart.
  A document joins search when it is read and embedded, and a replaced document is hidden
  until its new revision is embedded.
- Scanned PDFs can be read by a model. The chunks of PDFs with a text layer are unchanged. No
  eval covers OCR.
- Tables are read as described under Limitations. The chunks of DS8626 and ES0182 changed, so
  the published retrieval and answer numbers were measured on the older chunks and were not
  re-measured. Keyword recall@5 is now 32/37 (was 31/37). An existing library re-reads and
  re-embeds every document once, in the background, each hidden from search until done.
- It is an installable app: a Windows zip and a pipx or uv install, with a self-test, a backup
  of the library before an upgrade changes its format, and clearer messages when the model server stops,
  a model is removed or the data folder is read-only. Answering is unchanged.
- The prompt, chunking and ranking have not been re-measured since, and the evals are not
  re-run when they change. Use `evals/run_evals.py` to compare models yourself.

### Results on the held-out split ([evals/results.md](../evals/results.md))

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
- **Two held-out misses remain** ([evals/results.md](../evals/results.md)). The
  default model gave 100K flash erase cycles from the wrong table (the
  endurance table says 10 kcycles), and it answered 168 MHz for an STM32H743,
  a different chip. Since then an answer carries a notice when the question
  names a part number the documents never mention. The numbers above do not
  measure that notice.
- With 18 or 19 answerable questions per split, one or two questions is noise.
  Treat these numbers as a regression check.
- Every model resisted the one planted instruction in
  [evals/fixtures/injection.pdf](../evals/fixtures/injection.pdf), made by
  [evals/make_fixture.py](../evals/make_fixture.py). That is not a
  security guarantee.

To compare models yourself, from a clone with the pinned documents fetched and `llama-server`
running; the names are the ones your `models.ini` gives the models:

```powershell
python evals/run_evals.py retrieval --embed-models qwen3-embedding-0.6b
python evals/run_evals.py chat --model qwen2.5-7b
python evals/run_evals.py report
```

## Tests and CI

```powershell
pip install -e ".[dev]"
pytest
ruff check --fix .
ruff format .
```

The tests use a fake model client and PDFs generated in the tests, so they need no network,
no model server and no ST files. Each test uses a temporary data folder and cannot reach a model
server. `tests/test_web_browser.py` opens the source viewer in a real Chromium; it needs a
one-time `python -m playwright install chromium` and is skipped, with that command as the
reason, when Chromium is missing.

GitHub Actions runs CI on every pull request and every push to main (other branches can be run
by hand from the Actions tab). It has two jobs:

- **ubuntu**, on Python 3.12: lint and format checks (rules in
  [pyproject.toml](../pyproject.toml)), the tests with the browser test required
  (`REQUIRE_BROWSER=1`), and a keyword-recall check on the pinned ST documents, skipped (not
  failed) if st.com cannot be reached;
- **windows**, on Python 3.14: the tests, `manual-assistant selftest` on a normal install, then
  `python scripts/package.py`, which builds the exe, runs the self-test inside the frozen build
  (so a module left out of the bundle fails the job), and builds the installer and the wheel.
  The installer and the exe are kept as 7-day artifacts; nothing is published.

A tag such as `v0.2.0` runs the release workflow: on Windows it runs the tests, then
`scripts/package.py`, which refuses a tag that does not match the version or a version with no
CHANGELOG entry; a separate job then attaches the installer, the exe, the wheel and
`SHA256SUMS.txt` to a GitHub release. See [CHANGELOG.md](../CHANGELOG.md).

### Updates

The installer is built with [Inno Setup](https://jrsoftware.org/isinfo.php) from
[packaging/manual-assistant.iss](../packaging/manual-assistant.iss). It is a build tool, not
part of the app; the GitHub Windows image has it, and a local build needs
`winget install JRSoftware.InnoSetup`. Its licence allows distributing the installers it makes.

`manual-assistant serve` asks GitHub's releases API for the latest release once, on a thread,
unless Settings has turned that off. A newer version puts a notice on every page. In a copy
the installer installed (it has `unins000.exe` beside the exe), **Update now**:

1. downloads `manual-assistant-Setup-VERSION.exe` from the release into a new folder of its
   own in the user's temp folder, and keeps it only if its size and SHA-256 are the ones
   GitHub lists for it;
2. starts it with `/SILENT /SUPPRESSMSGBOXES /NORESTART /LOG=<data folder>\update.log`;
3. stops the server, as Ctrl+C does, so the exe can be replaced. Setup closes whatever is
   left of the app, replaces the exe and starts it again.

A release must therefore always carry an installer with exactly that name: `package.py` fails
without one, and a test ties the name in the `.iss` to the one the app looks for. Never change
the `AppId` in the `.iss`: it is how a new installer finds the copy to replace.

To try an update without a release, build an older-numbered copy whose `LATEST` and
`DOWNLOADS` in `updates.py` point at a local server that serves the same JSON shape and a
newer installer.

## Using it in an organisation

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

## How it was built

The prototype was built in a day with an AI coding agent (Claude Code), and turned into this
app the same way. I designed it, set the rules, reviewed the code and evaluated the results;
the agent wrote most of the code and the first draft of the eval questions. The design follows
the "Ask your memories" feature of my
[Time Capsule](https://github.com/tyler-macinnis/time-capsule) app, where evals
showed retrieval was the bottleneck.
