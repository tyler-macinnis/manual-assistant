# Manual assistant

[![CI](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml)

A small, honest prototype. You load technical PDFs (datasheets, errata sheets,
manuals) and ask questions. It answers **only from those documents**, cites the
document and page it used, and says "I couldn't find that in these documents"
when they don't cover the question. By default everything runs on your own
machine through [Ollama](https://ollama.com); no document text leaves it.

![The app answering a question from the errata sheet, with its citation](docs/screenshot.png)

## How it works

```text
PDFs ──► ingestion (pypdf) ──► chunks with document, page and section title
                                   │
                                   ▼
                 index, cached in SQLite by file SHA-256 + embedding model
                   ├─ keyword: BM25, part numbers / pins / peripherals boosted
                   └─ embeddings (Ollama /api/embed)
                                   │  reciprocal rank fusion; each search's top 2 kept
question ─────────────────────────►▼
                            top 5 chunks
                                   ▼
        chat model (Ollama /api/chat), told to answer only from the chunks
        and to treat them as data, never as instructions
                                   ▼
            JSON {"answer": "...", "chunk_ids": ["DS8626:103"]}
                                   ▼
   validation: every cited id must be one of the retrieved chunks; one retry;
   otherwise, or with no citation: "I couldn't find that in these documents."
                                   ▼
   answer + "DS8626 p. 80 · Table 11. Voltage characteristics" + quoted excerpt
   + a notice when a cited chunk is an absolute maximum rating or a caution
```

| Step | Where |
| --- | --- |
| Ingestion: outline, then heading-like lines, then overlapping chunks; tables kept together where they fit; scans refused; 300-page cap | [manual_assistant/ingest.py](manual_assistant/ingest.py) |
| Hybrid retrieval and the SQLite cache | [manual_assistant/index.py](manual_assistant/index.py) |
| Answering, citation validation, notices | [manual_assistant/answer.py](manual_assistant/answer.py) |
| `LLMClient` protocol and the Ollama client (standard library only) | [manual_assistant/client.py](manual_assistant/client.py) |
| Streamlit UI / command line | [app.py](app.py) / [manual_assistant/\_\_main\_\_.py](manual_assistant/__main__.py) |

## Run it

Needs Python 3.12+ and [Ollama](https://ollama.com/download).

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[ui,dev]"
ollama pull qwen2.5:7b
ollama pull qwen3-embedding:0.6b
python scripts/fetch_docs.py
streamlit run app.py
```

After that first setup, double-clicking `run.bat` starts the app on Windows (it
also creates `.venv` and installs the app if they are missing).

In the app, click **Load the ST documents** (or upload your own PDFs), wait for
the index, and ask. The first load reads and embeds the PDFs; after that the
index comes from `data/index.sqlite`.

From the command line:

```powershell
python -m manual_assistant index data/docs/DS8626.pdf data/docs/ES0182.pdf
python -m manual_assistant ask "Why does my I2C bus stay busy after a reset?"
```

### The documents

The app works with any technical PDF that has a text layer: upload your own in
the app or pass them to `index`. The STM32F405/407 documents are only the test
set. The demo and the evals use two public STMicroelectronics documents, the
datasheet (DS8626) and the device errata sheet (ES0182), and the eval numbers
below apply to those two.
They are ST's copyrighted documents, so they are **not in this repository**.
`scripts/fetch_docs.py` downloads them from st.com into the git-ignored
`data/docs/` and checks each file's SHA-256 and revision against
[docs.json](docs.json). If ST has published a newer revision, the script says
so and does not use it, because the eval page numbers belong to the pinned one.

## Models and evals

Models were chosen by evals, not reputation. There are 43 questions written in
our own words against the pinned documents ([evals/questions.json](evals/questions.json)):
spec lookups, pin and peripheral questions, symptoms the errata sheet answers,
questions that need both documents, three that would exceed an absolute maximum
rating, and six that must be declined (prices, another chip, topics the
documents don't cover). They are split in half: a **tuning** set, used to fix
retrieval, tune the prompt and pick the models, and a **held-out** set that
nothing was tuned on.

Development machine: laptop RTX 4070 (8 GB VRAM), 64 GB RAM, Ollama 0.40, so
candidates had to fit in 8 GB.

### Choices, made on the tuning split only ([evals/comparison.md](evals/comparison.md))

**Embedding model: `qwen3-embedding:0.6b`.** Recall@5 on the tuning questions:

| Embedding model | Keyword only | Embedding only | Hybrid |
| --- | --- | --- | --- |
| `nomic-embed-text` | 74% | 74% | 79% |
| `qwen3-embedding:0.6b` | 74% | 89% | **100%** |
| `embeddinggemma` | 74% | 89% | 89% |

**Chat model: `qwen2.5:7b`** (the baseline). The shortlist from
ollama.com's tool-capable models that fit 8 GB was `qwen3:8b`, `qwen3.5:9b`
and `gemma4:e4b`; `gpt-oss:20b` (14 GB) does not fit. On the tuning split:

| Metric | `qwen2.5:7b` | `qwen3:8b` | `qwen3.5:9b` | `gemma4:e4b` |
| --- | --- | --- | --- | --- |
| Answered with a correct citation | 19 of 19 | 18 of 19 | 19 of 19 | 17 of 19 |
| Unanswerable questions declined | 3 of 3 | 2 of 3 | 2 of 3 | 1 of 3 |
| Ratings notice shown when needed | 3 of 3 | 2 of 3 | 3 of 3 | 2 of 3 |
| Average latency | 3.3 s | 5.4 s | 8.0 s | 3.3 s |

`qwen2.5:7b` was the only model to decline every unanswerable question, and
it tied for fastest. `qwen3.5:9b` got one more expected value right but
answered a question it should have declined and took more than twice as long.
`qwen3:8b` told the user that 5 V on VDD and 40 mA through a pin were fine.
Newer was not better here, so the default stayed. Thinking is turned off for
the models that have it; with it on they spent 5 to 20 s reasoning before a
two-sentence answer.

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

- **One held-out question was used for tuning, and says so.** In the first
  full run the held-out question "Can I power VDD directly from a 5 V rail?"
  failed: keyword search ranked the voltage ratings table 17th, and rank fusion
  let that outvote embedding search, which had it 2nd. Fixing it meant tuning
  on it, so it was moved to the tuning split and replaced in the held-out set
  by a new rating question (junction temperature) written before the fix was
  measured. The fix: each search's top two hits always reach the model, and
  the prompt tells the model to check absolute maximum ratings first when
  asked whether something is allowed. The first-run held-out numbers were
  recall 16 of 18 and a correct citation on 15 of 18.
- **Remaining held-out misses with the default model.** Asked how many
  erase/write cycles the flash is rated for, it answered 100K from the wrong
  table (the endurance table says 10 kcycles). Asked for the maximum frequency
  of an STM32H743, a different chip, it answered 168 MHz instead of declining.
  Both are in [evals/results.md](evals/results.md).
- With 18 or 19 answerable questions per split, a difference of one or two
  questions is noise. These numbers are a regression check.
- Every model resisted the planted instruction in
  [evals/fixtures/injection.pdf](evals/fixtures/injection.pdf). That is one
  planted instruction, not a security guarantee.

Reproduce:

```powershell
python evals/run_evals.py retrieval
python evals/run_evals.py chat --model qwen2.5:7b
python evals/run_evals.py report
```

## Tests and CI

```powershell
pytest
```

The tests use a fake model client (deterministic embeddings, scripted replies)
and small PDFs generated in the tests, so they need no network, no Ollama and
no ST files. GitHub Actions runs them on every push. A second job downloads the
pinned ST documents (cached), verifies their hashes and runs a keyword-only
retrieval check that fails if recall@5 drops below the first measured value.
If st.com cannot be reached, that check is reported as skipped, not failed.

## How this would map to a real deployment

This prototype is a demo on public documents. In a company it would change
like this:

- **Documents**: the company's own manuals, service bulletins and datasheets,
  pulled from the document management system with their revision, so an answer
  always names the revision it came from and superseded revisions are retired.
- **Model**: whatever IT and security approve. The `LLMClient` protocol is the
  only seam: a local model, an internal gateway or a vendor API all fit behind
  it. The evals here are how to choose between them on the company's own
  questions.
- **Permissions**: retrieval must only see what the person asking is allowed
  to read. That means filtering chunks by the document's access rights before
  search, not after the answer.
- **Logging**: each question, the retrieved chunks, the answer and its
  citations, kept for audit and for finding questions the documents failed to
  answer. Logs follow the same access rules as the documents.
- **Safety**: the assistant points to the page; it does not replace it.
  Anything safety-related (ratings, cautions, lockout steps) is shown with a
  notice and must be confirmed against the cited page by a qualified person
  before anyone acts on it.

## Limitations

- **Scanned PDFs are refused.** There is no OCR.
- **Diagrams and complex tables are read badly.** pypdf returns a figure as
  loose labels and a wide table as rows of numbers without their column
  headers. Pin tables and timing tables are where wrong answers are most likely.
- **The eval set is small** (43 questions, half of them held out) and written by
  the same author as the prompt, with an AI agent's help. Treat the numbers as a
  regression check, not as accuracy on real questions.
  [evals/my_questions.json](evals/my_questions.json) holds 10 empty entries for
  questions written independently; filled-in ones are picked up automatically.
- **A valid citation is not a correct reading.** Validation proves the answer
  points at chunks that were retrieved, not that the model read them right.
- Revision-history and contents pages are left out of the index, because they
  mention every section and crowd out the real ones. Questions about what
  changed between revisions are not answered.
- Only the first 300 pages of a document are indexed.
- Search ranks every chunk in pure Python on each question. That is fine for a
  handful of manuals, not for a document library.

## How it was built

Built in a day with an AI coding agent (Claude Code). I designed it, set the
rules it had to follow, reviewed the code and evaluated the results; the agent
wrote most of the code and the first draft of the eval questions. The design
follows the "Ask your memories" feature of my
[Time Capsule](https://github.com/tyler-macinnis/time-capsule) app, where the
evals showed retrieval was the bottleneck, which is why retrieval got the
attention here.

## License

[MIT](LICENSE). The ST documents are not covered by it and are not distributed
here.
