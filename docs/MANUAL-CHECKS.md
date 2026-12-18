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

## A citation in Firefox

The app was checked in Edge (Chromium). Firefox was not installed on the build machine.

1. Open the app in Firefox at the address `serve` printed.
2. Add a PDF in **Library**, ask a question it answers, and click the citation.
3. Pass: a new tab opens Firefox's own PDF viewer at the cited page.
4. Open the developer tools console (F12) on the Ask page: no "Content-Security-Policy"
   errors.

When done, delete the throwaway folder:

```powershell
Remove-Item -Recurse $env:TEMP\ma-check
```
