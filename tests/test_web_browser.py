"""The source viewer in a real browser: Playwright's Chromium on the app served by uvicorn.
Ask, click the citation, and find the cited lines highlighted on the cited page."""

import json
import os

import pytest

from manual_assistant.pdfgen import make_pdf, ruled_table

from .fakes import FakeClient, make_scan
from .web import add_doc, live, make_app

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None

REQUIRED = os.environ.get("REQUIRE_BROWSER") == "1"  # CI sets it, so the test cannot skip there
INSTALL = "python -m playwright install chromium"
MISSING = f"Chromium for Playwright is not installed: {INSTALL}"
WAIT = 30_000  # ms

# Runs before each page's own scripts, so no violation is missed. Violations in PDF.js's
# worker do not reach it, but a blocked worker draws nothing, which the tests do see.
WATCH = (
    "window.violations = [];"
    "document.addEventListener('securitypolicyviolation',"
    " e => window.violations.push(e.violatedDirective + ' ' + e.blockedURI));"
)

PROSE = make_pdf(
    [
        ["Intro page", "Nothing here."],
        ["1 Ratings", "The maximum supply voltage is 24 V.", "Keep the board dry."],
    ],
    outline=[("Intro page", 0), ("1 Ratings", 1)],
)
ROWS = [["Pin", "Name", "Function"], ["1", "VDD", "Supply"], ["2", "GND", "Ground"]]
TABLE_TEXT, GRID = ruled_table("Table 3. Pins", ROWS, [6, 8, 12], line=1)
# One chunk over pages 1 and 2; the rows are on page 2, which the viewer must pick.
TABLE = make_pdf(
    [["Pinout", "Intro text about the pins."], ["Pinout", *TABLE_TEXT]],
    rules={1: GRID},
    font="Courier",
)
GONE = "Nothing like this is printed anywhere in the manual."


def missing(reason: str):
    if REQUIRED:
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture(scope="module")
def chromium():
    if sync_playwright is None:
        missing(f'Playwright is not installed: pip install -e ".[dev]", then {INSTALL}')
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Error as exc:
            if "Executable doesn't exist" not in str(exc):
                raise
            missing(MISSING)
        yield browser
        browser.close()


@pytest.fixture
def context(chromium):
    """A fresh context that records every policy violation, CSP console error and page error."""
    ctx = chromium.new_context()
    ctx.set_default_timeout(WAIT)
    ctx.add_init_script(WATCH)
    ctx.problems = []

    def console(message):
        # Warnings are ignored: the sandboxed viewer always logs one about its sandbox.
        if message.type != "warning" and "Content Security Policy" in message.text:
            ctx.problems.append(message.text)

    ctx.on("console", console)
    ctx.on("weberror", lambda e: ctx.problems.append(f"page error: {e.error}"))
    yield ctx
    ctx.close()


def cite(ctx, base: str, question: str):
    """Ask on the Ask page and wait for the answer; its first citation's link."""
    ask = ctx.new_page()
    ask.goto(base + "/")
    ask.fill("#question", question)
    ask.click("button[type=submit]")
    return ask.wait_for_selector('a[href^="/source/"]')


def open_source(ctx, link):
    """Click a citation, which opens a new tab, and wait for the viewer to finish."""
    with ctx.expect_page() as opened:
        link.click()
    viewer = opened.value
    viewer.wait_for_selector("#viewer[data-done]", state="attached")
    return viewer


def violations(ctx, page) -> list[str]:
    return page.evaluate("window.violations") + ctx.problems


@pytest.mark.parametrize(
    ("doc", "pdf", "chunk", "answer", "words"),
    [
        ("prose", PROSE, "prose:1", "The maximum supply voltage is 24 V.", ["24 V"]),
        ("table", TABLE, "table:0", "Pin 1 VDD is the supply.", ["VDD", "Supply"]),
    ],
    ids=["prose", "table"],
)
def test_a_citation_opens_its_page_with_the_passage_highlighted(
    tmp_path, context, doc, pdf, chunk, answer, words
):
    reply = json.dumps({"answer": answer, "chunk_ids": [chunk]})
    with make_app(tmp_path, FakeClient([reply])) as app:
        app.state.lib.set_settings(chat_model="fake-chat")
        add_doc(app, doc, pdf)
        with live(app) as base:
            viewer = open_source(context, cite(context, base, answer))
            marked = viewer.eval_on_selector_all(
                ".textLayer .passage", "spans => spans.map(s => s.textContent).join(' ')"
            )
            assert viewer.get_attribute("#viewer", "data-done") == "all"
            assert viewer.text_content("#status") == "The passage is highlighted on page 2."
            assert all(word in marked for word in words), marked
            assert "Intro" not in marked
            assert viewer.get_attribute("#plain", "href") == f"/pdf?name={doc}#page=2"
            assert violations(context, viewer) == []


def test_a_passage_not_on_the_page_is_shown_without_a_highlight(tmp_path, context):
    answer = "The maximum supply voltage is 24 V."
    reply = json.dumps({"answer": answer, "chunk_ids": ["prose:1"]})
    with make_app(tmp_path, FakeClient([reply])) as app:
        app.state.lib.set_settings(chat_model="fake-chat")
        add_doc(app, "prose", PROSE)
        with live(app) as base:
            link = cite(context, base, answer)
            # The saved citation now holds text the page does not, as after a replaced PDF.
            answer_id = int(link.get_attribute("href").split("/")[2])
            with app.state.lock, app.state.lib.db as db:
                row = db.execute("SELECT result FROM history WHERE id = ?", (answer_id,))
                saved = json.loads(row.fetchone()[0])
                saved["citations"][0]["text"] = GONE
                db.execute(
                    "UPDATE history SET result = ? WHERE id = ?", (json.dumps(saved), answer_id)
                )
            viewer = open_source(context, link)
            assert viewer.get_attribute("#viewer", "data-done") == "none"
            assert viewer.query_selector_all(".textLayer .passage") == []
            assert viewer.text_content("#status") == (
                "The cited lines were not found in the text of page 2, so nothing is "
                "highlighted. They are shown above."
            )
            assert viewer.text_content("#passage") == GONE
            assert viewer.query_selector(".textLayer span")  # the page was still drawn
            assert viewer.get_attribute("#plain", "href") == "/pdf?name=prose#page=2"
            assert violations(context, viewer) == []


def test_a_scan_is_drawn_and_said_to_have_no_highlight(tmp_path, context):
    answer = "The maximum supply voltage is 24 V."
    reply = json.dumps({"answer": answer, "chunk_ids": ["scan:0"]})
    with make_app(tmp_path, FakeClient([reply], scans={1: "Ratings", 2: answer})) as app:
        app.state.lib.set_settings(chat_model="fake-chat", ocr_model="eyes")
        add_doc(app, "scan", make_scan(2))
        with live(app) as base:
            viewer = open_source(context, cite(context, base, answer))
            assert viewer.get_attribute("#viewer", "data-done") == "scan"
            said = viewer.text_content("#status")
            assert said.startswith("Page 1 is a scan") and "Open in the browser's viewer" in said
            assert said.endswith("The cited text runs on to page 2.")
            assert viewer.query_selector("#page canvas")
            assert viewer.text_content("#passage") == f"Ratings\n{answer}"
            assert violations(context, viewer) == []


MATCHER_CASES = """async () => {
  const { findPassage, bestPage } = await import("/static/viewer.js");
  const hits = (items, lines) => findPassage(items, lines).hits;
  return {
    split: hits(["The maxi", "mum supply", " voltage is 24 V."], ["maximum supply voltage"]),
    row: hits(["1", "VDD", "Supply", "2", "GND", "Ground"], ["1 | VDD | Supply"]),
    ligature: hits(["Add a \ufb01lter cap"], ["filter cap"]),
    short: findPassage(["a b c", "Vdd"], ["abc", "b", "Vdd"]),
    repeated: hits(["VDD", "3.3 volts", "VDDA", "3.3 volts"], ["VDDA", "3.3 volts"]),
    absent: hits(["hello there"], ["not here at all"]),
    page: bestPage(
      [["Table 3. Pins", "Pin Name Function"], ["Pin Name Function", "1 VDD Supply", "2 GND"]],
      ["Pin | Name | Function", "1 | VDD | Supply", "2 | GND"],
    ).index,
    tie: bestPage([["Keep it dry."], ["Keep it dry."]], ["Keep it dry."]).index,
  };
}"""

# Resolves on the violation event itself, so the check does not depend on timing.
BLOCKED_FETCH = """() => new Promise(seen => {
  document.addEventListener("securitypolicyviolation", seen, { once: true });
  fetch("/").catch(() => {});
})"""


def test_the_matcher(tmp_path, context):
    """viewer.js's own functions, imported in the viewer page under its policy."""
    reply = json.dumps({"answer": "24 V", "chunk_ids": ["prose:1"]})
    with make_app(tmp_path, FakeClient([reply])) as app:
        app.state.lib.set_settings(chat_model="fake-chat")
        add_doc(app, "prose", PROSE)
        with live(app) as base:
            viewer = open_source(context, cite(context, base, "24 V"))
            got = viewer.evaluate(MATCHER_CASES)
            assert violations(context, viewer) == []
            # The watch does see a violation: the viewer may fetch only the PDF.
            viewer.evaluate(BLOCKED_FETCH)
            assert any(v.startswith("connect-src") for v in violations(context, viewer))
    assert got["split"] == [0, 1, 2]  # one line over three items
    assert got["row"] == [0, 1, 2]  # a table row against its cells
    assert got["ligature"] == [0]  # the PDF's "fi" ligature is the excerpt's "fi"
    # Lines under 4 characters are not looked for, nor counted.
    assert got["short"] == {"hits": [], "chars": 0, "found": 0, "wanted": 0}
    assert got["repeated"] == [2, 3]  # the 3.3 after VDDA, not the one after VDD
    assert got["absent"] == []
    assert got["page"] == 1  # the rows' page, not the caption's (amendment 1)
    assert got["tie"] == 0  # a tie goes to the earliest page
