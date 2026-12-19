import hashlib
import importlib.util
import json
from pathlib import Path

from manual_assistant.pdfgen import make_pdf

spec = importlib.util.spec_from_file_location(
    "fetch_docs", Path(__file__).parent.parent / "scripts" / "fetch_docs.py"
)
fetch_docs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch_docs)


def test_pinned_file_passes_and_a_new_revision_is_named():
    old = make_pdf([["rev twelve"]], metadata={"/Revision": "12"})
    pin = {"name": "DS1", "revision": "12", "sha256": hashlib.sha256(old).hexdigest()}
    assert fetch_docs.problem(old, pin) is None

    new = make_pdf([["rev thirteen"]], metadata={"/Revision": "13"})
    assert "published revision 13 (pinned: revision 12)" in fetch_docs.problem(new, pin)

    altered = make_pdf([["something else"]], metadata={"/Revision": "12"})
    assert "SHA-256 differs" in fetch_docs.problem(altered, pin)


def test_exit_codes_tell_ci_to_skip_only_when_st_com_is_unreachable(tmp_path, monkeypatch):
    good = make_pdf([["rev twelve"]], metadata={"/Revision": "12"})
    pins = [
        {
            "name": n,
            "title": n,
            "url": n,
            "revision": "12",
            "sha256": hashlib.sha256(good).hexdigest(),
        }
        for n in ("A", "B")
    ]
    (tmp_path / "docs.json").write_text(json.dumps(pins), encoding="utf-8")
    monkeypatch.setattr(fetch_docs, "PINS", tmp_path / "docs.json")
    monkeypatch.setattr(fetch_docs, "DEST", tmp_path / "docs")
    changed = make_pdf([["rev thirteen"]], metadata={"/Revision": "13"})

    def run(served: dict) -> int:
        monkeypatch.setattr(fetch_docs, "download", served.get)
        return fetch_docs.main()

    assert run({"A": None, "B": None}) == fetch_docs.UNREACHABLE
    assert run({"A": None, "B": changed}) == fetch_docs.CHANGED  # a real change wins over a skip
    assert run({"A": changed, "B": None}) == fetch_docs.CHANGED
    assert not (tmp_path / "docs" / "A.pdf").exists()  # a changed file is never saved
    assert run({"A": good, "B": good}) == fetch_docs.OK
    assert run({}) == fetch_docs.OK  # verified local copies: nothing downloaded
