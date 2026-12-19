# PyInstaller build of the Windows exe, one file. Run it through scripts/package.py.
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

ROOT = os.path.dirname(SPECPATH)  # SPECPATH: set by PyInstaller
sys.path.insert(0, ROOT)  # collect_data_files reads this checkout, not an installed copy

a = Analysis(
    ["launch.py"],
    pathex=[ROOT],
    # Templates, static files and PDF.js; the dist-info of every runtime dependency, which
    # carries their licences, and ours and Python's. Hooks bring pdfminer's cmaps, pdfium.dll
    # and numpy's DLLs.
    datas=collect_data_files("manual_assistant")
    + copy_metadata("manual-assistant", recursive=True)
    + [(os.path.join(ROOT, "LICENSE"), "."), (os.path.join(sys.base_prefix, "LICENSE.txt"), "python")],
    # Never imported by the app; the release job installs the dev extra alongside.
    excludes=["pytest", "_pytest", "playwright"],
)
EXE(
    PYZ(a.pure),
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="manual-assistant",
    icon=os.path.join(ROOT, "manual_assistant", "web", "static", "icon.ico"),
    console=True,  # the window shows the address and is how the app is stopped
    upx=False,  # packed exes draw more antivirus false positives
)
