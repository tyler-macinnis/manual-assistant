# Manual checks

Checks that need a person at the machine. Each uses a throwaway data folder, so your own
library is never touched.

Start the app on a throwaway folder from the repository root:

```powershell
manual-assistant --data $env:TEMP\ma-check serve
```

## Drag and drop onto the Library page

1. Open **Library**.
2. Drag a PDF from File Explorer and drop it anywhere inside the dashed box, near a corner
   rather than on the file button.
3. Pass: the PDF appears under "Indexing" and then in the documents table. Fail: the browser
   tab shows the PDF itself instead of the app.

## A citation in the source viewer (Edge)

Needs a document in the library and a chat model chosen in **Settings**.

1. Ask a question the document answers, then click its citation.
2. Pass: the viewer shows the cited page, the page number is right, and the highlight sits on
   the cited lines. Fail: another page, or the highlight is on other text.
3. Click **Open in the browser's viewer**. Pass: the whole PDF opens in Edge's own viewer.

If the page stays blank, AdGuard may be rewriting the page's security policy. Exclude
127.0.0.1 from filtering in AdGuard and reload.

## A long document: RM0090

Needs Ollama running with an embedding model chosen in **Settings**, and a second, short PDF
such as ES0182 already in the library. RM0090 is the STM32F4 reference manual, over 1,700
pages.

1. Open **Library** and add RM0090.
2. Watch the progress go past page 300. Pass: it keeps counting pages, and the finished
   document lists all its pages. Fail: it stops at 300.
3. While it embeds, open **Ask** and ask about the short document. Pass: you get an answer
   from it. Fail: Ask hangs until RM0090 finishes.
4. Close the app (Ctrl+C) in the middle of embedding, then start it again with the same
   `--data` folder. Pass: RM0090 resumes embedding from where it stopped rather than
   from zero, and reaches ready. Fail: it starts over or stays stuck.

When done, delete the throwaway folder:

```powershell
Remove-Item -Recurse $env:TEMP\ma-check
```
