"""Download the pinned ST documents into data/docs/ and verify them.

The PDFs are ST's copyrighted documents, so they are fetched, never committed.
Each file must match the SHA-256 and revision pinned in docs.json; a different
file is reported and not used.

Exit codes: 0 all verified, 2 a document differs from its pin, 3 st.com could
not be reached (CI treats that as "skipped", not as a failure).
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import urllib.request
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
PINS = ROOT / "docs.json"
DEST = ROOT / "data" / "docs"
OK, CHANGED, UNREACHABLE = 0, 2, 3


def revision(data: bytes) -> str:
    """The revision ST records in the PDF's metadata, or "unknown"."""
    try:
        return str((PdfReader(io.BytesIO(data)).metadata or {}).get("/Revision", "unknown"))
    except Exception:  # noqa: BLE001
        return "unknown"


def problem(data: bytes, pin: dict) -> str | None:
    """Why this file must not be used as the pinned document, or None if it matches."""
    if hashlib.sha256(data).hexdigest() == pin["sha256"]:
        return None
    found = revision(data)
    if found != pin["revision"]:
        return (
            f"{pin['name']}: ST has published revision {found} (pinned: revision "
            f"{pin['revision']}). Not using it. Review the new revision, then update "
            "docs.json and re-check the eval page numbers."
        )
    return (
        f"{pin['name']}: the file's SHA-256 differs from the pin although it still "
        f"says revision {found}. Not using it."
    )


def download(url: str) -> bytes | None:
    """The PDF's bytes, or None if st.com did not serve a PDF."""
    # st.com refuses urllib's default User-Agent.
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            data = response.read()
    except OSError as exc:
        print(f"  could not download: {exc}")
        return None
    if not data.startswith(b"%PDF"):
        print("  st.com answered, but not with a PDF (probably a bot check)")
        return None
    return data


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    status = OK
    for pin in json.loads(PINS.read_text(encoding="utf-8")):
        path = DEST / f"{pin['name']}.pdf"
        print(f"{pin['name']} ({pin['title']})")
        if path.exists():
            issue = problem(path.read_bytes(), pin)
            if issue is None:
                print(f"  already here, verified (revision {pin['revision']})")
                continue
            print("  the local copy does not match the pin; downloading again")
        data = download(pin["url"])
        if data is None:
            status = status or UNREACHABLE
            continue
        issue = problem(data, pin)
        if issue:
            print("  " + issue)
            status = CHANGED
            continue
        path.write_bytes(data)
        print(f"  downloaded and verified (revision {pin['revision']}, {len(data):,} bytes)")
    return status


if __name__ == "__main__":
    sys.exit(main())
