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

- (none yet)

## Stage 1: library and settings

Branch `stage-1-library`. Status: in progress.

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
