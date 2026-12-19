# Changelog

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
