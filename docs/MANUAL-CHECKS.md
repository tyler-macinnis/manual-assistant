# Manual checks

Checks that need a person at the machine. The first runs on a clean Windows account; the
others use a throwaway data folder, so your own library is never touched.

## The Windows zip on a clean machine

Use a Windows PC that has never had the app, Python or Ollama, or a second, new Windows user
account if there is no spare PC. This check uses the real data folder of that account,
`%LOCALAPPDATA%\manual-assistant`, so do not run it on your own account.

1. Download the zip: the `windows-zip` artifact of any CI run (Actions, the run,
   Artifacts), or `manual-assistant-0.2.0-windows.zip` from Releases once v0.2.0 exists.
   Right-click it, **Extract All**. Pass: one folder holding `manual-assistant.exe`,
   `_internal` and `LICENSE.txt`.
2. Double-click `manual-assistant.exe`. At SmartScreen click **More info**, then **Run
   anyway**. Pass: a console window shows `Manual assistant 0.2.0: http://127.0.0.1:8765`, the
   data folder, and how to stop the app, and the browser opens the app. Fail: the window
   closes at once, or shows a traceback.
3. With Ollama not installed, the app shows "Ollama is not answering" and a **Check again**
   button. Install Ollama, run `ollama pull qwen2.5:7b` and `ollama pull qwen3-embedding:0.6b`,
   then click **Check again**. Pass: the panel disappears, and Settings shows both models
   already chosen.
4. On **Settings**, check both models are chosen and click **Test** for each.
   Pass: each shows a time.
   On **Library**, add a PDF and wait for it to be ready. On **Ask**, ask a question it
   answers, then click the citation. Pass: a cited answer, and the viewer opens the cited page
   with the lines highlighted.
5. Close the console window. Pass: the browser tab stops answering. Double-click the exe
   again. Pass: the document is in **Library** and the answer is in **History**.
6. Replace the app: extract a newer build (a later CI artifact) into a new folder, close the
   old app, delete the old folder, and start the new one. Pass: the library and history are
   still there, and the console still shows the version (a build of the same version is fine).
7. Close the app and delete its folder. Pass: `%LOCALAPPDATA%\manual-assistant` is still there,
   with `library.sqlite` and `pdfs`. Delete it to finish.
8. Once the v0.2.0 tag exists, on a machine with Python 3.12 or newer:
   `pipx install git+https://github.com/tyler-macinnis/manual-assistant@v0.2.0` (and, with uv,
   `uv tool install` with the same address), then `manual-assistant selftest` and
   `manual-assistant --version`. Pass: "Self-test passed" and `manual-assistant 0.2.0`.

## With a throwaway data folder

The checks below start the app on a throwaway folder from the repository root:

```powershell
manual-assistant --data $env:TEMP\ma-check serve
```

### Drag and drop onto the Library page

1. Open **Library**.
2. Drag a PDF from File Explorer and drop it anywhere inside the dashed box, near a corner
   rather than on the file button.
3. Pass: the PDF appears under "Indexing" and then in the documents table. Fail: the browser
   tab shows the PDF itself instead of the app.

### A citation in the source viewer (Edge)

Needs a document in the library and a chat model chosen in **Settings**.

1. Ask a question the document answers, then click its citation.
2. Pass: the viewer shows the cited page, the page number is right, and the highlight sits on
   the cited lines. Fail: another page, or the highlight is on other text.
3. Click **Open in the browser's viewer**. Pass: the whole PDF opens in Edge's own viewer.

If the page stays blank, AdGuard may be rewriting the page's security policy. Exclude
127.0.0.1 from filtering in AdGuard and reload.

### A long document: RM0090

Needs Ollama running with an embedding model chosen in **Settings**, and a second, short PDF
such as ES0182 already in the library. RM0090 is the STM32F4 reference manual, over 1,700
pages.

1. Open **Library** and add RM0090.
2. Watch the progress go past page 300 (0.1.0 stopped there). Pass: it keeps counting
   pages, and the finished document lists all its pages. Fail: it stops at 300.
3. While it embeds, open **Ask** and ask about the short document. Pass: you get an answer
   from it. Fail: Ask hangs until RM0090 finishes.
4. Close the app (Ctrl+C) in the middle of embedding, then start it again with the same
   `--data` folder. Pass: RM0090 resumes embedding from where it stopped rather than
   from zero, and reaches ready. Fail: it starts over or stays stuck.

When done, delete the throwaway folder:

```powershell
Remove-Item -Recurse $env:TEMP\ma-check
```
