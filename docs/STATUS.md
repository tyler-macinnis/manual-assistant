# Build status

The run follows [PLAN.md](PLAN.md). After a compaction, a restart or a usage-limit wait, read
this file and the current stage's spec again before doing anything else.

## Run

- Started 2026-12-18 from `main` at be3f544.
- Machine: Windows 11, Python 3.15.0 in `.venv` (the only Python installed), ruff 0.17.7.
- Ollama 0.40.23 answers, with 15 models. `/api/show` reports capabilities (`completion`,
  `embedding`), so the pickers filter on that.

### Pre-flight

| Check | Result |
| --- | --- |
| On `main`, clean tree, `docs/ROADMAP.md` present | yes |
| `pytest` | 45 passed |
| `ruff check .` / `ruff format --check .` | All checks passed / 25 files already formatted |
| `keyword-check` | keyword recall@5: 31/37 = 0.838 (floor 0.83), missed s01 s04 r01 r02 b01 b03 |
| `gh auth status` | logged in as tyler-macinnis, scopes repo and workflow |
| `worktree.baseRef` | `head` (`.claude/settings.local.json`) |
| Wheels for Python 3.15 | fastapi, pydantic-core, pdfplumber, pypdfium2, pyinstaller, playwright, greenlet: all have wheels |

### Defaults taken during the run

Decisions made without asking, per the stop rules. Tyler's answers to the opening questions are
at the end of [PLAN.md](PLAN.md).

- Upload size limit is enforced by the Stage 2 upload route (500 MB); the service sets none.
- The same file under a second name is refused, naming the existing document.
- A suggested default model is stored as the setting the first time it is seen installed.
- Model capabilities are checked per model; a model whose capabilities are unknown is offered in both pickers.
- The command line runs `process()` (re-read and embed what is missing) before `add`, `search` and `ask`, and after `settings`.
- History has no size limit (Tyler: kept until cleared).
- A refused new file stays listed as `failed` with its reason until removed.
- Stage 2: three `Library` objects on one folder (requests, indexer, ask), each used by one thread or behind its own lock, instead of one shared `Library`.
- Stage 2: htmx 2.0.11 (latest 2.x), polling instead of server-sent events, no `--port` option, the PDF route takes the name as a query parameter.
- Stage 2: the 500 MB limit applies to one upload request; several large files dropped together are refused with "add them a few at a time".
- Stage 2: requests to Ollama bypass any system proxy and never follow a redirect.
- Stage 2: the default Ollama address is `http://127.0.0.1:11434`, not `localhost`.
- Stage 2: the README screenshot is retaken in Stage 7, when the interface is final.
- Stage 3: a replaced document is hidden from search while its new revision is embedded (no background swap).
- Stage 3: embedding search is an elementwise multiply and row sum in float64 over a float32 matrix, not `@`, so exact ties keep the Python loop's order.
- Stage 3: a changed page limit re-reads the documents it affects.
- Stage 6: the zip is a PyInstaller one-folder build with a console window; double-click runs `serve`; no installer, no signing; the self-test uses its own stand-in client.
- Stage 5: the viewer shows the one cited page; the browser's viewer has the whole document.
- Stage 4: table reading is on by default with up to 4 spawned worker processes; pdfplumber is a core dependency, pinned below 0.12.
- The Firefox citation check is dropped: Tyler does not use Firefox (relayed from a side chat during Stage 3).

## Stage 1: library and settings

Branch `stage-1-library`. Status: done. Draft pull request https://github.com/tyler-macinnis/manual-assistant/pull/10 (base `main`); CI green (13 checks).

### Plan

Drafted by three planners (Fable) from three angles (minimal; data safety; test-first interface), merged by a fourth, then checked by a fresh reviewer.

### Stage 1 plan (merged): library and settings

Base: the minimal draft (one new module on top of `Cache`, `Index` and `ask()`), with the data-safety rules of the risk draft and the test seams of the tests draft. Checked against `docs/PLAN.md`, `manual_assistant/index.py`, `client.py`, `__main__.py`, `tests/fakes.py` and the signatures in `answer.py`/`ingest.py`. Nothing was run.

#### Where the drafts disagreed

| Question | Decision | Why, in one line |
| --- | --- | --- |
| Reuse `Cache` or own `chunks`/`vectors` tables | Reuse `Cache` | Far less code; batch-saved vectors are Stage 3's stated job and arrive there as a migration. |
| `store.py` + service, or one module | One module, `library.py` | The runner and path helper are about 40 lines with one user. |
| A replacement that cannot be read | Old document stays, nothing stored | Data safety; `Cache.load` already reads before it deletes, so `add` reading synchronously costs nothing. |
| `add` queues only, or reads | `add` reads and stores chunks; `process()` embeds | Needed for the rule above; `add` still never calls the model server. |
| Same bytes under a second name | Refused with a message | `Cache.docs` is keyed by sha, so two names would steal each other's chunks. |
| Migration steps: SQL tuples or functions | Functions `(db) -> None` | Same size, and later steps can move data (Stage 6 hooks its backup here). |
| Suggested default: stored on first sight or resolved each time | Stored on first sight | One resolver, one `Settings` type, no `/api/tags` call per question afterwards. |
| Capabilities missing: per model or all-or-nothing | Per model | Meets the rule when the field is missing everywhere, and is more useful when it is mixed. |
| Unset model: `""` or `None` | `""` (absent key = never chosen) | Plain `str` fields, and JSON round-trips without special cases. |
| `reindex` as an eighth command | No; CLI runs `process()` before `add`, `search`, `ask` and after `settings` | The spec lists seven commands, and missing vectors repair themselves on next use. |
| WAL, per-operation connections, per-row vectors, dimension-change detection, `remove_all`, `AddResult`, `Answer.status` | Not built | None is needed for the Stage 1 spec; each is a few lines when a later stage needs it. |
| Terminal control characters | Stripped, with a hostile-text test | CLAUDE.md's untrusted-text rule; five lines. |
| Test guard against network | conftest blocks `urlopen` | The gate says no test calls a model server; this makes it fail loudly. |

#### 1. Design

##### Files

| File | Change |
| --- | --- |
| `manual_assistant/library.py` | NEW. `Library`, result dataclasses, `default_data_dir`, `MIGRATIONS`, `migrate`, `LibraryError`. No printing, no argparse. |
| `manual_assistant/index.py` | Two `Cache` methods added: `remove(name)`, `embedded(model)`. Nothing else touched. |
| `manual_assistant/client.py` | `OllamaClient(base_url, context_tokens=CONTEXT_TOKENS)` (used for `num_ctx`; default payload bytes unchanged); `capabilities(model)`; same method on the `LLMClient` protocol. |
| `manual_assistant/__main__.py` | Rewritten to call only `Library`. |
| `pyproject.toml` | `[project.scripts] manual-assistant = "manual_assistant.__main__:main"`. No new dependency. |
| `tests/fakes.py`, `tests/conftest.py` (new), `tests/test_library.py` (new), `tests/test_client.py`, `tests/test_index.py` (additions), `tests/test_cli.py` (rewritten) | Section 4. |
| `README.md`, `CLAUDE.md` | Section 5. |

Untouched: `answer.py`, `ingest.py`, `app.py`, `evals/`, `DEFAULT_DB`, `build_index`, `Cache.load/documents/vectors`.

##### Data folder

```
<data>/library.sqlite        Cache's docs + vectors tables, plus documents, history, settings
<data>/pdfs/<sha256>.pdf     never the uploaded name; written to a temp name, then os.replace
```

Resolution: `--data` > `MANUAL_ASSISTANT_DATA` > platform default (`%LOCALAPPDATA%\manual-assistant`, falling back to `~/AppData/Local` if the variable is missing; `~/Library/Application Support/manual-assistant`; `~/.local/share/manual-assistant`). `default_data_dir()` creates nothing; `Library.__init__` creates the folder and `pdfs/`. Settings live in the SQLite file.

##### SQLite schema and migration runner

`Library.__init__` opens `Cache(<data>/library.sqlite)` (which creates `docs` and `vectors` as today) and uses `cache.db` for its own tables. Schema version is `PRAGMA user_version`.

Migration 1:

```sql
CREATE TABLE documents (
    name TEXT PRIMARY KEY, sha TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,              -- queued | reading | embedding | ready | failed
    error TEXT NOT NULL DEFAULT '', added_at TEXT NOT NULL);
CREATE TABLE history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, asked_at TEXT NOT NULL, question TEXT NOT NULL,
    result TEXT NOT NULL);             -- JSON of the Answer, chunks in full
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
```

Pages, warnings and chunk count are not duplicated: `documents()` joins `docs` on `sha` (`json_array_length(chunks)`).

```python
MIGRATIONS: list[Callable[[sqlite3.Connection], None]]     # step i takes version i to i+1
def migrate(db, migrations=MIGRATIONS) -> int               # returns the version reached
```

For each pending step: `db.execute("BEGIN IMMEDIATE")`, re-read `user_version` under the lock, run the step, `PRAGMA user_version = i+1`, commit; rollback on error so a failed step leaves the earlier ones applied. Steps use `execute` only (`executescript` commits early; a comment says so). `user_version > len(migrations)` raises `LibraryError("this data folder was written by a newer manual-assistant; upgrade it, or use another folder with --data")` and changes nothing. Rule for CLAUDE.md: append a step, never edit an old one.

##### Statuses

- `queued`: the stored PDF must be read again (re-index, `CHUNKER_VERSION` change, or an inconsistency found on open).
- `reading`: `Cache.load` is running on the stored PDF.
- `embedding`: chunks stored, vectors being built for the current embedding model.
- `ready`: chunks stored. Whether vectors exist for the current model is computed (`DocInfo.embedded`), not a status.
- `failed` + `error`: the stored PDF could not be read again.

Searchable = documents with status `ready` or `embedding` whose sha has a current-version row in `docs` (`cache.documents()` filtered by that join). An embedding failure never makes a document `failed`.

##### Operations

**add(data, filename)**: `name = doc_name(filename)`, `sha = sha256(data)`.
1. Row with the same name and sha, not `failed`: return it, write nothing.
2. The sha is stored under another name: `LibraryError("this file is already in the library as X")`.
3. Write `pdfs/<sha>.pdf` (skip if present), then `cache.load(data, name, progress)`. On `NoTextLayer`/`ValueError`: delete the file just written, store nothing, return a `DocInfo` with `status="failed"` and the reason. A working document of that name is untouched, because `Cache.load` reads before it deletes.
4. On success: upsert the `documents` row (`ready`, new sha), then unlink the old sha's PDF. `Cache.load` has already replaced the old chunks and dropped the old vectors. A crash between steps leaves either the old or the new document; the open-time check below repairs the row.
5. No model call. The caller runs `process()` to embed.

**process(progress) -> str**: the one worker; returns `""` or the reason vectors could not be built.
1. Every row in `queued` or `reading`: set `reading`; read `pdfs/<sha>.pdf`; if the file is missing or its SHA-256 differs, or `cache.load` raises: `failed` with the reason and "add the file again". Otherwise `ready`.
2. If an embedding model is set: every searchable document whose sha is not in `cache.embedded(model)`: set `embedding`, `cache.vectors(doc, model, client, progress)`, set `ready`. The first `AIError` sets that document `ready`, ends the pass and is returned (one failed request when Ollama is down, not one per document).
3. With nothing to do it makes no network call.

**Re-chunk on `CHUNKER_VERSION`**: `__init__`, after `migrate`, runs `UPDATE documents SET status='queued' WHERE status IN ('ready','embedding') AND sha NOT IN (SELECT sha FROM docs WHERE version = ?)`. `Cache.documents()` and `Cache.vectors` already ignore other versions, so the next `process()` re-reads from `pdfs/` and rebuilds vectors. The same statement repairs a crash during `add`. It does not reset `reading` (a second process may be working); `process()` treats those rows as work.

**reindex(name)**: `cache.remove(name)`, status `queued`, error cleared; the caller runs `process()`. Works on `failed` rows too.

**remove(name) -> bool**: delete the `documents` row, `cache.remove(name)` (the `docs` row and vectors no document owns), unlink the PDF (`PermissionError` on Windows swallowed). History untouched.

**Index per call**: `_index()` builds `Index` from the searchable chunks on each `search`/`ask`. No in-process cache in Stage 1.

##### History

Each `ask()` on a non-empty library inserts one row; `result` is the `Answer` as JSON with `citations` and `retrieved` as full `asdict(Chunk)`. `history()` rebuilds `Chunk(**c)`, so `.citation`, `.pages` and `excerpt(chunk, answer)` work with the document gone. Passages-only results are saved too. `clear_history()` deletes all rows; nothing else does. The CLI and the Stage 2 app share it because both call `Library.ask`. Stored raw; escaped at each display surface.

##### Settings

Keys: `chat_model`, `embed_model`, `ollama_url` (default `OLLAMA_URL`), `context_tokens` (default `CONTEXT_TOKENS`). A model key that is absent means never chosen; `""` means the user chose none.

Resolver (private, used by `settings()`, `search`, `ask`, `process`): the stored value if the key is present; else, if `DEFAULT_*_MODEL` is exactly in `client.list_models()`, store it and return it; else `""`, nothing stored, `AIError` swallowed.

`set_settings` validates: `ollama_url` starts with `http://` or `https://` (`urllib` would otherwise open `file:`); `context_tokens` is an integer of at least 1. A bad value raises `LibraryError` and stores nothing.

Client: `Library(data, client=None)`. With no client injected, each operation builds `OllamaClient(settings.ollama_url, settings.context_tokens)`, so a changed address or context size applies at once.

The 500 MB upload limit from Tyler's answer is enforced by the Stage 2 upload route; the service sets no limit. Record that in `docs/STATUS.md`.

##### Model-choice rules and how the code meets each

| Rule | Code |
| --- | --- |
| Defaults are suggestions, pre-selected only when installed | The resolver above. An explicit `""` is never overridden. |
| No guessing from names | `OllamaClient.capabilities(model)` POSTs `/api/show {"model": name}` and returns the `capabilities` list, or `None` when the field is missing or not a list. `Library.models()`: chat = caps is `None` or contains `"completion"`; embed = caps is `None` or contains `"embedding"`. An `AIError` for one model counts as `None`. `list_models` failing gives `Models([], [], error)`. |
| Test action | `test_model(kind, model=None)`: embed sends `embed(model, ["test"])`, chat sends one message "Reply with OK."; returns `ModelTest(ok, seconds, error)`. The reply text is not returned. An unset model gives `ok=False` with the command that sets one. Never raises. |
| No embedding model | `_index()` returns `Index(chunks)`, `mode="keyword"`, `note="No embedding model is chosen, so search is by keyword only."` No embed call. |
| Embedding request fails | `_index()` embeds the query once inside `try`, with `prefixes(model)[0]` and `_unit`. On `AIError`: `Index(chunks)`, keyword, the error in `note`. On success: `Index(chunks, vectors, lambda _q: qvec)`, so `answer.ask()` cannot meet an embedding error later and the question is embedded once. |
| Embedding model changes | `set_settings` only stores. `_index()` goes hybrid only if every searchable sha is in `cache.embedded(model)`; otherwise keyword with `note="N of M documents have no vectors for MODEL yet, so search is by keyword only."` `search`/`ask` never embed documents; `process()` does. |
| Old vectors kept | `vectors` rows are keyed `(sha, "model|prefix")`; a model change deletes nothing, so switching back is hybrid with zero embed calls. |
| Unknown model, no prefix | `prefixes()` unchanged, used for query and document text. |
| No chat model | `Library.ask()` skips `answer.ask`: `answer=""`, `retrieved` = the search hits, `message="No chat model is chosen. These are the matching passages. To get an answer: manual-assistant settings --chat-model NAME (see manual-assistant models)"`. |
| Ollama down, chat fails, chosen model uninstalled | `answer.ask(question, index, client, chat_model=..., mode=mode)` inside `except AIError as exc`: the same passages result with `message=f"{exc}. These are the matching passages."` (the existing texts already say "is it running?" and `ollama pull NAME`). Never raised. |
| Citation rule | The only model text in an `Answer` is what `answer.ask()` returned after validation, or `NOT_FOUND`. The passages path has `answer == ""`; passages are document text. |

##### Command line

```
manual-assistant [--data DIR] COMMAND          (also: python -m manual_assistant ...)
  add FILE...             per file: added / replaced / unchanged / refused: reason; pages, chunks, warnings
  list                    name, status (+ reason), pages, chunks, embedded yes/no; prints the data folder
  remove NAME...
  search QUERY [-k N]     passages with pages; prints the keyword-only note
  ask QUESTION            answer, notices, citations with excerpt(); or the message and the passages
  models [--test]         the two lists, the chosen ones marked, or the Ollama error; --test runs both
  settings [--chat-model M] [--embed-model M] [--ollama-url URL] [--context-tokens N]
                          no flags: print the settings and the data folder; M = "none" unsets
```

- `main(argv=None, client=None) -> int`, `prog="manual-assistant"`; the `client` argument stays as the test seam.
- `add` calls `lib.add` per file then `lib.process`; `search` and `ask` call `lib.process` first; `settings` calls it after a change. Progress goes to stderr. If `process` returns a reason, it is printed and the command continues.
- "replaced" and "unchanged" are worked out in the CLI from `lib.documents()` before the add.
- Exit 0 on success, including a passages-only ask. Exit 1 for `LibraryError`, an unknown name, an empty library on `search`/`ask`, or every file refused.
- Removed: `index`, `--db`, `--embed-model`, `--keyword-only`, `--model`.
- Everything derived from a PDF or the model goes through `_plain()` before `print`: it drops control characters other than newline and tab, so a document cannot send terminal escape sequences. `sys.stdout.reconfigure(errors="replace")` stays.

#### 2. Public interface

```python
### manual_assistant/library.py
class LibraryError(Exception): ...            # the message is for the user and names the fix

Progress = Callable[[str, str, int, int], None]   # (document name, "reading" | "embedding", done, total)

def default_data_dir() -> Path                 # MANUAL_ASSISTANT_DATA, else the platform default; creates nothing
MIGRATIONS: list[Callable[[sqlite3.Connection], None]]
def migrate(db: sqlite3.Connection,
            migrations: Sequence[Callable[[sqlite3.Connection], None]] = MIGRATIONS) -> int

@dataclass
class DocInfo:
    name: str
    sha256: str
    status: str            # queued | reading | embedding | ready | failed
    error: str             # the reason when failed, else ""
    pages: int             # 0 until read
    chunks: int            # 0 until read
    warnings: list[str]
    added_at: str          # ISO 8601, UTC
    embedded: bool         # has vectors for the current embedding model

@dataclass
class SearchResult:
    chunks: list[Chunk]
    mode: str              # "hybrid" | "keyword"
    note: str              # why search was keyword only, else ""

@dataclass
class Answer:
    question: str
    answer: str            # validated model text or NOT_FOUND; "" when no model answered
    citations: list[Chunk]
    notices: list[str]
    retrieved: list[Chunk]
    seconds: float
    retried: bool
    mode: str              # as SearchResult
    note: str              # as SearchResult
    message: str           # why there is no answer and how to get one, else ""
    chat_model: str
    embed_model: str
    id: int = 0            # history row; 0 when not saved
    asked_at: str = ""

@dataclass(frozen=True)
class Settings:
    chat_model: str        # "" = none
    embed_model: str       # "" = none
    ollama_url: str
    context_tokens: int

@dataclass
class Models:
    chat: list[str]
    embed: list[str]
    error: str             # "" or why Ollama could not be asked (lists are then empty)

@dataclass
class ModelTest:
    ok: bool
    seconds: float
    error: str

class Library:
    def __init__(self, data: str | Path | None = None, client: LLMClient | None = None) -> None
        # data=None -> default_data_dir(). Creates the folder, migrates, marks documents needing a re-read.
        # Raises LibraryError for a newer data folder. Does no reading and no model call.
    data: Path

    def add(self, data: bytes, filename: str, progress: Progress | None = None) -> DocInfo
        # A refused file returns status "failed" with the reason and stores nothing.
        # LibraryError: the same file is already stored under another name.
    def process(self, progress: Progress | None = None) -> str     # "" or why vectors are incomplete
    def documents(self) -> list[DocInfo]                            # by name
    def remove(self, name: str) -> bool                             # False: no such document
    def reindex(self, name: str) -> None                            # LibraryError if unknown; then call process()
    def pdf_path(self, name: str) -> Path                           # LibraryError if unknown

    def search(self, query: str, k: int = TOP_K) -> SearchResult    # never raises AIError
    def ask(self, question: str) -> Answer                          # never raises AIError; saved to history
    def history(self) -> list[Answer]                               # newest first
    def clear_history(self) -> None

    def settings(self) -> Settings
    def set_settings(self, *, chat_model: str | None = None, embed_model: str | None = None,
                     ollama_url: str | None = None, context_tokens: int | None = None) -> Settings
        # None = leave as is; "" unsets a model. LibraryError on a bad value, nothing stored.
    def models(self) -> Models                                      # never raises
    def test_model(self, kind: str, model: str | None = None) -> ModelTest   # kind: "chat" | "embed"; never raises
```

`ask()` on an empty library returns `Answer(answer="", message="The library is empty. Add a PDF: manual-assistant add FILE.pdf", ...)` with `id=0`, calls no model and saves nothing. `search()` on an empty library returns no chunks. No `Library` method lets `AIError` escape. `pdf_path` is the only member Stage 1's CLI does not call; Stage 2's citation link needs it and it is one line.

A `Library` is not shared between threads in Stage 1; it is cheap to construct, so Stage 2 makes one per request or adds a lock.

```python
### manual_assistant/client.py
class LLMClient(Protocol):
    def capabilities(self, model: str) -> list[str] | None: ...    # None: Ollama does not report them
class OllamaClient:
    def __init__(self, base_url: str = OLLAMA_URL, context_tokens: int = CONTEXT_TOKENS) -> None
    def capabilities(self, model: str) -> list[str] | None         # AIError on failure

### manual_assistant/index.py
class Cache:
    def remove(self, name: str) -> None         # the docs row, and vectors no document owns any more
    def embedded(self, model: str) -> set[str]  # shas with current-version vectors under vectors()'s key

### tests/fakes.py (existing calls keep working)
class FakeClient:
    def __init__(self, replies=None, models: dict[str, list[str] | None] | None = None) -> None
        # models: name -> capabilities; default {"fake-chat": ["completion"], "fake-embed": ["embedding"]}
        # list_models() returns its keys, so tests/test_app.py sees the same two names as today.
    down: bool = False          # every method raises AIError("could not reach Ollama ...")
    embed_fails: bool = False   # only embed() raises AIError
    def capabilities(self, model: str) -> list[str] | None
```

#### 3. Build units

| Unit | Order | Files it owns | Depends on |
| --- | --- | --- | --- |
| **1. Service** | first | `manual_assistant/library.py`, `manual_assistant/index.py`, `manual_assistant/client.py`, `tests/fakes.py`, `tests/conftest.py`, `tests/test_library.py`, `tests/test_client.py`, `tests/test_index.py` | nothing |
| **2. Command line** | after Unit 1 is integrated | `manual_assistant/__main__.py`, `pyproject.toml`, `tests/test_cli.py` | Unit 1 |
| **3. Docs** | in parallel with Unit 2 | `README.md`, `CLAUDE.md` | sections 1 and 2 of this plan |

Three units: the client change and the two `Cache` methods are about 30 lines that only the service uses, so a separate unit would add a merge and no parallelism. After Unit 2 the conductor re-runs `pip install -e ".[ui,dev]"` in `.venv` so the console script exists for the real-run check. `docs/STATUS.md` is the conductor's.

#### 4. Tests

`tests/conftest.py`, one autouse fixture: sets `MANUAL_ASSISTANT_DATA` to a folder under `tmp_path`, and replaces `urllib.request.urlopen` with a function that fails the test ("tests must not call a model server"); `tests/test_client.py` installs its own patch on top, as it does now. Model names are `fake-chat`, `fake-embed`, `other-embed`, `mystery-embed`; the suggestion test imports `DEFAULT_CHAT_MODEL`/`DEFAULT_EMBED_MODEL` and never writes a default name.

Done-when items (`test_library.py` unless noted):

1. `test_added_pdf_survives_restart`: add + process, a new `Library` on the same folder lists it, finds it, and `ask` answers with a citation.
2. `test_cli_add_list_ask_from_another_directory` (`test_cli.py`): `main(["--data", d, "add", pdf])`, `monkeypatch.chdir` elsewhere, fresh `main` calls for `list` and `ask` print the answer and the citation; then `remove`: gone from `list`, `pdfs/` empty. Repeated once through `MANUAL_ASSISTANT_DATA` without `--data`.
3. `test_same_name_different_content_replaces`: one row, new sha, old PDF deleted, old text no longer found, old vectors gone, ids still `NAME:n`.
4. `test_same_file_twice_changes_nothing`: one row, `added_at` unchanged, no second read, no embed call.
5. `test_unreadable_file_does_not_replace_a_good_document`: a scan under an existing name returns `failed` with the reason; the old document is still listed and answerable; no new file in `pdfs/`. A scan under a new name stores nothing.
6. `test_same_file_under_another_name_is_refused`.
7. `test_remove_deletes_chunks_vectors_and_file`: zero rows in `docs`, `vectors`, `documents`, and the file is gone.
8. `test_migrations_apply_in_order`: two fake steps where the second alters the first's table; `user_version == 2`; a second run applies nothing; a database at version 1 gets only step 2.
9. `test_failed_migration_keeps_previous_version`; `test_newer_data_folder_is_refused` (file unchanged).
10. `test_history_after_document_removed`: ask, remove, new `Library`: `history()[0]` has the question, answer, notices and citations, and `.citation` and `excerpt(citation, answer)` match the originals. `clear_history()` empties it; `remove` does not.
11. `test_cli_and_service_share_history` (`test_cli.py`): after `main([... "ask", q])`, `Library(d).history()` has one entry.
12. `test_rechunks_when_chunker_version_changes`: monkeypatch `manual_assistant.index.CHUNKER_VERSION` (the module global `Cache` reads) and the copy `library.py` uses; reopen: `queued`; `process()`: `ready`, searchable, vectors rebuilt. With the stored PDF deleted: `failed` with a reason.
13. `test_interrupted_read_is_finished`: a row set to `reading` by hand becomes `ready` after `process()`.
14. `test_reindex_rebuilds_from_stored_pdf`.
15. `test_data_dir`: environment variable honoured; default computed under a monkeypatched `LOCALAPPDATA` and not created; `--data` beats the variable (`test_cli.py`).
16. `test_cache_remove_and_embedded` (`test_index.py`).
17. `test_console_script_entry` (`test_cli.py`): `pyproject.toml`, read with `tomllib`, names `manual_assistant.__main__:main`.

Model-choice rules:

18. `test_defaults_suggested_only_when_installed`: fake has the default names: `settings()` returns and stores them; fake lacks them: `""`, and add/search/ask still work; fake down: `""`; an explicit `""` is never overridden.
19. `test_pickers_use_reported_capabilities`: a chat-only model, an embedding-only model and one with `None`: the last is in both lists; `my-embed-chat` with `["completion"]` is only in chat. Down: `Models([], [], error)`, no exception.
20. `test_capabilities_parsing` (`test_client.py`): `/api/show` reply with the list; without the field gives `None`.
21. `test_test_action`: ok with seconds; the error text when down; `ok=False` when the model is unset.
22. `test_no_embedding_model_is_keyword_only`: `mode == "keyword"`, note set, `embed_calls == []`.
23. `test_failing_embedding_is_keyword_only`: `embed_fails` at query time: hits returned, keyword, note carries the error; at `process()` time: the document is `ready`, not `failed`, `embedded` is False, and `process` returns the reason.
24. `test_embedding_model_change`: hybrid with `fake-embed`; after `set_settings(embed_model="other-embed")` search is keyword with the "N of M" note and embeds nothing; after `process()` hybrid; with two documents and one embedded, still keyword.
25. `test_old_vectors_kept_on_switch_back`: back to `fake-embed`: `process()` makes no embed call and search is hybrid.
26. `test_unknown_model_gets_no_prefix`: `mystery-embed`: document texts start with the chunk path and the query is sent as typed; `nomic-embed-text:alt` gets `search_document: ` and `search_query: `.
27. `test_no_chat_model_returns_passages`: `answer == ""`, `retrieved` non-empty, message names the settings command, `chat_calls == []`, a history row exists.
28. `test_ollama_down_returns_passages`: `down = True`: passages, message mentions Ollama, `mode == "keyword"`, no exception.
29. `test_bad_citations_twice_is_not_found`: through the service, in the result and in history.
30. `test_settings_roundtrip_and_validation`: `ollama_url="file:///x"` and `context_tokens=0` raise `LibraryError` and store nothing.
31. `test_context_size_reaches_ollama` (`test_client.py`): `OllamaClient(context_tokens=4096)` sends `num_ctx: 4096`; the default still sends 8192.

Command line (`test_cli.py`):

32. `test_cli_ask_without_chat_model_exits_zero`: passages, the message and exit 0; with `down=True` the same.
33. `test_cli_models_and_settings`: `settings --chat-model fake-chat` then `settings` shows it; `none` unsets; `models` lists both; `models --test` prints a time.
34. `test_cli_search`: passages with pages and the keyword-only note.
35. `test_cli_output_strips_control_characters`: a PDF line and a model answer containing `\x1b[2J` print without the escape byte.
36. `test_cli_exit_codes`: empty library on `ask`, unknown name on `remove`, every file refused: exit 1.

The old `test_index_then_ask` is replaced by tests 2, 32 and 36, which check the same behaviour through the new commands. It is a rewrite for removed flags, not a weakened test; the pull request says so. `test_app.py`, `test_answer.py`, `test_ingest.py` and the existing `test_index.py` tests pass unmodified, which shows `Cache`, `build_index` and `app.py` still work.

#### 5. Docs

README:
- "Run it": the library is per user (`%LOCALAPPDATA%\manual-assistant` and the two other defaults), and it **starts empty**; the old `data/index.sqlite` is only the cache of the Streamlit page and the evals and is not imported. New commands replace the `python -m manual_assistant index/ask` lines: `manual-assistant add data/docs/DS8626.pdf data/docs/ES0182.pdf`, `list`, `ask`, `search`, `remove`, `models`, `settings`; `--data` and `MANUAL_ASSISTANT_DATA`; `pip install -e .` provides the command.
- "Models": the command line has no default model; choose with `manual-assistant settings`; without a chat model it shows the matching passages, without an embedding model search is by keyword. The Streamlit page keeps its own pickers and cache until the app replaces it. Add "the user chooses the models" to the list of what has changed since the eval snapshot; keep the numbers and the plain tone.
- "Tests and CI": tests use a temporary data folder and cannot reach a model server.

CLAUDE.md:
- Commands: `pip install -e ".[ui,dev]"` also installs `manual-assistant`; replace the `index`/`ask` lines with `manual-assistant add FILE.pdf ...`, `ask "question"`, `settings`, and the `--data` / `MANUAL_ASSISTANT_DATA` note.
- Architecture: five modules; add `library.py` (owns the data folder: SQLite with `user_version` migrations, PDFs by SHA-256, settings, history; `add` reads, `process()` is the only place documents are re-read or embedded; `search`/`ask` never embed documents). `__main__.py` calls only `Library`. `app.py` and the evals still use `Cache` and `build_index` on `data/index.sqlite`, so fix the sentence saying the front ends share one cache file. Tests paragraph: `tests/conftest.py` points every test at a temporary data folder and blocks network calls.
- Cache keys: a schema change is a new step appended to `MIGRATIONS`, old steps are never edited; the same file under two names is refused; re-chunking from the stored PDFs is automatic.
- Untrusted text: terminal output goes through `_plain()` in `__main__.py`.

#### 6. Risks and open decisions

| # | Risk or question | Recommendation |
| --- | --- | --- |
| 1 | `docs` and `vectors` are created by `Cache`, not by a migration. | Accept. A later migration that alters them must keep `Cache`'s SQL working for the evals; Stage 3 adds its batch-saved vectors as a new table through a migration and leaves `Cache.vectors` to the evals. |
| 2 | `add` reads synchronously, so `queued`/`reading` appear only on re-index and re-chunk. | Accept; it is what keeps a bad replacement from destroying a good document. Stage 3 must design how a background replacement keeps the old document until the new one reads. |
| 3 | An interrupted embedding loses that document's vectors (whole-document write in `Cache.vectors`). | Accept; it is Stage 3's stated problem. Finished documents are kept. |
| 4 | A refused new file leaves no row, so `list` does not show it. | Accept; `add` returns the reason and the CLI prints it. Stage 2 shows it from the upload response. |
| 5 | The same file under a second name is refused. | Refuse, naming the existing document; follows from `Cache`'s sha key. |
| 6 | The suggested model is stored on first sight, so the first `add` on a machine with the default embedding model installed embeds without the user choosing. | Accept; that is "pre-selected" without a picker, and `settings --embed-model none` turns it off. |
| 7 | CLI `search`/`ask` run `process()` first, so a question after a model change waits for the embedding. | Accept, with progress on stderr. The service never embeds during search, which Stages 2 and 3 rely on. |
| 8 | Passages-only asks are saved to history; passages-only results carry no notices. | Save them (one rule: every question on a non-empty library). Notices stay tied to cited chunks as in `answer.py`; revisit in Stage 2 if the page needs them. |
| 9 | History stores full chunks for cited and retrieved lists (about 12 KB a question) and grows until cleared. | Accept; Tyler asked for "kept until cleared". |
| 10 | `models()` makes one `/api/show` request per installed model. | Accept; local, and only on the models command or the Settings page. |
| 11 | `add()` takes bytes, so a 500 MB PDF is held in memory, as `read_pdf` requires. | Accept in Stage 1; Stage 2's upload route enforces the 500 MB limit. |
| 12 | Two processes on one data folder: plain SQLite locking with the default 5 s wait; the same work may be done twice. | Accept; writes are idempotent. Comment: `shortcut: no cross-process job claim, add one when the server and the command line index at once`. |
| 13 | Python's `sqlite3` does not open a transaction for DDL in its default mode. | The runner issues `BEGIN IMMEDIATE` itself and uses no `executescript`; the failing-step test proves it. |
| 14 | The `/api/show` shape comes from the task text, not from a live Ollama. | The `None` fallback makes a wrong assumption harmless; the conductor checks it in the optional real-Ollama step. |
| 15 | The conftest `urlopen` block could trip an existing test that reaches `urlopen` unpatched. | Unit 1 runs the whole suite; a test that needs it patches its own, as `test_client.py` does. |
| 16 | `doc_name` maps "my manual.pdf" and "my_manual.pdf" to one name, so one replaces the other. | Existing rule; the CLI prints "replaced". |
| 17 | `LLMClient` gains a method. | Only `OllamaClient` and `FakeClient` implement it; `app.py` and the evals never call it. |

Skipped on purpose: WAL, an in-memory `Index` cache, `reindex`/`history` CLI commands, `remove_all`, `XDG_DATA_HOME`, per-row vectors, checking that a chosen model is installed (the Test action covers it).
Not checked: nothing was executed; `app.py`, `tests/test_app.py`, `tests/test_fetch_docs.py` and the README text were not read in full. The risk to know: item 2, Stage 3 still has to design background replacement.

#### Amendments after the plan check

A fresh reviewer checked the merged plan against the spec and CLAUDE.md. These override the plan above:

1. A new name gets a `documents` row as `reading` before it is read. If it is refused, the row becomes `failed` with the reason, its PDF is deleted, and the row stays until `remove`. Only a refused file that would replace a working document leaves the old document and stores nothing. Test 5 checks both cases. Case 2 (same sha under another name) ignores `failed` rows.
2. `add` never raises for a refused file: the same file under another name also returns a `failed` DocInfo, and the reason says how to fix it: "manual-assistant remove X, then add it again".
3. The README says the eval numbers are a 2026-12-11 snapshot taken with the named models and starts a "What has changed since" list: the user picks the models; the command line keeps a per-user library. "Choices, made on the tuning split" and the comment in `client.py` say the defaults are suggestions.
4. CLI `ask` prints `Answer.note` (keyword-only) too.
5. The passages message always ends with a fixed hint: "Check Ollama, then ask again (manual-assistant models --test)."
6. `Cache.embedded(model)` applies the same hit test as `Cache.vectors` (current version, key `model|prefix`, non-zero dim, `len(data) == chunks*dim*4`, joined to `docs`). `_index()` checks coverage before it embeds the query, so search never embeds documents.
7. `default_data_dir()` reads `sys.platform` when called; its test is parametrized over win32, darwin and linux and passes on any OS.
8. The model resolver stays where the plan puts it, but the plan's claim is corrected: while a model key is absent, each command makes one `/api/tags` call. That is the cost of pre-selecting a suggestion that becomes installed later.
9. `process()` also deletes `pdfs/*.pdf` whose sha no `documents` row names (a crash during replacement).
10. `reindex` first checks that the stored PDF exists and hashes to its sha; if not it raises `LibraryError` with "add the file again: manual-assistant add FILE.pdf" and changes nothing.
11. Terminal output: one print helper in `__main__.py` applies `_plain` to everything printed. `_plain` drops every character with `unicodedata.category(ch) == "Cc"` except newline and tab (covers C1 such as `\x9b` and DEL). Test 35 includes `\x9b`.
12. Every error message names the fix, with the command.
13. `Library.close()`, and `__init__` closes the connection before it raises. Stage 2 builds one `Library` at startup and guards it with a lock.
14. Dropped: `pdf_path` (Stage 2 adds it), test 17 (the real run proves the console script), the `nomic-embed-text:alt` half of test 26. `library.py` reads `index.CHUNKER_VERSION` through the module, so test 12 patches one name.
15. Recorded for Stage 2, no Stage 1 code: `ask()` will need a stage callback; `set_settings(embed_model=...)` needs a later `process()` (docstring says so); history citations name a document, not a revision, so Stage 2 decides whether to store the sha with them.
16. Every real-run check uses `--data <temp folder>` or `MANUAL_ASSISTANT_DATA`, never the real data folder.

### Build

Three units, each in its own worktree, integrated by cherry-pick with pytest and ruff after each:
the service (`library.py`, `Cache.remove/embedded`, `OllamaClient.capabilities` and
`context_tokens`, `FakeClient`, `conftest.py`, tests), the docs (README, CLAUDE.md), then the
command line (`__main__.py`, console script, `test_cli.py`). Deviations the units reported and kept:
`models` exits 1 when Ollama cannot be asked; `process()`'s reason goes to stderr; `list` and
`add` never call `/api/tags`.

### Review

Two fresh reviewers (spec, bugs), each finding challenged by a refuter. Fixed (5 confirmed):
re-adding a file whose stored PDF was lost reported "unchanged" and left it lost; the orphan
sweep in `process()` could delete the new PDF of a replacing `add()` running in another process
(two reviewers found it); a hard kill could leave a document in "embedding" for good; a document
with no chunks turned off hybrid search for the whole library; `ask`'s keyword-only note was not
asserted. Each fix has a test that fails without it. Refuted and not changed: `reindex()` drops the
document's vectors for every model (it is an explicit rebuild, not a model switch); "no test
proves the CLI builds vectors after a model change" (the service test covers the rule, and
`search`/`ask` run `process()` first).

### Real run

`manual-assistant` (console script) with `MANUAL_ASSISTANT_DATA` set to a temporary folder:

- `add data/docs/ES0182.pdf` from `%TEMP%`: 45 pages, 112 chunks, embedded with
  `qwen3-embedding:0.6b` (pre-selected because it is installed).
- `list` from `C:\` in a new process: `ES0182  ready  45 pages, 112 chunks, vectors: yes`.
- `ask "Why does my I2C bus stay busy after a reset?"` from `C:\` with `qwen2.5:7b`: answered in
  9.5 s, citing `ES0182 p. 23 · Start cannot be generated after a misplaced Stop`
  (the extra end-to-end check: pass).
- `settings --ollama-url http://127.0.0.1:9`, then `ask`: "The embedding request failed (could
  not reach Ollama ...), so search is by keyword only", the passages message with the hint, the
  passages with pages, exit 0.
- `remove ES0182`: "The library is empty", `pdfs/` has 0 files.

### Gates

```
> pytest
89 passed in 2.26s
> ruff check .
All checks passed!
> ruff format --check .
30 files already formatted
> python evals/run_evals.py keyword-check
keyword recall@5: 31/37 = 0.838 (floor 0.83)
missed: s01 s04 r01 r02 b01 b03
```

No test calls a model server: `tests/conftest.py` replaces `urllib.request.urlopen` with a
failure for every test, and `test_client.py` patches its own.

Every Build and "Done when" item is demonstrated: items 1-8 by `tests/test_library.py` and
`tests/test_cli.py` (same name with different content, removal deleting chunks, vectors and file,
migrations applied in order, history after removal, each model-choice rule with `fake-*`,
`other-embed` and `mystery-embed` names) and by the real run above. README says the library
starts empty and the old `data/index.sqlite` is not imported.

## Stage 2: the app

Branch `stage-2-app`. Status: done. Draft pull request https://github.com/tyler-macinnis/manual-assistant/pull/11 (base `stage-1-library`); CI green (10 checks).

### Plan

Drafted by three planners (Fable) from three angles (minimal; security and untrusted text; user experience and parity), merged by a fourth, then checked by a fresh reviewer.

### Stage 2 plan (merged): the app

Repo: `C:\Users\thmac\Documents\GIT REPOS\manual-assistant`, branch `stage-2-app`.

#### 0. What is verified, and by whom

- **By me, in the repo:** the Stage 2 spec in `docs/PLAN.md`; STATUS amendments 13 and 15; `Library.ask(question)` has no callback yet and `answer.ask` makes two `client.chat` calls; `pyproject.toml` has `packages = ["manual_assistant"]` and the `ui` extra.
- **By the planners, not re-checked by me:**
  - npm registry: htmx latest 2.x is **2.0.11**, 0BSD, tarball `https://registry.npmjs.org/htmx.org/-/htmx.org-2.0.11.tgz`, integrity `sha512-Thx/WtpeOQqSrqBCw/A1cwGJGg4UrVa3+sW0GmrM3p4gJgO89ecH4qtbnyzDDWFvBTqjnIMCgELTNt636dtamA==`.
  - htmx.org docs (read through a summarising fetch): the minified 2.0.11 file's SRI is `sha384-2OatzQy1H+Zd/IIrjr1TcuDGqLXeHhbooAyJY1KdQMKnr4LZ22k31GBLdYKHmVjg`.
  - htmx config defaults: `allowEval`, `allowScriptTags`, `includeIndicatorStyles`, `allowNestedOobSwaps` and `selfRequestsOnly` are true; `historyCacheSize` is 10; `refreshOnHistoryMiss` is false.
  - `allowEval:false` disables trigger filters, `hx-on:` and `js:` values. `hx-disable` covers the element and its descendants and cannot be undone by injected content. Config goes in `<meta name="htmx-config">`. The CSRF token goes in `hx-headers` on `body`.
  - Installed: starlette 1.10.0, uvicorn 0.56.0, jinja2 3.1.6, python-multipart 0.0.34. `fastapi 0.168.3` and `httpx 0.29.0` resolve on the 3.15 venv (dry run) and pull in pydantic and `opentelemetry-api`.
  - Starlette's multipart parser spools files to disk and has no per-file size hook. `Library.__init__` resets `embedding` statuses.
- **Not verified by anyone:**
  - the SHA-256 of `htmx.min.js` (U2 computes it);
  - transitive licences of FastAPI (U2 lists them);
  - that `every 1s` polling and JSON `hx-headers` work with `allowEval:false` (inferred);
  - that htmx's indicator style is an inline `<style>`;
  - browser PDF viewers under our CSP.

#### 1. Design

##### Files

```
manual_assistant/web/__init__.py       create_app(data=None, client=None) -> FastAPI; serve(); bind_local()
manual_assistant/web/core.py           Guard middleware, check_csrf, templates, render(), locked(), Indexer,
                                       setup_state(), UPLOAD_LIMIT
manual_assistant/web/library_page.py   router: /library, /library/docs, /library/upload, /library/remove,
                                       /library/remove-all, /library/process, /pdf/{name}
manual_assistant/web/ask_page.py       router: /, /ask, /ask/{id}, /history, /history/clear
manual_assistant/web/settings_page.py  router: /settings (GET, POST), /settings/test
manual_assistant/web/templates/        base.html _setup.html | library.html _docs.html |
                                       ask.html _stages.html _answer.html history.html | settings.html
manual_assistant/web/static/           htmx.min.js  app.css  vendor.json
```

- Picked the `web/` package over flat `web_*.py` modules: three page units get disjoint files, and Stage 6 needs only `--collect-data manual_assistant`.
- `pyproject.toml`: `packages = ["manual_assistant", "manual_assistant.web"]` and `[tool.setuptools.package-data] "manual_assistant.web" = ["templates/*.html", "static/*"]`. Paths come from `Path(__file__).parent`.
- `FastAPI(docs_url=None, redoc_url=None, openapi_url=None)`: the built-in docs pages load scripts from a CDN.
- `vendor.json` records name, version, URL, SHA-256 and licence. Stage 5 appends PDF.js.
- No JavaScript of our own, no cookies, no sessions, no JSON API, no SSE.

##### Routes

Every GET is free of side effects. Every state change is a POST that ends in a 303, except upload, which returns a fragment.

| Route | Does |
| --- | --- |
| `GET /` | Ask page; with `?job=ID`, the stages block or the answer |
| `POST /ask` | Start a job, 303 to `/?job=ID` |
| `GET /ask/{id}` | Fragment: stages (keeps polling) or `_answer.html` (stops) |
| `GET /history`, `POST /history/clear` | Saved answers newest first; clear |
| `GET /library` | Upload form, refused list, documents table |
| `GET /library/docs` | Table fragment, polled only while the indexer is busy |
| `POST /library/upload` | htmx multipart post |
| `POST /library/remove`, `/library/remove-all`, `/library/process` | Name in a form field; "Try again" for vectors |
| `GET /pdf/{name}` | `FileResponse(lib.pdf_path(name), media_type="application/pdf")`, inline; 404 if unknown |
| `GET /settings`, `POST /settings`, `POST /settings/test` | Test is `<button formaction>` on the same form |
| `GET /static/*` | htmx, CSS |

##### Sharing the Library

`create_app` builds **two** `Library` objects on the same folder, both at startup before any work.

- `app.state.lib` with `app.state.lock`: every request handler and the ask thread. Handlers are sync `def` and use `with locked(request) as lib:` in the body.
- The `Indexer` owns the second. Only its one thread touches it.

Picked two over one (amendment 13) and over three: one lock held through `add()` would freeze the Library page that has to show progress, and a third object buys only concurrent browsing during a chat call. No Library is ever built per request.

##### Indexing seam (Stage 3 replaces the internals, keeps the members)

```python
class Indexer:                                  # core.py
    busy: bool
    progress: dict[str, tuple[str, int, int]]   # name -> ("reading" | "embedding", done, total)
    refused: list[tuple[str, str]]              # (name, reason) from the last upload
    note: str                                   # process()'s reason, "" when vectors are fine
    def add(self, filename: str, data: bytes) -> None   # lib.add, then lib.process
    def remove(self, name: str | None) -> None          # None removes all
    def process(self) -> None
    def wait(self, timeout: float = 30) -> None         # tests
    def stop(self) -> None
```

- Internals: a `queue.Queue` of callables and one daemon thread. A job that raises is caught and recorded in `note`, so the thread never dies.
- Add, remove and process all run in order on that thread, so a remove cannot race an add. Picked this over answering 409 while busy: less code, and the page says "waiting for indexing to finish".
- `create_app` submits one `process()` at startup (queued re-chunks, missing vectors, interrupted work).
- `shortcut:` queued uploads are held in memory until read; Stage 3's stored-PDF jobs replace this.

##### Library page

- **Upload:** one form with `hx-post="/library/upload" hx-encoding="multipart/form-data" hx-trigger="change, submit"`. It holds a labelled `<input type="file" multiple accept=".pdf,application/pdf">` styled as a large drop zone, plus an Add button. Browsers accept a drop on a file input, so a drop uploads at once. The limit is stated beside the control.
- **Refused list:** name and reason, from the route (too big, not a PDF) and from `add()`. Replaced on the next upload. Stored failures also stay as `failed` rows with Remove.
- **Table (`_docs.html`):** name, status, pages, chunks, search (hybrid, or keyword only), added date, "Open PDF", Remove. Warnings under the row.
- **Progress:** "Reading: page 212 of 300" or "Embedding: chunk 640 of 1,900" with a labelled `<progress>`. The container carries `hx-get="/library/docs" hx-trigger="every 1s" hx-swap="outerHTML"` only while `indexer.busy`, so polling stops by itself.
- **Vectors failed:** `indexer.note` with a "Try again" button.
- **Remove, Remove all, Clear history:** plain form posts. Each is a two-step `<details>` confirm. Picked over `hx-confirm`: no script, and it works inside `hx-disable`.

##### Ask page: htmx polling, not SSE

- All three planners chose polling. SSE needs a second vendored file, a long-lived response through the middleware and awkward tests. The Library page polls anyway.
- `POST /ask` creates a job under `secrets.token_urlsafe(16)` and starts a thread: `with lock: job.answer = lib.ask(q, on_stage=job.set)`. It then redirects to `/?job=ID`.
- The poller is `<div role="status" aria-live="polite" hx-get="/ask/ID" hx-trigger="every 1s" hx-swap="outerHTML">`. It shows three fixed labels from a dict (Searching, Reading the excerpts, Checking citations) with the current one marked `aria-current="step"`.
- **Invariant:** the job holds only a stage name until `Library.ask` returns. The template maps the name through the fixed dict. So no model text can reach a response before validation.
- When done, the response is `_answer.html` with no `hx-get`. An unknown id gets a 200 "Ask again, or see History". The last 20 jobs are kept.
- An empty library shows the hint with a link to Library, and starts no job.
- The form is `<label for=question>`, `<input id=question name=question autofocus required>` and a button, so Enter submits natively.
- `base.html` carries over app.py's caption about answering only from the loaded PDFs.

##### `_answer.html` (shared by Ask and History)

- Question, keyword-only note, answer, notices (`role="note"`).
- Each citation as a link with its excerpt in `<pre>`.
- Footer: time, "needed a retry", chat model, search mode.
- `<details>` "What was retrieved (N)".
- No answer: with no chat model chosen, one template branch says "Choose one in Settings"; otherwise `answer.message` as stored. Then the passages.

##### Citations and History

- `<a href="/pdf/{{ c.doc|urlencode }}#page={{ c.page_start }}" target="_blank" rel="noopener">` with visually hidden "(opens in a new tab)".
- Picked the document name over storing a sha in `Answer`: no schema change. A citation is a link only if a document of that name exists now, else text plus "(no longer in the library)". If `answer.asked_at < doc.added_at`, it adds "replaced since; the page may differ".
- History: newest first, one "Clear history" button. Removing documents never touches it. `shortcut:` shows the newest 200 and says so.

##### First run and Settings

- `setup_state(lib)` and `_setup.html` live in core. Ask includes the panel while a model is unset; Settings always. Picked inline rendering over an `hx-get` on load: one route fewer.
- Three states:
  1. Ollama does not answer at ADDRESS: the error, and "You can still search: questions return the matching passages."
  2. Ollama runs with no models: `ollama pull <DEFAULT_CHAT_MODEL>` and `ollama pull <DEFAULT_EMBED_MODEL>`, labelled "for example".
  3. Models exist but none is chosen: a link to Settings.
- States 1 and 2 have "Check again", a plain GET link.
- Settings form: two labelled `<select>`s from `lib.models()`, each with "(none)"; a chosen model that is gone shows as "NAME (not installed)". Test per picker shows "OK in 1.2 s" or the error, without saving. Address is `type=url`, context size `type=number min=1`. A `LibraryError` re-renders with status 400 and keeps the typed values. The data folder is shown as text.
- Any save calls `indexer.process()` (amendment 15).

##### Theme, keyboard, labels

- `app.css`, written whole by U2: `color-scheme: dark`, palette variables, `:focus-visible`, `.visually-hidden`, `.notice`, `.error`, `.dropzone`, `.stages`, `pre.excerpt`, tables, `details`, `progress`, the `.htmx-indicator` rules. Page units add no CSS.
- `base.html`: `<html lang="en">`, skip link, `<nav>` with `aria-current`, `<main>`.
- Native controls only, each with a `<label for>` or visible text. No positive `tabindex`.

##### serve

`manual-assistant [--data DIR] serve [--no-browser]`. No `--port`: nobody asked.

- `__main__.main` handles `serve` before opening its own Library and imports `web` lazily, so pypdf-only installs still import the package.
- It prints "Manual assistant: http://127.0.0.1:8766 (8765 was taken). Ctrl+C stops it." and then calls `webbrowser.open`.
- It returns 1 with the message on `LibraryError`.

#### 2. Security

One pure-ASGI `Guard` in `core.py`, outermost, in this order: Host, method, Origin, body limit. CSRF is an app-wide dependency. Every refusal is a fixed plain-text body that echoes nothing.

| Item | How |
| --- | --- |
| **Bind** | `bind_local(8765)` creates the socket itself on `127.0.0.1`, with `SO_EXCLUSIVEADDRUSE` on Windows and never `SO_REUSEADDR`. It goes to `uvicorn.Server(Config(app, access_log=False, proxy_headers=False, server_header=False)).run(sockets=[sock])`. There is no host option. |
| **Port taken** | Tries 8765 to 8784 and takes the first free one, with no check-then-bind race. All 20 taken: exit 1 with a message. |
| **Host** | The hostname part must be exactly `127.0.0.1` or `localhost`, else 400. Applies to every request. Websocket scopes are closed. |
| **Origin** | Any method other than GET or HEAD must be POST with `Origin == "http://" + Host`, port included, else 403. Missing or `null` is refused. Checked before the body is read. Picked this over passing the port into the app: the same rule, no parameter. |
| **CSRF issue** | One `secrets.token_urlsafe(32)` per process, no cookie. Rendered as `<body hx-headers='{"X-CSRF-Token":"…"}'>` and as a hidden `csrf_token` field in every form (one macro). |
| **CSRF check** | `check_csrf` on every non-GET: the header matches by `hmac.compare_digest`; or the body is urlencoded and its `csrf_token` field matches; else 403 "Reload this page". Multipart must carry the header, so an upload body is never read first. Picked the hybrid: plain forms work, and the upload check stays before the body. |
| **CORS** | No CORS middleware, no `Access-Control-*` header. OPTIONS gets 405. |
| **Escaping** | `Environment(autoescape=True, undefined=StrictUndefined)`. No `\|safe`, `Markup`, `{% autoescape %}`, inline script, `style=` or `hx-on`. Every `{{ }}` in an attribute is double-quoted. A test greps templates and `web/`. |
| **CSP** | `Content-Security-Policy: default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` on every response, errors, static files and PDFs included. Picked over `default-src 'none'` plus per-type sources, and without `object-src 'none'`: it is what the spec asks, and it is the least likely to block a browser's PDF viewer. |
| **Other headers** | `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, `Cache-Control: no-store` (not on `/static`). Not `no-referrer`: it makes browsers send `Origin: null` on form posts. |
| **htmx config** | `<meta name="htmx-config" content='{"allowEval":false,"allowScriptTags":false,"selfRequestsOnly":true,"includeIndicatorStyles":false,"historyCacheSize":0,"refreshOnHistoryMiss":true,"allowNestedOobSwaps":false}'>`. No `hx-boost`, `hx-push-url`, `hx-on`, trigger filters or OOB swaps. |
| **hx-disable** | On every element holding PDF, model or Ollama text: the `_answer.html` root, document names, warnings, errors, refused reasons, model names, test results. Polling containers carry `hx-get` themselves and wrap their content in an `hx-disable` child. Plain forms inside still work. |
| **Upload size** | `UPLOAD_LIMIT = 500 * 1024 * 1024` per request, so per PDF too. A POST with no `Content-Length` gets 411. Every other POST over 64 KB gets 413. An over-limit upload is drained unread and answered with the refusal fragment, so the browser shows our text. Files spool to disk. Picked 411 over counting bytes in `receive`: less code, and uvicorn frames the body by `Content-Length`. |
| **PDF signature** | The first 5 bytes of each part must be `%PDF-`, checked before the rest is read. Else "NAME is not a PDF" in the refused list. |
| **Store by hash** | Unchanged: `Library.add` writes `pdfs/<sha256>.pdf`. The uploaded name only passes through `doc_name()`. |
| **PDF route** | `lib.pdf_path(name)` looks the name up in the database. User input is never joined to a path. |
| **Static** | `StaticFiles`, plus `mimetypes.add_type("text/javascript", ".js")` and `("text/css", ".css")`: the Windows registry can map `.js` to `text/plain`, and `nosniff` would then block htmx. |
| **Outbound** | Only `OllamaClient` through `urlopen`. All assets are relative URLs. `webbrowser.open` is called only by `serve`, on our own URL. No external link is fetched by a page. |
| **Vendored htmx** | 2.0.11, 0BSD. U2 fetches the npm tarball in section 0 once, checks the sha512, extracts `package/dist/htmx.min.js`, checks it against the docs' sha384, commits it, and writes URL and SHA-256 to `vendor.json`. `.gitattributes` gets `*.min.js -text` so the hash holds on Windows. A test re-hashes the file. |

#### 3. Interface changes

```python
### library.py
def ask(self, question: str, on_stage: Callable[[str], None] | None = None) -> Answer
    # "searching" at the start, then "reading" before and "checking" after each chat call:
    # a name, never model text
def pdf_path(self, name: str) -> Path
    # LibraryError when no document has that name or its stored copy is missing
```

- The callback is a small client wrapper around `chat()` inside `library.py`. Picked over a new `answer.ask` parameter: `answer.py` stays byte-identical, so the eval rule is not in question.
- `Answer`, the schema, the service messages and `client.py` do not change.
- `index.py`: only the stale "Streamlit" comment on `check_same_thread`.

#### 4. Build units

Three waves: U1 and U2 together; then U3, U4 and U5 together; then U6.

| Unit | Owns | Needs |
| --- | --- | --- |
| **U1 service** | `manual_assistant/library.py`, `manual_assistant/index.py` (comment), `tests/test_library.py` | none |
| **U2 shell and security** | `web/__init__.py`, `web/core.py`, `templates/base.html`, `templates/_setup.html`, `static/*`, `__main__.py`, `pyproject.toml`, `.gitattributes`, `tests/web.py`, `tests/test_web_security.py`, `tests/test_web_core.py`, `tests/test_cli.py` | none |
| **U3 Library page** | `web/library_page.py`, `library.html`, `_docs.html`, `tests/test_web_library.py` | U1, U2 |
| **U4 Ask and History** | `web/ask_page.py`, `ask.html`, `_stages.html`, `_answer.html`, `history.html`, `tests/test_web_ask.py` | U1, U2 |
| **U5 Settings** | `web/settings_page.py`, `settings.html`, `tests/test_web_settings.py` | U2 |
| **U6 proofs and removal** | `tests/test_web_hostile.py`, `tests/test_web_outbound.py`; delete `app.py`, `.streamlit/`, `tests/test_app.py`; `run.bat`; `.github/workflows/ci.yml`; `README.md`; `CLAUDE.md` | U3, U4, U5 |

- U2 creates the three page modules as one-line stubs (`router = APIRouter()`); from then on each belongs to its page unit.
- `pyproject.toml` is U2's (dependencies `fastapi`, `uvicorn`, `jinja2`, `python-multipart`; dev `httpx`; package-data). U6 makes the one later edit, dropping the `ui` extra. The two never run together.
- **Contract for U3 to U5:** `request.app.state` has `lib`, `lock`, `indexer`, `jobs`; `locked(request)`; `render(request, template, **context)` adds the token; the form macro; `setup_state(lib)`.
- **`tests/web.py`:** `make_app(tmp_path, client)` with teardown `indexer.stop(); lib.close()`; `browser(app)`, a `TestClient(base_url="http://127.0.0.1:8765")` with Origin and token preset; `upload(c, name, pdf)`, which waits for the indexer; `ask(c, q)`, which polls to the final HTML.
- **U6 docs:**
  - `run.bat` runs `.venv\Scripts\manual-assistant serve`.
  - CI installs `.[dev]`.
  - README: "Run it" and the two notes from risks 3 and 10.
  - `CLAUDE.md`: Commands, Architecture, the on-screen untrusted-text rule (autoescape, `hx-disable`, the hostile test), Localhost.
- **Pull request states:** fastapi (MIT), uvicorn (BSD-3), jinja2 (BSD-3), python-multipart (Apache-2.0), httpx (BSD-3, dev only), htmx 2.0.11 (0BSD, vendored), and the transitive list U2 prints with `importlib.metadata`.

#### 5. Tests

All use `tmp_path` data, `FakeClient` and `TestClient`.

**U1 (`test_library.py`)**
- Stage sequence `searching, reading, checking`; `reading, checking` twice on a retry; only `searching` with no chat model.
- `pdf_path` for a known name, an unknown name and a deleted file.

**U2 security (`test_web_security.py`), one failing request each**
- Host: `evil.example`, `127.0.0.1.evil.example` or missing gets 400 on a page, a static file and a POST. `localhost:8765` passes.
- Origin: `http://evil.example`, `http://localhost:3000`, `null` and absent each get 403 with a valid token, and nothing changes.
- CSRF: every POST route found in `app.routes` gets 403 with no token or a wrong one, urlencoded and multipart. The token is accepted as a header and as a urlencoded field. A multipart field alone gets 403.
- All routes use only GET, HEAD or POST. Each POST route answers GET with 405.
- No `access-control-*` header on a foreign-Origin GET. OPTIONS gets 405.
- The exact CSP and the other headers on a page, a fragment, a static file, a 400, a 403 and a 404.
- `/docs`, `/redoc` and `/openapi.json` are 404.
- A non-upload POST over 64 KB gets 413. A POST without `Content-Length` gets 411.

**U2 core (`test_web_core.py`, `test_cli.py`)**
- The hash of `htmx.min.js` equals `vendor.json`, and the file contains `2.0.11`.
- The meta tag parses as JSON with the seven values.
- Source lint: no `|safe`, `Markup`, `autoescape`, `style=`, `hx-on`, inline script or `http(s)://` in `src=`, `<link href=`, `action=` or `url(`. `env.autoescape is True`.
- Static content types are `text/javascript` and `text/css`. An encoded `..` path is 404.
- Indexer: add then `wait()` leaves the document ready with vectors; `progress` seen for both stages; a refused replacement lands in `refused`; `note` set when the fake's embedding fails; remove and remove all.
- `setup_state` returns each of its three states, with non-default model names.
- `bind_local` returns a 127.0.0.1 socket and takes the next port when one is held.
- `main(["serve"])` with `uvicorn.Server.run` and `webbrowser.open` patched: URL matches. `--no-browser` opens nothing. A newer-schema folder returns 1.

**U3 (`test_web_library.py`)**
- Upload: listed as ready with pages, chunks and the warning (patched `MAX_PAGES`). Stored only as `pdfs/<sha>.pdf` for filename `..\..\x<script>.pdf`.
- Refusals with their reason: a non-PDF (nothing stored), a scan, the same file under a second name.
- A request over a patched `UPLOAD_LIMIT` is refused with the text and leaves the library unchanged.
- With embedding blocked on an Event: the fragment shows `embedding`, a `<progress>` and `hx-trigger`. Afterwards it has none.
- Embedding failing: the note, keyword-only wording, and "Try again" builds the vectors.
- Remove one and remove all; history survives both.
- `/pdf/NAME` returns the bytes as `application/pdf`, inline. An unknown name is 404.

**U4 (`test_web_ask.py`)**
- The question input has `autofocus`, a label, and sits in a form with a submit button.
- With chat blocked: the poll shows "Reading the excerpts" and none of the reply text. After release: answer, notice, citation link `/pdf/m#page=1` with `target="_blank"`, excerpt, time, retrieved list.
- A rejected first reply shows "needed a retry". Bad citations twice give `NOT_FOUND`, and the reply text is in no response.
- No chat model, or the fake down: 200 with the message and passages.
- An empty library: the hint and no job. An unknown job id: the message.
- History: newest first; survives a new app on the same folder; includes a CLI ask; clears. A removed document keeps its entry, without a link.

**U5 (`test_web_settings.py`)**
- Pickers follow reported capability, with non-default names. "(none)" unsets. A removed model shows "(not installed)".
- Save round-trips and triggers processing; a new embedding model ends with every document embedded.
- A `file://` address or bad context size gives 400 and stores nothing.
- Test shows seconds, or the error.
- Ollama down: 200 with the notice and Check again. No models: both `ollama pull` lines.
- The data folder is shown.

**U6 hostile text (`test_web_hostile.py`, the port of `tests/test_app.py`)**
- Strings: `<script>alert(1)</script>`, `<img src=x onerror=alert(1)>`, `<b hx-get="/x" hx-trigger="load">`, `![t](http://x/t.png)`.
- Placed in: the PDF outline title, a `Caution:` line, the model answer, the question, an upload filename, a model name, an Ollama error.
- Pages: `/`, `/?job=ID`, `/ask/{id}`, `/history`, `/library`, `/library/docs`, `/settings`.
- On each, parsed with `html.parser`:
  - no `<img>`; no `<script>` except `src="/static/htmx.min.js"`; no `on*` or `style` attribute; no `hx-get="/x"`; `http://x` never inside an attribute;
  - the escaped form `&lt;script&gt;` is present on the answer, History and Library;
  - every text node holding a marker has an `hx-disable` ancestor;
  - the CSP header is present;
  - every POST form has the token field, and every visible control has a label.

**U6 outbound (`test_web_outbound.py`)**
- Default settings, no injected client. `urlopen` is replaced by a recorder that raises `URLError`. `socket.create_connection` and `socket.socket.connect` record and refuse.
- The test walks every page, uploads, asks, runs Test and checks again.
- Every recorded URL starts with `http://localhost:11434`, and nothing else was attempted.

#### 6. Finish checklist

| `app.py` feature | New app | Shown by |
| --- | --- | --- |
| Both model pickers | Settings selects, by reported capability | `test_web_settings`; real run 3 |
| Uploading PDFs | Library drop zone, `POST /library/upload` | `test_web_library`; real run 4 |
| Clearing documents | Remove, Remove all (history kept, per Tyler) | `test_web_library` |
| Indexing progress | Polled `_docs.html` with `<progress>` | blocked-embed test; real run 4 |
| Refused files with reason | Refused list and failed rows | `test_web_library` |
| Page and chunk counts, warnings | Documents table | `test_web_library` |
| Ask | `/` form, job, poll | `test_web_ask` |
| Answer history | History page, kept across restarts | `test_web_ask`; real run 8 |
| Notices | `_answer.html` | `test_web_ask`, hostile test |
| Citations with excerpt | `_answer.html`, PDF link at `#page=N` | `test_web_ask`; real run 6 |
| Time taken, retry note | Answer footer | `test_web_ask` |
| What was retrieved | `<details>` | `test_web_ask` |
| Ollama not running | Setup panel; ask returns passages with a message | `test_web_settings`, `test_web_ask`; real run 2 |
| Spinner "Asking model" | Three stages | `test_web_ask` (blocked fake) |
| Dark theme, localhost only | `app.css`; `bind_local`, Host check | real run; security tests |
| `plain()` escaping | Autoescape and `hx-disable` | `test_web_hostile` |
| "Load the ST documents" | Not carried over; README gives `fetch_docs.py`, then `manual-assistant add` | README |

**Real run, in a temp `--data` folder**
1. `serve` opens the browser; a second `serve` takes 8766.
2. Ollama stopped: the notice shows, and keyword passages work.
3. Start Ollama, Check again, pick models, Test.
4. Drop a long generated PDF: reading, then embedding, with the 300-page warning.
5. Ask while it embeds: the keyword-only note.
6. Ask when ready, click the citation: a new tab at the page, in Edge or Chrome and in Firefox.
7. The devtools console shows no CSP violation. Tab reaches every control; Enter asks.
8. Restart: history and documents are still there.
9. An over-limit upload shows our refusal text.
10. `curl -H "Host: evil"` gets 400.
11. A built wheel contains `htmx.min.js` and the templates.

#### 7. Risks and decisions

1. **Two Library objects, where amendment 13 says one.** Recommend two. Fallback: one Library and one lock, with pages frozen during indexing.
2. **The request lock is held during a chat call or a Test,** so another tab's pages wait. The stage poll does not. Accept, with a `shortcut:` comment; Stage 3 gives ask its own Library.
3. **The 500 MB limit is per request, not per file.** Several large files dropped together are refused with "add them a few at a time". Accept: a per-file limit needs our own multipart parsing.
4. **Queued uploads and `add(bytes)` hold the PDF in memory.** Accepted in Stage 1; Stage 3 reads from the stored file.
5. **Upload and stage polling need htmx.** Everything else is plain forms. Accept.
6. **The CSP on the PDF response may upset a built-in viewer.** One policy everywhere, checked in real run 6. Only if blocked, `/pdf/*` sends `frame-ancestors 'none'` alone, and the headers test says so.
7. **A stale tab after a restart gets 403 "Reload this page".** Accept; no auto-refresh.
8. **History links carry no revision.** The name and `added_at` rule above, with no migration.
9. **Service messages name CLI commands.** One template branch for "no chat model"; the rest as stored. Rewording belongs to Stage 6.
10. **A second `serve`, or the CLI, on the same data folder** may index twice or reset the shown status (a Stage 1 shortcut). Accept; note in the README.
11. **Remove waits behind the document being indexed.** Accept; Stage 3's jobs lift it.
12. **The 300-page cap stays until Stage 3.** Say so in the pull request.
13. **FastAPI pulls in pydantic and `opentelemetry-api`.** The spec names FastAPI. Install plain `fastapi`; the outbound test covers it and the pull request lists the licences.
14. **urllib follows redirects and system proxy settings for the Ollama address.** Leave `client.py` alone; the outbound test covers the default address only.
15. **A drop outside the drop zone opens the PDF in the tab.** Accept with a large zone; preventing it needs custom JavaScript.
16. **Screenshot in the README.** Retake it in the real run, or list it under "Needs Tyler".

Skipped on purpose: `--port`, a wizard page, upload progress bar, re-index button, light theme, paging beyond 200, JSON API, SSE, storing the sha in history, the "204 while unchanged" poll trick.

Not checked: I ran nothing and re-verified none of the planners' htmx, npm or PyPI facts; the htmx SHA-256, the inferred htmx behaviours in section 0 and the PDF viewer under the CSP are settled by U2's tests and the real run.

#### Amendments after the plan check

A fresh reviewer checked the merged plan. These override the plan above:

1. **Stages must be visible.** `POST /ask` computes everything the job page needs (setup state, empty-library check, chat model) and stores it on the job. `GET /?job=ID`, `GET /ask/{id}` and `base.html` never touch a `Library`. Test: with chat blocked on an Event, `GET /?job=ID` returns before release and shows a stage.
2. **Asking gets its own `Library`** (a third object on the same folder) behind its own `ask_lock`, so a chat call never holds the request lock and other pages stay responsive. One question at a time.
3. Each citation shows `excerpt(c, a.answer)` (the lines Stage 5 will highlight), not the whole chunk; U4's test asserts it.
4. **Polling never replaces forms.** Only a status and progress region is polled (it contains no `<form>`); Remove, Remove all and their `<details>` confirms sit outside it. Test: the polled fragment has no `<form>`. A static `role="status"` wrapper holds the polled child, so screen readers announce it.
5. Upload: `hx-target` is the polled status region, `hx-swap="outerHTML"`. The refused list lives in that region. `Indexer.busy` is set before `queue.put`. Upload refusals (too big, not a PDF, stale token) return status 200 with the refusal fragment, so htmx swaps them. `Indexer.refused` holds only refusals that leave no `failed` row (route refusals, a refused replacement, the same file under a second name).
6. The ask thread wraps everything in `try/except Exception`: `job.error` set, a fixed "Something went wrong; ask again" shown with no `hx-get`. Test.
7. "Check again" is a button in a `<form method="get">`.
8. First-run state 3 lists the installed model names (inside `hx-disable`).
9. U6 also fixes README's architecture row for `app.py` and the sentence about `data/index.sqlite` being the Streamlit page's cache. `run.bat` keeps its first-run install, guards on `manual-assistant.exe`, installs `"."`, and runs `serve`.
10. The Library page shows `indexer.note` with app wording ("use Try again"), not the CLI's "run the command again".
11. **CSRF for multipart is checked in `Guard`, before the body is read**: any POST with `multipart/form-data` must carry a matching `X-CSRF-Token` header. Urlencoded forms keep the dependency. Test: a tokenless multipart POST gets 403 and the route is never called. The plan's "PDF signature checked before the rest is read" is dropped: the signature is checked on the spooled part.
12. **No proxy.** `client.py` opens every request through a module-level `_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open`, so a system proxy never receives document text. `tests/conftest.py` blocks `manual_assistant.client._open` as well as `urlopen`; `test_client.py` and the outbound test patch `_open`. U1 owns these three files.
13. `Guard` sets each security header only when the response has not set it, so Stage 5's viewer can set its own policy. The CSP string is one constant in `core.py`; the hostile test's page list is one module-level constant.
14. A `RequestValidationError` handler returns a fixed 400 text. Refusal bodies stay fixed but name the fix (e.g. 400 "Open the address that manual-assistant serve printed.", 403 "Reload this page.").
15. The pull request says why each dependency is needed, not only its licence.
16. The token is rendered `hx-headers='{{ {"X-CSRF-Token": csrf}|tojson }}'`; the template lint exempts that one attribute.
17. If Firefox is not installed, the Firefox part of real-run step 6 goes to `docs/MANUAL-CHECKS.md` and "Needs Tyler".
18. `Library`'s docstring and the index.py comment are updated for the shared, locked use. Decision recorded: three `Library` objects (requests, indexer, ask) instead of amendment 13's one.
19. `tests/web.py` offers `add_doc(app, name, pdf)` that calls `app.state.indexer.add(...)` then `wait()`; only U3 tests the HTTP upload.
20. The outbound test patches only `client._open` and `urllib.request.urlopen` (no socket patches: on Windows the event loop uses a loopback `socketpair`).
21. U2 creates `app.state.jobs = {}`; U4 owns the `Job` class in `ask_page.py`.
22. `uvicorn.Config(..., host="127.0.0.1", port=<bound port>)`; `bind_local` calls `listen()` before the browser opens; test that the socket accepts a connection.
23. The PDF route is `GET /pdf?name=NAME` (link `/pdf?name=NAME#page=N`), so names made of dots cannot be normalised away by the browser. U3's path test covers `..`.
24. Dropped: the "replaced since; the page may differ" rule; `historyCacheSize`, `refreshOnHistoryMiss` and the `.htmx-indicator` CSS (nothing uses them; `includeIndicatorStyles:false` stays because htmx would inject an inline style the CSP blocks).

### Build

Six units in three waves, each in its own worktree, integrated by cherry-pick with pytest and
ruff after each: U1 service (`ask` stage callback, `pdf_path`, the proxy-free opener) and U2
shell and security (`web/`, Guard, CSRF, Indexer, setup, htmx 2.0.11, `serve`); then U3
Library, U4 Ask and History, U5 Settings; then U6 (hostile-text and outbound tests, Streamlit
removed, `run.bat`, CI, README, CLAUDE.md). Deviations kept: htmx `responseHandling` swaps 4xx
into the target so Guard's 403/411/413 show as text; the polled route is `/library/status` and
sends `HX-Refresh` when indexing ends; `_macros.html` holds the CSRF field; FastAPI's built-in
OpenTelemetry is switched off in `create_app` and asserted off.

htmx: npm tarball `htmx.org-2.0.11.tgz`, sha512 checked against the registry's integrity and
the docs' sha384 SRI; `htmx.min.js` SHA-256
`d6fdc75f204e6bdefa99b69bf1e6d4ac69b8a364f77929f45c13476b4000f717`, recorded in
`manual_assistant/web/static/vendor.json`.

### Found by the real run and fixed

- **Ollama address.** `localhost` resolves to `::1` first; Ollama listens on IPv4 only, and
  Windows takes about a second to refuse, so every request (tags, show, embed, chat) cost an
  extra second. `Library.models()` took 16.9 s with 15 models, and since the Ask page's
  first-run check calls it under the request lock, `POST /ask` took 16.8 s and the stages were
  never seen. The default is now `http://127.0.0.1:11434`: `/api/tags` 0.15 s, all 15
  `/api/show` 0.4 s, `POST /ask` 0.54 s, and the stages show.
- **First run said nothing when all was well.** Settings now says "Ollama answers at ADDRESS
  and has N models installed."

### Review

Three fresh reviewers (spec, bugs, security), each finding challenged by a refuter. Fixed
(confirmed): dropping a PDF on the drop zone away from the small file button opened the PDF in
the tab (the input now covers the zone, CSS only); saving Settings on first run while Ollama
was down stored "(none)" and stopped the suggested models from ever being pre-selected;
`bind_local` set no `SO_REUSEADDR` off Windows, so a restart there would move to the next
port; `run.bat` skipped installing new dependencies into an existing `.venv`. Refuted but
fixed because they cost a line: the Library page read the table before the busy flag; the
Ollama client followed redirects to another host (now refused, with a test against two local
servers). Refuted and not changed: Test uses the saved Ollama address; the outbound test does
not patch sockets (all requests go through `client._open`); the README screenshot (retaken in
Stage 7 or listed for Tyler).

### Real run

`python -m manual_assistant --data %TEMP%\ma-s2-run serve --no-browser`, driven in the
desktop app's browser pane (Chromium), against Ollama with `qwen2.5:7b` and
`qwen3-embedding:0.6b`:

- Ask page in the dark theme; the question box has focus on load; Enter asks.
- Settings: pickers by reported capability (12 chat, 3 embedding models), "Test chat model":
  "OK in 4.0 s"; the data folder shown.
- Library: ES0182 uploaded through the file input; "Embedding ES0182" with a progress bar
  while polled; then ready, 45 pages, 112 chunks, hybrid. A text file named `notes.pdf`:
  "Not added: notes is not a PDF." The file input covers the whole drop zone.
- Ask "Why does my I2C bus stay busy after a reset?": stages Searching, Reading the excerpts,
  Checking citations, then the answer citing `ES0182 p. 23 · Start cannot be generated after a
  misplaced Stop` with its excerpt, time, model, search mode and "What was retrieved (5)"
  (the extra end-to-end check: pass).
- The citation opened `/pdf?name=ES0182#page=23` in the browser's PDF viewer at page 23. No
  console errors and no CSP violations.
- History lists every answer; after a restart the library and all 5 answers are still there.
- Ollama address set to a dead port: the Ask page shows "Ollama is not answering" with Check
  again, and a question returns the keyword passages with the message. No error page.
- A second `serve` printed `http://127.0.0.1:8766 (8765 was taken)`. `curl -H "Host:
  evil.example"` got 400; a foreign Origin POST and a token-less POST got 403; the CSP,
  `nosniff`, `Referrer-Policy` and `Cross-Origin-Resource-Policy` headers are present.

### Finish checklist (everything `app.py` did)

| `app.py` feature | Where now | Shown by |
| --- | --- | --- |
| Chat and embedding model pickers | Settings | `test_web_settings.py`; real run |
| Uploading PDFs | Library drop zone | `test_web_library.py`; real run |
| Clearing documents | Library: Remove, Remove all | `test_web_library.py` |
| Indexing progress | Library status region, polled | `test_web_library.py` (blocked embed); real run |
| Refused files with their reason | Library "Not added" list and failed rows | `test_web_library.py`; real run |
| Page and chunk counts, warnings | Library table | `test_web_library.py`; real run |
| Ask | Ask page, job with stages | `test_web_ask.py`; real run |
| Answer history | History page, kept across restarts | `test_web_ask.py`; real run |
| Notices | Answer | `test_web_ask.py`, `test_web_hostile.py` |
| Citations with their excerpt | Answer, link to the PDF page | `test_web_ask.py`; real run |
| Time taken and the retry note | Answer footer | `test_web_ask.py`; real run |
| What was retrieved | Answer, `<details>` | `test_web_ask.py`; real run |
| Clear message when Ollama is not running | Setup panel; passages with a message | `test_web_settings.py`, `test_web_ask.py`; real run |
| "Load the ST documents" | Not carried over: README gives `fetch_docs.py`, then `manual-assistant add` | README |

### Gates

```
> pytest
200 passed, 1 warning
> ruff check .
All checks passed!
> ruff format --check .
42 files already formatted
> python evals/run_evals.py keyword-check
keyword recall@5: 31/37 = 0.838 (floor 0.83)
missed: s01 s04 r01 r02 b01 b03
```

The warning is Starlette's notice that its test client will want `httpx2`; it does not affect
the app. No test calls a model server (`tests/conftest.py` blocks `client._open` and
`urlopen`).

## Stage 3: long documents

Branch `stage-3-long-documents`. Status: done. Draft pull request https://github.com/tyler-macinnis/manual-assistant/pull/12 (base `stage-2-app`); CI green (10 checks).

### Plan

One planner, then a fresh reviewer.

### Stage 3 plan: long documents

I read PLAN.md, STATUS.md, CLAUDE.md, `ingest.py`, `index.py`, `library.py`, the `web/` package, `__main__.py`, the tests, `evals/run_evals.py` and `ci.yml`. I measured the facts below in `.venv` (numpy 2.5.5, Python 3.15). Nothing in the repository was changed.

#### 0. Facts that shape the plan

| Fact | Consequence |
| --- | --- |
| BLAS `M @ q` gives two **identical rows different scores depending on their position**. This happened in 5 of 15 shapes in float64 and 7 of 15 in float32. `(M * q).sum(axis=1)` and einsum always scored them equal. | Exact ties are real: DS8626 and ES0182 both end with the same "IMPORTANT NOTICE" page. The Python loop scored those pages equal and broke the tie by index, but `@` would split them. So use an elementwise multiply in float64, then a row sum (section 1.6). |
| For 6,000 × 1,024 vectors: the Python loop takes 193 ms, `astype(f64) @` 9 ms, `(M*q).sum(1)` 16 ms. On random data all four methods ranked exactly like the loop. | 16 ms is well under the 200 ms target. |
| Building `Index(...)` over 6,000 chunks of about 230 words takes 0.48 s. A keyword search takes 0.6 ms. | Rebuilding on every question is the real cost, so the index is cached in memory per `Library`. "Ready to answer" should fit in 3 s. |
| Making an 1,800-page PDF with `tests/pdfgen.make_pdf` takes 0.12 s and reading it 0.77 s. Page lines must vary in their words, not only their digits, or `_body_lines` drops them as running headers. | The 1,800-page test is cheap. |
| DS8626 has 206 pages and ES0182 has 45. | Removing the 300-page cap leaves the evals' chunks, and so keyword-check (31/37), unchanged. |
| CI `retrieval-check` runs `pip install pypdf` only, then runs `keyword-check`, which imports `index.py`. | That step must also install numpy, or CI goes red. |
| numpy's licence expression is BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0. | All of these allow MIT distribution. |
| `data/docs/SLAU445.pdf` (676 pages, not committed) is on this machine. | Use it in the real run to show reading past page 300 on a real PDF. |

#### 1. Design

##### 1.1 Page cap setting
- `read_pdf(..., max_pages=0)`: 0 means every page. `MAX_PAGES` is removed. When a limit applies, the warning wording stays the same: "X has N pages; only the first M were indexed."
- Settings key `max_pages`, default 0. `set_settings(max_pages=...)` accepts an integer of 0 or more. Anything else raises `LibraryError`, and the message names `manual-assistant settings --max-pages 0`.
- On the command line: `settings --max-pages N`, printed as "Page limit: none" or "Page limit: N pages". The Settings page gets a number input, "Page limit per document (0 = no limit)".
- **A changed limit applies to documents already in the library.** `documents.max_pages` records the limit each document was read with. When the library opens, and after the setting changes, a document is re-queued if `max_pages != cap AND (pages = max_pages OR (cap > 0 AND pages > cap))`. Migration 2 sets existing rows to 300, so documents capped before Stage 3 are re-read in full automatically.

##### 1.2 Schema: migration 2
```sql
CREATE TABLE chunk_vectors (
  sha TEXT NOT NULL, version INTEGER NOT NULL, pages INTEGER NOT NULL,  -- which chunking
  model TEXT NOT NULL,             -- "model|document prefix", the key Cache.vectors uses
  start INTEGER NOT NULL,          -- first chunk in this batch
  count INTEGER NOT NULL, dim INTEGER NOT NULL,
  data BLOB NOT NULL,              -- count*dim float32 unit vectors
  PRIMARY KEY (sha, version, pages, model, start));
ALTER TABLE documents ADD COLUMN next_sha TEXT NOT NULL DEFAULT '';   -- a replacement being indexed
ALTER TABLE documents ADD COLUMN max_pages INTEGER NOT NULL DEFAULT 0;
UPDATE documents SET max_pages = 300;                                 -- rows so far were read under the old cap
-- only if a `vectors` table exists (an existing folder): each old whole-document set becomes one batch
INSERT INTO chunk_vectors SELECT v.sha, v.version, d.pages, v.model, 0, length(v.data)/(4*v.dim), v.dim, v.data
  FROM vectors v JOIN docs d ON d.sha = v.sha AND d.version = v.version
  WHERE v.dim > 0 AND length(v.data) = json_array_length(d.chunks) * v.dim * 4;
DELETE FROM vectors;
```
- Chunks depend only on the PDF, `CHUNKER_VERSION` and the number of pages read. So `(sha, version, pages)` identifies the chunking: switching the page limit back reuses the vectors.
- When the library writes a docs row whose chunks differ from the stored row for the same `(sha, version)` (a `reindex` after a pypdf upgrade, say), it first deletes that row's vectors.
- Embedding text and normalisation are exactly what `Cache.vectors` uses (`f"{prefix}{c.path}\n{c.text}"`, then `_unit`), so migrated vectors and new ones agree.
- `Cache.load`, `Cache.vectors` and the `vectors` table stay for the evals. The library stops using `Cache.load` (it deletes by name) and `Cache.embedded`.

##### 1.3 Statuses: a document joins search when its indexing finishes
| Status | Meaning | Searchable |
| --- | --- | --- |
| `queued` / `reading` | The stored PDF must be read, or is being read: a new document, an interrupted read, a chunker or page-limit change. | no |
| `embedding` | Chunks are stored and vectors are still missing: a first indexing. | no |
| `ready` | Finished. If the embedding model changes later, vectors are built while the document stays `ready`. | yes |
| `failed` + error | As in Stage 1. | no |

- `_searchable()` returns `status = 'ready'` only.
- Hybrid search needs every ready document to have every vector for the model. Otherwise search is keyword only, with the "N of M" note. Documents still being indexed are excluded, so they never switch off hybrid search for the others.
- `__init__` no longer resets `embedding` to `ready`: that status is now resumable work.
- If an embedding request fails (`AIError`), every document still pending is finished without vectors (`ready`, or swapped in for a replacement), and the reason is returned, as Stage 1 does today. Documents never wait on Ollama to become searchable.

##### 1.4 Jobs, batches and resuming
- **`add(source, filename, progress)`**:
  1. Hashes the source. A `Path` is streamed through `hashlib.file_digest`.
  2. Runs the Stage 1 checks: same file twice changes nothing; the same file under another name is refused. That check now also looks at `next_sha`.
  3. Stores `pdfs/<sha>.pdf` by copying through a temp file and `os.replace`. A path is never read whole into memory.
  4. Records the work before reading it: a new name gets a row with status `reading`; a replacement of a working document sets `next_sha`.
  5. Calls `read_pdf(self._pdf(sha), name, progress, cap)` and stores the chunks with `INSERT OR REPLACE INTO docs` keyed by sha. Unlike `Cache.load`, it does not delete rows with the same name.
  6. A new document becomes `embedding`; a replacement stays pending. Refusals behave as in Stage 1: a refused new name stays as `failed`; a refused replacement clears `next_sha`, deletes its file, and returns `failed` with nothing stored.
  7. Returns a `DocInfo` for the revision just read.
  - add() never makes a document searchable. That always happens in `process()`.
- **`process(progress, stop)`**:
  1. **Reads:** rows `queued`/`reading`, and any `next_sha` without a current-version docs row (a kill during the read of a replacement). The stored copy is checked by a streaming hash (`_intact(sha)` replaces `_stored`, which loaded the whole file into memory).
  2. **Orphan sweep:** as today. Both `sha` and `next_sha` count as named.
  3. **Vectors, one document at a time:** first pending documents (`embedding` rows and replacements), then ready documents that lack vectors for the model. For each document:
     - The resume point is `SUM(count)` for the key; batches are always written in order, so they form a prefix.
     - For each batch of `EMBED_BATCH` from there: check `stop()` and that the stored embedding model is unchanged, call `client.embed`, then insert the batch in its own transaction and report progress `(done, total)`.
     - When the document is complete: new documents go to `ready`; replacements are swapped (below).
  - With no embedding model, step 3 just finishes every pending document.
  - A batch that has been committed is never embedded again. A batch in flight at a kill was never saved, so it is embedded once on resume.
- **Replacing an existing name.** The old row keeps `sha` and `status = 'ready'` and stays searchable, while the new revision's chunks and vectors sit under `next_sha`. Both docs rows share a name, but search filters on documents' `(name, sha)`, so their chunk ids never meet. The swap is one transaction:
  - `sha = next_sha`, `next_sha = ''`, `ready`, new `added_at` and `max_pages`;
  - delete the old docs row and the old sha's `chunk_vectors`;
  - then unlink the old PDF.
  - A newer replacement replaces a pending one; the pending one's chunks, vectors and file are deleted.
  - Re-adding the old file cancels a pending replacement.
  - `remove(name)` deletes both revisions, both files, and every `chunk_vectors` row whose sha no document names.
- **The embedding model changes.** The partial set for the old model stays stored and resumes if that model is chosen again. Vectors for the old model are never deleted on a model change, only when their document is removed or replaced.
- **Uploads.** The upload route streams each file (`shutil.copyfileobj`, 1 MB at a time) into `<data>/uploads/` after checking `%PDF-` in its first bytes, then calls `indexer.add(name, path)`. The job calls `lib.add(path, ...)` and deletes the upload in `finally`. `create_app` deletes files in `uploads/` older than `ORPHAN_AGE`.
  - shortcut: an upload still waiting in the queue when the app stops is not resumed (add it again). Recording a row at upload time would fix it if it turns out to matter.
- **Indexer.**
  - Still one thread and one job per uploaded document (`add`, then `process`). The startup `process()` resumes everything left in SQLite.
  - New: `remove()` and `stop()` interrupt embedding at the next batch, through `stop=` (a counter of pending removals behind a lock, plus a stopping flag). The remove job then runs at once, and `process()` is queued after it to resume.
  - Reading cannot be interrupted: RM0090 takes 1 to 2 minutes at most.
  - This lifts Stage 2 risk 11 ("remove waits behind indexing").

##### 1.5 The other documents stay searchable
- The app's `ask_lib` searches ready documents only, while the indexer's `Library` writes batches in short transactions on its own connection.
- SQLite stays in rollback-journal mode with Python's default 5 s busy timeout.
- `Library.ask` on an empty search, with some documents still indexing, says: "Your documents are still being indexed. Ask again when the Library page shows them ready (manual-assistant list)."
- The Ask page's `_empty` counts `ready` documents only, and its message says the same thing.

##### 1.6 numpy search: `index.py`
- `Index.__init__` stores `self.vectors = np.asarray(vectors, np.float32).reshape(len(chunks), -1)` (an empty list gives shape `(0, 0)`). It accepts a float32 matrix (no copy), a list of `array('f')` (from `build_index` and the evals) or a list of lists (tests).
- `_by_embedding`:
  ```python
  q = np.asarray(self.embed_query(query), dtype=np.float64)
  # Not @: BLAS sums a row differently by where it sits, so equal rows (the same notice
  # page in two documents) could score apart; the Python loop scored them equal.
  scores = (self.vectors * q).sum(axis=1)  # float32*float64 products are exact
  return np.argsort(-scores, kind="stable")[:RANK_DEPTH].tolist()  # ties: lower index first
  ```
- Each float32 × float32 product is exact in float64. The sum then differs from Python's compensated `sum()` by about 1e-16, and equal rows score exactly equal. Stable argsort on `-scores` sorts the same way as `(-score, i)`. Keyword search, `_fuse`, SURE_HITS and the constants are untouched.
- `build_index` and `Cache` keep their signatures, and the evals change nowhere. Their only new requirement is numpy installed (CI step).

##### 1.7 In-memory index cache, per `Library`
- On each `search`/`ask`, `_index()` runs two small queries:
  - `rows = SELECT d.name, d.sha, c.pages FROM documents d JOIN docs c ON c.sha = d.sha AND c.version = ? WHERE d.status = 'ready' ORDER BY d.name`. It reads no chunk JSON.
  - Per `(sha, pages)`, `SUM(count)` from `chunk_vectors` for the model key and version, over about 400 rows.
- Keyword part: when `(CHUNKER_VERSION, rows)` changes, load only those shas' chunks, build `Index(chunks)`, and drop the matrix.
- Vector part: hybrid only if every ready document with chunks has `SUM(count) == len(chunks)`. Build one float32 matrix when `(keyword key, model key)` changes: blobs ordered by document, then `start`, read with `np.frombuffer` and stacked.
- Per query: `copy.copy(base)` with `.vectors = matrix` and `.embed_query = lambda _q: qvec` (still embedded once, still inside `try` for `AIError`).
- Invalidation needs no messages between the three `Library` objects, because the key is read from SQLite on every search. A document added, finished, removed or replaced changes `rows`; a chunker or page-limit change changes the status, sha or pages; a model change changes the model key.
- In the app only `ask_lib` builds a cache. The command line builds one per command.

#### 2. Interface changes
```python
### ingest.py
def read_pdf(source: bytes | Path, name: str, progress: Progress | None = None,
             max_pages: int = 0) -> Document          # 0 = every page; MAX_PAGES removed

### index.py
class Index:
    def __init__(self, chunks: list[Chunk],
                 vectors: np.ndarray | Sequence[Sequence[float]] | None = None,
                 embed_query: Callable[[str], Sequence[float]] | None = None) -> None
    vectors: np.ndarray | None                         # (len(chunks), dim) float32
### build_index, Cache.load/documents/remove/vectors: unchanged.
### Cache.embedded: unused after U1; the conductor deletes it and its test lines when integrating U1.

### library.py
MIGRATIONS = [_create_tables, _vector_batches]
@dataclass(frozen=True)
class Settings: chat_model: str; embed_model: str; ollama_url: str; context_tokens: int; max_pages: int
class Library:
    def add(self, source: bytes | Path, filename: str, progress: Progress | None = None) -> DocInfo
    def process(self, progress: Progress | None = None,
                stop: Callable[[], bool] | None = None) -> str   # stop: checked before each batch
    def set_settings(self, *, chat_model=None, embed_model=None, ollama_url=None,
                     context_tokens=None, max_pages: int | None = None) -> Settings
    # documents/remove/reindex/search/ask/history/pdf_path: same signatures, semantics as in section 1

### web/core.py
class Indexer:
    def add(self, filename: str, path: Path) -> None   # the job reads it, then deletes it
    def remove(self, name: str | None) -> None         # interrupts embedding at the next batch
    def stop(self) -> None                             # interrupts too, then joins
### web/__init__.py: create_app makes <data>/uploads and deletes files there older than ORPHAN_AGE

### __main__.py
###   add: lib.add(Path(file), file, _progress); OSError still gives "refused: ... Check the path."
###   settings --max-pages N   (0 = no limit)
```
- `pyproject.toml` adds `numpy>=2` to `dependencies`, with a comment: "numpy does the embedding search".
- `ci.yml`: `retrieval-check` runs `pip install pypdf numpy`.

#### 3. Build units (disjoint files, in order)

| Unit | Order | Owns | Notes |
| --- | --- | --- | --- |
| **U1 core** | first | `ingest.py`, `index.py`, `library.py`, `pyproject.toml`, `.github/workflows/ci.yml`, `tests/test_ingest.py`, `tests/test_index.py`, `tests/test_library.py`, new `tests/test_chunk_reference.py` and `tests/chunk_reference.json`, plus the one `MAX_PAGES` line in `tests/test_web_library.py` | Commit 1 is the chunk reference against the unchanged `ingest.py` (section 4). Then ingest and index, then library. Some tests searched right after `add`; they now call `process()` first. That is the new rule ("joins search when finished"), not a weakened test, and the PR says so. |
| **U2 app** | after U1 | `web/core.py`, `web/__init__.py`, `web/library_page.py`, `web/ask_page.py`, `web/settings_page.py`, `templates/settings.html`, `templates/ask.html`, `tests/test_web_core.py`, `tests/test_web_library.py`, `tests/test_web_settings.py`, `tests/test_web_ask.py` | Runs alongside U3. |
| **U3 CLI and benchmark** | after U1 | `__main__.py`, `tests/test_cli.py`, new `scripts/benchmark.py`, new `tests/test_benchmark.py` | Runs alongside U2. |
| **U4 docs** | after U2 and U3 | `README.md`, `CLAUDE.md`, `docs/MANUAL-CHECKS.md` | Runs `scripts/benchmark.py` itself for the numbers it writes. |

`docs/STATUS.md` stays the conductor's. After U1, the conductor runs `pip install -e ".[dev]"` so that numpy is recorded as a dependency.

#### 4. Tests

##### Must not change
- **Chunks** (`test_chunk_reference.py`, U1).
  - Fixtures:
    - `evals/fixtures/injection.pdf`, read only.
    - A doc built with `pdfgen`, using heading lines, a contents page, a revision-history section, running headers and footers on at least 4 pages, and one section longer than `WHOLE_CHARS`, so it splits with overlap.
    - A doc with no structure, so it falls back to fixed splits.
    - A 320-page doc.
  - Capturing "before":
    1. U1's first commit adds the test file with a `__main__` writer. Run at the stage branch's head with `ingest.py` untouched, the writer dumps `pages`, `warnings` and `[asdict(c) for c in chunks]` for each fixture into `tests/chunk_reference.json`.
    2. The test passes in that commit, against the old code. Nothing under `evals/` is written.
    3. The ingest commit changes only the 320-page fixture's call, to `max_pages=300`, the old default. The JSON never changes.
  - The test reads each fixture both from bytes and from a `Path`, and both must equal the reference.
  - Real run (conductor): dump the chunks of DS8626 and ES0182 from a worktree at the stage base and from the stage head; the two must be equal. Keyword-check must stay at 31/37.
- **Rankings** (`test_index.py`, U1).
  - `LoopIndex(Index)` overrides `_by_embedding` with the old loop: `sum(map(mul, q, row.tolist()))`, sorted by `(-score, i)`.
  - Corpus: chunks from the reference fixtures plus `CHUNKS`, with two vector sets:
    - FakeClient's 64-dimensional bag-of-words vectors, which tie often;
    - seeded random float32 unit vectors, 1,001 × 1,024 and 37 × 1,023, with identical rows planted at offsets that span block boundaries (the case that breaks `@`).
  - About 20 queries, including some with no keyword hit. Assert identical ids for `keyword`, `embedding` and `hybrid` at `k=TOP_K` and `k=RANK_DEPTH`, and for the full `_by_embedding` list.
  - Also assert that equal rows come out adjacent, lower index first.
  - The existing index tests pass unmodified.

##### Build items
| Item | Test (unit) |
| --- | --- |
| `read_pdf(max_pages=…)`, warning wording, `Path` source | `test_ingest` (U1). `test_page_cap…` passes `max_pages=2` instead of monkeypatching. |
| Page-limit setting | `test_library` (U1): validation; cap 300 on the 1,800-page doc re-reads it to 300 pages with the warning, and 0 re-reads it to 1,800 with none; a migrated row at 300 pages is re-queued. `test_cli` (U3): `settings --max-pages`. `test_web_settings` (U2): the field saves, and a bad value gives 400 with the message. |
| Migration 2 | `test_library` (U1). Build a Stage 2 folder with `migrate(db, MIGRATIONS[:1])`, `Cache.load` and `Cache.vectors`, then open a `Library`: the document is `embedded`, search is hybrid, and no embed call is made. `user_version` is 2. |
| Statuses and join-on-finish | `test_library` (U1): after `add`, a new document is `embedding` and not found by search; after `process()` it is `ready` and found. Hybrid search over the others stays on while one is pending. |
| Replacement in the background | `test_library` (U1): with v1 ready, add v2 and stop process after one batch. v1 is searchable and v2 is not; across a restart the same holds. `process()` then swaps: v2 found, v1 gone, the old PDF and its vectors deleted, ids `NAME:n`. A newer replacement supersedes the pending one. |
| Batches and resume | `test_library` (U1), see Done when. Also: a model change mid-embedding stops at the next batch; switching back resumes the partial set with no batch embedded twice; old-model vectors are kept. |
| Index cache | `test_library` (U1). Searching twice with nothing changed builds nothing (monkeypatch `library.Index` to count constructions). A second `Library` adds, processes, removes, or changes the model or chunker version: the first one's next search reflects it. |
| Uploads to disk | `test_web_library` (U2): the job is given a `Path` under `uploads/` (spy on `Indexer.add`), and `uploads/` is empty after `wait()`; `create_app` removes old upload files. `test_web_core` (U2): `Indexer.add(path)` deletes the file even when the job fails. |
| Remove and stop interrupt | `test_web_core` (U2): with embedding blocked on an Event, `remove(name)` cuts the job at the next batch, the document is gone, and the other documents resume. |

##### Done when
- **1,800 pages** (`test_library`, U1, about 2 s). `make_pdf` builds 1,800 pages, each with one line of varied words. `Library.add` followed by `process()` with FakeClient gives `pages == 1800`, no warnings, and `max(page_end) == 1800`. Searching for a word that appears only on page 1,500 cites `p. 1500`.
- **Stop partway, then resume** (`test_library`, U1).
  - A document of 7 batches, processed with `stop=lambda: len(client.embed_calls) >= 3`, leaves status `embedding` and 3 batches stored. Then `close()`.
  - A new `Library` with a new client runs `process()`. The new client makes exactly 4 calls, and across both clients every chunk text is embedded exactly once.
  - Kill variant: a client that raises `RuntimeError` on its 4th call (a crash, not an `AIError`). After a restart the resumed run makes 4 calls.
- **A question answered while another document indexes** (`test_web_ask`, U2).
  - The client blocks `embed` only on the thread named `indexer`.
  - Document A is ready. B is uploaded, and while it blocks, `ask(c, q about A)` returns a cited answer from A in hybrid mode with nothing from B.
  - Release the client: B becomes `ready`.
- **Benchmark** (`scripts/benchmark.py`, U3). Uses a `tempfile.TemporaryDirectory`, never the user's folder.
  - Builds three PDFs with `tests/pdfgen`, sized like the real set (about 1,750, 206 and 45 pages), with sections of about 1,000 to 1,500 characters, totalling about 6,000 chunks.
  - Indexes them through `Library.add` and `process()` with an in-script fake client: 1,024 numbers per text from a numpy RNG seeded by the CRC32 of the text. Prints the indexing time (fake embeddings) and the actual chunk count.
  - `close()`, then measures **ready to answer**: from `Library(folder)` to the first `search()` that returns hybrid results over every chunk. That covers opening and migration checks, loading chunks and vectors, BM25 tokenising, building the matrix and one search. It excludes Python start-up and imports, and the query embedding.
  - Then 50 varied queries: prints the median and slowest `search()` time, minus the fake client's measured embed time.
  - Output: `ready to answer: X.XX s (target 3 s)` and `search: median N ms, slowest M ms (target 200 ms, query embedding not counted)`. It fails nothing.
  - `tests/test_benchmark.py` runs `main()` with about 60 chunks and 8 dimensions and checks both lines print.
  - In the app, the first question after start or after a document finishes pays the ready time once.

##### Gates
`pytest`, `ruff check .`, `ruff format --check .`, and `keyword-check` at 31/37 or better. No test calls a model server, and `conftest.py` is unchanged.

#### 5. Docs (U4)
- **README Limitations:**
  - Drop "Only the first 300 pages…". Say instead: documents of any length are read, and a page limit can be set in Settings or with `--max-pages`.
  - Replace "Search is pure Python…" with the real limit: every chunk is kept in memory. The library is sized for a few thousand pages, with the benchmark's measured "ready" and "search" times on this machine (dated), and is not a document library.
- **README architecture table** (line 37): "300-page cap" becomes "page limit (none by default)". Note numpy for embedding search.
- **README "What has changed since the snapshot":**
  - Long documents are read in full; DS8626 and ES0182 are under 300 pages, so their chunks are unchanged.
  - Embedding search uses numpy, and a test shows it ranks exactly as the measured Python loop did.
  - Indexing runs in the background and resumes after a restart.
- **README "Run it":** a document joins search when it has been read and embedded; the progress shown; restarting resumes; `settings --max-pages`.
- **CLAUDE.md**
  - Commands: add `python scripts/benchmark.py` and `manual-assistant settings --max-pages N`.
  - Architecture:
    - `index.py`: BM25 in Python, embedding search in numpy.
    - `library.py`: statuses, `next_sha` replacement, `chunk_vectors` saved per batch, the in-memory index cache keyed from SQLite.
    - `web/`: Indexer interrupts, `uploads/`.
  - Cache keys: vectors are keyed by sha, chunker version, pages read, `model|prefix` and first chunk.
  - New rule under "Rules that span files": numpy must rank exactly as the Python loop did; `tests/test_index.py` holds the loop as the reference.
  - Dependencies: numpy is core.
- **`docs/MANUAL-CHECKS.md`:** adding RM0090 through the app (Tyler's own check): progress past page 300, asking while it embeds, restarting mid-embedding, then resuming.
- **PR:** numpy, why it is needed, and its licence expression; the benchmark output, and which target was missed, if any.

#### 6. Risks and decisions

| # | Risk or decision | Recommendation |
| --- | --- | --- |
| 1 | `@` versus elementwise multiply and row sum | Elementwise in float64, measured at 16 ms. `@` splits exact ties by row position (measured). Its comment says why. |
| 2 | A new document is not searchable, even by keyword, until it is embedded. | Follow the spec. Others stay hybrid. If `AIError` interrupts embedding, pending documents join keyword-only search, so none waits on Ollama. |
| 3 | A re-read (page-limit change, or Stage 4's `CHUNKER_VERSION` bump) hides the document until it is read and embedded again: docs is keyed by sha, so two chunkings of one file cannot coexist. | Accept. Put it in the PR for Stage 4. |
| 4 | A changed page limit applies to existing documents (`max_pages` column, re-queue rule). | Do it. The fallback, "applies to new reads only, and the Settings page says so", saves about 10 lines but leaves capped documents stuck: re-adding the same file changes nothing. |
| 5 | Remove and stop interrupt embedding between batches (counter in the Indexer, `stop=` in `process`). | Do it. It is the same seam the resume test needs, and it lifts Stage 2 risk 11. A read in progress (up to about 2 minutes) is not interrupted. |
| 6 | An upload still queued when the app stops is lost. | Accept with a `shortcut:` comment. The file in `uploads/` is cleaned after an hour. |
| 7 | Concurrency: three connections in rollback-journal mode; the indexer commits once per batch. | No WAL unless the real run shows "database is locked". Switching to WAL is one pragma in `Library.__init__`. |
| 8 | Memory: one cached `Index` and matrix per searching `Library` (about 24 MB of vectors, a 49 MB float64 temporary per query, and the BM25 postings). | Accept for about 2,000 pages. The README states the limit. Only `ask_lib` caches in the app. |
| 9 | The first question after start, or after a document finishes, pays the rebuild (about 1 s at 6,000 chunks). | Accept. No warm-up thread. |
| 10 | Python's compensated `sum()` and numpy's pairwise sum could order two *distinct* vectors whose scores are within 1e-15. | Accept. It is astronomically rare with real embeddings, and the fixed-corpus test proves equality. |
| 11 | `Cache.embedded` becomes dead code. | The conductor deletes it and its test lines when integrating U1. `Cache.vectors` and `Cache.load` stay for the evals. |
| 12 | CI `retrieval-check` lacks numpy. | U1 edits `ci.yml`. Without it CI goes red. |
| 13 | A model re-pulled with a different vector size under the same name gives a matrix of mixed sizes. | Not handled (rare). Note it for Stage 6's clear-message work. |
| 14 | `documents()` still runs `json_array_length` over all chunk JSON, which the status poll calls every second. | Accept: tens of milliseconds. |
| 15 | Two serves, or a serve and the CLI, on one folder. | Unchanged Stage 1 shortcut. Batch inserts are idempotent (primary key), so work done twice is harmless. |

Left out on purpose: a persisted keyword index, shorter vectors, a vector database, WAL, a cross-process job claim, resuming queued-but-unstarted uploads, interrupting a read, warming the cache at start-up, sharing the index cache between `Library` objects, and keeping a re-read document searchable.

What I did not check: none of this design was built or run. The timings come from scratch scripts, not the benchmark. The ready-time estimate (about 1 to 1.5 s at 6,000 chunks) and the concurrency behaviour under real Ollama are open until U3's benchmark and the real run. If the tie test ever fails on CI's CPU, the scoring line in `index.py` is the place to look.

#### Amendments after the plan check

A fresh reviewer checked the plan. These override it:

1. **No `next_sha`, no background swap.** A replacement is read by `add()`; while it reads, the old revision stays searchable. When the new revision reads successfully, the old one's docs row, `chunk_vectors` and PDF are deleted in one transaction (the rule `Cache.load` follows today), and the new revision joins search when it is embedded. A refused replacement leaves the old one untouched, as in Stage 1. Every `next_sha` item in the plan (column, swap, superseding, cancel on re-add, two-revision remove, b11) is dropped.
2. **`chunk_vectors` key is `(sha, version, model, start)`**: no `pages` column. Whenever a sha's chunks are rewritten (a re-read, a page-limit change, `reindex`), that sha's vectors are deleted in the same transaction. Migration 2 is simpler accordingly.
3. **`_index()` reads one snapshot**: every read it does (key rows, counts, chunks, blobs) runs inside one `BEGIN ... COMMIT`. `Index.__init__` checks `vectors.shape == (len(chunks), dim)` instead of reshaping; if the stored sizes differ, or the query vector's length differs from the matrix's, search falls back to keyword with a note that names the fix (choose the embedding model again in Settings, or `manual-assistant settings --embed-model NAME`). No `ValueError` reaches the user.
4. **The page-limit re-queue rule runs only at the start of `process()`**, on the thread that indexes. `set_settings` and `__init__` do not re-queue. Settings' save already queues `process()`; the CLI `settings --max-pages` calls `_process`. Status updates that finish a document are conditional (`WHERE name=? AND sha=? AND status=?`), so a concurrent re-queue is not overwritten.
5. **`reindex(name)`** deletes that sha's docs row (by sha) and its `chunk_vectors` in one transaction, then queues it.
6. **CLI `ask` and `search` no longer call `_process()`.** When documents are still being indexed, the message says how to finish: run `manual-assistant add FILE.pdf` again (add runs `process()`, which resumes).
7. **Shutdown:** `Indexer.stop()` empties the queue before its sentinel (queued uploads are already accepted as lost) and sets the stop flag so embedding stops at the next batch; `close(app)` skips `indexer.lib.close()` if the thread is still alive after the join.
8. **Remove does not jump the queue**: a remove waits behind queued adds, but the add in progress stops embedding at the next batch. The plan's "runs at once" is corrected in the PR and STATUS; Stage 2 risk 11 is only partly lifted.
9. **`add()` hashes while it copies** into a temp file in `pdfs/`, then `os.replace`s it to `<sha>.pdf`: one read, always consistent. (pypdf still reads the stored file whole into memory to parse it.)
10. **Any `Exception` while embedding** (not only `AIError`) finishes the pending documents keyword-only and records the reason, so a document is never left hidden. The kill in the resume test uses a `BaseException` (`KeyboardInterrupt`), which this does not catch.
11. Small points: batch inserts use `INSERT OR IGNORE`; `count = len(texts)` and the reply length is checked; the per-batch model check reads `self._get("embed_model")`, not `settings()`; upload files are named with a random token (`tempfile.mkstemp` in `uploads/`), never from the uploaded name, and the hostile-text test covers it.
12. **Changed assertions are listed in the PR** with the reason (a new document joins search when finished): `add()` returns `embedding`; tests that searched right after `add` call `process()` first. The orphan-race test is re-pointed at the library's `read_pdf` call so it still tests the race.
13. **Benchmark "ready to answer" includes start-up**: it times a subprocess (`sys.executable`) that imports the package, opens the `Library` and runs the first hybrid search, and prints that next to the in-process time. `scripts/benchmark.py` adds the repo root to `sys.path` to import `tests/pdfgen`.
14. The PR says why the search is an elementwise multiply and row sum in float64 rather than the spec's "matrix product" (BLAS splits exact ties by row position, measured).
15. The chunk-reference commit reads fixtures from bytes only; the `Path` case is added in the ingest commit. The 1,800-page test asserts `page_start <= 1500 <= page_end`. New model-change tests use non-default names. U1 deletes `Cache.embedded` and its test lines itself. U1 and U2 both touch `tests/test_web_library.py` (U1 only the `MAX_PAGES` line); U2 starts after U1 is integrated.
16. `Index` rounds hand-written vectors to float32; tests that need exact scores use values exact in float32. The planted-ties test keeps dimension 1,023 so CI on another CPU checks the row-sum behaviour.
17. Stage 2 documents capped at 300 pages are re-read on upgrade and hidden until read and embedded again; the Library page shows them as reading/embedding, and the README says so.

### Build

Four units in three waves, each in its own worktree, integrated by cherry-pick with pytest and
ruff after each: U1 core (chunk reference first, against the unchanged chunker; then page
limit, migration 2 with `chunk_vectors`, statuses, batch-saved vectors with resume, numpy
search, the in-memory index read in one snapshot); then U2 app (uploads streamed to disk under
random names, Indexer stop and remove cut embedding at the next batch, page-limit field, Ask
waits for documents still indexing) and U3 command line and benchmark; then U4 docs.

Changed test assertions (U1), each because a new document now joins search only when it is
read and embedded: `add()` returns `embedding` where tests expected `ready`; tests that
searched right after `add` call `process()` first; `vectors` became `chunk_vectors` in table
counts; `test_embedding_model_change` now expects hybrid search after adding a pending
document (pending documents no longer switch hybrid off; the "N of M" note is still asserted
earlier in the test); monkeypatch targets moved from `index.read_pdf`/`cache.load` to
`library.read_pdf` (the orphan-race test still runs the second `process()` mid-read);
`Cache.embedded` and its test lines are deleted with the method.

### Review

Two fresh reviewers (spec, bugs), each finding challenged by a refuter. Fixed (confirmed): an
upload made while a long document embedded was invisible and waited for the whole embedding
(queued uploads now show as "Waiting", cut the embedding at the next batch, and the document
with the fewest chunks left goes first); the command line's `ask` and `search` never indexed,
so re-reads from stored PDFs and vectors that failed never happened there (`manual-assistant
add` with no files now finishes indexing from the stored copies, and the hint names it); the
cached vector matrix went stale when a document's vectors were rebuilt between two searches
(a vector generation counter is now part of its key); a 19-digit page limit crashed every
later add (now refused above 1,000,000); asking about a document still being indexed gave a
plain "couldn't find" (the answer's note now names the documents not searched yet). Refuted:
the elementwise multiply instead of a matrix product (deliberate, documented; it keeps exact
ties in the Python loop's order).

### Real run

- **Chunks unchanged**: DS8626 (206 pages, 254 chunks) and ES0182 (45 pages, 112 chunks)
  chunked by `stage-2-app`'s `ingest.py` and by this branch's: identical.
- **Migration**: the Stage 2 run folder opened with this code: `user_version` 2, ES0182's 112
  vectors moved into `chunk_vectors` as one batch, the old `vectors` table empty, ES0182
  ready with vectors, nothing re-embedded, search answered.
- **App, fresh folder** (`qwen2.5:7b`, `qwen3-embedding:0.6b`): ES0182 uploaded and ready;
  then SLAU445 (676 pages, 969 chunks; not committed) uploaded: "Embedding SLAU445: chunk 32 of
  969" while ES0182 stayed ready and hybrid.
- **Answered while another indexes**: "Why does my I2C bus stay busy after a reset?" answered
  in 7.4 s with hybrid search, citing `ES0182 p. 23`, while SLAU445 embedded.
- **Restart resumes**: the server stopped mid-embedding with 272 of 969 vectors saved and
  SLAU445 still `embedding`; after a restart the Library page showed "Embedding SLAU445: chunk
  336 of 969", and it finished with exactly 969 vectors stored.
- **Past page 300**: SLAU445 is listed with 676 pages; 132 chunks start past page 600. The
  command line answered an eUSCI I2C question citing `SLAU445 p. 637 · I2C Master Transmitter
  Mode` (the extra end-to-end check: pass).
- `manual-assistant add` with no files on that folder: exit 0, both documents ready with
  vectors.

### Benchmark

```
> python scripts/benchmark.py
indexed 2001 pages, 6003 chunks in 7.0 s (made-up vectors of 1024 numbers)
ready to answer: 0.38 s in process, 0.75 s from a cold start (target 3 s)
search: median 17 ms, slowest 18 ms (target 200 ms, query embedding not counted)
```

Both targets are met.

### Gates

```
> pytest
245 passed, 1 warning
> ruff check .
All checks passed!
> ruff format --check .
45 files already formatted
> python evals/run_evals.py keyword-check
keyword recall@5: 31/37 = 0.838 (floor 0.83)
missed: s01 s04 r01 r02 b01 b03
```

Every Build, Must-not-change and Done-when item is demonstrated: page limit
(`test_ingest`, `test_library`, `test_cli`, `test_web_settings`); background jobs, progress,
batch-by-batch vectors and resume (`test_library` stop/kill-and-resume, `test_web_core`,
the real run); joining search when finished (`test_library`); numpy search
(`test_index` ranks identically to the Python loop, ties included); chunk output unchanged
(`test_chunk_reference` against a reference written by the old chunker, and the real run);
1,800 pages indexed past page 300 (`test_library`); answering while another document indexes
(`test_web_ask`, the real run); the benchmark above.

## Stage 4: tables

Branch `stage-4-tables`. Status: done. Draft pull request https://github.com/tyler-macinnis/manual-assistant/pull/13 (base `stage-3-long-documents`); CI green (10 checks). Table reading is on by default: the fallback was not needed.

Measured before planning (conductor, this machine, 32 logical CPUs): `read_pdf` on DS8626
(206 pages) 1.82 s best of 3 = 8.9 ms per page (runs 1.89, 1.88, 1.82 s); pdfplumber
`find_tables()` on every page 57 ms per page (496 tables on 164 pages). The 3x bound is
about 26.7 ms per page.

### Plan

One planner (who prototyped both speed attempts), then a fresh reviewer.

### Stage 4 plan: tables

I read PLAN.md (stop rules, Stage 4), STATUS.md (Stage 3 plan, amendments, real run), CLAUDE.md, `ingest.py`, `library.py`, `web/__init__.py` and `web/core.py` (startup `process()`), `tests/pdfgen.py`, `tests/test_ingest.py`, `tests/test_chunk_reference.py`, `evals/run_evals.py` and `ci.yml`. I prototyped in `.venv`, reading DS8626 only. The scratch scripts are in `C:\Users\thmac\AppData\Local\Temp\claude\s\447590510873\scratchpad\` (`proto.py`, `bench2.py`, `bench3.py`, `grid.py`). I changed nothing in the repository.

#### 0. Measured facts (this machine, 32 logical CPUs, 2026-12-18)

All timings are interleaved best of 3 wall clock on DS8626 bytes (206 pages). The machine is noisy: runs roughly doubled after the first round, so every number must be compared within one session.

| Variant | Best | ms/page | vs base |
|---|---|---|---|
| Base `read_pdf` | 1.79 s | 8.7 | 1.0x |
| **Attempt 1**: pdfplumber only on pages whose pypdf text has a `Table N.` line (132 of 206), PDF opened once, `page.close()` after each page, serial | 6.63 s | 32.2 | **3.7x: fails** |
| **Attempt 2**: attempt 1, plus a spawn process pool fed while pypdf reads; each worker opens the PDF once, 4 workers | 2.70 s | 13.1 | **1.5x: passes** |
| Attempt 2 with 8 workers | 3.14 s | 15.3 | 1.8x |

- 4 workers beat 8 because each worker costs about 0.3 s to start and import pdfplumber.
- With 2 workers it came to 1.7x in an earlier session.

**Keyword-check with the prototype chunker:** 32/37 (b01 is now hit; b01 is in the tuning split). The misses are s01 s04 r01 r02 b03, against 31/37 today.

**Reference fixtures:** with table reading on, all five fixtures in `chunk_reference.json` come out byte-identical. "outlined" has a `Table 1.` caption but no ruling, so pdfplumber finds nothing there.

**Other checks:**
- pdfplumber returns rotated header text reversed ("46PFQL", "epyt niP"). `t.extract(char_dir_rotated="btt")` fixes it ("LQFP64", "type Pin").
- A Courier text grid with ruling lines drawn by pypdf is found exactly by pdfplumber, and pypdf reads it as space-padded lines (`grid.py`).

#### 1. Design

##### 1.1 Where tables enter: `read_pdf`, before `_body_lines`

pypdf still produces each page's text. For a page whose pypdf text has a line matching `CAPTION = ^Table\s+\d+(?:[.-]\d+)*\.?\s` (this covers ST's "Table 7." and TI's "Table 2-1."), `_page_tables` runs pdfplumber's `find_tables()` and `extract(char_dir_rotated="btt")`. `_merge(text, tables)` then rewrites that page's text:

1. **Cells.** Whitespace is collapsed (`" ".join(c.split())`) and `None` becomes `""`. Columns stay aligned, so every row has the same number of `" | "` separators.
2. **Skipped tables.** A table with fewer than 2 rows or fewer than 2 columns is skipped. These are boxed notes and figure frames: on DS8626 pdfplumber finds 496 "tables", 206 of them on caption pages.
3. **Header.**
   - Normally the header is row 0.
   - If row 0 has merged cells (`None`), fill each gap from the cell to its left, then join row 0 and row 1 column by column into one header line, e.g. `Pin number LQFP64 | Pin number WLCSP90 | … | Pin name … | Notes`.
4. **Which pypdf lines the table replaces.**
   - `T = _norm(all cells in row order)`. A pypdf line is *covered* if `_norm(line)` is non-empty and a substring of `T`.
   - The window runs from the first to the last covered line with at least 4 normalised characters. Inside the window, covered lines are removed. Uncovered lines stay, after the table. Lines outside the window are never touched.
   - If fewer than 2 such lines are covered, the table is ignored and the page keeps its pypdf text.
5. **Caption.** Use the last unused `CAPTION` line above the window, else the first unused one on the page. It is moved to sit directly before the header. pypdf often emits the caption and header *after* the rows (DS8626 p. 51), so this also puts the outline heading where the table starts.
6. **Rendering.** Caption line, header line, then one line per row as `" | ".join(cells)`.
7. **Return value.** `_merge` returns the new page text plus, for each table, `(caption, header, rows)`.

`read_pdf` then runs `_body_lines` as now. A small `_table_heads(lines, tables)` walks the result: on each page, it finds a table's header line, then marks each following line equal to that table's next row. It returns `repeat: dict[int, list[Line]]` (line index → `[caption, header]`).

Nothing else changes: outline and heading detection, running-header removal, the contents and revision-history skips.

**Failure.** Any exception in the table step (a worker crash, `BrokenProcessPool`, pdfplumber failing on a page) adds the warning "Tables in NAME could not be read (reason); its text is indexed without them." and keeps the pypdf text. Table reading never refuses a document that pypdf can read.

**Untrusted text.** Cell text joins the same path as pypdf text: `_defuse` in the prompt, Jinja autoescape on the pages. There is no new surface.

##### 1.2 `_split` keeps the caption and header with every piece

`_split(lines, repeat=None)` takes `repeat` offset to the section: `{i - start: h for i, h in repeat.items() if start <= i < end}`.

- **New piece.** When a piece starts (after a cut, or at the start of the section) and the next line is a marked row, the piece begins with its `[caption, header]`, skipping any already in the overlap. Then come the usual `OVERLAP_LINES` lines, then new lines.
- **Size.** The size that triggers a cut includes the repeated lines. A piece always takes at least one new line, so a very wide header still ends the loop.
- **Last piece.** With no repeated lines, the end rule stays exactly `len(current) > OVERLAP_LINES`; the reference test pins this. With them, subtract the repeated lines first.
- **`repeat=None` is today's `_split`, byte for byte.**

##### 1.3 Speed: both attempts in one code path

```python
TABLE_WORKERS = min(4, os.cpu_count() or 1)  # 0 = find tables in this process (attempt 1)
POOL_PAGES = 16  # a shorter document is read in-process: starting workers costs more
```

- The executor is created lazily on the first caption page, only when `tables and TABLE_WORKERS and total > POOL_PAGES`:
  - `ProcessPoolExecutor(TABLE_WORKERS, mp_context=get_context("spawn"), initializer=_open_tables, initargs=(source,))`.
  - It uses `spawn` on every OS: the web app reads on its indexer thread, and forking a threaded process is unsafe.
  - A `Path` is opened by path in each worker; bytes (only `Cache.load`, i.e. the evals) are pickled once per worker.
  - Each caption page is submitted as soon as pypdf has read it, so pdfplumber runs alongside pypdf.
  - After the loop, collect the results and merge.
- The in-process path (small documents, or `TABLE_WORKERS = 0`) calls the same `_page_tables` on a local `pdfplumber.open`.
- `pdfplumber` is imported inside these functions (one-line comment: it adds about 0.3 s to every CLI start).
- **"Seconds per page"** means the wall clock of `read_pdf(Path("data/docs/DS8626.pdf"), "DS8626")` divided by 206. "Before" and "after" are best of 3, interleaved in one session. "Before" is a worktree at the stage base 6b9d5c0. Attempt 1 is measured with `monkeypatch`/`ingest.TABLE_WORKERS = 0`, with no extra code. All three numbers go into STATUS, with every run listed, the CPU count, and the note that it is wall clock on 32 logical CPUs; total CPU time rises about 4x.

##### 1.4 `CHUNKER_VERSION` 2 → 3 and the background re-chunk: confirmed, no library change

- `Library.__init__` re-queues every `ready`/`embedding` row whose sha has no docs row at `index.CHUNKER_VERSION` (`library.py:232-239`).
- `create_app` queues `indexer.process()` at startup (`web/__init__.py:74`). `process()` re-reads from `pdfs/<sha>.pdf`, and `_save` → `_drop` deletes the old chunks and vectors, then re-embeds.
- On the command line, `manual-assistant add` with no files does the same.
- `test_library.py:236/247` already covers a version change.
- As Stage 3 risk 3 says, a re-read document is hidden until it is read and embedded again. The PR and README say so.
- The evals' `Cache` keys on `CHUNKER_VERSION` too, so the repo's eval cache is rebuilt by itself.

##### 1.5 The chunk-reference test evolves without weakening

- `chunk_reference.json` is **not regenerated**; it still pins the pre-Stage-3 chunker.
- The test is parametrised over `tables in (False, True)`. Every fixture must equal the reference both ways:
  - `False` pins the table-off path exactly.
  - `True` pins that table reading leaves PDFs without ruled tables untouched, including "outlined", which has a caption and so does call pdfplumber.
- The docstring is updated to say both. Table output itself is tested by properties (section 4), not by a new snapshot.

#### 2. Fallback (from the spec's "If it does not hold")

**Trigger.** After U1 is integrated, the conductor runs keyword-check and the timing in 1.3. The fallback is built if either holds:

- keyword hits fall below 31; or
- default `read_pdf` is more than 3.0x slower per page than base, best of 3 in the same session (about 26.7 ms/page at the conductor's 8.9).

Attempts 1 and 2 are the two honest attempts. I measured attempt 1 at 3.7x (fails) and attempt 2 at 1.5x (passes).

**If triggered, unit UF replaces the default-on behaviour:**

1. **`ingest.py`**
   - `read_pdf(..., tables=False)` becomes the default, and `CHUNKER_VERSION` goes back to 2, so default output is identical and nobody's documents are re-read.
   - Add `TABLES_VERSION = 3`: the docs `version` stored for chunks read with tables.
2. **`library.py`**
   - New setting `read_tables` (stored "0"/"1", default off), set with `set_settings(read_tables: bool | None)`.
   - `self._version()` returns `TABLES_VERSION` when the setting is on, else `CHUNKER_VERSION`. It replaces the 7 uses of `index.CHUNKER_VERSION` in `library.py`.
   - Pass `tables=` to both `read_pdf` calls.
   - Copy `__init__`'s "no docs row at this version → queued" statement to the start of `process()`, following Stage 3 amendment 4, so a toggle re-reads in the background.
   - docs is keyed by sha, so one chunking exists at a time; toggling re-embeds.
3. **Command line and app.**
   - `settings --tables on|off` on the command line.
   - A Settings-page checkbox "Read ruled tables (slower)" with its test.
4. **Dependency and import failure.**
   - pdfplumber becomes the optional extra `[tables]`.
   - Turning the setting on when the import fails raises `LibraryError` naming `pip install "manual-assistant[tables]"`.
5. **Tests**
   - `test_library`: on re-reads and table rows appear; off restores the old chunks.
   - The reference test runs unchanged.
   - keyword-check runs the off path and stays at 31.
6. **The PR** says the fallback was taken, with the numbers that triggered it.

#### 3. Interface changes

```python
### manual_assistant/ingest.py
CHUNKER_VERSION = 3
TABLE_WORKERS = min(4, os.cpu_count() or 1)   # 0 = in-process
POOL_PAGES = 16
CAPTION = re.compile(r"^Table\s+\d+(?:[.-]\d+)*\.?\s")
def read_pdf(source: bytes | Path, name: str, progress: Progress | None = None,
             max_pages: int = 0, tables: bool = True) -> Document
def _open_tables(source: bytes | Path) -> None              # worker initializer (module level, spawn-safe)
def _page_tables(index: int) -> list[list[list[str | None]]]  # one page's tables
def _merge(text: str, tables) -> tuple[str, list[tuple[str, str, list[str]]]]
def _table_heads(lines: list[Line], tables: dict[int, list[tuple[str, str, list[str]]]]) -> dict[int, list[Line]]
def _split(lines: list[Line], repeat: dict[int, list[Line]] | None = None) -> list[list[Line]]

### tests/pdfgen.py: existing calls produce identical bytes (the reference test checks it)
def make_pdf(pages, outline=None, metadata=None,
             rules: dict[int, list[tuple[float, float, float, float]]] | None = None,  # page index -> line segments
             font: str = "Helvetica") -> bytes
def ruled_table(caption: str, rows: list[list[str]], widths: list[int]) -> tuple[list[str], list[tuple]]
    # Courier 10 pt = 6 pt per character, 12 pt leading from (40, 760): the caption line, then
    # space-padded rows, and the grid's horizontal and vertical segments around them
```

- `library.py`, `index.py`, `Cache.load`, `web/` and `__main__.py` are unchanged on the main path.
- `pyproject.toml`: `"pdfplumber>=0.11.11"` in `dependencies`, with the comment "pdfplumber finds ruled tables; pypdf still reads the text".
- `ci.yml` `retrieval-check`: `pip install pypdf numpy pdfplumber`, or keyword-check fails at import on DS8626's caption pages.
- `evals/run_evals.py`: if the final keyword-check is 32/37, raise `KEYWORD_RECALL_FLOOR` to 0.86, per CLAUDE.md's "raised when retrieval improves". b01 is a tuning question, so no held-out disclosure is needed.

#### 4. Build units (disjoint files, in order)

| Unit | Owns | Content |
|---|---|---|
| **U1 core** | `ingest.py`, `tests/pdfgen.py`, `tests/test_ingest.py`, `tests/test_chunk_reference.py`, `pyproject.toml`, `.github/workflows/ci.yml` | Commit 1: pdfgen `rules`/`font`/`ruled_table`, and the reference test parametrised over `tables` while `read_pdf` has no such parameter yet (`tables=False` only), passing against the unchanged chunker. Commit 2: the table step, `_split` repeat, pool, `CHUNKER_VERSION = 3`, the tests below. Then the conductor runs `pip install -e ".[dev]"`, the gates and the measurement (1.3), and decides on the fallback (2). |
| **UF fallback** (only if triggered) | `ingest.py` (defaults), `library.py`, `__main__.py`, `web/settings_page.py`, `templates/settings.html`, `pyproject.toml` (extra), `tests/test_library.py`, `tests/test_cli.py`, `tests/test_web_settings.py` | Section 2. |
| **U2 docs** (after U1 or UF) | `README.md`, `CLAUDE.md`, `evals/run_evals.py` (floor only, if 32) | Section 5. STATUS stays the conductor's. |

##### Tests (U1, `test_ingest.py` unless noted)

- **Done when: `test_a_ruled_table_too_long_for_one_chunk_keeps_caption_and_header_in_every_piece`.**
  - Fixture: `ruled_table("Table 3. Pin functions", header + about 55 rows of varied words, widths)`, over 2,400 characters, with a prose line before it.
  - Assertions:
    1. At least 2 chunks hold rows.
    2. Every chunk holding a row has the caption line and the header line before its first row.
    3. Every row appears in some chunk as a `" | "` line, and the space-padded pypdf version of a row appears nowhere.
    4. **Negative control:** with `tables=False`, some piece lacks the header. This proves the test detects the old behaviour.
- **`test_pool_and_in_process_table_reading_agree`.** A 20-page document with a ruled table on several pages: `TABLE_WORKERS=2` and `TABLE_WORKERS=0` give equal chunks. This exercises spawn on Windows and Linux, about 1 s.
- **`test_a_table_that_cannot_be_read_keeps_the_text_and_warns`.** Monkeypatch `_page_tables` to raise. The chunks equal `tables=False` and the warning is present.
- **`test_a_caption_without_ruling_changes_nothing`.** Covered by the reference parametrisation; no separate test.
- **Merged header.** A unit test of the header rule on plain lists (row 0 with `None` cells joined with row 1). pdfgen cannot draw merged cells, so this is not tested on a PDF.

##### Gates

`pytest`, `ruff check .`, `ruff format --check .`, and keyword-check with at least 31 hits (prototype: 32). No model server, temporary folders only, `conftest.py` unchanged.

##### Real run (conductor)

1. Measure 1.3 and write it into STATUS, with every run.
2. Open a Stage 3 temporary data folder holding DS8626 with this code: the document goes to `queued`, then `reading`, then `embedding`, then `ready` by itself, and the Library page shows it.
3. Ask a pin question, e.g. "What are the alternate functions of PA2?". The citation shows a `" | "` row from Table 7.

#### 5. Docs (U2)

- **README Limitations.** Replace "Diagrams and wide tables are read badly" with:
  - Ruled tables that have a "Table N." caption are read with pdfplumber, one row per line with cells separated by `|`, and the caption and header are repeated on every chunk of a long table.
  - Tables without a caption or without ruling lines, merged data cells and diagrams are still read as loose text.
  - Rotated header words can come out in the wrong order.
  - Reading uses up to 4 worker processes, with DS8626 before and after in ms/page (date, machine, CPU count).
- **README "What has changed since the snapshot":**
  - Tables are read as above.
  - The chunks of DS8626 and ES0182 changed, and keyword recall@5 is 32/37 (the real number).
  - An existing library re-reads and re-embeds every document once, in the background, and each is hidden until done.
  - The evals have not been re-run.
- **CLAUDE.md**
  - Architecture, `ingest.py`: tables via pdfplumber in spawn worker processes, merged into pypdf's text; `_split` repeats caption and header.
  - Dependencies: pdfplumber is core, with its licences.
  - New rule: any entry point that reads PDFs keeps an `if __name__ == "__main__":` guard (spawn re-imports `__main__`), and a frozen build calls `multiprocessing.freeze_support()`.
  - The chunk reference pins both `tables=False` and table-free PDFs with `tables=True`.
- **"Needs Tyler":** re-run `python evals/run_evals.py retrieval`, `chat --model qwen2.5:7b`, then `report`. Chunking changed, and the run's rules forbid running them.

#### 6. Dependency

**Core**, not an optional extra (unless the fallback is taken, then `[tables]`).

- With tables on by default, chunk output must not depend on what is installed: cache keys do not include it, and CI keyword-check would silently differ.
- It is not an ML runtime or a system binary. Installed size is about 46 MB, mostly Pillow, cryptography and pypdfium2.

**Licences for the PR** (from the installed metadata):

| Package | Version | Licence |
|---|---|---|
| pdfplumber | 0.11.11 | MIT |
| pdfminer.six | 20260107 | MIT |
| pypdfium2 | 5.15.2 | BSD-3-Clause, Apache-2.0, plus licences of the bundled PDFium dependencies, in the wheel's `licenses/` folder (`LICENSES`, `BUILD_LICENSES`). The PR names that folder. |
| Pillow | 13.0.0 | MIT-CMU |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| cffi | 2.1.1 | MIT-0 |
| pycparser | 3.12 | BSD-3-Clause |
| charset-normalizer | 3.5.3 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |

All allow MIT distribution. Wheels for Python 3.15 were already checked in pre-flight.

#### 7. Risks and decisions

| # | Risk or decision | Recommendation |
|---|---|---|
| 1 | Wall clock depends on CPU count. It passes here with 4 workers (1.5x); a 2-core laptop would be about 3-4x, and total CPU time is about 4x everywhere. | Accept. STATUS and README name the machine. `TABLE_WORKERS = min(4, cpu_count)`. |
| 2 | Spawn safety: `__main__.py`, `run_evals.py`, `benchmark.py` and `fetch_docs.py` have guards, and so does the console-script wrapper. Uvicorn reads on a thread, which is fine with spawn. PyInstaller needs `freeze_support()`. | Use spawn explicitly. Put `freeze_support()` on Stage 6's list (STATUS). |
| 3 | Substring line matching can drop a short prose line inside a table's window, or miss a table, which then stays pypdf text. | Accept. Only within the window; a table that cannot be matched is left alone. The reference test and keyword-check guard it. |
| 4 | Only tables with a `Table N.` caption are read. | Accept. ST and TI caption every table, and it is what makes attempt 2 cheap. README says so. |
| 5 | Upgrade re-reads and re-embeds every document, hidden until done (minutes for RM0090). | Accept, as Stage 3 risk 3. PR and README say it. |
| 6 | Published eval numbers go stale; the run may not re-run them. | README bullet, plus "Needs Tyler" with the commands. |
| 7 | Stage 5: rendered `a \| b \| c` rows are not in PDF.js page text, so a highlight lookup by line fails on table chunks. | Note for Stage 5: compare normalised text (`_norm`), not raw lines. |
| 8 | Progress reaches 100% while workers finish (about 1 s). | Accept. |
| 9 | A table failure must never refuse a document. | Catch, warn, keep pypdf text (tested). |
| 10 | Timing noise on this machine (runs doubled between rounds). | Interleave and take best of 3 in one session; record every run. |
| 11 | Floor: raise to 0.86 only if the final code gives 32/37. | Do it in U2 (CLAUDE.md rule). |

Left out on purpose:
- No setting unless the fallback triggers.
- No pdfplumber text replacing pypdf's.
- No pinned snapshot of table chunks.
- No detection of uncaptioned tables.
- No persistent worker pool between documents.
- No table settings tuning.

I did not check: none of the merge code was written in the repo. The 32/37 and the timings come from the scratch prototype, which matched rows in a slightly simpler way (no 2-column skip, no merged-header join), so the conductor must re-measure both on the real U1 code before deciding on the fallback. Pool behaviour on CI's Linux runners is untested until CI runs.

#### Amendments after the plan check

A fresh reviewer checked the plan. These override it:

1. **Say what replaces what.** Inside a detected table the cells come from pdfplumber; every other line on the page stays pypdf's. The "No pdfplumber text replacing pypdf's" bullet under "Left out" is withdrawn.
2. **A multi-page table is tested.** Add a fixture where one ruled table continues over 3 pages of a 6-page PDF, each page with a "Table N. ... (continued)" caption and the header repeated; every chunk holding a row has the caption and header before its first row.
3. **Running-header removal must not eat table captions and headers.** `_body_lines` works out its repeated-edge keys from the original pypdf lines (before the merge), or exempts the lines `_merge` produced; the multi-page fixture covers it.
4. **Caption pattern requires the period**: `^Table\s+\d+(?:-\d+)?\.\s` (ST "Table 7.", TI "Table 2-1."), so a sentence starting "Table 5 shows" is never taken as a caption.
5. **Uncovered lines inside a table's window**: the real run records how many there are on DS8626; if significant, drop lines whose words all appear in the table.
6. **pdfplumber is pinned** `>=0.11.11,<0.12`, with `pdfminer.six>=20251107` as an explicit floor (a second parser now reads untrusted PDFs; noted for Stage 6's SECURITY.md). CLAUDE.md "Cache keys": a pdfplumber upgrade that changes tables needs a `CHUNKER_VERSION` bump. CI's retrieval-check installs with `pip install .`, not a hand list.
7. **Failures**: only a per-page pdfplumber exception becomes the warning (deterministic, so reading again would not help), and the warning names the fix ("remove it and add it again"). A pool-level failure (`BrokenProcessPool`) falls back to the in-process path for the remaining pages. `KeyboardInterrupt`, `MemoryError` and `ImportError` propagate, so the document stays queued or reading and `process()` resumes it.
8. **Pool lifetime**: the executor is shut down in a `finally` with `shutdown(wait=True, cancel_futures=True)`; the in-process `pdfplumber.open` is in a `with`. No module global for the open PDF on the in-process path: `_page_tables(pdf, index)`, with a worker wrapper that passes the worker's PDF.
9. Monkeypatching does not reach spawned workers: the failure test sets `TABLE_WORKERS=0` (or uses a document shorter than `POOL_PAGES`) and says why; the pool-failure case has its own test (a worker initializer that raises).
10. The pool starts only when `count > POOL_PAGES` (pages actually read, after a page limit).
11. **Speed is recorded honestly**: in one interleaved session, best of 3, wall clock: before (a worktree at the stage base, run with that worktree first on `PYTHONPATH` and `manual_assistant.__file__` printed), after with `TABLE_WORKERS` = 4, 2, 1 and 0. The PR says the pass holds at 4 workers on 32 logical CPUs and gives the 2-worker figure. A long real document (SLAU445, 676 pages) is timed too; not a gate.
12. **Fallback only if triggered** (keyword hits below 31, or default reading more than 3.0x slower at 4 workers). If triggered: the version is decided at read time and passed to the save; it is derived, never a literal (`CHUNKER_VERSION * 2 + tables`); `_version()` reads the setting from SQLite on every call; every use of `index.CHUNKER_VERSION` in `library.py` goes through it. U1 pre-builds none of this.
13. **No eval re-run is asked of Tyler** (CLAUDE.md: changing chunking does not call for it). The README "What has changed since" bullet says chunking changed and the snapshot was not re-measured.
14. If the final keyword-check is 32/37, `KEYWORD_RECALL_FLOOR` goes to 0.86 with its comment updated to the new basis (b01 is a tuning question).
15. Stage 5 note: table rows rendered as `a | b | c` are not in PDF.js's page text, so the highlight compares normalised text. Stage 6 note: PyInstaller needs `multiprocessing.freeze_support()`; every entry point that reads PDFs keeps its `if __name__ == "__main__":` guard.

### Build

U1 core in two commits (pdfgen draws ruled tables and the chunk reference is parametrised,
passing against the unchanged chunker; then the table step), then U2 docs and the keyword
floor. Deviations kept: `ruled_table(..., line=0)`; rows whose cells are all empty are dropped;
both protections for captions against running-header removal; `_split` looks for a row to
repeat a header for in the overlap lines too. On DS8626, 762 of the 4,211 pypdf lines inside
table spans were left uncovered and kept after their table (mostly table footnotes; 139 have
every word in the table); kept, since they carry footnotes.

### Speed (Build 4)

`read_pdf(Path("data/docs/DS8626.pdf"))`, wall clock, best of 3, interleaved in one session,
32 logical CPUs. "before" is `stage-3-long-documents`' `ingest.py` loaded from a file; "after"
is this branch's final code. The machine was noisy (some runs doubled); every run is listed.

```
DS8626 (206 pages)
  before             best   1.73 s =   8.4 ms/page  x1.00  runs [1.73, 3.48, 3.46]
  after, 4 workers   best   3.00 s =  14.6 ms/page  x1.74  runs [3.0, 4.14, 5.18]
  after, 2 workers   best   3.53 s =  17.1 ms/page  x2.04  runs [3.53, 5.08, 6.02]
  after, 1 workers   best   5.61 s =  27.2 ms/page  x3.25  runs [5.61, 10.6, 6.41]
  after, 0 workers   best   6.95 s =  33.7 ms/page  x4.02  runs [6.95, 12.46, 7.15]

SLAU445 (676 pages)
  before             best   4.48 s =   6.6 ms/page  x1.00  runs [4.51, 4.48, 6.78]
  after, 4 workers   best   7.08 s =  10.5 ms/page  x1.58  runs [7.19, 7.21, 7.08]
  after, 2 workers   best   9.04 s =  13.4 ms/page  x2.02  runs [9.23, 9.04, 9.04]
  after, 1 workers   best  15.14 s =  22.4 ms/page  x3.38  runs [15.17, 15.14, 15.19]
  after, 0 workers   best  18.39 s =  27.2 ms/page  x4.10  runs [18.39, 24.89, 18.66]
```

Attempt 1 (caption pre-filter, in-process: "0 workers") is 4.0x and fails the bound; attempt 2
(plus a spawn pool, default 4 workers) is 1.7x on DS8626 and 1.6x on SLAU445 and passes. With
one or two workers (a laptop with few cores) it is 3.3x and 2.0x. The README states these.

### Review

Two fresh reviewers (spec, bugs), each finding challenged by a refuter. Fixed (confirmed): a
header or row with an empty first or last cell lost the caption and header repeat; a stray line
above a table that matched a cell pulled the section heading after the table; two tables on one
page sharing a header and a row lost the second table's text; an uncaptioned ruled frame took
the next table's caption; closing the app mid-read waited for every queued table page, and a
late submit could fail the document. The fixes for the second and third use one rule (a table
replaces only its longest unbroken run of matching lines). The reviewer's suggested caption
anchor and box-text check each lowered keyword hits (31 and 29), so they were not used; the run
rule fixes both bugs with tests and keeps 32. One changed test assertion: the merged-header unit
test's input no longer puts an unrelated line between two rows, because such a line now ends
the run by design. Refuted: the pool-agreement test passing without the pool (it does run the
pool); STATUS lacking timings (recorded above). The fixes changed chunks again (DS8626 277 to
293 chunks), so `CHUNKER_VERSION` is 4.

### Real run

- Opening the Stage 3 folder in the app with the version-3 code: ES0182 and SLAU445 were
  re-read and re-embedded in the background by themselves ("Reading SLAU445: page 247 of 676",
  "Embedding ES0182"); DS8626 uploaded meanwhile showed as "Waiting".
- **Ollama fault, not this stage**: the embedding then failed with "Ollama returned HTTP 400:
  Post .../tokenize ... connection was forcibly closed". It reproduced with Stage 3's chunker on
  the same text (8 of 8 batches of 8 failed), so the chunks were not the cause. Ollama had been
  upgraded from 0.40.23 to 0.40.24 during the run and several models were removed. The app
  handled it as designed: every document stayed searchable by keyword, with the message and Try
  again. Tyler allowed reinstalling the embedding model (relayed from a side chat); unloading it
  (`ollama stop qwen3-embedding:0.6b`) so Ollama started a fresh runner was enough, and nothing
  was reinstalled.
- With the final code (`CHUNKER_VERSION` 4), `manual-assistant add` with no files re-read and
  re-embedded all three documents in 75 s (DS8626 293 chunks, ES0182 113, SLAU445 997).
- "What are the alternate functions of pin PA2?" with `qwen2.5:7b`, hybrid search: USART2_TX,
  TIM5_CH3, TIM9_CH1, TIM2_CH3, ETH_MDIO and EVENTOUT, citing `DS8626 p. 64 · Table 9.
  Alternate function mapping` with its header row repeated in the excerpt (extra end-to-end
  check: pass).

### Gates

```
> pytest
261 passed, 1 warning
> ruff check .
All checks passed!
> ruff format --check .
45 files already formatted
> python evals/run_evals.py keyword-check
keyword recall@5: 32/37 = 0.865 (floor 0.86)
missed: s01 s04 r01 r02 b03
```

Keyword hits rose from 31 to 32 (b01, a tuning question), so `KEYWORD_RECALL_FLOOR` went from
0.83 to 0.86, as CLAUDE.md says. Every Build and Done-when item is demonstrated: tables found
with pdfplumber while pypdf supplies the text (`test_ingest`); every piece of a split table
carries the caption and header (the Done-when test with its negative control, the multi-page
continued table, empty edge cells); `CHUNKER_VERSION` bumped and the library re-chunks from the
stored PDFs in the background (real run); seconds per page before and after (above); README
Limitations and "What has changed since the snapshot" updated.

## Stage 5: check the source

Branch `stage-5-viewer`. Status: done. Draft pull request https://github.com/tyler-macinnis/manual-assistant/pull/14 (base `stage-4-tables`); CI green (10 checks, the browser test required).

### Plan

One planner, who prototyped the viewer against the real app in Playwright's Chromium, then a fresh reviewer.

### Stage 5 plan: check the source (PDF.js viewer with the cited passage highlighted)

Branch `stage-5-viewer`. Read: PLAN.md (stop rules, defaults, Stage 5 spec), STATUS.md (Stage 2 security and amendments 13, 23, 24; Stage 4 note 15), CLAUDE.md, `web/*`, `answer.excerpt`, `library.history`, `tests/web.py`, `tests/test_web_hostile.py`, `tests/test_web_core.py`, `tests/test_web_security.py`, and the CI file.

#### 0. What I checked by running it

I built a prototype under `%TEMP%\...\scratchpad\s5\` (nothing was committed). It ran the **real app** (`create_app`, `Guard`, `/pdf`, a FakeClient, a temporary data folder) with the prototype viewer mounted beside it. Playwright's Chromium headless shell 161.0.8219.4 loaded it.

**pdfjs-dist 6.5.438 is the latest on npm. Licence Apache-2.0.**
- Tarball: `https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-6.5.438.tgz`.
- Integrity: `sha512-vg8Pw1x+AFKy4AMDvhuWl5cOYV8d698UoEANoFFhc79hqXDnZQqnOXoxw3HG907WHOg1JYOvLhP756boddFxpA==`. I downloaded the tarball and the sha512 matched.
- SHA-256 of the two files we ship:
  - `build/pdf.min.mjs` (474,284 B): `3a88402882cfa3e7e72c2c9b5149f52f0f88baf1c5b62aa11a41abdbc2072440`
  - `build/pdf.worker.min.mjs` (1,271,915 B): `1e64c8240e54735ec5913b37acd5134747799cb8c6bb3777c70adbc01232d2aa`
- The tarball has a `LICENSE` file and no NOTICE file.

**Which build:** the modern `build/` ES-module pair works in current Chromium. The legacy build is also `.mjs` only, so it gains nothing.

**Eval:**
- 6.x has **no `isEvalSupported` option**. It appears 0 times in the builds, and so does `eval(`. The one `new Function` hit is `new FunctionBasedShading`.
- So eval is off by construction, and the CSP has no `'unsafe-eval'` anyway. Passing the old option would do nothing, so we leave it out.
- `enableScripting` exists only in the annotation layer, which we do not use.
- Not shipped: `pdf.sandbox*`, `quickjs-eval.wasm`, `pdf.renderer*` (a new optional OffscreenCanvas renderer worker, off unless `GlobalWorkerOptions.rendererSrc` is set), `wasm/`, `standard_fonts/`, `cmaps/`, `iccs/`.

**Results under each policy:**

| Policy | Prose PDF (non-embedded Helvetica) | Ruled table (Courier) | Passage missing | DS8626 p. 64 (real ST table, rotated page, embedded fonts) | CSP violations |
|---|---|---|---|---|---|
| App CSP (`default-src 'self'…`) | highlighted (2 items) | highlighted (8 items, row `1 \| VDD \| Supply`) | message, no highlight | highlighted (27 items, rows PA0–PA2) | 0 |
| Viewer CSP below, worker served with the app CSP | same | same | same | same | 0 |
| Viewer CSP below, worker served with `default-src 'none'` | same | — | — | same | 0 |

More findings from the same runs:
- **No `blob:`, `data:`, `font-src` or `img-src` is needed.**
  - The worker is same-origin, so PDF.js does not build a blob wrapper.
  - Embedded fonts load through `new FontFace(name, ArrayBuffer)`, which `default-src 'none'` does not block.
  - Images are drawn to the canvas.
  - The text layer's CSSOM writes (`style.setProperty`, `style.cssText`) work under `style-src 'self'`.
- With `useWasm: false`, nothing tries to compile wasm. That matters because our CSP has no `'wasm-unsafe-eval'`.
- **Escape probes, run from inside the viewer page** under the viewer CSP:
  - `fetch('/')` was blocked by connect-src.
  - A `POST /library/remove` was blocked.
  - `window.open('/')` returned null (sandbox, no allow-popups).
  - A form submit was blocked (sandbox, no allow-forms).
- **Chromium applies the worker script's own response CSP to the worker.**
  - A worker served with the app CSP could `fetch('/')` (status 200).
  - The same worker served with `default-src 'none'` was blocked.
  - The PDF.js worker renders fine under `default-src 'none'`.
- The sandboxed page logs one console **warning**, not a violation: "An iframe which has both allow-scripts and allow-same-origin … can escape its sandboxing". It is harmless here because the page is top-level and the sandbox comes from a header. The test ignores warnings.
- **Rotated pages need three CSS rules** (`[data-main-rotation="90|180|270"]`, adapted from `web/pdf_viewer.css`). Without them the DS8626 highlights landed off the page. With them they sit exactly on rows PA0–PA2 (screenshot checked).
- **The plain link works under the sandbox.** In full Chromium, a same-tab link to `/pdf?name=…#page=64` navigates and opens the PDF. The headless shell turns a PDF navigation into a download, which the sandbox blocks, so the browser test checks the link's `href` and does not follow it.
- **`.mjs` is served as `text/plain` on this machine** (`mimetypes.guess_type('a.mjs')` on Python 3.15/Windows). Combined with nosniff, the module would be refused. `core.py` needs `mimetypes.add_type("text/javascript", ".mjs")`, like `.js`.
- **AdGuard on this machine rewrites the CSP in Edge and in full Chrome.**
  - In installed Edge 159, the CSP the browser actually saw had `local.adguard.org`, `'self'` added to connect-src, and `'unsafe-inline'` added to style-src. AdGuard also injects a script, whose eval our CSP blocks (it shows as a violation).
  - The Playwright headless shell is not filtered: its header arrives exactly as sent.
  - This weakens every page of the app in Edge, not only the viewer. It is not something to fix in code; it goes under "Needs Tyler" (below).
- Playwright 1.66.1 requires only `greenlet` (MIT). `pyee` is no longer a dependency.

#### 1. Design

**Route:** `GET /source/{answer_id}/{n}` in a new `web/viewer_page.py`.
- Both values are int path parameters. A bad one gets FastAPI validation, so the existing fixed 400.
- The handler calls `lib.answer(answer_id)` under `locked(request)`. That is a new one-row lookup.
- It takes `c = answer.citations[n]` and `passage = excerpt(c, answer.answer)`, the same lines the answer already shows.
- `lib.pdf_path(c.doc)` checks the document still exists.
- 404 plain text in three cases:
  - "That answer is no longer in History."
  - "That source is not in this answer."
  - "That document is not in the library. Add it again on the Library page."
- No document text and no model text goes into the URL. The server recomputes the passage.

**`_answer.html`:** each citation becomes two links.
- The citation text links to `/source/{{ a.id }}/{{ loop.index0 }}` (`target="_blank" rel="noopener"`, with the visually hidden "(opens in a new tab)").
- Beside it, the Stage 2 link stays as **"Open in the browser's viewer"** (`/pdf?name=…#page=N`, new tab).
- `rel="noopener"` also means the viewer tab gets no handle on the Ask page.
- Every answer that has citations is saved, so `a.id` is always set.

**`viewer.html`** extends `base.html`. `base.html` gets two blocks: `{% block scripts %}` around the htmx tag and `{% block body_attrs %}` around `hx-headers`. The viewer overrides them with `<script type="module" src="/static/viewer.js"></script>` and no attributes. So **the viewer page loads no htmx and carries no CSRF token.** The nav links stay. Content:
```html
<div id="viewer" hx-disable data-first="{{ c.page_start }}" data-last="{{ c.page_end }}">
  <h1>{{ c.citation }}</h1>
  <pre class="excerpt" id="passage">{{ passage }}</pre>
  <p id="status" role="status">Loading page {{ c.page_start }}.</p>
  <p><a id="plain" href="/pdf?name={{ c.doc|urlencode }}#page={{ c.page_start }}">Open in the browser's viewer</a></p>
  <section id="page" aria-label="The cited page"></section>
</div>
```
- The only data attributes are two ints.
- The JS reads the passage from `#passage.textContent` and the PDF URL from `#plain.href`, so there is no data channel beyond what is shown.
- The plain link is same-tab here, because the sandbox blocks popups. Back returns to the viewer.

**`static/viewer.js`** (our own ES module, about 70 lines; DOM writes only through `textContent`, `classList` and CSSOM):
- `export norm(s)` = `s.normalize("NFKC").toLowerCase().replace(/[^a-z0-9]/g, "")`. This is ingest's `_norm` plus NFKC, so ligatures match.
- `export findPassage(items, lines)`:
  - It concatenates `norm(item)` over the page's text items, remembering which item owns each character.
  - For each excerpt line whose `norm` has at least 4 characters (Stage 4's threshold), it finds the line after the previous match first, then anywhere on the page.
  - It returns the indexes of the items covering each match.
  - Table rows work because `"1 | VDD | Supply"` normalises to `1vddsupply`, which is the concatenation of the cells' items. The separators and whitespace vanish on both sides.
- `main()`:
  - `getDocument({url, useWasm: false})` with `GlobalWorkerOptions.workerSrc = "/static/pdf.worker.min.mjs"`.
  - For each page p in `first..last` it runs `getTextContent()` and takes the first page with any match. Otherwise it uses `first`.
  - It renders that page to a canvas fitted to the width, using devicePixelRatio, and sets `--total-scale-factor` on the box.
  - It builds a `TextLayer` from the same text content. `textDivs[i]` matches `items[i]` (checked in the 6.5 source), and it adds `passage` to the matched spans.
  - It scrolls the first match to the centre.
  - The status text is one of:
    - "The passage is highlighted on page N."
    - "The cited lines were not found in the text of page N, so nothing is highlighted. They are shown above."
    - "This page could not be shown. Use the browser's viewer." (from `catch`)
  - At the end it sets `data-done` on the root, which the browser test waits on.
- It only renders the page that is found. There is no previous/next; the plain link is the whole document.

**`app.css`** gets a viewer section, about 25 lines:
- The minimal `.textLayer` and span rules from `pdf_viewer.css` (Apache-2.0, credited in a comment).
- `--scale-round-x/y: 1px` and the three rotation rules.
- `#page canvas { background: white }`.
- `.textLayer .passage { background: rgb(255 200 0 / .4); mix-blend-mode: multiply; outline: 2px solid var(--focus) }`, so the page text stays readable. In forced colours the outline still shows.
- The page stays white on the dark theme.

**Keyboard and labels:** all controls are native links. The status is `role="status"`, so the result is announced. The page region has a label. The text layer is real, selectable text. No tabindex.

#### 2. Security

| Item | How |
|---|---|
| Viewer page CSP (set by the route; Guard's `setdefault` leaves it) | `core.VIEWER_CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src http://{host}/pdf; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; sandbox allow-scripts allow-same-origin"`. `host` is the request's Host, already limited by Guard to `127.0.0.1`/`localhost` plus digits. The path source `/pdf` matches `/pdf?name=…` (the query is ignored), so the page can fetch only the PDF. No `'unsafe-inline'`, no `'unsafe-eval'`, no `blob:`/`data:`, no `wasm-unsafe-eval`. All verified above. |
| Worker CSP | `core.WORKER_CSP = "default-src 'none'"`. Guard sets it only for `scope["path"] == "/static/pdf.worker.min.mjs"` (one line before the existing setdefault loop). The worker parses the untrusted bytes; with this it can fetch nothing. Every other static file keeps `CSP`. |
| Cannot call state-changing routes | Every POST still needs Origin plus the token; Guard is otherwise unchanged. On top of that, the viewer has no token. Its connect-src allows only `/pdf`, so it cannot `fetch('/')` to read a token, and it cannot POST. form-action is `'none'` and the sandbox drops allow-forms and allow-popups, so no form and no `window.open` of a same-origin page it could script. The opener is cut by `rel="noopener"`. The worker can fetch nothing. All probed. |
| Why not an opaque-origin sandbox (no `allow-same-origin`) | Module scripts and the worker would then be cross-origin loads needing `Access-Control-Allow-Origin`. On `/pdf` that would let any website read the user's PDFs. Rejected. |
| PDF scripting and eval | We use the display API only: no annotation layer, no scripting manager, `enableXfa` left at its default (false). No sandbox or quickjs file is shipped. The 6.5.438 builds contain no eval path, and the CSP refuses eval in both page and worker. A test greps the vendored files for `new Function(` and `eval(` and checks that no `pdf.sandbox*` file is present. |
| Our JS | Only `static/viewer.js`, no inline script. A lint test forbids `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function`, `setAttribute("style"` and remote URLs in it. |
| Untrusted text | The passage, citation and title are autoescaped inside `hx-disable`, even though htmx is not loaded on this page, so the rule stays uniform. PDF.js puts PDF text into spans with `textContent`. Data attributes hold only ints. |
| MIME | `.mjs` is mapped to `text/javascript`. `.gitattributes` gets `*.min.mjs -text` so the hashes hold on Windows. |
| Outbound | None new. PDF.js fetches only `/pdf` and the same-origin worker; no CDN. |

#### 3. Interface changes

```python
### library.py
def answer(self, answer_id: int) -> Answer | None   # one row; history() and answer() share a row->Answer helper
### web/core.py
VIEWER_CSP: str   # with "{host}"
WORKER_CSP = "default-src 'none'"
WORKER = "/static/pdf.worker.min.mjs"
mimetypes.add_type("text/javascript", ".mjs")
### web/viewer_page.py (new)
router: GET /source/{answer_id}/{n}
### web/__init__.py: include viewer_page.router
### templates/base.html: {% block scripts %}, {% block body_attrs %} (defaults unchanged)
```

Vendored files sit flat in `static/`, so the existing `static/*` package-data covers them: `pdf.min.mjs`, `pdf.worker.min.mjs`, `pdf.js-LICENSE`. `vendor.json` gets two entries, each with name `pdfjs-dist`, version, file, url, `path_in_archive`, `archive_integrity` and sha256 as above, and licence `Apache-2.0`. `pyproject.toml` dev extra adds `"playwright>=1.66"`, with a comment that it runs the browser test.

#### 4. Build units (disjoint files, in order)

1. **U1: vendor and service.**
   - Files: the two `.mjs` files and the licence, fetched from the tarball after the sha512 check; `vendor.json`; `.gitattributes`; `pyproject.toml`; `library.py` (`answer()`).
   - Tests in `tests/test_library.py`: `answer(id)` returns the saved answer with full Chunks; an unknown id gives None; it still works after `clear_history`.
2. **U2: viewer (server and client).**
   - Files: `web/core.py`, `web/__init__.py`, `web/viewer_page.py`, `templates/viewer.html`, `templates/base.html`, `templates/_answer.html`, `static/viewer.js`, `static/app.css`.
   - New `tests/test_web_viewer.py` (TestClient):
     - 200 with the CSP equal to `VIEWER_CSP.format(host="127.0.0.1:8765")`;
     - the `#passage` text equals `excerpt(c, answer)`;
     - the data ints, the plain link href, `<script type="module" src="/static/viewer.js">`;
     - no htmx and no CSRF token in the body;
     - each of the three 404s;
     - a non-int gives 400;
     - the worker gets `WORKER_CSP` and `pdf.min.mjs` gets `CSP`;
     - `.mjs` is served as `text/javascript`.
   - `tests/test_web_core.py`:
     - the vendor test loops over all entries;
     - the no-eval and no-sandbox greps;
     - the template script lint allows exactly the htmx tag and the viewer module tag;
     - `viewer.js` added to `SOURCES`, plus the JS lint;
     - `test_base_page_shell` keeps passing unchanged.
   - `tests/test_web_ask.py`: lines 113, 216 and 291 now expect the `/source/…` link and the `/pdf` link labelled "Open in the browser's viewer".
3. **U3: browser, hostile test, CI.**
   - `tests/web.py`: `live(app)` starts uvicorn on a port-0 `127.0.0.1` socket in a thread and yields the base URL. The thread ends through `should_exit`.
   - New `tests/test_web_browser.py`:
     - `pytest.importorskip("playwright.sync_api")`.
     - A module fixture launches Chromium. If Chromium is missing it skips with "Chromium for Playwright is not installed: python -m playwright install chromium", unless `REQUIRE_BROWSER=1`, which turns the skip into a failure.
     - **E2E, parametrised prose/table:**
       - `make_pdf` with two pages; the cited passage is on page 2 (the table case uses `ruled_table`).
       - FakeClient replies citing that chunk.
       - The test asks on `/`, waits for the answer, clicks the citation (`expect_page`), and waits for `#viewer[data-done]`.
       - It asserts that `.textLayer .passage` is not empty and holds the expected words, that the status names page 2, and that the plain link's href is `/pdf?name=…#page=2`.
       - It asserts no CSP violation: no `securitypolicyviolation` events (collected by an init script), no console message containing "Content Security Policy", and no pageerror. Warnings are ignored.
     - **Matcher unit tests**, through `page.evaluate(import('/static/viewer.js'))` on the viewer page (`wait_for_function` uses eval and is refused by the CSP; `evaluate` and `wait_for_selector` are not). Cases:
       - a line split across items;
       - a table row against cell items;
       - an NFKC ligature;
       - lines shorter than 4 characters skipped;
       - a repeated value matches the row after the previous match;
       - a passage that is not there gives `[]`.
   - `tests/test_web_hostile.py`:
     - `PAGES` gets `"/source/{answer}/0"`, filled from `job.answer.id`, and `ESCAPED_ON` gets it too.
     - The CSP check expects `VIEWER_CSP` (formatted) for that path and `core.CSP` otherwise.
     - The allowed script tags are per path.
     - That page must not contain the token.
     - The hostile title, CAUTION and name must reach it.
   - `.github/workflows/ci.yml`, tests job:
     - a `python -m playwright install --with-deps --only-shell chromium` step;
     - `env: REQUIRE_BROWSER: "1"` on pytest;
     - no new actions, so the pinned SHAs stay.
4. **U4: docs.**
   - README:
     - reading citations: the viewer, the highlight, the "not found" message, "Open in the browser's viewer";
     - limits: one page shown; highlight misses on a replaced document, a scan, or table cells printed in another order; JPX/JBIG2 images and non-embedded CJK fonts are not drawn, though the text layer still works;
     - "what has changed since the snapshot".
   - CLAUDE.md:
     - Architecture: `viewer_page.py`, `viewer.js`. "There is no JavaScript of our own" becomes "one module, `viewer.js`".
     - Rules: the viewer CSP and sandbox, the worker CSP, PDF.js pinned in `vendor.json` and served by the app, the viewer is in the hostile test, `.mjs` MIME.
     - Dependencies: Playwright is dev-only.
   - `docs/MANUAL-CHECKS.md`: open a citation in Edge and check the highlight by eye.

The conductor writes STATUS, including the Stage 6 SECURITY notes:
- the viewer CSP and sandbox;
- the worker CSP;
- PDF.js parses untrusted PDFs in a worker that can fetch nothing;
- how to upgrade PDF.js: re-check the integrity, the greps and the browser test;
- local filtering proxies can rewrite the CSP.

**Real run (conductor):**
- `serve --data <temp>` and add a copy of DS8626.
- Ask the PA2 question with qwen2.5:7b if Ollama answers; otherwise use FakeClient through a script.
- Click the citation in the Playwright headless shell, screenshot it, and confirm the rows are highlighted on p. 64.

#### 5. Risks and decisions

- **D1: PDF.js 6.5.438, modern build, two files (1.75 MB).** Recommended. No wasm, standard fonts, cmaps or ICC profiles: PDF.js falls back to system fonts, and the cost is listed in the README.
- **D2: sandbox plus path-limited connect-src on the viewer, and `default-src 'none'` on the worker.** Recommended. The cost is about 3 lines and one known console warning. An opaque sandbox was rejected (it needs ACAO on `/pdf`).
- **D3: the passage is located server-side by id, matched client-side by text.** Line-level matching with a minimum of 4 characters. Risk: a short generic line (like "Notes") can match the wrong spot. The "after the previous match" rule limits this; accept it.
- **D4: one page, no previous/next.** The plain link covers the whole document. Skipped: zoom, find, paging.
- **R1: Playwright adds about 40 MB to `.[dev]`**, and CI adds a headless-shell download. If the install fails twice in CI, use PLAN's default: skip with the reason, and put "check the highlight by eye" under "Needs Tyler".
- **R2: AdGuard on this machine rewrites the app's CSP and injects scripts in Edge and Chrome.** It loosens connect-src and style-src on every page. Recorded for Tyler; no code change. Excluding `127.0.0.1` from AdGuard filtering is his choice.
- **R3: chunks spanning pages are covered (`first..last`).** Stage 4's repeated table caption and header can sit on an earlier page and then match only partly; that is still highlighted.
- **R4: page loads.** `Cache-Control: no-store` on `/pdf` means each view fetches again; PDF.js used range requests on the 2 MB DS8626 (several `/pdf` requests seen). Acceptable locally.

Not checked: how a real Edge without AdGuard behaves, an actual CI run (`--only-shell` exists in 1.66.1 here), and JPX or scanned PDFs in the viewer. A known gap: PDFs that use JPX/JBIG2 images or non-embedded CJK fonts will show blank areas or no text in the viewer.

#### Amendments after the plan check

A fresh reviewer checked the plan. These override it:

1. **Page choice**: `findPassage` runs on every page in `first..last`; the page with the most matched normalised characters wins, ties to the earliest. A table piece's repeated caption and header keep their original page, so the first page with any match can be the wrong one. Matcher test: page 1 has caption and header items, page 2 has header and rows, the excerpt is header plus rows, and page 2 wins.
2. **Partial matches are said plainly**: count eligible and matched lines; when not all matched, the status says "Part of the passage is highlighted on page N."
3. **Guard the item-to-span mapping**: if `textLayer.textDivs.length !== items.length`, take the not-found path. The PDF.js upgrade steps (STATUS, Stage 6 SECURITY.md) include this check.
4. **Route bounds**: `answer_id` and `n` are `Path(ge=0, le=2**63 - 1)`; a negative or huge value is a fixed 400 or 404, never a negative index or an OverflowError.
5. **The PR says how** scripting and eval are off, the viewer CSP and sandbox, the worker CSP, why an opaque sandbox was rejected, the probe results, and why PDF.js and Playwright are needed with their licences.
6. In `_answer.html` both links stay inside the existing "document still in the library" condition; `test_web_ask` checks no `/source/` link once the document is gone.
7. U1 test: `answer(id) is None` after `clear_history`.
8. The viewer page title is fixed ("Source - Manual assistant"), never document text.
9. **Every `/static/` response gets `default-src 'none'`** (a response's CSP does not apply when the file loads as a script or stylesheet in a page, only when it runs as a worker or is opened as a document), instead of keying on the worker's exact path. `test_web_security`'s header test is updated to expect it on static files.
10. Eval grep: `\bFunction\s*\(` and `eval(` must not appear in the vendored files; `isEvalSupported` and `enableScripting` must not appear in `pdf.min.mjs`; `getDocument` passes `enableXfa: false` explicitly.
11. Template lint: the module tag is allowed only in `viewer.html`, the htmx tag only in `base.html`.
12. **E2E not-found case**: the test changes the saved history chunk text so it is not on the page; there is no `.passage`, the status says nothing is highlighted, and the passage is still shown.
13. Worker CSP violations are not observed by the page listeners; the docs do not claim they are (the E2E still fails if the worker is blocked, because nothing renders).
14. `REQUIRE_BROWSER=1` also makes a missing `playwright` module fail, not only missing Chromium.
15. Units: U1 (vendor and service) and U2 (viewer) are built by one agent in order; U3 (browser test, hostile test, CI) and U4 (docs) follow in parallel.
16. Needs Tyler: AdGuard on this machine rewrites the app's CSP in Edge and Chrome (it adds `'unsafe-inline'` to style-src and its own host to connect-src, and injects a script on every page). Excluding `127.0.0.1` from AdGuard's filtering is Tyler's choice; the app cannot prevent it.

### Build

Three units: U1 and U2 by one agent in order (PDF.js 6.5.438 from the npm tarball, sha512
checked against the registry and both files' SHA-256 against the planner's; `Library.answer()`;
the viewer route, page, `viewer.js` and CSS), then U3 (browser test, hostile test, CI) and U4
(docs) in parallel. Deviations kept: `enableScripting` does appear in `pdf.min.mjs` (13 times,
all in the annotation layer, which the viewer never builds), so the test asserts it is absent
from the worker and that `viewer.js` never touches `AnnotationLayer` or `enableScripting`; the
worker policy is `core.STATIC_CSP`, on every `/static/` response; `findPassage` returns counts
and `bestPage` picks the page; `viewer.js` points the plain link at the page it shows.

### Review

Three fresh reviewers (spec, bugs, security), each finding challenged by a refuter. Security:
no finding. Confirmed: CCITT fax images (and JPX, JBIG2) are left blank by the viewer because
PDF.js's no-wasm fallbacks are not shipped; CCITT is how most black-and-white scans are stored,
so an OCR'd scan can show as a nearly blank page with its highlight. Fixed in the README's
limits, which now name it and point to "Open in the browser's viewer"; shipping the fallbacks
would mean widening the worker's policy, so it was not done. Refuted, two applied anyway
because each is one line of README: the Chromium install for the browser test and the vendored
licences (htmx 0BSD, PDF.js Apache-2.0). Refuted and not changed: the browser test does not
check span geometry (the rotation rules were checked by screenshot on DS8626 p. 64); "part"
and the load-failure path have no browser test (both are one expression and a caught error);
a cited page past the end of a replaced document shows the generic fallback.

### Real run

Prototype and build checks in Playwright's Chromium headless shell 161.0.8219.4 against the
real app (FakeClient, temporary folder): prose highlighted on page 2; a ruled table chunk
spanning pages 1-2, page 2 chosen; DS8626 p. 64 (rotated page, real ST table) "Part of the
passage is highlighted on page 64." with 27 spans on rows PA0-PA2 (screenshot checked); a
missing passage gives the not-found message. 0 CSP violations. From inside the viewer:
`fetch('/')` blocked by connect-src, `POST /library/remove` blocked, `window.open('/')` null.

App in the desktop app's browser pane, Stage 3/4 temporary folder, `qwen2.5:7b`: "What are the
alternate functions of pin PA2?" answered citing `DS8626 p. 64 · Table 9. Alternate function
mapping` (link `/source/6/0`, with "Open in the browser's viewer" beside it). The viewer
showed "Part of the passage is highlighted on page 64.", 27 spans marked from "Port A PA0",
the plain link `/pdf?name=DS8626#page=64`, and only the expected console warning about
`allow-scripts` with `allow-same-origin` (extra end-to-end check: pass).

### Gates

```
> REQUIRE_BROWSER=1 pytest
276 passed, 1 warning
> ruff check .
All checks passed!
> ruff format --check .
48 files already formatted
> python evals/run_evals.py keyword-check
keyword recall@5: 32/37 = 0.865 (floor 0.86)
missed: s01 s04 r01 r02 b03
```

The 4 browser tests ran (not skipped). Every Build and Done-when item is demonstrated: PDF.js
vendored at a pinned version with its SHA-256 in `vendor.json` and served by the app
(`test_web_core`); a citation opens the viewer at the cited page with the passage highlighted,
and a passage not found opens the page without a highlight and says so (`test_web_browser`,
real run); PDF.js scripting and eval off, the viewer unable to reach state-changing routes, the
CSP intact (`test_web_viewer`, `test_web_core`, the probes above); the plain link kept as
"Open in the browser's viewer"; the browser test clicks a citation and finds the highlight on
the cited page; the hostile-text test covers the viewer page.

Notes for Stage 6's SECURITY.md: the viewer's CSP and sandbox, the worker's `default-src
'none'`, PDF.js parsing untrusted PDFs in a worker that can fetch nothing, the PDF.js upgrade
steps (archive integrity, file hashes, eval greps, the text-span count guard, the browser
test), and that local filtering proxies such as AdGuard can rewrite the CSP.

## Stage 6: install and upgrade

Branch `stage-6-install`. Status: done. Draft pull request https://github.com/tyler-macinnis/manual-assistant/pull/15 (base `stage-5-viewer`); CI green (14 checks, Windows included).

### Plan

One planner, who prototyped the PyInstaller build and a frozen spawn on this machine, then a fresh reviewer.

### Stage 6 plan: install and upgrade

#### 0. What I checked by running it (this machine, 2026-12-18, scratch output under %TEMP% only)

| Check | Result |
| --- | --- |
| PyInstaller 6.22.3 on Python 3.15.0, one-folder build, `--collect-data manual_assistant` | Builds in 70 s. The bundle runs: `add`, `search`, `list`, and `serve --no-browser`. `/`, `/library`, `/settings`, `/history`, `/static/htmx.min.js`, `/static/pdf.worker.min.mjs` and `/pdf?name=…` all return 200. |
| Data files in the bundle | `manual_assistant/web/templates/*`, `static/*` (PDF.js too), `pdfminer/cmap`, `pypdfium2_raw/pdfium.dll` and numpy all arrive. hooks-contrib 2026.11 already has hooks for pdfminer, pypdfium2, pypdfium2_raw, uvicorn, pydantic and numpy, so no hidden imports were needed. |
| Size | 216 MB at first: the dev `.venv` still has Streamlit's pandas and pyarrow (84 MB + 14 MB). With `excludes` the build is **112 MB unpacked and a 55 MB zip**. |
| `copy_metadata("manual-assistant", recursive=True)` | Copies the dist-info of all 30 runtime distributions, including 77 licence files. No dev tools come along. |
| Spawn in the frozen app, 20-page PDF with a captioned ruled table | **With** `freeze_support()`: the workers run and the rows come out as `VBAT \| 1.65 \| 3.6`. **Without** it, every child hits argparse (`invalid choice: 'parent_pid=…'`), and ingest's BrokenProcessPool fallback still reads the tables in-process. Exit code is 0 and there is no warning, so checking the indexed text alone cannot catch a missing `freeze_support`. The self-test needs its own spawn check (section 3). |
| Read-only `library.sqlite` (`os.chmod(p, stat.S_IREAD)`, Windows) | Today `Library()` raises `sqlite3.OperationalError: attempt to write a readonly database` (`sqlite_errorcode` 8, `SQLITE_READONLY`) from the UPDATE in `__init__`. So the read-only case can be simulated portably on Windows and on non-root POSIX. |
| New action pins (looked up with `gh api …/git/ref/tags/…`; both are lightweight tags, so the SHA is the commit) | `actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2` (node24). `actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2` (node24). Existing pins stay: checkout v4.4.0, setup-python v5.6.0. |
| Repo | Public, and private vulnerability reporting is **enabled**, so SECURITY.md can point to it. No tags exist yet. pipx and uv are not installed here. |
| `.gitignore` | Has `data/`, which ignores **any** directory named `data`, so the fixture cannot live under `tests/data/`. |
| Python's licence | `sys.base_prefix/LICENSE.txt` exists and can be copied into the zip. |

#### 1. Routes

**Developers (README gives exactly this):**
```powershell
pipx install git+https://github.com/tyler-macinnis/manual-assistant@v0.2.0
### or
uv tool install git+https://github.com/tyler-macinnis/manual-assistant@v0.2.0
manual-assistant serve
```
- Upgrade: run the same command with the new tag and `--force`. The builder checks the flag wording against pipx and uv `--help`.
- The release wheel also installs: `pipx install manual_assistant-0.2.0-py3-none-any.whl`.
- From a clone it stays `pip install -e ".[dev]"`.
- The console script stays `manual_assistant.__main__:main`, which already has its `__main__` guard.

**Everyone else: Windows zip, PyInstaller one-folder build.**
- **Build definition:** a spec file, `packaging/manual-assistant.spec`, not command-line flags. It holds excludes, metadata and the `upx=False` setting in one readable place.
  ```python
  from PyInstaller.utils.hooks import collect_data_files, copy_metadata

  a = Analysis(
      ["launch.py"],
      pathex=[os.path.dirname(SPECPATH)],
      datas=collect_data_files("manual_assistant")
      + copy_metadata("manual-assistant", recursive=True),
      excludes=["pandas", "pyarrow", "pytest", "_pytest", "playwright"],
  )  # only in a dev .venv
  exe = EXE(
      PYZ(a.pure),
      a.scripts,
      [],
      exclude_binaries=True,
      name="manual-assistant",
      console=True,
      upx=False,
  )
  coll = COLLECT(exe, a.binaries, a.datas, name="manual-assistant", upx=False)
  ```
  - `collect_data_files` brings templates, static files and PDF.js.
  - The hooks bring pdfminer's cmaps, pdfium.dll and numpy's DLLs.
  - `copy_metadata` brings the third-party licences.
- **Entry point:** `packaging/launch.py`, about 15 lines:
  - It calls `multiprocessing.freeze_support()` first, then `main(sys.argv[1:] or ["serve"])`.
  - A double-click (no arguments) runs `serve`, which already opens the browser with `webbrowser.open`. With arguments, the exe is the full command line, and `selftest` runs through it.
  - If it was double-clicked and the exit code is non-zero, or an exception escaped, it prints the error or traceback and then waits on `input("Press Enter to close this window.")`, so a startup error (read-only folder, all ports taken) can be read.
- **Console window: yes** (`console=True`).
  - Windowed mode leaves `sys.stdout` as None, which crashes `__main__`'s `reconfigure`, and the user would have no way to stop the app.
  - `serve` prints `Manual assistant 0.2.0: http://127.0.0.1:8765. Data folder: …. Keep this window open while you use the app; closing it (or Ctrl+C) stops it.`
- **Zip:** `dist/manual-assistant-0.2.0-windows.zip`. At its root: `manual-assistant.exe`, `_internal/`, `LICENSE.txt` (ours) and `_internal/python-LICENSE.txt`. Windows "Extract All" then gives one folder, `manual-assistant-0.2.0-windows\`.
- No installer, no admin rights, no UPX. Binding to 127.0.0.1 does not raise a firewall prompt.
- `run.bat` is deleted, along with its `.gitattributes` line and its README mention.

#### 2. Version, CHANGELOG, workflows

- **One source for the version.**
  - `manual_assistant/__init__.py` gets `__version__ = "0.2.0"`.
  - In `pyproject.toml`, `version = "0.1.0"` becomes `dynamic = ["version"]` plus `[tool.setuptools.dynamic] version = {attr = "manual_assistant.__version__"}` (read statically, no import).
  - `--version` is an argparse `action="version"` that prints `manual-assistant 0.2.0`. `serve` prints the version too.
  - New extra: `bundle = ["pyinstaller>=6.22.3,<7"]`. It is a build tool, not a runtime dependency. Its licence (GPL-2.0 with the bootloader exception) allows distributing the built app; the PR says so.
- **`CHANGELOG.md`:**
  - `## 0.2.0`: the app (Stages 1–6, one line each, user-facing).
  - `## 0.1.0 - 2026-12-11`: the prototype (Streamlit page, CLI, evals).
- **`scripts/package.py`** is the one build script for the PR job, the release and the conductor. It refuses to run off Windows, and:
  1. If `GITHUB_REF_TYPE == "tag"`, refuses unless `GITHUB_REF_NAME == f"v{__version__}"`.
  2. Refuses unless `CHANGELOG.md` has `## {__version__}`.
  3. Runs `python -m PyInstaller --noconfirm --clean --distpath build/bundle --workpath build/pyinstaller packaging/manual-assistant.spec`.
  4. Runs `build/bundle/manual-assistant/manual-assistant.exe selftest` (timeout 600 s, must exit 0).
  5. Copies the two licence files in, then `shutil.make_archive` builds the zip into `dist/`.
  6. Runs `pip wheel . --no-deps -w dist`.
  7. Writes `dist/SHA256SUMS.txt` (the binaries are unsigned).
  - `.gitignore` adds `build/` and `dist/`.
- **`ci.yml`:**
  - `tests` gets `runs-on: ${{ matrix.os }}`, `fail-fast: false`, `os: [ubuntu-latest]` × `["3.12", "3.14"]`, and `include: {os: windows-latest, python-version: "3.14"}`. The Playwright and pytest steps stay as they are.
  - New job `windows-zip` (windows-latest, 3.14): checkout and setup-python with the existing pins, then `pip install ".[bundle]"`, then `manual-assistant selftest` (the non-editable install, so the wheel route and its package data are tested), then `python scripts/package.py`. Last, `upload-artifact` (pinned) with `dist/*.zip`, `retention-days: 7` and `if-no-files-found: error`. That artifact is what Tyler downloads for the manual checks; nothing is published.
  - Top-level `permissions: contents: read` stays.
- **`release.yml`** (written, never triggered):
  - `on: push: tags: ["v*"]`, top-level `permissions: contents: read`.
  - Job `build` (windows-latest, 3.14): the same steps as `windows-zip`, then upload `dist/*` as artifact `release`.
  - Job `publish` (`needs: build`, ubuntu-latest, `permissions: contents: write`): no checkout, so it runs no repository code. It downloads the artifact (pinned), then runs:
    ```sh
    gh release create "$GITHUB_REF_NAME" dist/* --repo "$GITHUB_REPOSITORY" --verify-tag \
      --title "Manual assistant ${GITHUB_REF_NAME#v}" --notes "What changed: CHANGELOG.md. The Windows zip is not code-signed; see the README."
    ```
    with `GH_TOKEN: ${{ github.token }}`.
  - No new third-party action beyond the two official artifact actions.

#### 3. The packaged self-test

`manual-assistant selftest` is a visible subcommand: "check this install works, with a built-in stand-in for the model; touches no data folder". Its code is in the new `manual_assistant/selftest.py` (`run() -> int`).

- **PDF generator:** `git mv tests/pdfgen.py manual_assistant/pdfgen.py`, so the bytes are unchanged and the chunk reference test still holds. Then sed the imports in `tests/*.py`, `evals/make_fixture.py` and `scripts/benchmark.py`. pypdf is already a core dependency.
- **Stand-in client** (in selftest.py, in-process):
  - Models `selftest-chat` (completion) and `selftest-embed` (embedding). Embeddings are a crc32 bag of words.
  - `chat` finds the `<excerpt id="…">` whose text contains `VBAT` and returns `{"answer": "VBAT is 1.65 V to 3.6 V.", "chunk_ids": [id]}`.
- **Steps** (fail by raising, so the traceback names the missing module; no `assert`):
  1. **Spawn check.** Use `ProcessPoolExecutor(1, mp_context=get_context("spawn"), initializer=ingest._open_tables, initargs=(pdf,))`, submit `ingest._worker_tables(<table page>)`, and require the VBAT row. This is the only check that catches a missing `freeze_support` (section 0). It also loads pdfplumber, pdfminer and pypdfium2 in a child.
  2. In `tempfile.TemporaryDirectory(ignore_cleanup_errors=True)`, call `create_app(tmp/"data", stand_in)` with an explicit path, so `--data` and `MANUAL_ASSISTANT_DATA` are ignored. Set both models.
  3. Run `indexer.add("selftest.pdf", pdf)` and `indexer.wait(120)`. The PDF has 20 pages (more than `POOL_PAGES` 16) and a "Table 1." ruled table (Courier). Require the document `ready`, no warnings, and `VBAT | 1.65 | 3.6` in a chunk. Table reading with spawned workers runs here.
  4. Start uvicorn on `bind_local(0, 1)` in a thread, as `tests/web.py` `live()` does, and talk to it with `http.client`, not urllib, which conftest blocks:
     - GET `/`, `/static/htmx.min.js`, `/static/pdf.min.mjs`, `/static/pdf.worker.min.mjs` and `/static/viewer.js`: each must return 200.
     - POST `/ask` with the question, `Origin` and `X-CSRF-Token = app.state.csrf`.
     - Poll `/ask/{job}` until there is no `hx-get="/ask/`.
     - Require the answer text and its citation.
     - GET `/source/{id}/0`: must return 200.
  5. Stop the server, call `close(app)`, print `Self-test passed: manual-assistant 0.2.0, N s`, return 0.
- **Tests:** `tests/test_selftest.py`.
  - `main(["selftest"]) == 0` and the output says passed. It runs in all three CI legs, and conftest's model-server block fails it if it ever reaches Ollama.
  - `main(["--version"])` prints `manual-assistant 0.2.0`.
- CI runs the frozen self-test on Windows (section 2).

#### 4. Upgrade safety

- **Backup before migrating** (`library.py`):
  - `migrate(db, migrations=MIGRATIONS, backups: Path | None = None)`. When a step is pending **and** the database already has tables, it calls `db.backup(sqlite3.connect(dest))` (a consistent copy) before the first step.
  - The copy goes to `<data>/backups/library-{UTC %Y%m%dT%H%M%SZ}-v{old}.sqlite`. The timestamp comes first, so names sort by time.
  - Keep `BACKUPS = 3`, the newest by name; delete the older ones.
  - If the backup fails, raise `LibraryError` and do not migrate.
  - A fresh, empty database gets no backup.
  - `Library.__init__` passes `backups=self.data / "backups"`.
- **Stage 1 folder fixture:** `tests/stage1_folder/` (`library.sqlite` plus `pdfs/<sha>.pdf`). The conductor or the unit agent makes it honestly:
  1. `git worktree add %TEMP%\ma-stage1 stage-1-library` (commit 8f312ec).
  2. From the main `.venv`, run a scratch script that puts the worktree first on `sys.path` and checks `manual_assistant.__file__` points into it. The script uses that branch's `Library`, `tests/fakes.FakeClient` and `tests/pdfgen.make_pdf`: a 2-page PDF ("The HSI oscillator runs at 16 MHz."), `set_settings(chat_model="fake-chat", embed_model="fake-embed")`, `add`, `process` (writes Cache's `vectors`), and `ask` once with a scripted reply citing `tiny:0`, so history has a row. Then `close()`.
  3. Copy the folder into `tests/stage1_folder/`, then remove the worktree.
  4. Record the commands in STATUS and in the test's docstring. No ST documents are involved.
  - `.gitattributes` adds `*.sqlite binary` and `*.pdf binary`, because CRLF conversion would break the stored SHA.
- **`tests/test_upgrade.py`:**
  - Copy the fixture to `tmp_path`, never opening it in place. Open `Library(copy, FakeClient())`. Check:
    - the document is found (queued because the chunker changed);
    - after `process()` it is `ready`, and `search("HSI")` finds it;
    - history and settings survived;
    - `pdf_path` works;
    - `backups/` holds exactly one file whose `PRAGMA user_version` is 1.
  - Opening the copy again makes no new backup.
  - With 4 old backups present, a migration leaves 3.
  - A failed backup (monkeypatched) leaves `user_version` unchanged.

#### 5. Clear messages (each with a test)

1. **Ollama stops mid-question** (the query embedding succeeds, the chat call fails).
   - `ask()` already returns the passages plus `"{exc}. These are the matching passages. Check Ollama…"`. No library change.
   - Test in `tests/test_web_messages.py`, using an inline FakeClient subclass whose `chat` raises `AIError("could not reach Ollama at http://fake (is it running?)")`: the Ask page is 200, shows "could not reach Ollama", "These are the matching passages" and the retrieved passage, contains no "Traceback", and the mode is hybrid.
2. **Chosen model removed.**
   - In `client.py`, the 404 message becomes `model X is not installed: ollama pull X, or choose another in Settings`.
   - Update the case in `test_client.py`. A web test shows it on the Ask page, with passages.
   - The embedding-model case already reads "The embedding request failed (…), so search is by keyword only"; the test checks it too.
3. **Read-only data folder.**
   - In `Library.__init__`, wrap mkdir, connect, migrate (with its backup), Cache and the UPDATE. Convert `OSError` from mkdir, and `sqlite3.OperationalError` whose `sqlite_errorcode & 0xFF` is in (8 READONLY, 14 CANTOPEN), into a `LibraryError`: `The data folder X cannot be written, so the library cannot open. Make it writable, or use another folder: set MANUAL_ASSISTANT_DATA (or --data DIR on the command line).`
   - Every CLI command, `add` included, and `serve` already print a `LibraryError` and exit 1. The zip's launcher then waits for Enter.
   - In the app, `upload()` catches `OSError` from `mkstemp` and puts the same message in the refused list (no 500).
   - Tests:
     - real: `os.chmod(library.sqlite, S_IREAD)`, then `main(["--data", d, "list"])` and `"serve"` both return 1 with the message and no traceback. Skip when `os.access` still says writable (root). Restore the mode in `finally`.
     - portable directory case: monkeypatch `Path.mkdir` to raise `PermissionError`.
     - web upload case: monkeypatch `tempfile.mkstemp` in `library_page`.
   - The newer-folder message in `migrate` drops the wrong `pip install -U` (the package is not on PyPI): `…written by a newer version of Manual assistant. Use that version or a later one (the latest zip, or the developer install), or another data folder.`
4. **CLI wording in the app (cheap: one filter).**
   - `for_app(text) -> str` in `web/core.py`, a list of about 8 `(regex, replacement)` pairs. It returns a plain `str`, never `Markup`, so autoescape stays on. Registered as the Jinja filter `app`. Examples:
     - `(manual-assistant models --test)` → `(Test in Settings)`
     - `: manual-assistant add FILE.pdf` → ` on the Library page`
     - `See the names: manual-assistant list` and ` (manual-assistant list)` → removed
     - `for example: manual-assistant settings --x ` → `for example: `
     - `manual-assistant settings --chat-model NAME (see manual-assistant models)` → `choose one in Settings`
     - `manual-assistant remove X` → `remove X on the Library page`
     - `run the command again` → `use Try again` (this folds in library_page's existing `.replace`)
   - Apply it to `a.message`, `a.note`, the settings error, the library note, refused reasons and `doc.error`.
   - Old history entries get the new wording too, because the filter runs at render time.
   - Test: an `ast` walk over every string and f-string in `library.py` containing `"manual-assistant "` (placeholders filled with `X`) asserts that none survives `for_app`. A future CLI-worded message without a rewrite then fails. The hostile test must still pass.

#### 6. Docs

- **README** (rewritten for an application):
  - What it is (drop "prototype"); keep the screenshot (Stage 7 retakes it).
  - Install: the Windows zip first (Releases, Extract All, double-click; SmartScreen "More info, then Run anyway"; the console window and how to stop the app; Smart App Control may block unsigned apps, use the developer route then), then the developer route.
  - Ollama and models are not bundled: the first-run panel, `ollama pull`, Settings with Test.
  - Adding documents (refused scans, non-PDFs, 500 MB).
  - Asking, reading citations (the viewer and the browser's viewer), notices, "I couldn't find that", passages without a chat model, keyword-only notes.
  - Your data: the per-OS paths, `MANUAL_ASSISTANT_DATA`/`--data`; upgrading by replacing the folder; backups in `backups\` and how to restore one; removing the app leaves `%LOCALAPPDATA%\manual-assistant`, delete it to remove the library.
  - The command line, briefly.
  - "Models and evals" unchanged as the dated snapshot, plus a line in "What has changed since".
  - Tests and CI: Windows, the self-test, the release workflow.
  - Limitations, plus: unsigned, Windows-only zip, about 55 MB, a second copy takes the next port.
  - License: the bundled third-party licences live in `_internal\*.dist-info`.
- **SECURITY.md:**
  - Reporting: GitHub private vulnerability reporting (enabled). Supported: the latest release.
  - Untrusted PDFs: pypdf, pdfplumber/pdfminer.six (pinned floor; spawned workers are not a sandbox), PDF.js in a worker with `default-src 'none'`, the viewer CSP and `sandbox allow-scripts allow-same-origin`, scripting and eval off, the PDF.js upgrade steps (integrity, hashes, eval greps, span-count guard, browser test). Prompt injection can steer an answer, but only validated, cited text is shown.
  - The local server: 127.0.0.1 only, Host, Origin, CSRF, CSP and headers, no CORS, size limits, no outbound request except the Ollama address (no proxy, no redirects). A remote Ollama address receives your document text. Other programs running as you can read the pages. Filtering proxies (AdGuard) can rewrite the CSP.
  - What is stored and where: `library.sqlite` (chunks, vectors, settings, every question and answer), `pdfs/`, `uploads/`, `backups/`; nothing is encrypted; removing the app keeps the folder.
  - The zip: unsigned; check it against `SHA256SUMS.txt`.
- **docs/MANUAL-CHECKS.md:** the clean-machine walk-through, on a second Windows user account if no spare PC:
  1. Download the zip (PR artifact or release) and Extract All.
  2. Double-click; get through SmartScreen; the console shows the URL, the data folder and the version, and the browser opens.
  3. First run with no Ollama: the panel's steps. Install Ollama, pull the models, Check again.
  4. Choose models and Test them; add a PDF; ask; the citation opens the viewer.
  5. Close the window: the tab stops answering. Reopen: library and history are there.
  6. Replace with a newer build (a later CI artifact) in a new folder, then delete the old one: the library is there and the console shows the new version.
  7. Delete the app folder: `%LOCALAPPDATA%\manual-assistant` remains.
  8. The pipx and uv commands once `v0.2.0` exists.
- **CHANGELOG.md:** section 2.
- **CLAUDE.md:**
  - Commands: `pip install -e ".[dev,bundle]"`, `python scripts/package.py`, `manual-assistant selftest`, `--version`.
  - Architecture: `selftest.py`, `pdfgen.py` now in the package, `packaging/`, `backups/`.
  - Rules: the launcher's `freeze_support` and the self-test's spawn check; back up before migrating; `tests/stage1_folder` is never regenerated or edited; one version in `__init__`, and `package.py` checks the tag and the CHANGELOG; the release workflow is the only job with write permission.

#### 7. Build units (disjoint files, in order) and tests

| # | Unit | Files | Tests |
| --- | --- | --- | --- |
| U1 (first) | Version, self-test, pdfgen move | `__init__.py`, `pyproject.toml` (dynamic version, `bundle` extra), `__main__.py` (`--version`, `selftest`), `web/__init__.py` (serve's line), new `selftest.py`, `git mv tests/pdfgen.py manual_assistant/pdfgen.py` plus import lines in `tests/*`, `evals/make_fixture.py`, `scripts/benchmark.py` | new `tests/test_selftest.py` |
| U2 | Upgrade safety and read-only startup | `library.py` (backup, read-only `LibraryError`, newer-folder wording), `tests/stage1_folder/**`, `.gitattributes` (binary lines; drop `*.bat`) | new `tests/test_upgrade.py` (fixture, backups, keep 3, failed backup, read-only CLI and serve, mkdir) |
| U3 | Messages in the app | `client.py` (404 wording), `web/core.py` (`for_app`), `web/library_page.py` (mkstemp; old replace removed), `templates/_answer.html`, `settings.html`, `library.html`, `_docs.html`, `_status.html` | `tests/test_client.py` (404 case), new `tests/test_web_messages.py` (mid-question, model removed, upload read-only, ast walk) |
| U4 | Packaging and CI | new `packaging/launch.py`, `packaging/manual-assistant.spec`, `scripts/package.py`, `.github/workflows/ci.yml`, new `.github/workflows/release.yml`, delete `run.bat`, `.gitignore` | CI itself; `package.py` locally |
| U5 (last) | Docs | `README.md`, new `SECURITY.md`, new `CHANGELOG.md`, `docs/MANUAL-CHECKS.md`, `CLAUDE.md` | none |

U2, U3 and U4 run in parallel after U1 is integrated. After integrating U1, the conductor runs `pip install -e ".[dev,bundle]"` so the editable metadata says 0.2.0, which `copy_metadata` reads.

**What the conductor runs for real (after U5):**
1. Gates: `pytest`, `ruff check .`, `ruff format --check .`, `keyword-check`.
2. `python scripts/package.py` on Python 3.15: the bundle builds, the frozen `selftest` exits 0, and the zip, wheel and SHA256SUMS land in `dist/`. Record the zip size.
3. Unzip into `%TEMP%\ma-zip-a`.
   - Set `MANUAL_ASSISTANT_DATA=%TEMP%\ma-run` and run `manual-assistant.exe` with no arguments (the double-click path). Read the URL from the console, open it in the Browser pane, add a generated PDF through the Library page, and ask: a real Ollama question if Ollama answers (the "one extra check"), else rely on the self-test. Stop it.
   - Unzip again into `%TEMP%\ma-zip-b`, delete `-a`, start `-b` on the same folder: the library is still there.
4. Run `ma-zip-b\manual-assistant.exe --data <copy of tests/stage1_folder> list`: the frozen build upgrades a Stage 1 folder, finds its document and writes `backups\`.
5. Make the temp `library.sqlite` read-only and start with no arguments, piping Enter: the clear message, then the pause, and no traceback.
6. Optional: `pip install pipx` into `.venv`, then `PIPX_HOME`/`PIPX_BIN_DIR` under `%TEMP%`, `pipx install <repo>`, and `manual-assistant selftest`.
7. Push and check that the `windows-zip` job and the Windows test leg are green. Never push a tag.

#### 8. Risks and decisions

| # | Risk or decision | Recommendation |
| --- | --- | --- |
| 1 | PyInstaller on Python 3.15 | Verified with 6.22.3 here. CI and the release use 3.14. Pin `>=6.22.3,<7` in the `bundle` extra. |
| 2 | Bundle size: 112 MB unpacked, 55 MB zip | Accept. Do not trim PIL or cryptography (pdfplumber and pdfminer import them); the self-test would catch a bad trim, but the saving is not worth it. |
| 3 | The dirty local `.venv` (Streamlit leftovers) pulls in pandas and pyarrow (+100 MB) | `excludes` in the spec. A clean CI venv does not need it, but local and CI bundles then match. |
| 4 | Spawn in the frozen app | `freeze_support()` in `launch.py`, verified. A missing call is silent (ingest falls back in-process), so the self-test spawns a worker directly. |
| 5 | SmartScreen, Smart App Control, antivirus false positives on an unsigned PyInstaller exe | Per the plan's default: no signing. One-folder build, no UPX, `SHA256SUMS.txt`. Document "More info, then Run anyway", and the developer route if Smart App Control blocks it. A false positive is reported to Microsoft by Tyler. |
| 6 | Windows CI differences | Low risk: the suite already passes on Windows locally, and the chmod simulation works on Windows. `fail-fast: false`, so the Ubuntu legs still report. |
| 7 | CI time | Two extra Windows jobs (tests about 6 min, zip about 5 min), in parallel. Accept; no caching. |
| 8 | Unlocked Python dependencies in the zip | Accept for 0.2.0: the self-test gates the build, and the dist-info shows the versions. A lock file is out of scope. |
| 9 | Closing the console window kills the process | SQLite commits are atomic and embedding resumes by batch (Stage 3). Document it. |
| 10 | A second double-click starts a second server on the next port | Accept (the existing Stage 2 shortcut). README and MANUAL-CHECKS mention it. |
| 11 | README pipx/uv commands cannot run until the tag exists | Verify `pipx install <repo path>` here (real run step 6). The git+tag form goes in MANUAL-CHECKS. |
| 12 | `data/` in `.gitignore`; CRLF conversion of binary files | Fixture folder named `stage1_folder`; `*.sqlite` and `*.pdf` marked binary. |
| 13 | Licences in the zip | `copy_metadata(recursive=True)` (77 files, verified), plus our LICENSE and Python's LICENSE at the zip root and in `_internal`. |
| 14 | Release notes | A pointer to CHANGELOG.md, not extracted text. The release is created directly, not as a draft, per the spec. |

I did not build or run anything outside these: I did not write the self-test or any workflow, and did not check pipx or uv flags. The stage-1 fixture script is unrun, but the stage-1 `Library` and `FakeClient` signatures match what it needs.

Risk for the conductor: the local `.venv`'s editable metadata reports 0.1.0 until `pip install -e ".[dev,bundle]"` is re-run after U1. The prototype bundles are about 220 MB under `C:\Users\thmac\AppData\Local\Temp\claude\s\447590510873\scratchpad\pyi`, safe to delete.

#### Amendments after the plan check

A fresh reviewer checked the plan. These override it:

1. **The self-test never opens a data folder it was not given.** `main()` dispatches `selftest` before any `Library` is built, next to `serve`. `test_selftest` asserts the conftest folder (`tmp_path/"data"`) does not exist afterwards.
2. **Every real-run start without arguments sets `MANUAL_ASSISTANT_DATA` in the same command**, and the conductor checks before and after the run that `%LOCALAPPDATA%\manual-assistant` has not changed (exists or not, mtime).
3. `packaging/launch.py` puts `freeze_support()` and `main(...)` inside `if __name__ == "__main__":`. It waits on `input()` only when it was started without arguments, so a spawned child never waits. It prints errors through `__main__.say`, so `_plain()` covers this surface. One small test loads it with `main` and `input` monkeypatched.
4. **Message tests prove the app's own wording**: the model-removed and embedding-removed cases run the real `OllamaClient` (`client=None`) with `manual_assistant.client._open` stubbed to answer `/api/tags` and `/api/show` and raise `HTTPError(404)` for `/api/chat` or `/api/embed`; they assert the new wording on the Ask page and "(not installed)" in Settings. Mid-question: a `chat_fails` flag on `FakeClient`; assert "These are the matching passages", the passage, hybrid mode, "Test in Settings", and no "manual-assistant" in the HTML.
5. MANUAL-CHECKS step 6 checks that the library survives a replacement; the version line stays 0.2.0. Upgrading an older folder is proven by the frozen run on the Stage 1 fixture and by `test_upgrade`.
6. The release `build` job runs `pytest` before packaging. Needs Tyler: a tag ruleset for `v*` so only he can push release tags.
7. `persist-credentials: false` on `actions/checkout` in `windows-zip` and the release `build`; uploads are `dist/*` only. `ci.yml` keeps `on: push` with no tag filter.
8. Spawn check: `result(timeout=60)`; the rows are matched as cells `["VBAT", "1.65", "3.6"]`.
9. The self-test also GETs `/library`, `/settings` and `/history`, and uploads the PDF as a multipart POST to `/library/upload` (the user's path, with `uploads/`), not `indexer.add`.
10. serve's `uvicorn.Config(...)` moves into `_config(app, port)`, used by `serve()` and by the self-test.
11. package.py runs the frozen self-test with `PATH` cut to `%SystemRoot%\System32;%SystemRoot%`, so a DLL left out of the bundle cannot load from the runner's Python.
12. `test_upgrade` first asserts the fixture is Stage 1: `user_version == 1`, no `chunk_vectors` table; right after `Library()` opens the copy and before `process()`, `chunk_vectors` has a row (the migration converted Stage 1's vectors); the backup holds the `documents` row. The generating script is saved as `tests/stage1_folder/README.md` with the commands, and no `-wal`, `-shm` or `-journal` file is in the fixture.
13. Backups: prune only `library-*.sqlite`; close the destination connection; delete a partial file when the backup fails; a permission failure gives the read-only message.
14. package.py deletes `build/` first, and refuses unless `importlib.metadata.version("manual-assistant") == __version__`.
15. The ast walk is backed by rendering an Ask page with the Ollama hint and the still-indexing note and a Library page refusal, and asserting "manual-assistant" is absent from the HTML.
16. `--version` test uses `pytest.raises(SystemExit)` and capsys. The read-only `serve` test passes `--no-browser` and checks return code 1, the message, the folder path and `MANUAL_ASSISTANT_DATA` in it.
17. The self-test keeps its own small stand-in client (about 15 lines), because `tests/` is not shipped in the zip.
18. Units: U1 first; then U2, U3 and U4 in parallel; then U5 (docs).

### Build

Five units: U1 (version, `selftest`, `pdfgen` moved into the package), then U2 (backups,
read-only startup, the Stage 1 fixture), U3 (messages in the app) and U4 (packaging, CI,
release workflow) in parallel, then U5 (docs). Changed test assertions, each because of a
planned wording change: `test_cli_serve_prints_and_opens_its_address` (serve's line now has the
version and the data folder; it checks more than before); the newer-folder wording in
`test_cli.py` and `test_library.py`; the 404 wording in `test_client.py`; the page-limit error
on the Settings page now shows the app wording. `tests/stage1_folder/` was written by the
`stage-1-library` code (8f312ec) in a temporary worktree, with the exact script in its README.

### Review

Three fresh reviewers (spec, bugs, security), each finding challenged by a refuter. Fixed
(confirmed): a data folder that refuses new files while `library.sqlite` stays writable passed
the open and crashed at the first write with a raw traceback (two reviewers; the library now
probes the folder when it opens; reproduced and fixed on Windows with a deny-write ACL); the
new app-wording filter had a lazy regex that is quadratic on untrusted text, so a hostile
Ollama error stored in history could stall every History view (the old pattern took about
150 s on 1 MB; the capture is bounded and Ollama's error text is capped at 500 characters);
`test_version` repeated the version number instead of reading `__version__`. Each fix has a
test that fails without it. Refuted: a cut mid-reply from Ollama escaping as
`IncompleteRead` (non-streamed replies cannot be cut that way); a wrong `--data` path getting
the read-only advice (the advice is still the right fix).

### Real run

All with temporary folders; `%LOCALAPPDATA%\manual-assistant` did not exist before and does
not exist after.

- `python scripts/package.py` on Python 3.15 and PyInstaller 6.22.3: the frozen self-test
  passed and `manual-assistant-0.2.0-windows.zip` (57 MB, 109 MB unpacked), the wheel and
  `SHA256SUMS.txt` were written, in 50 s.
- Unzipped: `manual-assistant.exe --version` gives `manual-assistant 0.2.0`; `selftest` with
  `PATH` cut to `%SystemRoot%\System32;%SystemRoot%`: "Self-test passed: manual-assistant
  0.2.0, 2 s".
- Started with no arguments (the double-click path), `MANUAL_ASSISTANT_DATA` set to a temp
  folder and Python's `BROWSER` pointed at `echo` so no real browser opened: it printed
  "Manual assistant 0.2.0: http://127.0.0.1:8765. Data folder: ... Keep this window open..."
  and called the browser with that address. In the browser pane: ES0182 uploaded and ready
  (hybrid); "Why does my I2C bus stay busy after a reset?" answered by `qwen2.5:7b` in 8.8 s
  citing `ES0182 p. 23` (extra end-to-end check: pass); the source viewer: "The passage is
  highlighted on page 23."
- Replaced: unzipped into a second folder, deleted the first, ran the new copy on the same
  data folder: ES0182 ready with vectors, search works, the history row is there.
- A copy of `tests/stage1_folder` opened by the frozen build: `backups\library-...-v1.sqlite`
  written, the document re-read and ready, search finds "HSI".
- A read-only `library.sqlite`, started like a double-click: "The data folder ... cannot be
  written, so the library cannot open. Make it writable, or use another folder: set
  MANUAL_ASSISTANT_DATA ...", then "Press Enter to close this window.", exit 1, no traceback.
- Developer route: `pipx install .` (pipx in `.venv`, its homes under `%TEMP%`) in 36 s; the
  installed `manual-assistant --version` gives 0.2.0 and `selftest` passes.

### Gates

```
> pytest
301 passed, 1 skipped, 1 warning
> ruff check .
All checks passed!
> ruff format --check .
58 files already formatted
> python evals/run_evals.py keyword-check
keyword recall@5: 32/37 = 0.865 (floor 0.86)
missed: s01 s04 r01 r02 b03
> python scripts/package.py
Self-test passed: manual-assistant 0.2.0, 12 s
Built manual-assistant-0.2.0-windows.zip (57 MB) and manual_assistant-0.2.0-py3-none-any.whl in 50 s.
```

The skip is the POSIX read-only-folder test, which runs on CI's Ubuntu legs. Every Build and
Done-when item is demonstrated above or by a test: both install routes; Ollama and models not
bundled (README, first-run panel); one version source, CHANGELOG and the release workflow
(written, not triggered); the packaged self-test, run by CI on Windows, plus a Windows test
leg; backup before migration and the Stage 1 folder test; the three clear messages with
tests; README, SECURITY.md and the clean-machine walk-through in `docs/MANUAL-CHECKS.md`.

## Stage 7: clean up

Branch `stage-7-cleanup`. Status: done; this file and PLAN.md are deleted in the branch's last commit.

- `docs/ROADMAP.md` deleted; the Roadmap section and the "roadmap Phase 9" line removed from CLAUDE.md.
- Dead code removed after an audit (each checked by grep): `Library.reindex`, `Cache.documents`,
  `Cache.remove`, `DEFAULT_DB`, the export of `norm` in `viewer.js`. Streamlit leftovers: the
  pandas and pyarrow excludes in the build spec (Streamlit was also removed from `.venv`).
- The upgrade fixture renamed to `tests/format1_folder/`, with build wording removed; test
  comments that named build stages reworded; the stale `.gitignore` comment fixed.
- `docs/screenshot.png` retaken with headless Chromium: the app answering a question with its
  citation.
- The 26 agent worktrees and their branches removed; the seven stage branches kept.
- A fresh reader who had seen none of the run reported 20 stale or unexplained items (model
  pre-selection, which steps of the manual checks would fail, SECURITY.md details, comments);
  all fixed except the release-pending "once v0.2.0 is published" wording, which is true until
  the tag exists, and the `shortcut:` comments, which are the repo's convention.
- A search for ROADMAP, PLAN.md, STATUS.md, Phase and Stage finds only "stage" as a product term
  (the stages of answering and indexing).

Gates: pytest 299 passed, 1 skipped; ruff check clean; ruff format --check 57 files;
keyword-check 32/37 = 0.865 (floor 0.86).

### Final report of the build

The run built the application in seven stages, one draft pull request each. All seven are done; none was skipped and the run never stopped under the stop rules. Every gate passed, with CI green on each pull request.

### Branches and pull requests (merge in this order, with merge commits)

| # | Stage | Branch | Pull request | Base |
| --- | --- | --- | --- | --- |
| 1 | Library and settings | `stage-1-library` | #10 | `main` |
| 2 | The app | `stage-2-app` | #11 | `stage-1-library` |
| 3 | Long documents | `stage-3-long-documents` | #12 | `stage-2-app` |
| 4 | Tables | `stage-4-tables` | #13 | `stage-3-long-documents` |
| 5 | Check the source | `stage-5-viewer` | #14 | `stage-4-tables` |
| 6 | Install and upgrade | `stage-6-install` | #15 | `stage-5-viewer` |
| 7 | Clean up | `stage-7-cleanup` | this one | `stage-6-install` |

Merge #10 into `main` first, then each next one. Merging #10 into `main` retargets #11 to `main` automatically, and so on.

### Gate output, per stage

| Stage | pytest | ruff check / format | keyword-check | CI |
| --- | --- | --- | --- | --- |
| 1 | 89 passed | clean / 30 files | 31/37 = 0.838 (floor 0.83) | green, 13 checks |
| 2 | 200 passed | clean / 42 files | 31/37 | green, 10 checks |
| 3 | 245 passed | clean / 45 files | 31/37 | green, 10 checks |
| 4 | 261 passed | clean / 45 files | **32/37 = 0.865**; floor raised to 0.86 | green, 10 checks |
| 5 | 276 passed (browser test required) | clean / 48 files | 32/37 | green, 10 checks |
| 6 | 301 passed, 1 skipped (POSIX-only) | clean / 58 files | 32/37 | green, 14 checks (Windows leg and the zip job) |
| 7 | 299 passed, 1 skipped | clean / 57 files | 32/37 | (this PR) |

No test calls a model server: `tests/conftest.py` blocks it. Stage 3's benchmark: ready to answer in 0.38 s in process and 0.75 s from a cold start (target 3 s); search median 17 ms (target 200 ms). Stage 4's reading speed on DS8626: 14.6 ms per page with tables against 8.4 ms before (1.7x, inside the 3x bound). Stage 6's `scripts/package.py`: a 57 MB zip, with the frozen self-test passing.

The extra end-to-end check with a real model passed in every stage, with `qwen2.5:7b` and `qwen3-embedding:0.6b` on temporary data folders. The last one ran from the unzipped Windows bundle.

### What the run found and fixed beyond the specs

- **Ollama address.** `localhost` made every Ollama request about a second slower on Windows (IPv6 tried first), so the default is now `http://127.0.0.1:11434`.
- **Security fixes from the reviews:**
  - Ollama requests bypass system proxies and refuse redirects.
  - The viewer runs in a sandbox, and the PDF.js worker can fetch nothing.
  - A regex that a hostile Ollama error could make quadratic is now bounded.
- **Ollama changed during the run.** It was upgraded from 0.40.23 to 0.40.24, and models were removed outside the run: `nomic-embed-text`, `embeddinggemma`, `gemma4:e4b`, `qwen3:8b` and `qwen3.5:9b`. Afterwards, batched embedding failed with HTTP 400 until the embedding model was unloaded; nothing was reinstalled. The app handled it as designed: keyword search, a message, and Try again.

### Defaults taken without asking

- Your answers: the data folder under `%LOCALAPPDATA%\manual-assistant`, port 8765 or the next free one, a 500 MB upload limit, history kept until cleared, the command line sharing history, and CI Python versions as proposed.
- The same file under a second name is refused, naming the existing document.
- A suggested model (`qwen2.5:7b`, `qwen3-embedding:0.6b`) is pre-selected when it is installed and nothing is chosen. Saving Settings while Ollama is down keeps that suggestion.
- Model capabilities come from Ollama's `/api/show`, per model. A model with unknown capabilities is offered in both pickers.
- The command line's `add` reads and embeds. `ask` and `search` never index, and `manual-assistant add` with no files finishes any pending indexing. (Stage 1 had them index first; Stage 3 changed that.)
- A refused new file stays listed as `failed` until removed. History has no size limit.
- The web app uses three `Library` objects on one folder: page requests, the indexer, and asking.
- htmx 2.0.11 with polling (no server-sent events). There is no `--port` option, and the PDF route takes the name as a query parameter.
- The 500 MB limit applies per upload request.
- A replaced document is hidden from search until its new revision is embedded.
- Embedding search is an elementwise multiply and row sum, not `@`, so exact ties keep their order.
- A changed page limit re-reads the documents it affects.
- Table reading is on by default with up to 4 worker processes, so the fallback was not needed.
- The source viewer shows the one cited page; "Open in the browser's viewer" shows the whole document.
- The Windows zip is a PyInstaller one-folder build with a console window, unsigned, with no installer. Double-clicking runs `serve`.
- The Firefox citation check was dropped at your request, relayed from a side chat.

### Needs Tyler

1. **Clean-machine walk-through** of the Windows zip, on a second Windows account. Use the `windows-zip` artifact of a CI run. Steps are in `docs/MANUAL-CHECKS.md`.
2. **Drag a PDF** onto the Library drop zone by hand. The test browser could only set the file input.
3. **Open a citation in Edge** and check the highlight by eye.
4. **Add RM0090 through the app**, as you planned. Progress past page 300, asking while it embeds, and resuming after a restart are all covered in `docs/MANUAL-CHECKS.md`.
5. **AdGuard** rewrites the app's Content-Security-Policy in Edge and Chrome and injects a script into every page. Exclude `127.0.0.1` from its filtering if you want the policy as the app sends it.
6. **Add a tag ruleset for `v*`** on GitHub, so only you can push release tags. The release workflow publishes on any `v*` tag.
7. **To release 0.2.0**, after the stack is merged, push the tag `v0.2.0`. `release.yml` builds and publishes the zip, the wheel and `SHA256SUMS.txt`. The README's "once v0.2.0 is published" wording can then go, and the CHANGELOG heading can get its date.


## Needs Tyler

- Walk through the Windows zip on a clean machine or a second Windows account (SmartScreen, first run, models, add, ask, close, reopen, replace). Steps in `docs/MANUAL-CHECKS.md`.
- Add a tag ruleset for `v*` on GitHub so only you can push release tags (the release workflow publishes on any `v*` tag).
- AdGuard on this machine rewrites the app's Content-Security-Policy in Edge and Chrome and injects a script into every page. Exclude `127.0.0.1` from its filtering if you want the policy as the app sends it.
- Add RM0090 through the app (Tyler said he would). Steps in `docs/MANUAL-CHECKS.md`.
- Open a citation in Edge and check the highlight by eye. Steps in `docs/MANUAL-CHECKS.md`.
- Drag and drop a PDF onto the Library drop zone by hand (the browser pane could only set the
  file input). Steps in `docs/MANUAL-CHECKS.md`.
