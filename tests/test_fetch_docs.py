import hashlib
import importlib.util
from pathlib import Path

from .pdfgen import make_pdf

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
