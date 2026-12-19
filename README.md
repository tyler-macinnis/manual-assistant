# Manual assistant

[![CI](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml)

An app for asking questions of your technical PDFs (datasheets, errata sheets, manuals). It
answers **only from those documents**, cites the document and page it used, and says "I
couldn't find that in these documents" when they don't cover the question. It runs on your
own computer, in your browser, with models from [Ollama](https://ollama.com); no document text
leaves the machine unless you point it at an Ollama on another one.

![The app answering a question from the errata sheet, with its citation](docs/screenshot.png)

## Install

### Windows: the zip

1. Download `manual-assistant-0.2.0-windows.zip` from
   [Releases](https://github.com/tyler-macinnis/manual-assistant/releases) once v0.2.0 is
   published. It is about 57 MB.
2. Right-click it, **Extract All**, and open the folder it makes.
3. Double-click `manual-assistant.exe`. The app opens in your browser.

No installer and no admin rights. The zip is not code-signed, so Windows warns about it:

- **SmartScreen** says "Windows protected your PC". Click **More info**, then **Run anyway**.
- **Smart App Control**, where it is on, may block unsigned apps outright. Use the developer
  route below instead.
- To check the download, compare its SHA-256 with `SHA256SUMS.txt` on the same release:
  `Get-FileHash manual-assistant-0.2.0-windows.zip` in PowerShell.

A console window stays open while the app runs. It shows the address, the version and the data
folder. Closing that window, or Ctrl+C in it, stops the app. The app uses port 8765, or the
next free one: a second copy started while the first runs takes the next port. If the app
cannot start (a data folder it cannot write, every port taken), the window shows why and waits
for Enter.

### Any system: the developer route

Needs Python 3.12 or newer, and [pipx](https://pipx.pypa.io) or
[uv](https://docs.astral.sh/uv/):

```powershell
pipx install git+https://github.com/tyler-macinnis/manual-assistant@v0.2.0
# or
uv tool install git+https://github.com/tyler-macinnis/manual-assistant@v0.2.0

manual-assistant serve
```

To upgrade, run the same install command with the new version's tag and `--force`. From a
clone, for development: `pip install -e ".[dev]"` in a virtual environment.

`manual-assistant selftest` checks an install: it reads a generated PDF, with tables, and asks
it one question through the app, with a built-in stand-in for the model. It touches no data
folder and no model server. `manual-assistant --version` prints the version.

## Ollama and the models

Ollama and the models are not bundled. Install [Ollama](https://ollama.com/download)
yourself. On the first run the app says whether Ollama answers and which models it has. With
no models it shows the commands to install two, for example:

```powershell
ollama pull qwen2.5:7b
ollama pull qwen3-embedding:0.6b
```

and a **Check again** button. When these two are installed and you have chosen nothing, the
app pre-selects them. On the **Settings** page you can choose other models, or "(none)" to
turn one off, and **Test** sends each one small request and shows the time it took or the
error. Settings also holds the Ollama address and the context size. The evals below say how
the two did.

The app works before any model is chosen. Without a chat model, or with Ollama not running, a
question returns the matching passages and their pages, with a note on how to get an answer.
Without an embedding model, search is by keyword only and the result says so.

## Adding documents

Add PDFs on the **Library** page: drop them on the upload area or choose them. One upload is
limited to 500 MB in total, so add several large PDFs a few at a time. A file that is not a
PDF is refused, and so is a scan with no text layer (there is no OCR); the page lists what was
refused and why. The same file added twice changes nothing, and a different file under an
existing name replaces it.

The page shows each document's progress while it is read and embedded, then its pages, chunks
and warnings. A document joins search once it is read and embedded; the others stay
searchable meanwhile. If you close the app in the middle, indexing resumes from the last saved
batch when you start it again. Documents of any length are read; to cap the pages read from
each PDF, set a page limit in Settings.

## Asking and reading the answer

Ask on the **Ask** page. An answer carries one or more citations, such as
`DS8626 p. 80 · Table 11. Voltage characteristics`, with the lines it relied on. An answer
whose citations do not check out is never shown, whichever model you chose.

- **The source viewer.** A citation opens the cited page with the cited lines highlighted. If
  only some lines match, it says "Part of the passage is highlighted"; if none match, the page
  opens without a highlight and says so, with the lines shown above it.
- **Open in the browser's viewer** opens the whole PDF in the browser's own viewer.
- **Notices** appear when a cited passage is an absolute maximum rating or a caution, and when
  the question names a part number the documents never mention.
- **"I couldn't find that in these documents."** means the documents, as retrieved, do not
  answer it, or the model's reply did not cite them properly after one retry.
- **Passages only.** With no chat model, or Ollama stopped or the model removed, you get the
  matching passages and a message that names the fix (Settings, or `ollama pull`).
- **Keyword only.** When there is no embedding model, its request fails, or a new embedding
  model's vectors are still being built, the result says search was by keyword only.

**History** keeps every question and answer, from the app and the command line, until you
press **Clear history**. Removing documents does not clear it.

## Your data

The app and the command line share one library per user:

| System | Data folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\manual-assistant` |
| macOS | `~/Library/Application Support/manual-assistant` |
| Linux | `~/.local/share/manual-assistant` |

The `MANUAL_ASSISTANT_DATA` environment variable, or `--data DIR` before a command, picks
another folder. The library starts empty. [SECURITY.md](SECURITY.md) says what is stored there.

- **Upgrading the zip:** close the app, extract the new zip to a new folder, start it, and
  delete the old folder. The library is in the data folder, not the app folder, so it stays.
- **Backups:** before an upgrade changes the format of `library.sqlite`, the app copies it to
  `backups\` in the data folder, named by time and old format version, and keeps the newest 3.
  To go back: close the app, copy a backup over `library.sqlite`, and start the older version.
- **Removing the app:** delete the app folder (or `pipx uninstall manual-assistant`). That
  leaves the data folder, `%LOCALAPPDATA%\manual-assistant` on Windows; delete it to remove the
  library too.

## The command line

The zip's `manual-assistant.exe` takes the same commands from a terminal in its folder.

```powershell
manual-assistant add DS8626.pdf ES0182.pdf   # with no files: finish indexing the stored copies
manual-assistant list                        # the documents and the data folder
manual-assistant remove ES0182
manual-assistant search "I2C busy flag" -k 5
manual-assistant ask "Why does my I2C bus stay busy after a reset?"
manual-assistant models --test               # installed models; --test tries the chosen ones
manual-assistant settings --chat-model qwen2.5:7b --embed-model qwen3-embedding:0.6b
manual-assistant settings --max-pages 400    # 0 = no limit; "none" unsets a model
manual-assistant selftest
manual-assistant --version
```

`ask` and `search` never index, and they name the documents they left out. Run one app per
data folder: a second one, or the command line adding documents while the app indexes, can
index a document twice or show a stale status until the work finishes.

## How it works

```mermaid
flowchart TD
    pdfs([PDFs]) --> ingest["Ingestion (pypdf, pdfplumber for tables)<br/>chunks with document, page and section title"]
    ingest --> cache[("Library, in SQLite<br/>chunks by file SHA-256, vectors by embedding model")]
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
| Ingestion: outline, then heading-like lines, then overlapping chunks; tables read with pdfplumber; scans refused | [manual_assistant/ingest.py](manual_assistant/ingest.py) |
| Hybrid retrieval (BM25 in Python, embedding search in numpy) | [manual_assistant/index.py](manual_assistant/index.py) |
| Answering, citation validation, notices | [manual_assistant/answer.py](manual_assistant/answer.py) |
| `LLMClient` protocol and the Ollama client (standard library only) | [manual_assistant/client.py](manual_assistant/client.py) |
| The library: data folder, stored PDFs, settings, history, backups | [manual_assistant/library.py](manual_assistant/library.py) |
| The app (FastAPI, Jinja templates, vendored htmx and PDF.js) / command line | [manual_assistant/web/](manual_assistant/web/) / [manual_assistant/\_\_main\_\_.py](manual_assistant/__main__.py) |
| The self-test / the Windows build | [manual_assistant/selftest.py](manual_assistant/selftest.py) / [packaging/](packaging/), [scripts/package.py](scripts/package.py) |

### The documents

Any technical PDF with a text layer works. The evals use two
public STMicroelectronics documents: the STM32F405/407 datasheet (DS8626) and
its errata sheet (ES0182). They are ST's copyright, so they are **not in this
repository**. From a clone, `python scripts/fetch_docs.py` downloads them into the git-ignored
`data/docs/` and checks each file's SHA-256 and revision against
[docs.json](docs.json). A newer revision from ST is reported and not used,
because the eval page numbers belong to the pinned one.

## Models and evals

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

- You pick the models; the app only pre-selects qwen2.5:7b and qwen3-embedding:0.6b when they
  are installed. The numbers say nothing about a model that is not named here.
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
- Tables are read as described under Limitations. The chunks of DS8626 and ES0182 changed, so
  the published retrieval and answer numbers were measured on the older chunks and were not
  re-measured. Keyword recall@5 is now 32/37 (was 31/37). An existing library re-reads and
  re-embeds every document once, in the background, each hidden from search until done.
- It is an installable app: a Windows zip and a pipx or uv install, with a self-test, a backup
  of the library before an upgrade changes its format, and clearer messages when Ollama stops,
  a model is removed or the data folder is read-only. Answering is unchanged.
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
  [evals/fixtures/injection.pdf](evals/fixtures/injection.pdf), made by
  [evals/make_fixture.py](evals/make_fixture.py). That is not a
  security guarantee.

Reproduce, from a clone with the pinned documents fetched:

```powershell
python evals/run_evals.py retrieval
python evals/run_evals.py chat --model qwen2.5:7b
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
no Ollama and no ST files. Each test uses a temporary data folder and cannot reach a model
server. `tests/test_web_browser.py` opens the source viewer in a real Chromium; it needs a
one-time `python -m playwright install chromium` and is skipped, with that command as the
reason, when Chromium is missing.

Before a release, run the checks in [docs/MANUAL-CHECKS.md](docs/MANUAL-CHECKS.md). They need
a clean Windows machine and cover what the tests cannot.

GitHub Actions runs on every push:

- lint and format checks (rules in [pyproject.toml](pyproject.toml));
- the tests on Ubuntu with Python 3.12 and 3.14 and on Windows with 3.14, with the browser
  test required (`REQUIRE_BROWSER=1`);
- the Windows zip: `manual-assistant selftest` on a normal install, then
  `python scripts/package.py`, which builds the zip, runs the self-test inside the frozen build
  (so a module left out of the bundle fails the job), and builds the wheel. The zip is kept as
  a 7-day artifact; nothing is published;
- a keyword-recall check on the pinned ST documents, skipped (not failed) if st.com cannot be
  reached.

A tag such as `v0.2.0` runs the release workflow: on Windows it runs the tests, then
`scripts/package.py`, which refuses a tag that does not match the version or a version with no
CHANGELOG entry; a separate job then attaches the zip, the wheel and `SHA256SUMS.txt` to a
GitHub release. See [CHANGELOG.md](CHANGELOG.md).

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

## Limitations

- **Scanned PDFs are refused.** There is no OCR.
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
  [evals/my_questions.json](evals/my_questions.json) has 10 empty entries for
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

- **The zip is Windows only and not code-signed**, so SmartScreen warns and Smart App Control
  may block it. It is about 57 MB. On macOS and Linux, use the developer route.
- Closing the console window stops the app at once. Nothing saved is lost: indexing resumes
  from its last saved batch, and a question in flight is simply not answered.

## How it was built

The prototype was built in a day with an AI coding agent (Claude Code), and turned into this
app the same way. I designed it, set the rules, reviewed the code and evaluated the results;
the agent wrote most of the code and the first draft of the eval questions. The design follows
the "Ask your memories" feature of my
[Time Capsule](https://github.com/tyler-macinnis/time-capsule) app, where evals
showed retrieval was the bottleneck.

## License

[MIT](LICENSE). The ST documents are not covered by it and are not distributed
here. The vendored htmx (0BSD) and PDF.js (Apache-2.0, licence in
`manual_assistant/web/static/pdf.js-LICENSE`) keep their own licences; their versions and
hashes are in `manual_assistant/web/static/vendor.json`. The Windows zip also carries Python
and the libraries the app uses: their licences are in `_internal\*.dist-info` and
`_internal\python-LICENSE.txt`, and the app's own licence is `LICENSE.txt` beside the exe.
