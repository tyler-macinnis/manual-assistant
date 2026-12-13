import json

from manual_assistant.__main__ import main

from .fakes import FakeClient
from .pdfgen import make_pdf


def test_index_then_ask(tmp_path, capsys):
    pdf = tmp_path / "widget manual.pdf"
    pdf.write_bytes(
        make_pdf([["1 Ratings", "The widget runs at up to 12 volts."]], outline=[("1 Ratings", 0)])
    )
    scan = tmp_path / "scan.pdf"
    scan.write_bytes(make_pdf([[]]))
    db = ["--db", str(tmp_path / "i.sqlite"), "--embed-model", "fake-embed"]
    client = FakeClient([json.dumps({"answer": "12 volts.", "chunk_ids": ["widget_manual:0"]})])

    assert main([*db, "ask", "How many volts?"], client) == 1  # nothing indexed yet
    assert main([*db, "index", str(pdf), str(scan)], client) == 0
    out = capsys.readouterr().out
    assert "1 pages, 1 chunks" in out and "no text layer" in out

    assert main([*db, "ask", "How many volts?"], client) == 0
    out = capsys.readouterr().out
    assert "Searching: widget_manual\n" in out
    assert "12 volts." in out and "[widget_manual p. 1 · Ratings]" in out
