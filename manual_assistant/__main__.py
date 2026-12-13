"""Command line: python -m manual_assistant index FILE... / ask "QUESTION"."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .answer import ask, excerpt
from .client import (
    DEFAULT_CHAT_MODEL,
    DEFAULT_EMBED_MODEL,
    AIError,
    LLMClient,
    OllamaClient,
)
from .index import DEFAULT_DB, Cache, build_index
from .ingest import NoTextLayer, doc_name


def _progress(label: str, done: int, total: int) -> None:
    end = "\n" if done == total else ""
    print(f"\r  {label}: {done}/{total}", end=end, flush=True)


def main(argv: list[str] | None = None, client: LLMClient | None = None) -> int:
    parser = argparse.ArgumentParser(prog="manual_assistant", description=__doc__)
    parser.add_argument("--db", default=str(DEFAULT_DB), help="index cache (default: %(default)s)")
    parser.add_argument("--embed-model", default=DEFAULT_EMBED_MODEL)
    parser.add_argument("--keyword-only", action="store_true", help="search without embeddings")
    commands = parser.add_subparsers(dest="command", required=True)
    index_cmd = commands.add_parser("index", help="read and index PDFs")
    index_cmd.add_argument("files", nargs="+", metavar="FILE")
    ask_cmd = commands.add_parser("ask", help="ask the indexed documents a question")
    ask_cmd.add_argument("question")
    ask_cmd.add_argument("--model", default=DEFAULT_CHAT_MODEL, help="chat model")
    args = parser.parse_args(argv)

    sys.stdout.reconfigure(errors="replace")  # a console that cannot print "·"
    client = client or OllamaClient()
    embed_model = None if args.keyword_only else args.embed_model
    cache = Cache(args.db)
    try:
        if args.command == "index":
            docs = []
            for file in args.files:
                name = doc_name(file)
                print(f"{name}: reading")
                try:
                    doc = cache.load(
                        Path(file).read_bytes(), name, lambda d, t: _progress("pages", d, t)
                    )
                except (NoTextLayer, ValueError, OSError) as exc:
                    print(f"  skipped: {exc}")
                    continue
                for warning in doc.warnings:
                    print(f"  note: {warning}")
                print(f"  {doc.pages} pages, {len(doc.chunks)} chunks")
                docs.append(doc)
            if not docs:
                return 1
            if embed_model:
                print(f"Embedding with {embed_model}")
                build_index(docs, cache, client, embed_model, _progress)
            print('Indexed. Now: python -m manual_assistant ask "your question"')
            return 0

        docs = cache.documents()
        if not docs:
            print("Nothing is indexed yet. Run: python -m manual_assistant index FILE...")
            return 1
        # The cache also holds PDFs once loaded in the app: say what is searched.
        print("Searching: " + ", ".join(d.name for d in docs) + "\n")
        index = build_index(docs, cache, client, embed_model)
        result = ask(args.question, index, client, chat_model=args.model)
    except AIError as exc:
        print(f"Model error: {exc}")
        return 1

    print(result.answer)
    for notice in result.notices:
        print(f"\n! {notice}")
    for chunk in result.citations:
        print(f"\n[{chunk.citation}]")
        for line in excerpt(chunk, result.answer).splitlines():
            print(f"    {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
