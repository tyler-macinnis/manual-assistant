# Manual assistant

[![CI](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml)

Ask questions of your technical PDFs (datasheets, errata sheets, manuals). The app answers
**only from those documents**, cites the document and page, and says "I couldn't find that in
these documents" when they don't cover the question. It runs on your computer, in your
browser, with models from [Ollama](https://ollama.com); your documents never leave the machine
unless you point it at an Ollama on another one.

![The app answering a question from the errata sheet, with its citation](docs/screenshot.png)

## Install

**Windows:** open the
[latest release](https://github.com/tyler-macinnis/manual-assistant/releases/latest), download
the `manual-assistant-<version>-windows.zip` under **Assets**, right-click it, **Extract All**,
and double-click `manual-assistant.exe` in the folder it makes. The app opens in your browser.
There is no installer and no admin rights are needed.

The zip is not code-signed, so Windows warns about it: on "Windows protected your PC", click
**More info**, then **Run anyway**. If Smart App Control blocks it, use the install below.

A console window stays open while the app runs; close it to stop the app.

**macOS, Linux, or Windows with Python 3.12 or newer:**

```powershell
pipx install git+https://github.com/tyler-macinnis/manual-assistant
manual-assistant serve
```

This installs the current `main` branch. `uv tool install` works the same way.

## Set up the models

Install [Ollama](https://ollama.com/download), then pull a chat model and an embedding model:

```powershell
ollama pull qwen2.5:7b
ollama pull qwen3-embedding:0.6b
```

The app picks these two when they are installed. To use other models, choose them on the
**Settings** page; **Test** checks each one. Until a chat model is set up, a question returns
the matching passages instead of an answer.

## Use it

1. **Library:** drop PDFs on the upload area. Each one is read and indexed in the background;
   it can be asked about once it shows as ready. Scanned PDFs without a text layer are refused.
2. **Ask:** type a question and press Enter.
3. **Check the answer:** click a citation to see the cited page with the lines it relied on
   highlighted, or **Open in the browser's viewer** for the whole PDF. A notice appears when
   the answer cites an absolute maximum rating or a caution.

**History** keeps every question and answer until you clear it.

An answer whose citations do not hold is never shown. Still, a valid citation is not proof
the model read the page right: check anything safety-related against the cited page.

## Your data

Your documents, settings and history are kept in one folder:

| System | Folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\manual-assistant` |
| macOS | `~/Library/Application Support/manual-assistant` |
| Linux | `~/.local/share/manual-assistant` |

- **Upgrade:** close the app, extract the new zip to a new folder, and start it from there
  (with pipx: `pipx reinstall manual-assistant`). Your library stays. Before an upgrade changes
  the library's format, a copy is saved in `backups` in that folder.
- **Uninstall:** delete the app folder (or `pipx uninstall manual-assistant`). Delete the data
  folder too to remove your library.

## Command line

The same commands work with the zip's `manual-assistant.exe` from a terminal:

```powershell
manual-assistant add manual.pdf
manual-assistant ask "What is the maximum supply voltage?"
manual-assistant list
manual-assistant --help
```

## Limitations

- Scanned PDFs are not read: there is no OCR.
- Ruled tables with a "Table N." caption are read row by row; other tables and diagrams are
  read as loose text, so that is where wrong answers are most likely.
- Revision-history and contents pages are not indexed.
- The library is held in memory and is sized for a few thousand pages.
- The Windows zip is not code-signed.

How the app works, how its models were evaluated, and how to build it:
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). Security: [SECURITY.md](SECURITY.md). Changes:
[CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE). The bundled htmx (0BSD), PDF.js (Apache-2.0) and the Python libraries in the
zip keep their own licences, which ship with them.
