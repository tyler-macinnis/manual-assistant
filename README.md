# Manual assistant

[![CI](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/tyler-macinnis/manual-assistant/actions/workflows/ci.yml)

Ask questions of your technical PDFs (datasheets, errata sheets, manuals). The app answers
**only from those documents**, cites the document and page, and says "I couldn't find that in
these documents" when they don't cover the question. It runs on your computer, in your
browser, with models served by [llama.cpp](https://github.com/ggml-org/llama.cpp); your
documents never leave the machine unless you point it at a llama.cpp server on another one.

![The app answering a question from the errata sheet, with its citation](docs/screenshot.png)

## Install

**Windows:** open the
[latest release](https://github.com/tyler-macinnis/manual-assistant/releases/latest), download
`manual-assistant-Setup-<version>.exe` under **Assets** and run it. It installs the app for
your user, with no admin rights, and adds **Manual assistant** to the Start menu. The app
opens in your browser.

The installer is not code-signed, so Windows warns about it: on "Windows protected your PC",
click **More info**, then **Run anyway**. If Smart App Control blocks it, use the install below.

A console window stays open while the app runs; close it to stop the app.

To run the app without installing it, download `manual-assistant-<version>.exe` instead and
double-click it. That copy does not update itself.

**macOS, Linux, or Windows with Python 3.12 or newer:**

```powershell
pipx install git+https://github.com/tyler-macinnis/manual-assistant
manual-assistant serve
```

This installs the current `main` branch. `uv tool install` works the same way.

## Set up the models

The app gets a chat model and an embedding model from one llama.cpp server, `llama-server`.

1. Install llama.cpp: `winget install llama.cpp` on Windows, `brew install llama.cpp` on macOS
   or Linux
   ([other ways](https://github.com/ggml-org/llama.cpp/blob/master/docs/install.md)).
2. Download the two models into one folder, for example `C:\models`:
   [Qwen2.5-7B-Instruct-Q4_K_M.gguf](https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/Qwen2.5-7B-Instruct-Q4_K_M.gguf)
   (4.7 GB, the chat model) and
   [Qwen3-Embedding-0.6B-Q8_0.gguf](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/resolve/main/Qwen3-Embedding-0.6B-Q8_0.gguf)
   (0.6 GB).
3. Save this beside them as `models.ini`, with your folder in the two paths:

   ```ini
   version = 1

   [qwen2.5-7b]
   model = C:\models\Qwen2.5-7B-Instruct-Q4_K_M.gguf
   ctx-size = 8192

   [qwen3-embedding-0.6b]
   model = C:\models\Qwen3-Embedding-0.6B-Q8_0.gguf
   embeddings = true
   ctx-size = 4096
   ```

4. Start the server, and leave it running while you use the app:

   ```powershell
   llama-server --port 8080 --models-preset C:\models\models.ini
   ```

The app looks for llama.cpp at `http://127.0.0.1:8080` and picks these two models by the
names in the square brackets. Any other GGUF models work: give each a section, choose them on
the **Settings** page, and **Test** checks each one. Until a chat model is set up, a question
returns the matching passages instead of an answer.

Three things are set in `models.ini`, because the app cannot set them:

- **The name.** A model's name is its section's name, and it cannot contain a colon.
- **The context size.** The chat model needs `ctx-size = 8192` or more. A passage longer than
  the embedding model's `ctx-size` is refused, and search is then by keyword only, with a note
  that says so. The longest passages of a 206-page datasheet were about 1,100 tokens.
- **Thinking.** A model that thinks before it answers takes longer to say the same thing.
  `reasoning-budget = 0` in its section turns that off.

**Scanned PDFs (optional).** A scan has no text to search, so a third model has to read its
pages. It needs a GGUF model that accepts images, with its image encoder (the `mmproj` file)
beside it:

```ini
[qwen4-35b-a3b]
model = C:\models\Qwen4-35B-A3B-UD-Q4_K_M.gguf
mmproj = C:\models\mmproj-BF16.gguf
ctx-size = 16384
```

Then choose it as the **OCR model** in **Settings**. This one read test pages of a datasheet
well, at one to two minutes per page on a laptop with 8 GB of video memory; its file is 35 GB.
Small models can invent table rows that are not on the page, so compare a few pages before you
trust another one.

**Coming from Ollama?** Version 0.5.0 no longer talks to Ollama. Set up llama.cpp as above,
then choose the two models on **Settings**: they have new names. Your documents stay, and are
embedded again, once, under the new embedding model's name.

## Use it

1. **Library:** drop PDFs on the upload area. Each one is read and indexed in the background;
   it can be asked about once it shows as ready. A scanned PDF needs
   an OCR model (see above) and is read page by page, which can take hours for a long one.
2. **Ask:** type a question and press Enter.
3. **Check the answer:** click a citation to see the cited page with the lines it relied on
   highlighted, or **Open in the browser's viewer** for the whole PDF. A notice appears when
   the answer cites an absolute maximum rating, a caution, or a page read from a scan.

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

- **Update:** when a newer version is out, a notice appears at the top of every page. In the
  installed app, press **Update now**: it downloads the new installer from GitHub, checks it,
  installs it and starts the app again. With the single exe, download the new one; with pipx,
  `pipx reinstall manual-assistant`. Your library stays. Before an update changes the
  library's format, a copy is saved in `backups` in that folder.
- **The update check** asks GitHub for the latest release each time the app starts. It sends
  nothing about your documents or questions. Turn it off in **Settings**.
- **Uninstall:** in Windows Settings, **Apps**, **Installed apps**, **Manual assistant**,
  **Uninstall** (or delete the single exe, or `pipx uninstall manual-assistant`). Delete the
  data folder too to remove your library.

## Command line

The same commands work with the exe from a terminal (`.\manual-assistant-<version>.exe ask ...`;
the installed one is `%LOCALAPPDATA%\Programs\Manual assistant\manual-assistant.exe`):

```powershell
manual-assistant add manual.pdf
manual-assistant ask "What is the maximum supply voltage?"
manual-assistant list
manual-assistant --help
```

## Limitations

- A scanned PDF is read by a model, which can misread a value: check it against the page. The
  cited lines cannot be highlighted on a scan.
- In a PDF that mixes scanned pages with text pages, the scanned ones are not read.
- Ruled tables with a "Table N." caption are read row by row; other tables and diagrams are
  read as loose text, so that is where wrong answers are most likely.
- Revision-history and contents pages are not indexed.
- The library is held in memory and is sized for a few thousand pages.
- The Windows installer and exe are not code-signed.

How the app works, how its models were evaluated, and how to build it:
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). Security: [SECURITY.md](SECURITY.md). Changes:
[CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE). The bundled htmx (0BSD), PDF.js (Apache-2.0) and the Python libraries in the
exe keep their own licences, which ship with them.
