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

When done, delete the throwaway folder:

```powershell
Remove-Item -Recurse $env:TEMP\ma-check
```
