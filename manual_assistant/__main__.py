"""Answers questions from your PDFs, citing document and page, from the command line."""

from __future__ import annotations

import argparse
import sys
import unicodedata
from pathlib import Path

from . import __version__
from .answer import excerpt
from .client import CONTEXT_TOKENS, LLMClient
from .index import TOP_K
from .ingest import Chunk
from .library import EMPTY, INDEXING, WORKING, Library, LibraryError

FINISH = "To finish indexing from the stored copies: manual-assistant add"


def _plain(text: str) -> str:
    """Drop control characters (C0, DEL, C1) so a document cannot send terminal escapes."""
    return "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch) != "Cc")


def say(text: str = "", *, err: bool = False, end: str = "\n") -> None:
    """Every line printed goes through here, so text from a PDF or a model is made plain."""
    print(_plain(text), end=end, file=sys.stderr if err else sys.stdout, flush=err)


def _progress(name: str, stage: str, done: int, total: int) -> None:
    say(f"  {name}: {stage} {done}/{total}", err=True, end="\n" if done == total else "\r")


def _process(lib: Library) -> str:
    if reason := lib.process(_progress):
        say(reason, err=True)
    return reason


def _pending(lib: Library) -> bool:
    """Name the command that finishes indexing: ask and search never index, so they stay fast.
    The library's note says which documents are left out. True if some are not ready."""
    model = lib.settings().embed_model  # first: it may store the default that documents() reads
    docs = lib.documents()
    pending = any(d.status in WORKING for d in docs)
    if pending or (
        model and any(d.status == "ready" and d.chunks and not d.embedded for d in docs)
    ):
        say(FINISH, err=True)
    return pending


def _passages(chunks: list[Chunk], text: str) -> None:
    for chunk in chunks:
        say(f"\n[{chunk.citation}]")
        for line in excerpt(chunk, text).splitlines():
            say(f"    {line}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="manual-assistant", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--data",
        metavar="DIR",
        help="library folder (default: MANUAL_ASSISTANT_DATA, else per user)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser(
        "add",
        help="add PDFs; a new file under an existing name replaces it. With no files, finish "
        "indexing: read again what needs it and build missing vectors",
    )
    add.add_argument("files", nargs="*", metavar="FILE")
    commands.add_parser("list", help="the documents and the data folder")
    remove = commands.add_parser("remove", help="remove documents by name")
    remove.add_argument("names", nargs="+", metavar="NAME")
    search = commands.add_parser("search", help="the best passages, without a model's answer")
    search.add_argument("query")
    search.add_argument(
        "-k", type=int, default=TOP_K, help="passages to show (default: %(default)s)"
    )
    ask = commands.add_parser("ask", help="answer a question from the documents, with citations")
    ask.add_argument("question")
    models = commands.add_parser("models", help="the models llama.cpp offers")
    models.add_argument("--test", action="store_true", help="send each chosen model a request")
    settings = commands.add_parser("settings", help="show or change the settings")
    settings.add_argument("--chat-model", metavar="M", help='"none" unsets it')
    settings.add_argument("--embed-model", metavar="M", help='"none" unsets it')
    settings.add_argument(
        "--ocr-model", metavar="M", help='reads scanned PDFs; must accept images; "none" unsets it'
    )
    settings.add_argument("--server-url", metavar="URL", help="where llama-server answers")
    settings.add_argument("--max-pages", type=int, metavar="N", help="pages read per PDF; 0 = all")
    settings.add_argument(
        "--update-check",
        choices=("on", "off"),
        help="whether the app asks GitHub for a newer version when it starts",
    )
    serve = commands.add_parser("serve", help="the app in your browser, on this computer only")
    serve.add_argument("--no-browser", action="store_true", help="do not open a browser")
    commands.add_parser(
        "selftest",
        help="check this install works, with a built-in stand-in for the model; "
        "touches no data folder",
    )
    return parser


def main(argv: list[str] | None = None, client: LLMClient | None = None) -> int:
    try:
        return _main(argv, client)
    except KeyboardInterrupt:  # Ctrl+C; the finally blocks on the way here closed the library
        say("\nStopped.", err=True)
        return 130  # what a shell reports for Ctrl+C


def _main(argv: list[str] | None, client: LLMClient | None) -> int:
    args = _parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # a console that cannot print "·"
    if args.command == "selftest":  # before any Library: it must not open a data folder
        from . import selftest

        return selftest.run()
    if args.command == "serve":
        from . import web  # here, so the other commands load no web code

        try:
            return web.serve(args.data, client, browser=not args.no_browser)
        except LibraryError as exc:
            say(str(exc), err=True)
            return 1
    try:
        lib = Library(args.data, client)
    except LibraryError as exc:
        say(str(exc), err=True)
        return 1
    try:
        return _run(lib, args)
    except LibraryError as exc:
        say(str(exc), err=True)
        return 1
    finally:
        lib.close()


def _run(lib: Library, args: argparse.Namespace) -> int:
    if args.command == "add":
        return _add(lib, args.files)

    if args.command == "list":
        say(f"Data folder: {lib.data}")
        docs = lib.documents()
        if not docs:
            say(EMPTY)
        for d in docs:
            status = f"{d.status}: {d.error}" if d.error else d.status
            vectors = "yes" if d.embedded else "no"
            scan = ", read by OCR" if d.ocr else ""
            say(f"{d.name}  {status}  {d.pages} pages, {d.chunks} chunks, vectors: {vectors}{scan}")
        return 0

    if args.command == "remove":
        code = 0
        for name in args.names:
            if lib.remove(name):
                say(f"{name}: removed")
            else:
                say(f"No document is named {name}. See the names: manual-assistant list", err=True)
                code = 1
        return code

    if args.command in ("search", "ask"):
        if not lib.documents():
            say(EMPTY, err=True)
            return 1
        pending = _pending(lib)

    if args.command == "search":
        found = lib.search(args.query, k=args.k)
        if found.note:
            say(found.note)
        if not found.chunks and not pending:
            say("No passage matches. Try other words.")
        _passages(found.chunks, args.query)
        return 0

    if args.command == "ask":
        result = lib.ask(args.question)
        if result.note:
            say(result.note + "\n")
        if not result.answer:
            if result.message != INDEXING:  # _pending() said it, with the command line's fix
                say(result.message)
            _passages(result.retrieved, args.question)
            return 0 if result.id else 1
        say(result.answer)
        for notice in result.notices:
            say(f"\n! {notice}")
        _passages(result.citations, result.answer)
        return 0

    if args.command == "models":
        return _models(lib, args.test)
    return _settings(lib, args)


def _settings(lib: Library, args: argparse.Namespace) -> int:
    changes = {
        "chat_model": args.chat_model,
        "embed_model": args.embed_model,
        "ocr_model": args.ocr_model,
        "server_url": args.server_url,
        "max_pages": args.max_pages,
        "update_check": args.update_check and args.update_check == "on",
    }
    if any(v is not None for v in changes.values()):
        lib.set_settings(**{k: "" if v == "none" else v for k, v in changes.items()})
        if any(v is not None for k, v in changes.items() if k != "update_check"):
            # A new embedding model needs vectors; a new page limit, a new reading; and a new
            # OCR model reads the scans that wait for one.
            _process(lib)
    s = lib.settings()
    say(f"Data folder: {lib.data}")
    say(f"Chat model: {s.chat_model or '(none)'}")
    say(f"Embedding model: {s.embed_model or '(none)'}")
    say(f"OCR model: {s.ocr_model or '(none)'}")
    say(f"llama.cpp: {s.server_url}")
    # A request cannot set it, so there is no setting: say where it is set.
    say(f"Context: set when llama-server starts (-c {CONTEXT_TOKENS} or more)")
    say(f"Page limit: {f'{s.max_pages} pages' if s.max_pages else 'none'}")
    say(f"Update check: {'on' if s.update_check else 'off'}")
    return 0


def _add(lib: Library, files: list[str]) -> int:
    if not files:  # what ask and search leave: re-reads (a new chunker) and missing vectors
        return 1 if _process(lib) else 0
    before = {d.name: d.sha256 for d in lib.documents() if d.status != "failed"}
    added = 0
    for file in files:
        try:
            info = lib.add(Path(file), file, _progress)
        except OSError as exc:
            say(f"{file}: refused: {exc.strerror or exc}. Check the path.")
            continue
        if info.status == "failed":
            say(f"{info.name}: refused: {info.error}")
            continue
        added += 1
        old = before.get(info.name)
        word = "added" if old is None else "unchanged" if old == info.sha256 else "replaced"
        if info.status == "ocr":
            say(f"{info.name}: {word}, a scan: the OCR model reads it now, page by page")
        else:
            say(f"{info.name}: {word}, {info.pages} pages, {info.chunks} chunks")
        for warning in info.warnings:
            say(f"  note: {warning}")
    if not added:
        return 1
    _process(lib)
    say('Now: manual-assistant ask "your question"')
    return 0


def _models(lib: Library, test: bool) -> int:
    found, chosen = lib.models(), lib.settings()
    if found.error:
        say(
            f"{found.error}. Start llama-server, or set its address: manual-assistant "
            "settings --server-url URL",
            err=True,
        )
        return 1
    for title, names, current in (
        ("Chat models", found.chat, chosen.chat_model),
        ("Embedding models", found.embed, chosen.embed_model),
        ("OCR models", found.ocr, chosen.ocr_model),
    ):
        say(f"{title}:")
        for name in names:
            say(f"  {name}{'  (chosen)' if name == current else ''}")
        if not names:
            say("  none (start llama-server with its models: see the README)")
    say("Choose with: manual-assistant settings --chat-model M --embed-model M --ocr-model M")
    if not test:
        return 0
    code = 0
    kinds = [("chat", chosen.chat_model), ("embed", chosen.embed_model)]
    if chosen.ocr_model:  # optional, so none is not a failure
        kinds.append(("ocr", chosen.ocr_model))
    for kind, model in kinds:
        result = lib.test_model(kind)
        if result.ok:
            say(f"{kind} model {model}: ok in {result.seconds:.1f} s")
        else:
            say(f"{kind} model {model or '(none)'}: failed: {result.error}")
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
