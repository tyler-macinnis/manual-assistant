"""Streamlit UI. Run: streamlit run app.py"""

from __future__ import annotations

import re
from pathlib import Path

import streamlit as st

from manual_assistant.answer import AskResult, ask, excerpt
from manual_assistant.client import (
    DEFAULT_CHAT_MODEL,
    DEFAULT_EMBED_MODEL,
    AIError,
    OllamaClient,
)
from manual_assistant.index import Cache, build_index
from manual_assistant.ingest import NoTextLayer, doc_name

ST_DOCS = Path(__file__).parent / "data" / "docs"

st.set_page_config(page_title="Manual assistant", page_icon="📄")
st.title("Manual assistant")
st.caption(
    "Answers only from the PDFs you load, cites the document and page, and says so "
    "when they don't cover the question. Check anything safety-related against the page."
)

client = OllamaClient()
try:
    models = client.list_models()
except AIError as exc:
    st.error(f"{exc}. Start Ollama, then reload this page.")
    st.stop()


def pick(label: str, options: list[str], default: str) -> str:
    if not options:
        st.sidebar.error(f"No {label.lower()} installed. Run: ollama pull {default}")
        st.stop()
    match = next((i for i, name in enumerate(options) if name.startswith(default)), 0)
    return st.sidebar.selectbox(label, options, index=match)


chat_model = pick("Chat model", [m for m in models if "embed" not in m], DEFAULT_CHAT_MODEL)
embed_model = pick("Embedding model", [m for m in models if "embed" in m], DEFAULT_EMBED_MODEL)

files: dict[str, bytes] = st.session_state.setdefault("files", {})


def add(name: str, data: bytes) -> None:
    # One file under two names would be re-read on every rerun and fill the results twice.
    if data not in files.values():
        files[name] = data


def plain(text: str) -> str:
    """Escape Markdown: text from a PDF or the model must not become an image or a link.

    Streamlit fetches a Markdown image from any address, which would let a document
    reach an outside server from the reader's browser.
    """
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", text)


st.sidebar.divider()
if st.sidebar.button(
    "Load the ST documents", help="DS8626 and ES0182, fetched by scripts/fetch_docs.py"
):
    found = sorted(ST_DOCS.glob("*.pdf"))
    if not found:
        st.sidebar.warning("None found. Run: python scripts/fetch_docs.py")
    for path in found:
        add(doc_name(path.name), path.read_bytes())
# The uploader keeps its files across reruns; a new key is the only way to empty it.
uploader = f"uploads-{st.session_state.get('clears', 0)}"
for upload in (
    st.sidebar.file_uploader("Or upload PDFs", type="pdf", accept_multiple_files=True, key=uploader)
    or []
):
    add(doc_name(upload.name), upload.getvalue())
if files and st.sidebar.button("Clear documents"):
    files.clear()
    st.session_state.pop("history", None)  # answers about documents that are gone
    st.session_state["clears"] = st.session_state.get("clears", 0) + 1
    st.rerun()

if not files:
    st.info("Load the ST documents or upload PDFs from the sidebar to begin.")
    st.stop()

# Reading and embedding are cached by file hash, so this is quick after the first time.
cache = Cache()
docs = []
# A refused file stays in the uploader: remember the refusal instead of re-reading it every rerun.
refused: dict[int, str] = st.session_state.setdefault("refused", {})
bar = st.progress(0.0, text="Indexing")
for name, data in list(files.items()):
    if hash(data) not in refused:
        try:
            docs.append(
                cache.load(
                    data,
                    name,
                    lambda d, t, n=name: bar.progress(d / t, text=f"Reading {n}: page {d} of {t}"),
                )
            )
            continue
        except (NoTextLayer, ValueError) as exc:
            refused[hash(data)] = str(exc)
    st.error(plain(refused[hash(data)]))  # pypdf's message can quote the file
try:
    index = build_index(
        docs,
        cache,
        client,
        embed_model,
        lambda n, d, t: bar.progress(d / max(t, 1), text=f"Embedding {n}: chunk {d} of {t}"),
    )
except AIError as exc:
    st.error(f"Indexing failed: {exc}")
    st.stop()
bar.empty()

for doc in docs:
    st.sidebar.write(f"**{doc.name}**: {doc.pages} pages, {len(doc.chunks)} chunks")
    for warning in doc.warnings:
        st.sidebar.warning(warning)
if not docs:
    st.stop()


def show(result: AskResult) -> None:
    st.write(plain(result.answer))
    for notice in result.notices:
        st.warning(plain(notice), icon="⚠️")
    for chunk in result.citations:
        with st.expander(plain(chunk.citation), expanded=True):
            st.text(excerpt(chunk, result.answer))
    st.caption(f"{result.seconds:.1f} s" + (" · needed a retry" if result.retried else ""))
    with st.expander("What was retrieved"):
        for chunk in result.retrieved:
            st.write(plain(chunk.citation))


# Earlier answers stay on screen. The model still sees one question at a time.
history: list[tuple[str, AskResult]] = st.session_state.setdefault("history", [])
for asked, past in history:
    st.chat_message("user").write(asked)
    with st.chat_message("assistant"):
        show(past)

question = st.chat_input("Ask about the loaded documents")
if question:
    st.chat_message("user").write(question)
    with st.chat_message("assistant"):
        try:
            with st.spinner(f"Asking {chat_model}"):
                result = ask(question, index, client, chat_model=chat_model)
        except AIError as exc:
            st.error(str(exc))
            st.stop()
        history.append((question, result))
        show(result)
