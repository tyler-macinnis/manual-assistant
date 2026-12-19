# Manual assistant: build the application in one run

You are the conductor for seven stages on this machine, in order. I am here for your questions at the start, and only then. After that I will not approve plans, answer questions or merge between stages. The gates below replace my sign-off, and the run ends with one draft pull request per stage for me to review.

Stop after stage: 7

Use subagents and dynamic workflows (ultracode) as described under "How to work each stage". Do not wrap the whole run in one workflow: a workflow takes no input mid-run, and you check the gates between stages yourself.

## What this run is for

Turn the prototype into an application I install and use on my own PDFs. Two things have changed since `docs/ROADMAP.md` was written, and they override it:

1. **The user picks the models.** The app stops recommending a chat or embedding model. Whoever uses it picks from the models their Ollama has, in Settings. The citation rule does not depend on the model, because `ask()` already refuses to show an answer whose citations do not hold. How well a model reads the excerpts is the user's trade-off to make.
2. **Evals are a tool, not a gate.** Nothing in this run calls a model to judge the work. Every check is a test that uses `tests/fakes.py`, ruff, or the keyword check, and none of them needs Ollama. The model evals stay in the repo for comparing models, and you never run them.

Not in this run, so build none of it: the bigger eval set (the old Phase 1), an MCP server, OCR, hosted models or any model server other than Ollama, quotes written by the model, collections or scopes, follow-up questions, reranking, a team server, an installer, code signing.

## Before you start

Check these. Fix what you can, and stop with a clear message if one still fails:

- You are on `main` with a clean working tree, and `docs/ROADMAP.md` exists.
- `pytest`, `ruff check .` and `ruff format --check .` pass.
- `python evals/run_evals.py keyword-check` passes. If the pinned PDFs are missing, run `python scripts/fetch_docs.py` first.
- `gh auth status` succeeds.
- `worktree.baseRef` is `head`, so an agent's isolated copy starts from the stage branch and not from `main`.

Note whether Ollama answers and which models it has. The run does not need it.

## Questions first

After those checks, read the repo and all seven specs. Then ask me everything you need in one message, before the first commit:

- Ask only where my answer changes what you build.
- Give each question the default you will take.
- If you have no questions, say so and start.

Wait for my answers. Once I have answered, I am gone: from then on take the default, record it in `docs/STATUS.md`, and keep going.

## First commit

On the Stage 1 branch and before any code, make one commit with these two changes, so every agent's copy has them:

1. Save this prompt word for word as `docs/PLAN.md`, add my answers under a heading at its end, and create `docs/STATUS.md` with a section per stage. Every agent takes its instructions from `docs/PLAN.md`. After a compaction, a restart or a usage-limit wait, read `docs/STATUS.md` and the current stage's spec again before doing anything else.
2. Update `CLAUDE.md`, keeping every rule not named here:
   - Replace the "Roadmap" section with: "The application is being built from `docs/PLAN.md`, one stage per branch and pull request. `docs/PLAN.md` overrides `docs/ROADMAP.md`."
   - Replace the rule that starts "The published eval numbers describe specific code" with: "**The published eval numbers are a dated snapshot.** They were measured on 2026-12-11 with the models named beside them. The app does not recommend a model: the user picks one in Settings. Changing the prompt, chunking or ranking does not call for re-running the evals. The README says the numbers are a snapshot and lists what has changed since."
   - In "Eval discipline", replace the paragraph that starts "Model evals need Ollama" with: "The model evals are a tool for comparing models. A build never runs them and never waits for them."
   - As stages land, keep "What this is", "Commands" and "Architecture" true.

`docs/ROADMAP.md` stays where it is until Stage 7 deletes it. Its decisions still hold, except two: the user now picks the models, with Ollama as the only model server, and evals gate nothing. Its phases no longer apply.

## How model choice works

This holds in every stage.

- Settings hold a chat model, an embedding model, the Ollama address and the context size. Either model may be unset. `DEFAULT_CHAT_MODEL` and `DEFAULT_EMBED_MODEL` become suggestions: they are pre-selected only when installed, and nothing fails when they are missing.
- Do not guess what a model is for from its name, as `app.py` does with "embed". Use what Ollama reports about a model if its current API reports it. Otherwise offer every installed model in both pickers.
- A Test action sends one small request to the chosen model and shows the time taken or the error.
- With no embedding model, or when the embedding request fails, search is keyword only and the result says so.
- With no chat model, or with Ollama not running, asking still returns the matching passages and their pages, with a message that says how to get an answer. It is never an error page.
- When the embedding model changes, vectors for the new model are built, and search is keyword only until every document has them. Vectors for the old model stay stored, as `Cache` keys them today, so switching back costs nothing.
- `PREFIXES` in `index.py` stays. A model it does not know gets no prefix.
- Tests prove each of these rules with model names that are not the defaults.

## How to work each stage

1. Branch from the previous stage's branch, and Stage 1 from `main`, using the branch name in the spec.
2. Explore with subagents, so the reading stays out of your context.
3. Plan in `docs/STATUS.md`. For Stages 1 and 2, run a workflow that drafts the plan from three independent angles, then merge the strongest parts into one. For the other stages one plan is enough. Have a fresh subagent check the plan against the spec and `CLAUDE.md`, fix what it finds, and go.
4. Build with a workflow. Split the plan into units that own separate files, and run one agent per unit, each in its own isolated copy of the repo. A unit the others depend on goes first. Keep each workflow to about eight agents.
5. Each agent first confirms that its copy contains the stage branch's latest commit, and stops if it does not. It uses the main checkout's virtual environment, runs only `python -m pytest` and ruff from the root of its copy, and confirms it imports its own copy of `manual_assistant`, not the editable install. It commits its unit on its copy's branch and reports the branch name.
6. Integrate each unit onto the stage branch yourself, running pytest and ruff after each one. Only you commit to the stage branch, push, and open pull requests.
7. Review with fresh eyes. Run a workflow of reviewers that have not seen the build: one checks every Build and "Done when" item in the spec against the diff, one hunts for bugs, and for Stages 2, 5 and 6 one checks the security and untrusted-text rules. Have a second agent try to refute each finding before you act on it. Fix what survives, and skip style.
8. Run the real thing. Start the app or the command line with a temporary data folder and walk through the stage's "Done when" list.
9. Pass the gates, update `docs/STATUS.md`, push, and open a draft pull request whose base is the previous stage's branch. Wait for CI and fix until it is green.
10. Integration and review stay on the session's model. Routine build units and test writing may use a smaller one. The plans for Stages 1 and 2, and the root cause of a gate that has failed twice, may go to Fable. If a Fable agent cannot start, use the session's model and say so in `docs/STATUS.md`.

## Gates

A stage is done only when all of these hold, with the command output pasted into `docs/STATUS.md`:

- `pytest`, `ruff check .` and `ruff format --check .` pass. No test calls a model server.
- `python evals/run_evals.py keyword-check` passes, with at least the hits it had before the stage.
- Every Build and "Done when" item in the spec is demonstrated, or listed under "Needs Tyler" with the reason.
- CI is green on the pull request.

One extra check that is not a gate: if Ollama answers and has a chat model, ask one real question end to end in a temporary data folder and record the model and the result. "I couldn't find that" is a pass. Only an error in the app is a failure. If Ollama is not there, write "skipped" and move on.

## Stop rules

- Three failed attempts at the same gate for the same reason end the stage. In Stages 1, 2, 3, 6 and 7, stop the whole run: leave the branch as it is and write what failed and what you tried in `docs/STATUS.md`. Stages 4 and 5 may be skipped instead: open the draft pull request marked as failed, then start the next stage from the last green branch.
- Never merge a pull request, push to `main`, force-push, push a tag or publish a release.
- Never commit anything under `data/`, and never weaken a test, a floor or a gate to get past it.
- Never run `evals/run_evals.py` with `retrieval`, `chat` or `report`. Never edit `docs.json`, `evals/questions.json`, `evals/results.md`, `evals/comparison.md` or anything in `evals/runs/`.
- Never change `SYSTEM_PROMPT`, `ANSWER_SCHEMA`, the question message or the ranking constants. Chunking changes only in Stage 4.
- Never touch my real data folder. Every test and every check uses a temporary data folder through the override that Stage 1 adds.
- Do not install system-wide software on this machine. Python packages go in `.venv`. A browser downloaded by Playwright into my user folder is fine.
- After the questions at the start, do not ask me anything. Take the default, record it in `docs/STATUS.md`, and keep going.

## Defaults

- A package with no wheel for the Python in `.venv`: do not build it from source. If another supported Python is installed, make a second virtual environment with it and use that for the run. Otherwise treat it as a failed gate.
- The browser test in Stage 5: if Chromium cannot be installed here or in CI after two tries, skip that test with the reason, keep the server-side tests, and put "check the highlight by eye" under "Needs Tyler".
- The README screenshot: retake it if a headless browser is available. Otherwise put it under "Needs Tyler".
- Stage 6: no code signing, with the SmartScreen warning documented. Removing the app leaves the data folder and says where it is. Write the release workflow and do not trigger it.
- The version after this run is 0.2.0.
- A check that needs my hands goes into `docs/MANUAL-CHECKS.md` as steps I can follow.

## When the run ends

Whether it finished or stopped, give me the final report: each stage's branch and pull request, the gate output, the defaults you took, any stage that was skipped and why, everything under "Needs Tyler", and the order to merge. The pull requests are a stack, so they merge in order with merge commits. Stage 7 deletes `docs/STATUS.md`, so put the same report in the Stage 7 pull request's description.

## Spec: Stage 1, library and settings

Branch: `stage-1-library`

### Problem

- `app.py` keeps uploaded PDFs in `st.session_state["files"]`, so every session starts empty. `Cache` stores chunks and vectors but not the PDF, and nothing lists what it holds.
- `DEFAULT_DB` is `data/index.sqlite` under the working directory, shared by the app, the command line and the evals.
- The models are constants and command-line flags.

### Build

1. A service module with no interface code in it. It owns a data folder: the SQLite file, the PDFs stored by SHA-256, and the settings. It does add, list, remove, re-index, search, ask, history, and reading and changing settings.
2. The data folder is per user, under `%LOCALAPPDATA%` on Windows. A `--data` flag and the `MANUAL_ASSISTANT_DATA` environment variable override it.
3. The SQLite file has a schema version and a migration runner. Each document has a status: queued, reading, embedding, ready, or failed with the reason.
4. One document per name, as now. Adding a different file under an existing name replaces it, and adding the same file twice changes nothing. Chunk ids stay `NAME:n`.
5. History: each question with its answer, notices and citations, and enough of each cited chunk that an old answer still displays after its document is removed.
6. Model choice, as described above.
7. The command line calls only the service: `add`, `list`, `remove`, `search`, `ask`, `models`, `settings`. Add a console script named `manual-assistant`. `python -m manual_assistant` keeps working.
8. When `CHUNKER_VERSION` changes, the library re-chunks from the stored PDFs by itself.

### Leave alone

`app.py`, which Stage 2 deletes, and the evals with their cache under the repo's `data/`. `Cache` and `build_index` keep working for both. How much of them the service reuses is your call.

### Done when

- A PDF added on the command line is listed and answerable after a restart, from any working directory. Removed, it is gone from the list and from disk.
- Tests cover: the same name with different content; removal deleting chunks, vectors and the file; the migration runner applying two steps in order; history after a document is removed; each model-choice rule.
- The old `data/index.sqlite` is a cache. Do not migrate it. The README says the library starts empty.

## Spec: Stage 2, the app

Branch: `stage-2-app`

### Goal

A FastAPI backend with server-rendered pages (Jinja templates, htmx) on top of the Stage 1 service. It does everything `app.py` does today. Then Streamlit is removed.

### Build

1. `manual-assistant serve` starts the server on 127.0.0.1 and opens the browser. If the port is taken, it uses the next free one.
2. Pages: Library (add by upload or drag and drop, status and progress, page and chunk counts, warnings, refused files with their reason, remove one, remove all), Ask (answer, notices, citations with their excerpt, what was retrieved, time taken, the retry note), History, and Settings (the two model pickers with Test, the Ollama address, the context size, where the data lives).
3. First run: say whether Ollama answers and what it has, and let me pick. With no models installed, show the `ollama pull` commands and a button to check again. The app is usable before that, because keyword search and passages need no model.
4. A citation opens its PDF at the cited page in a new tab, in the browser's own viewer.
5. While a question is being answered, show stages: searching, reading the excerpts, checking citations. Do not stream model text. Nothing from the model is displayed before its citations are validated.
6. Every script and style is served by the app, with no CDN, so it works offline. Dark theme by default, as now.
7. The question box has focus on load, Enter asks, and every control is reachable by Tab and has a label.

### Security

A local web server can be reached by any page open in my browser, so:

- Bind to 127.0.0.1 only. Reject a request whose Host is not the local address, and a state-changing request whose Origin is not the app. Require a CSRF token on every state-changing request. No permissive CORS.
- Jinja autoescape stays on. No `|safe` and no `Markup` on anything that came from a PDF or a model.
- A Content-Security-Policy that allows only the app's own origin.
- Follow htmx's guidance on untrusted content for the version you install: turn off its eval and script-tag handling, and mark containers of document text so htmx ignores attributes inside them.
- Uploads: limit the size, accept only files that start with the PDF signature, and store them by hash, never under the uploaded name.
- The app makes no outbound request except to the Ollama address in Settings. No telemetry and no update check.

### Tests

- Port the test in `tests/test_app.py`: a PDF title, a caution line and a model answer that contain HTML, a script tag and a Markdown image come out escaped on every page, and the CSP header is present.
- A failing-request test each for the Host, Origin and CSRF checks.
- With default settings, a test sees no request to any address but the Ollama address.

### Finish

Tick off in the pull request everything `app.py` does: both model pickers, uploading PDFs, clearing documents, indexing progress, refused files with their reason, page and chunk counts and warnings, ask, answer history, notices, citations with their excerpt, time taken and the retry note, the list of what was retrieved, and a clear message when Ollama is not running. The "Load the ST documents" button is not carried over: the README says to run `python scripts/fetch_docs.py` and then `manual-assistant add` on the two files.

When the list is complete, delete `app.py`, `.streamlit/`, the `ui` extra and `tests/test_app.py`, then update `run.bat`, CI and the README's "Run it" section. State each new dependency and its license in the pull request.

## Spec: Stage 3, long documents

Branch: `stage-3-long-documents`

### Problem

- `MAX_PAGES = 300` in `ingest.py`. Reference manuals are far longer: RM0090 is about 1,750 pages.
- `Cache.vectors` writes vectors only after a whole document is embedded, so an interruption loses all of it.
- Embedding search is a Python loop over every vector.

### Scope

Size this for the documents I use: DS8626, ES0182 and one reference manual. That is about 2,000 pages. No persisted keyword index, no shorter vectors, no vector database. I will add RM0090 myself through the app.

### Build

1. Replace the page cap with a setting that defaults to no cap. Keep the warning for whatever limit is set.
2. Index in the background: one job per document that shows progress and saves vectors batch by batch, so a restart resumes instead of starting over. A new document joins search when its indexing finishes.
3. Vector search with numpy: one float32 matrix per embedding model and one matrix product per query.

### Must not change

- Chunks for existing documents. A test shows that chunking a fixed fixture gives identical output before and after, so `CHUNKER_VERSION` stays as it is.
- Rankings. A test shows that keyword and hybrid rankings on a fixed test corpus are the same with numpy as with the Python loop.

### Done when

- A generated PDF of 1,800 pages, built with `tests/pdfgen.py`, is indexed past page 300.
- A test stops indexing partway and starts again. It resumes, and finished batches are not embedded twice.
- A question about one document is answered while another is still indexing.
- A benchmark with 6,000 chunks and made-up vectors of 1,024 numbers prints two times: ready to answer within 3 seconds of starting, and search under 200 ms, not counting the query embedding. A missed target does not fail the stage. The pull request says which one and why.

## Spec: Stage 4, tables

Branch: `stage-4-tables`. This stage may be skipped under the stop rules.

### Problem

pypdf returns a wide table as loose labels and rows of numbers without their column headers, and `_split` in `ingest.py` then cuts a long table into pieces that carry two overlapping lines, not the header row. Pin and timing tables are where a wrong reading is most likely.

### Build

1. Find tables with pdfplumber. pypdf still supplies the page text.
2. A table that must be split keeps its caption and header row with every piece.
3. Bump `CHUNKER_VERSION`. The library re-chunks from the stored PDFs in the background.
4. Measure seconds per page on DS8626 before and after, and put both in `docs/STATUS.md`.

### Done when

- A test builds a PDF with a ruled table too long for one chunk, and every piece carries the header row.
- The keyword check has at least the hits it had before the stage.
- The README's Limitations section and its list of what has changed since the snapshot are updated.

### If it does not hold

If the keyword hits fall, or reading gets more than three times slower per page, and two honest attempts do not fix it: put table reading behind a setting that is off by default, keep the default chunker's output identical to before, and say so in the pull request.

## Spec: Stage 5, check the source

Branch: `stage-5-viewer`. This stage may be skipped under the stop rules.

### Build

1. A viewer page in the app that uses PDF.js, vendored at a pinned version with its SHA-256 recorded, and served by the app.
2. A citation opens the viewer at the cited page with the passage highlighted. The passage is the lines `excerpt()` already picks, so the prompt does not change and any model works. If the passage cannot be found in the page's text, open the page without a highlight and say so.
3. The PDF is untrusted. Turn off PDF.js scripting and eval, keep the viewer where it cannot call the app's state-changing routes, and keep the Content-Security-Policy intact. Say how in the pull request.
4. The plain link from Stage 2 stays as "Open in the browser's viewer".

### Done when

- A browser test, with Playwright as a development-only dependency, loads a generated PDF, clicks a citation and finds the highlight on the cited page.
- The hostile-text test from Stage 2 covers the viewer page.

## Spec: Stage 6, install and upgrade

Branch: `stage-6-install`

### Goal

Someone who has never opened a terminal gets the app running on Windows, adds a PDF and gets a cited answer. A later version replaces it and the library is still there.

### Build

1. Two routes. For developers: `pipx install` or `uv tool install` from the repo, using the console script. For everyone else: a Windows zip made from a PyInstaller one-folder build. Unzip it, double-click, and the browser opens. No installer and no admin rights. `run.bat` goes away.
2. Ollama and the models are not bundled. First-run setup from Stage 2 handles them, and the README says so.
3. One source for the version number, a CHANGELOG, and a release workflow that runs on a version tag such as `v0.2.0`, builds the wheel and the zip on a Windows runner, and attaches both to a GitHub release. Keep the actions pinned to commit SHAs and the token read-only except in the one job that publishes. A pull-request job builds the same zip without publishing it.
4. A packaged self-test: the bundle starts with a fake model client, loads a generated PDF, answers one question and exits 0. CI runs it on Windows, so a module missing from the bundle fails the build. Add Windows to the test matrix too.
5. Upgrade safety: back up the database before a migration, and keep a small data folder as Stage 1 wrote it in `tests/`, with a test that opens it and finds its documents.
6. Clear messages, each with a test: Ollama stops mid-question, a chosen model has been removed, the data folder is read-only.
7. Documents: a README rewritten for an application (install, first run, choosing models, adding documents, reading citations and notices, limits) that keeps the eval tables as a dated snapshot and the plain account of misses, and a `SECURITY.md` (untrusted PDFs, the local server, what is stored).

### Done when

- If this machine runs Windows, the bundle builds here and the packaged self-test exits 0.
- CI builds the zip and runs the self-test on a Windows runner.
- `docs/MANUAL-CHECKS.md` holds the clean-machine walk-through: unzip, first run, pick models, add a PDF, ask, close, reopen, replace with a newer build, library still there.

## Spec: Stage 7, clean up

Branch: `stage-7-cleanup`. Run it after the last build stage, also when Stage 4 or 5 was skipped. Do not run it if the run stopped under the stop rules.

### Goal

The repository reads as a finished application. Nothing in it describes a project in progress, and nothing in it is left over from the prototype or from this run.

### Build

1. Delete `docs/ROADMAP.md`, and remove the "Roadmap" section from `CLAUDE.md`.
2. Remove what the run made dead: code, tests, fixtures, settings, dependencies, extras and CI steps that nothing uses any more, and any leftover of Streamlit or `run.bat`. `Cache` and `build_index` stay for as long as the evals use them.
3. Make every document true: the README, `CLAUDE.md`, the CHANGELOG, `SECURITY.md` and `docs/MANUAL-CHECKS.md`. "What this is" in `CLAUDE.md` no longer says prototype. No file mentions phases, stages, the roadmap or the plan. `docs/screenshot.png` shows the new app, or retaking it is under "Needs Tyler".
4. Tidy `pyproject.toml` and `.gitignore`, and move any script worth keeping, such as the Stage 3 benchmark, into `scripts/`.
5. Remove the isolated copies and the agent branches this run created on this machine. Leave the seven stage branches, which the pull requests need.
6. As the last commit, delete `docs/PLAN.md` and `docs/STATUS.md`, after the final report is in the pull request's description.

### Never delete

The evals with their questions, runs and reports, `docs.json`, `scripts/fetch_docs.py`, `LICENSE`, and anything under `data/`.

### Done when

- The gates pass on the cleaned branch.
- A search of the repository for "ROADMAP", "PLAN.md", "STATUS.md", "Phase" and "Stage" finds nothing that refers to this build.
- A fresh subagent that has seen none of the run reads the repository as a newcomer and reports anything stale, unused or unexplained. Fix what it finds.

## Tyler's answers

Asked on 2026-12-18, before the first commit. "All defaults, except we want a larger upload size limit. 500 MB."

1. Data folder: `%LOCALAPPDATA%\manual-assistant` on Windows, `~/.local/share/manual-assistant` on Linux, `~/Library/Application Support/manual-assistant` on macOS.
2. Server port: 8765, or the next free port if it is taken.
3. Upload size limit: **500 MB** per PDF (Tyler's answer; the proposed default was 200 MB).
4. History is kept until cleared. The History page has one "Clear history" button. Removing documents, including "remove all", never deletes history.
5. An answer asked on the command line goes into the same history as one asked in the app.
6. Python: CI tests on Ubuntu with 3.12 and 3.14; Stage 6 adds Windows with 3.14, and the release zip is built on a Windows runner with 3.14. The local bundle uses this machine's Python 3.15. The package still requires Python 3.12 or newer.
