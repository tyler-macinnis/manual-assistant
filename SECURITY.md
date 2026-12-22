# Security

## Reporting a vulnerability

Report it privately through GitHub's private vulnerability reporting: the **Security** tab of
this repository, then **Report a vulnerability**. Please do not open a public issue for it.

Supported: the latest release. Fixes go into a new release, not into older ones.

## Untrusted PDFs

Every PDF is treated as hostile input. It is parsed by:

- **pypdf**, for the text, in the app's own process.
- **pdfplumber and pdfminer.six**, for tables. pdfplumber is pinned below 0.12 and
  pdfminer.six has a floor of 20251107. They usually run in spawned worker processes so reading
  is faster; PDFs of 16 pages or fewer, and pages whose worker failed, are parsed in the app's
  own process. The workers run as you, with your rights, and are **not a sandbox**.
- **pdfium**, through pypdfium2, for scanned PDFs only, and only when an OCR model is chosen. It
  draws each page as an image for the model. pdfium is native code, so a flaw in it is more
  serious than one in the Python parsers. Each page is drawn in a process of its own, so a crash
  there costs that page and not the app, but that process runs as you, with your rights, and is
  **not a sandbox**. The image is capped at 4,000 pixels on its longest side, whatever size the
  page claims; pictures inside the PDF are still decoded at their own size.
- **PDF.js** (6.5.438, vendored and served by the app), in the browser, to show a cited page:
  - Its worker, which parses the PDF, is served with `default-src 'none'`, so it can fetch
    nothing. Every file under `/static/` gets that policy.
  - The viewer page has its own policy: `default-src 'none'`, scripts and styles only from the
    app, `connect-src` only `/pdf`, `form-action 'none'`, and
    `sandbox allow-scripts allow-same-origin`, which drops forms and popups. It carries no
    CSRF token and loads no htmx, so it cannot call a route that changes anything.
  - No PDF scripting: the annotation layer is never built and XFA is off. No eval: the
    vendored build has no eval path, and the policy refuses one. No wasm is loaded.
  - Upgrading PDF.js means checking the npm archive's integrity and the files' SHA-256 in
    `vendor.json`, the eval and scripting greps in `tests/test_web_core.py`, the text-span count
    guard in `viewer.js`, and the browser test.

The text a model reads from a scan is as untrusted as the text of a PDF, and takes the same
paths. Text from a PDF, from the model and from llama.cpp is escaped on every surface: Jinja autoescape
on the pages, inside `hx-disable` containers so htmx ignores any attribute in it; control
characters dropped on the command line. `tests/test_web_hostile.py` feeds the pages hostile
text.

**Prompt injection.** A document can contain instructions aimed at the model, and they may
steer an answer. What they cannot do is put uncited text on the screen: an answer is shown
only when every chunk it cites was actually retrieved, and the cited lines are shown with it.
A valid citation is still not a correct reading, so check the cited page.

## The local server

- It listens on **127.0.0.1 only**. There is no option to listen wider.
- Any web page you visit can still send requests to it, so every request is checked before it
  reaches a route: the Host must be `127.0.0.1` or `localhost` (against DNS rebinding), only
  GET, HEAD and POST are allowed, a POST's Origin must be the app, and every POST carries the
  process's CSRF token. WebSocket connections are refused.
- Every response carries a Content-Security-Policy (`default-src 'self'`, `base-uri 'none'`,
  `form-action 'self'`, `frame-ancestors 'none'`; stricter on the viewer and static files),
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`,
  `Cross-Origin-Resource-Policy: same-origin`, and `Cache-Control: no-store` on pages. There
  are no CORS headers, so another site cannot read a response.
- Size limits: 500 MB per upload, 64 KB for any other POST.
- **Outbound requests:** to the llama.cpp address in Settings and, for updates, to GitHub;
  nothing else. `tests/test_web_outbound.py` checks this.
  - The llama.cpp client ignores proxy settings, the system's included, and refuses redirects.
    It sends no API key, so it cannot use a `llama-server` started with `--api-key`.
  - The update check is one GET of
    `https://api.github.com/repos/tyler-macinnis/manual-assistant/releases/latest` when the app
    starts, or when you press **Check for a new version now** in Settings. It carries the
    app's version and nothing about the library. Settings turns the check at start off.
  - **Update now** downloads the installer from this repository's release on `github.com`,
    which redirects to GitHub's file host. See "Updates" below.
  - These two requests use the system's proxy settings and follow redirects only to `https`.
- **A remote llama.cpp address receives your document text**: the retrieved passages go to it
  with every question, the documents' text when they are embedded, and an image of every page
  of a scan when an OCR model is chosen. The default is
  `http://127.0.0.1:8080`, this computer.
- **`llama-server` is a separate program with its own exposure.** By default it listens on
  127.0.0.1 only, with no API key, and answers any program on this computer. Do not start it
  with `--host 0.0.0.0` on a network you do not trust.
- **Other programs running as you can reach the pages.** The port is local, not private to
  you as a user; anything on this computer that can connect to 127.0.0.1 can read the library
  through it while the app runs.
- **Filtering proxies can rewrite the policy.** Some local filters, AdGuard for one, rewrite
  the Content-Security-Policy and inject scripts into every page. Exclude 127.0.0.1 from such
  filtering to get the policy as the app sends it.

## What is stored, and where

Everything is in the data folder: `%LOCALAPPDATA%\manual-assistant` on Windows,
`~/Library/Application Support/manual-assistant` on macOS, `~/.local/share/manual-assistant`
on Linux, or the folder `MANUAL_ASSISTANT_DATA` or `--data` names.

- `library.sqlite`: the documents' text in chunks, the text read from each page of a scan, their
  vectors, the settings (models, llama.cpp
  address, page limit, the update check) and **every question and answer**,
  with the passages cited, until you clear History.
- `pdfs/`: each PDF as added, named by its SHA-256.
- `uploads/`: files being received from the browser; each is removed once read, and leftovers
  older than an hour are removed at the next start.
- `backups/`: copies of `library.sqlite` from before the last 3 format upgrades. Each holds
  whatever the library held then, removed documents and cleared history included.
- `update.log`: what the last update's installer did. The installer itself is downloaded to
  a new folder of its own in your temp folder (`manual-assistant-update-...`), removed by a
  later start.

Nothing is encrypted; anyone who can read the folder can read your documents and questions.
Removing a document deletes its PDF, chunks, vectors and OCR text, but History keeps the answers that
quote it. Uninstalling the app leaves the folder; delete it to remove the library.

## The Windows installer and exe

Neither is code-signed. Each release lists the SHA-256 of its files in `SHA256SUMS.txt`;
compare it with `Get-FileHash` before running one. The release is built and published by
GitHub Actions from the tagged commit: the build job runs the tests, builds the exe, runs its
self-test and builds the installer with a read-only token, and only the separate publish job,
which checks out and runs no repository code, may write to the release.

The installer runs as you, without admin rights. It puts the exe in
`%LOCALAPPDATA%\Programs\Manual assistant`, adds a Start menu shortcut and an uninstall entry
for your user, and does not touch the data folder.

## Updates

An installed copy replaces itself only when you press **Update now**.

- GitHub's answer to the update check is untrusted. The app reads three things from it: a
  version made of digits, and the size and SHA-256 that GitHub lists for the installer. It
  builds the download address itself, inside this repository's releases.
- The installer is downloaded over HTTPS and run only if its size and SHA-256 are the listed
  ones; otherwise it is deleted and the page says so.
- That check catches a damaged or swapped download. It does **not** tell you who built the
  release: the installer is not signed, so whoever can publish a release in this repository
  can ship code to every copy whose user presses **Update now**. A manual download has the
  same limit.
- The installer then runs without questions, as you, and starts the new version. What it did
  is in `update.log` in the data folder. If it fails, the old version stays installed.
