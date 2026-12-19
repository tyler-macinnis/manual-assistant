# A data folder in library format 1

`library.sqlite` and `pdfs/` were written on 2026-12-18 by the library at commit 8f312ec
(format 1), not built by hand. `tests/test_upgrade.py` copies this folder and opens the copy
with the current library, so an upgrade from format 1 stays tested.
Never regenerate or edit these files: they are the old format the test needs.

What is in it: `PRAGMA user_version` 1, one document `tiny` (2 pages: "The HSI oscillator runs
at 16 MHz." and "The LSE crystal runs at 32.768 kHz."), its chunks in `docs`, its vectors in
Cache's `vectors` table (model `fake-embed`), the settings `chat_model=fake-chat` and
`embed_model=fake-embed`, and one history row citing `tiny:0`. No `-wal`, `-shm` or
`-journal` file. `.gitattributes` marks `*.sqlite` and `*.pdf` binary, because a line-ending
conversion would change the bytes and so the PDF's SHA-256.

## Commands (PowerShell, from the main checkout, with its `.venv`)

Save the script below as `make_format1_folder.py` in the checkout root, then:

```powershell
git worktree add $env:TEMP\ma-format1 8f312ec
$env:MANUAL_ASSISTANT_DATA = "$env:TEMP\ma-format1-unused"   # never the real data folder
.venv\Scripts\python.exe make_format1_folder.py $env:TEMP\ma-format1 $env:TEMP\ma-format1-out
# copy library.sqlite and pdfs\*.pdf from ma-format1-out into tests\format1_folder\
git worktree remove $env:TEMP\ma-format1
```

## make_format1_folder.py

```python
"""Write a data folder with the library at commit 8f312ec (format 1), for tests/format1_folder.

Usage: python make_format1_folder.py WORKTREE OUT_FOLDER
"""

import json
import sys
from pathlib import Path

worktree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(worktree))

import manual_assistant  # noqa: E402
from manual_assistant.library import Library  # noqa: E402
from tests.fakes import FakeClient  # noqa: E402
from tests.pdfgen import make_pdf  # noqa: E402

assert Path(manual_assistant.__file__).resolve().is_relative_to(worktree), manual_assistant.__file__
assert not out.exists(), f"{out} exists; pick a new folder"

pdf = make_pdf([["The HSI oscillator runs at 16 MHz."], ["The LSE crystal runs at 32.768 kHz."]])
reply = json.dumps({"answer": "The HSI oscillator runs at 16 MHz.", "chunk_ids": ["tiny:0"]})
lib = Library(out, FakeClient([reply]))
lib.set_settings(chat_model="fake-chat", embed_model="fake-embed")
print(lib.add(pdf, "tiny.pdf"))
print("process:", repr(lib.process()))
answer = lib.ask("How fast does the HSI oscillator run?")
print("answer:", answer.answer, [c.id for c in answer.citations])
assert [c.id for c in answer.citations] == ["tiny:0"]
assert len(lib.history()) == 1
lib.close()
print("version:", sorted(p.name for p in out.iterdir()))
```

Its output:

```
DocInfo(name='tiny', sha256='1284d4a6d20c114877ea51268611a5c00e472f1b50bbca5326cd3db1341dad32', status='ready', error='', pages=2, chunks=1, warnings=[], added_at='2026-12-19T00:21:17+00:00', embedded=False)
process: ''
answer: The HSI oscillator runs at 16 MHz. ['tiny:0']
version: ['library.sqlite', 'pdfs']
```
