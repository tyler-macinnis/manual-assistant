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

## Stage 1: library and settings

Branch `stage-1-library`. Status: gates passed locally; draft pull request open, CI pending.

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

Branch `stage-2-app`. Status: not started.

## Stage 3: long documents

Branch `stage-3-long-documents`. Status: not started.

## Stage 4: tables

Branch `stage-4-tables`. Status: not started.

## Stage 5: check the source

Branch `stage-5-viewer`. Status: not started.

## Stage 6: install and upgrade

Branch `stage-6-install`. Status: not started.

## Stage 7: clean up

Branch `stage-7-cleanup`. Status: not started.

## Needs Tyler

- (none yet)
