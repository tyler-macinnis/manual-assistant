# PyInstaller build of the Windows zip, one folder. Run it through scripts/package.py.
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

ROOT = os.path.dirname(SPECPATH)  # SPECPATH: set by PyInstaller
sys.path.insert(0, ROOT)  # collect_data_files reads this checkout, not an installed copy

a = Analysis(
    ["launch.py"],
    pathex=[ROOT],
    # Templates, static files and PDF.js; the dist-info of every runtime dependency, which
    # carries their licences. Hooks bring pdfminer's cmaps, pdfium.dll and numpy's DLLs.
    datas=collect_data_files("manual_assistant")
    + copy_metadata("manual-assistant", recursive=True),
    # Never imported by the app; a dev .venv has them (pandas and pyarrow add 100 MB).
    excludes=["pandas", "pyarrow", "pytest", "_pytest", "playwright"],
)
exe = EXE(
    PYZ(a.pure),
    a.scripts,
    [],
    exclude_binaries=True,
    name="manual-assistant",
    console=True,  # the window shows the address and is how the app is stopped
    upx=False,  # packed exes draw more antivirus false positives
)
coll = COLLECT(exe, a.binaries, a.datas, name="manual-assistant", upx=False)
