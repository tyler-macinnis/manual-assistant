"""Build the Windows exe, check it with the frozen self-test, and build its installer and the
wheel, into dist/:

    pip install -e ".[dev,bundle]"
    python scripts/package.py

dist/ then holds manual-assistant-Setup-VERSION.exe (the installer), manual-assistant-VERSION.exe
(the same app, to run without installing), the wheel and SHA256SUMS.txt. The installer needs
Inno Setup 6 or newer: winget install JRSoftware.InnoSetup.
The CI windows job, the release workflow and a local build all run this one script.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # for this copy of manual_assistant

from manual_assistant import __version__ as VERSION  # noqa: E402
from manual_assistant.updates import SETUP  # noqa: E402

BUILD = ROOT / "build"
DIST = ROOT / "dist"
EXE = BUILD / "bundle" / "manual-assistant.exe"


def _iscc() -> str:
    """The Inno Setup compiler: on PATH on the CI image, in Program Files after an install."""
    folders = [
        Path(os.environ[var]) / f"Inno Setup {n}"
        for var in ("ProgramFiles(x86)", "ProgramFiles")
        if var in os.environ
        for n in (6, 7)
    ]
    found = shutil.which("iscc") or next(
        (str(f / "ISCC.exe") for f in folders if (f / "ISCC.exe").is_file()), None
    )
    if not found:
        sys.exit(
            "Inno Setup builds the installer and was not found. "
            "Install it: winget install JRSoftware.InnoSetup"
        )
    return found


def _check() -> None:
    """Refuse a build whose version would not match its tag, its metadata or its changelog."""
    if sys.platform != "win32":
        sys.exit("The exe is a Windows build: run scripts/package.py on Windows.")
    try:
        installed = importlib.metadata.version("manual-assistant")
    except importlib.metadata.PackageNotFoundError:
        installed = None
    if installed != VERSION:
        # The bundle carries the installed dist-info, so it must describe this source.
        sys.exit(
            f"The installed manual-assistant is {installed}, but the source says {VERSION}. "
            'Reinstall it: pip install -e ".[dev,bundle]"'
        )
    tag = os.environ.get("GITHUB_REF_NAME", "")
    if os.environ.get("GITHUB_REF_TYPE") == "tag" and tag != f"v{VERSION}":
        sys.exit(
            f"The tag {tag} does not match the version {VERSION} in manual_assistant/__init__.py. "
            f"Tag the release v{VERSION}, or change __version__ first."
        )
    changelog = ROOT / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8") if changelog.exists() else ""
    if not re.search(rf"^## {re.escape(VERSION)}(\s|$)", text, re.MULTILINE):
        sys.exit(f"CHANGELOG.md has no '## {VERSION}' section. Add one that says what changed.")


def _selftest() -> None:
    windows = os.environ["SYSTEMROOT"]
    # Only Windows on PATH: a DLL missing from the bundle must not load from this Python.
    env = dict(os.environ, PATH=f"{windows}\\System32;{windows}")
    code = subprocess.run([str(EXE), "selftest"], env=env, timeout=600).returncode
    if code:
        sys.exit(f"The frozen self-test failed with exit code {code}: see its output above.")


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main() -> None:
    _check()
    iscc = _iscc()  # before the long build, so a missing compiler stops it at once
    start = time.monotonic()
    shutil.rmtree(BUILD, ignore_errors=True)  # never ship what an earlier build left behind
    subprocess.run(
        [
            sys.executable,
            *("-m", "PyInstaller", "--noconfirm", "--clean"),
            *("--distpath", BUILD / "bundle", "--workpath", BUILD / "pyinstaller"),
            ROOT / "packaging" / "manual-assistant.spec",
        ],
        check=True,
        cwd=ROOT,
    )
    _selftest()

    DIST.mkdir(exist_ok=True)
    app = Path(shutil.copyfile(EXE, DIST / f"manual-assistant-{VERSION}.exe"))
    # A release without its installer would leave every installed copy unable to update.
    script = ROOT / "packaging" / "manual-assistant.iss"
    subprocess.run([iscc, f"/DAppVersion={VERSION}", "/Qp", script], check=True, cwd=ROOT)
    setup = DIST / SETUP.format(version=VERSION)
    if not setup.is_file():
        sys.exit(f"Inno Setup did not write {setup.name}: the app looks for that name to update.")
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "-w", str(DIST)],
        check=True,
        cwd=ROOT,
    )
    wheel = DIST / f"manual_assistant-{VERSION}-py3-none-any.whl"
    # The binaries are not code-signed, so the checksums are how a download is checked.
    sums = "".join(f"{_sha256(p)}  {p.name}\n" for p in (setup, app, wheel))
    (DIST / "SHA256SUMS.txt").write_bytes(sums.encode())
    print(
        f"Built {setup.name} and {app.name} ({app.stat().st_size / 1e6:.0f} MB each) and "
        f"{wheel.name} in {time.monotonic() - start:.0f} s."
    )


if __name__ == "__main__":
    main()
