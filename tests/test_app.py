"""The Streamlit page, run without a browser."""

import json
from pathlib import Path

import pytest

from .fakes import FakeClient
from .pdfgen import make_pdf

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest  # the "ui" extra
APP = Path(__file__).parent.parent / "app.py"


def test_text_from_a_pdf_or_the_model_is_never_shown_as_markdown(tmp_path, monkeypatch):
    title = "1 Ratings ![t](http://x/t.png)"
    pdf = make_pdf(
        [[title, "The maximum supply voltage is 24 V.", "Caution: ![n](http://x/n.png) hot."]],
        outline=[(title, 0)],
    )
    reply = json.dumps({"answer": "24 V ![a](http://x/a.png)", "chunk_ids": ["m:0"]})
    fake = FakeClient([reply])
    monkeypatch.setattr("manual_assistant.client.OllamaClient", lambda: fake)
    monkeypatch.chdir(tmp_path)  # the index cache is written under the working directory

    page = AppTest.from_file(str(APP), default_timeout=30)
    page.session_state["files"] = {"m": pdf}
    page.run()
    page.chat_input[0].set_value("What is the maximum supply voltage?").run()

    assert not page.exception
    shown = [m.value for m in page.markdown] + [w.value for w in page.warning]
    shown += [e.label for e in page.expander]
    hostile = [text for text in shown if "http" in text]
    assert len(hostile) == 4  # the answer, the caution notice, the citation, the retrieved list
    assert all("![" not in text and "](" not in text for text in hostile)
