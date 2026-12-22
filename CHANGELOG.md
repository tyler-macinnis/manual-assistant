# Changelog

## 0.6.0 - 2026-12-21

- **Scanned PDFs can be read**, by a model on your llama.cpp server that accepts images. Choose
  one as the **OCR model** in **Settings**, or with `manual-assistant settings --ocr-model
  NAME`. None is chosen for you, and without one a scan is refused as before; the message now
  says how to turn OCR on. Add again any scan that was refused earlier.
- A scan is read page by page in the background, after every other document, which can take a
  minute or more per page. Each page is saved as it is read, so a restart, a new upload or a
  stopped server loses at most the page in progress.
- An answer that cites a scan says that a model read the text, so that you check the value
  against the page. The Library page marks such documents, and the source viewer says that it
  cannot highlight them.
- A page the model could not read in full is not indexed; the document names it in a warning.
- A library opened by this version can no longer be opened by 0.5.1.

## 0.5.1 - 2026-12-20

- Fixed: when two copies of the app (or the app and `manual-assistant add`) indexed the same
  document at once, some of its embedding vectors could be stored against the wrong passages,
  and search by meaning then found the wrong text. Vectors stored that way are deleted when
  this version first opens the library and are built again; until then that document is
  searched by keyword.
- **History** reads only the 200 answers it shows, so it stays fast however long it gets.
- Settings and Ask ask llama.cpp for its model list once per page instead of once per model.
- A library opened by this version can no longer be opened by 0.5.0.

## 0.5.0 - 2026-12-19

- The app gets its models from [llama.cpp](https://github.com/ggml-org/llama.cpp)'s
  `llama-server`, at `http://127.0.0.1:8080`, and **no longer talks to Ollama**. The README's
  "Set up the models" has the steps: one server, a chat model and an embedding model.
- After updating, a library that used Ollama opens with a notice: llama.cpp is not answering,
  or the chosen models are not offered. Set up llama.cpp, then choose the two models on
  **Settings**, where they have new names. Documents and history stay. Documents are embedded again, once, under the new
  embedding model's name; until then search is by keyword.
- The **Context size** setting and `--context-tokens` are gone: llama.cpp takes its context
  size when it starts (`ctx-size` in `models.ini`, 8192 or more for the chat model). The app
  can no longer turn a model's thinking off either; `reasoning-budget = 0` there does it.
- The Ollama address is not carried over. The address setting is now the llama.cpp address,
  and `--ollama-url` is `--server-url`.
- The app pre-selects models named `qwen2.5-7b` and `qwen3-embedding-0.6b`, the names the
  README gives them: a llama.cpp model name cannot contain a colon.
- Each picker on **Settings** offers only the models that fit it, read from how llama.cpp
  starts each one: a model started with `embeddings = true` is an embedding model.

## 0.4.0 - 2026-12-18

- Windows: an installer, `manual-assistant-Setup-0.4.0.exe`. It installs the app for your
  user without admin rights, adds it to the Start menu and to Windows' list of installed
  apps, and uninstalls from there. Your library is not touched by either. The single
  `manual-assistant-0.4.0.exe` is still published, to run without installing.
- The app looks for a newer release on GitHub when it starts, and every page says so when
  there is one. An installed copy has an **Update now** button: it downloads the new
  installer, checks it against the SHA-256 GitHub lists for it, installs it and starts the app
  again. The single exe and a pipx install are told where to get the new version.
- This check is the app's first request to anything but Ollama. It sends nothing about your
  documents or questions, and **Settings** turns it off (so does
  `manual-assistant settings --update-check off`). Settings also shows the version and has
  **Check for a new version now**.
- Ctrl+C in a double-clicked window closes it without asking for Enter.

## 0.3.2 - 2026-12-18

- The app's console window opens with a short block in place of one long line: the version,
  then the address, the library folder and how to stop it, one per line. It prints "Stopped."
  when it stops.
- On Windows the console window is titled "Manual assistant" while the app runs.

## 0.3.1 - 2026-12-18

- Ctrl+C stops the app with one line, "Manual assistant stopped.", where it used to print a
  Python traceback. When a document is being indexed it first says that it is waiting for it,
  for up to 10 seconds, and that indexing continues at the next start.
- Ctrl+C during a command such as `add` prints "Stopped." and no traceback, and the processes
  that read tables no longer print one each.

## 0.3.0 - 2026-12-18

- Windows: the app is one file, `manual-assistant-0.3.0.exe`, in place of the zip. Download it
  and double-click it; there is nothing to extract. It starts a few seconds slower than the
  zip did, while it unpacks itself.
- The app has its own icon, on the exe and in the browser tab.

## 0.2.0 - 2026-12-18

- You choose the chat and embedding models from those your Ollama has; the app only
  pre-selects qwen2.5:7b and qwen3-embedding:0.6b when they are installed. Without a chat
  model, or with Ollama stopped, a question returns the matching passages.
- A per-user library holds the PDFs, settings and question history, shared by the app and the
  command line (`add`, `list`, `remove`, `search`, `ask`, `models`, `settings`).
- A local web app (`manual-assistant serve`) replaces the Streamlit page: Ask, Library,
  History and Settings, with a first-run panel for Ollama and its models.
- Documents of any length are read (0.1.0 stopped at 300 pages).
  Indexing runs in the background and resumes after a restart; a document joins search when it is read and embedded.
- Ruled tables with a "Table N." caption are read row by row, with the caption and header kept
  on every piece of a long table.
- A citation opens the source viewer: the cited page with the cited lines highlighted.
- A Windows zip (unzip, double-click), a pipx or uv install, `manual-assistant selftest` and
  `--version`. The library is backed up before an upgrade changes its format, and the messages
  for Ollama stopping, a removed model and a read-only data folder say what to do.

## 0.1.0 - 2026-12-11

- The prototype: a Streamlit page and a command line that answer from technical PDFs with
  cited pages, and the evals on two ST documents that picked the models.
