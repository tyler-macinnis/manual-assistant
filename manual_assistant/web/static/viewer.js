// The source viewer: draws the cited page with PDF.js and highlights the cited lines.
// Text reaches the page only through PDF.js's text layer and textContent.
import { getDocument, GlobalWorkerOptions, TextLayer } from "/static/pdf.min.mjs";

GlobalWorkerOptions.workerSrc = "/static/pdf.worker.min.mjs";

// ingest's _norm plus NFKC, so a ligature in the PDF matches the letters in the excerpt.
function norm(text) {
  return text.normalize("NFKC").toLowerCase().replace(/[^a-z0-9]/g, "");
}

// Which text items hold the passage's lines. Separators and spaces vanish on both sides, so
// a table row "1 | VDD | Supply" matches its cells. A line is looked for after the previous
// match first, so a repeated value lands on the cited row. Lines under 4 characters are
// skipped, as ingest skips them. chars, found and wanted say how much matched.
export function findPassage(items, lines) {
  let text = "";
  const owner = [];
  items.forEach((item, i) => {
    const n = norm(item);
    text += n;
    for (let k = 0; k < n.length; k++) owner.push(i);
  });
  const hits = new Set();
  let from = 0;
  let chars = 0;
  let found = 0;
  let wanted = 0;
  for (const line of lines) {
    const key = norm(line);
    if (key.length < 4) continue;
    wanted++;
    let at = text.indexOf(key, from);
    if (at < 0) at = text.indexOf(key);
    if (at < 0) continue;
    found++;
    chars += key.length;
    for (let j = at; j < at + key.length; j++) hits.add(owner[j]);
    from = at + key.length;
  }
  return { hits: [...hits].sort((a, b) => a - b), chars, found, wanted };
}

// The page that matches the most characters, the earliest on a tie: a table piece repeats
// its caption and header, which also match the page they first appeared on.
export function bestPage(pages, lines) {
  return pages
    .map((items, index) => ({ index, ...findPassage(items, lines) }))
    .reduce((best, page) => (page.chars > best.chars ? page : best));
}

const SAID = {
  all: (n) => `The passage is highlighted on page ${n}.`,
  part: (n) => `Part of the passage is highlighted on page ${n}.`,
  none: (n) =>
    `The cited lines were not found in the text of page ${n}, so nothing is highlighted. ` +
    "They are shown above.",
  scan: (n, last) =>
    `Page ${n} is a scan, read by a model, so nothing can be highlighted. The cited lines are ` +
    "shown above. To check them, or if the page looks blank here, use Open in the browser's viewer." +
    (last > n ? ` The cited text runs on to page ${last}.` : ""),
};

async function show(root) {
  const plain = document.getElementById("plain");
  const link = new URL(plain.href);
  const first = Number(root.dataset.first);
  const last = Number(root.dataset.last);
  const lines = document.getElementById("passage").textContent.split("\n");
  // No XFA forms, and no wasm decoders, which the page's policy would refuse anyway.
  const pdf = await getDocument({
    url: link.pathname + link.search,
    enableXfa: false,
    useWasm: false,
  }).promise;
  const contents = [];
  for (let p = first; p <= Math.min(last, pdf.numPages); p++) {
    contents.push(await (await pdf.getPage(p)).getTextContent());
  }
  const best = bestPage(
    contents.map((c) => c.items.map((item) => item.str)),
    lines,
  );
  const number = first + best.index;
  // The browser's viewer opens at the page shown here.
  plain.setAttribute("href", `${link.pathname}${link.search}#page=${number}`);
  const page = await pdf.getPage(number);
  const content = contents[best.index];

  const box = document.getElementById("page");
  const scale = Math.min(2, box.clientWidth / page.getViewport({ scale: 1 }).width);
  const viewport = page.getViewport({ scale });
  const ratio = window.devicePixelRatio || 1;
  const canvas = document.createElement("canvas");
  canvas.width = Math.floor(viewport.width * ratio);
  canvas.height = Math.floor(viewport.height * ratio);
  canvas.style.width = `${viewport.width}px`;
  canvas.style.height = `${viewport.height}px`;
  box.style.setProperty("--total-scale-factor", scale);
  box.append(canvas);
  await page.render({
    canvas,
    viewport,
    transform: ratio === 1 ? null : [ratio, 0, 0, ratio, 0, 0],
  }).promise;

  const layer = document.createElement("div");
  layer.className = "textLayer";
  box.append(layer);
  const text = new TextLayer({ textContentSource: content, container: layer, viewport });
  await text.render();
  // One span per text item, in order (PDF.js 6.5). Should that ever change, the indexes
  // would mark the wrong text, so nothing is marked instead.
  const hits = text.textDivs.length === content.items.length ? best.hits : [];
  for (const i of hits) text.textDivs[i].classList.add("passage");
  let outcome = "scan" in root.dataset ? "scan" : "none";
  if (hits.length) outcome = best.found === best.wanted ? "all" : "part";
  document.getElementById("status").textContent = SAID[outcome](number, last);
  document.querySelector(".passage")?.scrollIntoView({ block: "center" });
  root.dataset.done = outcome;
}

const root = document.getElementById("viewer");
if (root) {
  show(root).catch((error) => {
    document.getElementById("status").textContent =
      "This page could not be shown. Use the browser's viewer.";
    console.error(error);
    root.dataset.done = "error";
  });
}
