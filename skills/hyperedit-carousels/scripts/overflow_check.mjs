// Overflow check for a built deck (build/index.html).
//
//   node overflow_check.mjs <build/index.html> --chrome <chrome path> [--json-out file] [--tolerance 2]
//                           [--sparse-cover 0.16] [--sparse-font 60] [--shots <dir>] [--quiet]
//                           [--fonts <hyperframes dist/deterministicFonts-*.js>]
//
// --shots also saves <dir>/slide-NN.png, each slide at its end state, from the same open page. One
// browser launch then does the check and the pictures (render.py uses this for stills).
// --fonts swaps system fonts (Arial, Georgia, ...) for the ones HyperFrames bundles, as its own snapshot does.
//
// Opens the page in HyperFrames' own Chrome (headless, over the DevTools protocol, no npm packages),
// seeks the GSAP timeline to the end state of each slide and reports, per slide:
//   - an element whose content is bigger than its box (scrollHeight > clientHeight, or width)
//   - text that sits outside the slide
//   - a word broken across two lines ("OUTLIE / R"); counted as overflow
//   - warning: text inside the bottom 120 px the Instagram UI covers, only on tall 9:16 decks
//     (reels, stories); a 4:5, 3:4 or square carousel has only the dots over it
//   - warning "sparse": visible text covers under 16% of the slide (each line = its width x its font
//     size; --sparse-cover) and its largest text is under 60 px (--sparse-font; and pictures cover under 25%), so the slide
//     probably needs a bigger layout
// Elements (or their ancestors) with data-allow-overflow / data-layout-allow-overflow are skipped;
// data-decor marks decoration that may sit in the bottom zone.
// Exit 0 = all OK, 3 = overflow found, 1 = could not run. Needs Node 22+ (built-in WebSocket).

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const args = process.argv.slice(2);
const opt = (name, dflt) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : dflt;
};
const page = args.find((a, i) => !a.startsWith("--") && !(i > 0 && args[i - 1].startsWith("--") && args[i - 1] !== "--quiet"));
const chrome = opt("--chrome");
const jsonOut = opt("--json-out");
const shots = opt("--shots");
const fontsModule = opt("--fonts");
const quiet = args.includes("--quiet");
const tol = Number(opt("--tolerance", "2"));
const IG_PX = 120;          // bottom px the Instagram UI covers on a reel / story
const TALL = 1.7;           // height / width at or above this = a 9:16 deck
// text area / slide area below this ... (0.16: the test deck's two near-empty reading slides
// measured 11.8% and 15.1%; full small-text slides measure 20%+)
const SPARSE_COVER = Number(opt("--sparse-cover", "0.16"));
const SPARSE_FONT = Number(opt("--sparse-font", "60"));  // ... and largest font below this (px) = sparse
const SPARSE_MEDIA = 0.25;  // ... unless pictures cover at least this much

if (!page || !chrome) {
  console.error("usage: node overflow_check.mjs <build/index.html> --chrome <path> [--json-out f] [--tolerance 2]");
  process.exit(1);
}
if (typeof WebSocket === "undefined") {
  console.error("overflow check needs Node 22+ (built-in WebSocket)");
  process.exit(1);
}

const profile = mkdtempSync(join(tmpdir(), "ct-overflow-"));

// ---- the page to open (its fonts are worked out while Chrome starts)
let html = readFileSync(resolve(page), "utf8");
const pageFile = (async () => {
  if (!fontsModule) return resolve(page);
  const say = [process.stdout.write, process.stderr.write];
  process.stdout.write = process.stderr.write = () => true; // it reports every font it reuses
  try {
    const { injectDeterministicFontFaces } = await import(pathToFileURL(resolve(fontsModule)).href);
    html = await injectDeterministicFontFaces(html);
  } finally { [process.stdout.write, process.stderr.write] = say; }
  html = html.replace(/<head>/i, `<head><base href="${pathToFileURL(dirname(resolve(page))).href}/">`);
  const file = join(profile, "page.html");
  writeFileSync(file, html);
  return file;
})().catch((e) => fail("could not work out the page's fonts: " + e.message));

// ---- launch Chrome
const proc = spawn(chrome, [
  "--headless", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
  "--no-default-browser-check", "--hide-scrollbars", "--allow-file-access-from-files",
  // Pictures must match `hyperframes snapshot`, so paint with its flags. Measuring alone needs no GPU.
  ...(shots ? ["--disable-checker-imaging", "--font-render-hinting=none", "--force-color-profile=srgb", "--force-device-scale-factor=1",
    "--ignore-gpu-blocklist", "--use-gl=angle", "--enable-gpu-rasterization",
    ...(process.platform === "darwin" ? ["--use-angle=metal"] : [])] : ["--disable-gpu"]),
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });

const gone = new Promise((r) => proc.once("exit", r));
const cleanup = async () => {
  try { proc.kill("SIGKILL"); } catch {}
  await Promise.race([gone, new Promise((r) => setTimeout(r, 1000))]);
  try { rmSync(profile, { recursive: true, force: true, maxRetries: 3 }); } catch {}
};
const fail = async (msg) => { console.error("overflow check: " + msg); await cleanup(); process.exit(1); };
setTimeout(() => fail("timed out"), 90000).unref();

const wsUrl = await new Promise((res, rej) => {
  let buf = "";
  proc.stderr.on("data", (d) => {
    buf += d.toString();
    const m = buf.match(/DevTools listening on (ws:\/\/\S+)/);
    if (m) res(m[1]);
  });
  proc.on("exit", (c) => rej(new Error("Chrome exited (" + c + "): " + buf.slice(-500))));
}).catch(async (e) => fail(e.message));

// ---- minimal CDP client
const ws = new WebSocket(wsUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error("websocket error")); }).catch((e) => fail(e.message));
let nextId = 1;
const pending = new Map();
const waiters = [];
ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    const { res, rej } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? rej(new Error(msg.error.message)) : res(msg.result);
  } else if (msg.method) {
    for (const w of waiters) if (w.method === msg.method) { waiters.splice(waiters.indexOf(w), 1); w.res(msg.params); break; }
  }
};
const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
  const id = nextId++;
  pending.set(id, { res, rej });
  ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
});
const waitFor = (method) => new Promise((res) => waiters.push({ method, res }));

const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
const S = (m, p) => send(m, p, sessionId);
const evaluate = async (expression) => {
  const r = await S("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};

await S("Page.enable");
await S("Runtime.enable");
const markup = html.match(/<div id="root"[^>]*>/)?.[0] ?? "";
const declared = (k) => Number(markup.match(new RegExp(`data-${k}="(\\d+)"`))?.[1]);
if (declared("width") && declared("height")) {
  await S("Emulation.setDeviceMetricsOverride", { width: declared("width"), height: declared("height"), deviceScaleFactor: 1, mobile: false });
}
if (shots) {
  // Chrome keeps the first scaled copy of a picture it paints. On a busy machine that could be one from the
  // middle of the entrance animation, so keep every slide hidden until POSE shows it in its end state.
  await S("Page.addScriptToEvaluateOnNewDocument", { source: `new MutationObserver((_, o) => {
    if (!document.head) return;
    const st = document.createElement("style");
    st.textContent = "#root > section.slide { visibility: hidden }";
    document.head.appendChild(st);
    o.disconnect();
  }).observe(document, { childList: true, subtree: true });` });
}
const loaded = waitFor("Page.loadEventFired");
await S("Page.navigate", { url: pathToFileURL(await pageFile).href });
await loaded;
await evaluate("document.fonts.ready.then(() => true)");
const info = await evaluate(`(() => {
  const r = document.getElementById("root");
  return { w: +r.dataset.width, h: +r.dataset.height, hasTl: !!(window.__timelines && window.__timelines.main),
    slides: [...document.querySelectorAll("#root > section.slide")].map(s => ({ n: +s.dataset.slide, layout: s.dataset.layout, start: +s.dataset.start, dur: +s.dataset.duration })) };
})()`);
if (!info.hasTl) await fail("the page registered no timeline at window.__timelines.main");
await S("Emulation.setDeviceMetricsOverride", { width: info.w, height: info.h, deviceScaleFactor: 1, mobile: false });
const IG = info.h / info.w >= TALL ? IG_PX : 0;
if (shots) {
  mkdirSync(shots, { recursive: true });
  // a picture that is still decoding would be photographed blank
  await evaluate("Promise.all([...document.images].map((i) => i.decode().catch(() => {}))).then(() => true)");
}
// The slide as a viewer gets it: only this one showing, 0.2 s before its window ends (build_deck's still_at).
const POSE = (index) => {
  const all = document.querySelectorAll("#root > section.slide"), s = all[index];
  all.forEach((x) => { x.style.visibility = x === s ? "visible" : "hidden"; });
  window.__timelines.main.seek(+s.dataset.start + +s.dataset.duration - 0.2, false);
  return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(true))));
};

const MEASURE = (index, tol, IG, SP) => {
  const s = document.querySelectorAll("#root > section.slide")[index];
  const tl = window.__timelines.main;
  tl.seek(+s.dataset.start + +s.dataset.duration - 0.05, false);
  document.querySelectorAll("#root > section.slide").forEach((x) => { x.style.visibility = x === s ? "visible" : "hidden"; });
  const R = s.getBoundingClientRect();
  const skip = (el) => el.closest("[data-allow-overflow],[data-layout-allow-overflow],[data-layout-ignore]");
  const label = (el) => {
    let t = el.tagName.toLowerCase();
    const cls = [...el.classList].filter((c) => c !== "clip").slice(0, 2);
    if (cls.length) t += "." + cls.join(".");
    const txt = el.textContent.replace(/\s+/g, " ").trim();
    return t + (txt ? ' "' + (txt.length > 48 ? txt.slice(0, 45) + "..." : txt) + '"' : "");
  };
  const visible = (el) => {
    for (let e = el; e && e !== s; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.display === "none" || cs.visibility === "hidden" || +cs.opacity === 0) return false;
    }
    return true;
  };
  const issues = [], warns = [];
  // Tight leading (line-height below the font's ascent + descent) lets glyph boxes stick out of
  // their line boxes; Chrome counts that in scrollHeight. That is a design choice, not overflow,
  // so allow (ascent + descent - line-height) / 2 for the biggest text inside an element.
  const slackCache = new Map();
  const slackOf = (el) => {
    const cs = getComputedStyle(el);
    const key = cs.font + "|" + cs.lineHeight;
    if (slackCache.has(key)) return slackCache.get(key);
    let slack = 0;
    const L = parseFloat(cs.lineHeight);
    if (Number.isFinite(L)) {
      // an inline span's box is the font's content area (ascent + descent), whatever the line-height
      const box = document.createElement("div");
      box.style.cssText = "position:absolute;left:0;top:0;visibility:hidden;white-space:nowrap";
      const p = document.createElement("span");
      p.textContent = "Hg";
      box.appendChild(p);
      el.appendChild(box);
      slack = Math.max(0, (p.getBoundingClientRect().height - L) / 2);
      box.remove();
    }
    slackCache.set(key, slack);
    return slack;
  };
  const subtreeSlack = (el) => {
    let m = 0;
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) if (w.currentNode.nodeValue.trim()) m = Math.max(m, slackOf(w.currentNode.parentElement));
    return Math.ceil(m);
  };
  // 1. content bigger than its box
  const boxHits = [];
  for (const el of [s, ...s.querySelectorAll("*")]) {
    if (skip(el) || !el.textContent.trim() || !visible(el)) continue;
    if (el.clientHeight === 0 && el.clientWidth === 0) continue;
    let dy = el.scrollHeight - el.clientHeight;
    const dx = el.scrollWidth - el.clientWidth;
    if (dy > tol) dy -= subtreeSlack(el);
    if (dy > tol || dx > tol) boxHits.push({ el, dy, dx });
  }
  for (const h of boxHits) {
    if (boxHits.some((o) => o !== h && h.el.contains(o.el))) continue; // report the innermost
    const parts = [];
    if (h.dy > tol) parts.push(`${h.dy}px too tall`);
    if (h.dx > tol) parts.push(`${h.dx}px too wide`);
    if (h.el === s) issues.push({ kind: "box", element: "slide content", px: Math.max(h.dy, h.dx), detail: `does not fit the layout's area (inside its padding): ${parts.join(", ")}` });
    else issues.push({ kind: "box", element: label(h.el), px: Math.max(h.dy, h.dx), detail: `overflows its box: ${parts.join(", ")}` });
  }
  // 2. text outside the slide, 3. text in the IG bottom zone
  const seen = new Map(), zone = new Map();
  const walker = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const n = walker.currentNode, el = n.parentElement;
    if (!n.nodeValue.trim() || skip(el) || !visible(el)) continue;
    const range = document.createRange();
    range.selectNodeContents(n);
    for (const r of range.getClientRects()) {
      if (r.width < 1 || r.height < 1) continue;
      const out = Math.max(R.left - r.left, r.right - R.right, R.top - r.top, r.bottom - R.bottom);
      if (out > tol) seen.set(el, Math.max(seen.get(el) || 0, Math.ceil(out)));
      const into = r.bottom - (R.bottom - IG);
      if (IG > 0 && into > tol && !el.closest("[data-decor]")) zone.set(el, Math.max(zone.get(el) || 0, Math.ceil(into)));
    }
  }
  for (const [el, px] of seen) issues.push({ kind: "slide", element: label(el), px, detail: `text runs ${px}px outside the slide` });
  for (const [el, px] of zone) warns.push({ kind: "ig-zone", element: label(el), px, detail: `text reaches ${px}px into the bottom ${IG}px (Instagram's UI covers it)` });

  // 4. a word broken across lines (overflow-wrap: anywhere / break-word, or a too-narrow box).
  //    Break chances after a hyphen, dash or slash are fine, so those split words first.
  const broken = new Map();
  const ww = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
  const lineTops = (range) => {
    const rs = [...range.getClientRects()].filter((r) => r.width >= 1 && r.height >= 1);
    return { rs, h: rs.length ? Math.min(...rs.map((r) => r.height)) : 0 };
  };
  while (ww.nextNode()) {
    const n = ww.currentNode, el = n.parentElement, text = n.nodeValue;
    if (!text.trim() || skip(el) || !visible(el)) continue;
    const re = /[^\s\-\u2010-\u2015\/]+[\-\u2010-\u2015\/]?/g;
    let m;
    while ((m = re.exec(text))) {
      if (m[0].replace(/[\-\u2010-\u2015\/]$/, "").length < 2) continue;
      const range = document.createRange();
      range.setStart(n, m.index);
      range.setEnd(n, m.index + m[0].length);
      const { rs, h } = lineTops(range);
      if (rs.length < 2) continue;
      const tops = rs.map((r) => r.top);
      if (Math.max(...tops) - Math.min(...tops) <= h * 0.5) continue;
      // where does it break? walk the characters
      let out = "", lastTop = null;
      for (let i = 0; i < m[0].length; i++) {
        const cr = document.createRange();
        cr.setStart(n, m.index + i);
        cr.setEnd(n, m.index + i + 1);
        const r = [...cr.getClientRects()].find((x) => x.width >= 0.5) || cr.getBoundingClientRect();
        if (lastTop !== null && r.top - lastTop > h * 0.5) out += " / ";
        lastTop = r.top;
        out += m[0][i];
      }
      if (!broken.has(el)) broken.set(el, []);
      broken.get(el).push(out);
    }
  }
  for (const [el, words] of broken) issues.push({ kind: "word-break", element: label(el), px: 0,
    detail: `breaks inside a word: "${words.slice(0, 3).join('", "')}" (make the text smaller or shorter, or the box wider; never overflow-wrap: anywhere on display text)` });

  // 5. sparse: little text, all of it small, and no big picture
  let textArea = 0, maxFont = 0, mediaArea = 0;
  const slideArea = R.width * R.height;
  const clipArea = (r) => Math.max(0, Math.min(r.right, R.right) - Math.max(r.left, R.left)) *
                          Math.max(0, Math.min(r.bottom, R.bottom) - Math.max(r.top, R.top));
  const tw = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
  while (tw.nextNode()) {
    const n = tw.currentNode, el = n.parentElement;
    if (!n.nodeValue.trim() || !visible(el)) continue;
    const fs = parseFloat(getComputedStyle(el).fontSize) || 0;
    maxFont = Math.max(maxFont, fs);
    const range = document.createRange();
    range.selectNodeContents(n);
    // each line counts as its width x the font size (the em box), so a font's tall ascenders or
    // loose line metrics don't make the same text "cover" more of the page
    for (const r of range.getClientRects()) {
      const a = clipArea(r);
      if (a > 0 && r.height > 0) textArea += a * Math.min(1, fs / r.height);
    }
  }
  for (const el of [s, ...s.querySelectorAll("*")]) {
    if (!visible(el)) continue;
    const tag = el.tagName.toLowerCase();
    const bgImg = getComputedStyle(el).backgroundImage;
    if (["img", "video", "svg", "canvas", "picture", "iframe"].includes(tag) || (bgImg && bgImg !== "none" && !bgImg.startsWith("linear-gradient") && !bgImg.startsWith("radial-gradient"))) {
      mediaArea += clipArea(el.getBoundingClientRect());
    }
  }
  if (s.classList.contains("has-bg-video")) mediaArea = slideArea;
  const cover = textArea / slideArea, media = mediaArea / slideArea;
  const sparse = cover < SP.cover && maxFont < SP.font && media < SP.media;
  if (sparse) warns.push({ kind: "sparse", element: "slide", px: 0, cover: +cover.toFixed(3), maxFont: Math.round(maxFont),
    detail: `sparse: text covers ${(cover * 100).toFixed(1)}% of the slide and its largest text is ${Math.round(maxFont)}px; ` +
            `the page will look empty on a phone. Use a bigger layout (e.g. statement) or bigger type` });
  document.querySelectorAll("#root > section.slide").forEach((x) => { x.style.visibility = ""; });
  return { issues, warns, stats: { textCover: +cover.toFixed(3), maxFont: Math.round(maxFont), mediaCover: +media.toFixed(3) } };
};

const results = [];
let bad = 0, sparseN = 0;
const SP = { cover: SPARSE_COVER, font: SPARSE_FONT, media: SPARSE_MEDIA };
console.log(`overflow check: end state of each slide, ${info.w}x${info.h}`);
if (!quiet) console.log(IG ? `  bottom ${IG}px checked (a 9:16 reel/story: Instagram's UI covers it)`
               : `  bottom zone not checked (not 9:16: a carousel only has the dots over it)`);
for (let i = 0; i < info.slides.length; i++) {
  const sl = info.slides[i];
  const r = await evaluate(`(${MEASURE.toString()})(${i}, ${tol}, ${IG}, ${JSON.stringify(SP)})`);
  if (r.warns.some((x) => x.kind === "sparse")) sparseN++;
  const name = `slide ${String(sl.n).padStart(2, "0")}  ${(sl.layout || "").padEnd(8)}`;
  if (!r.issues.length) { if (!quiet) console.log(`  ${name} OK`); }
  else {
    bad++;
    console.log(`  ${name} OVERFLOW`);
  }
  for (const x of r.issues) console.log(`      ${x.element}: ${x.detail}`);
  for (const x of r.warns) console.log(`      warning: ${x.element}: ${x.detail}`);
  if (shots) {
    await evaluate(`(${POSE.toString()})(${i})`);
    const { data } = await S("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
    writeFileSync(join(shots, `slide-${String(sl.n).padStart(2, "0")}.png`), Buffer.from(data, "base64"));
  }
  results.push({ slide: sl.n, layout: sl.layout, ok: r.issues.length === 0, issues: r.issues, warnings: r.warns, stats: r.stats });
}
const sparseNote = sparseN ? ` (${sparseN} sparse slide warning${sparseN > 1 ? "s" : ""})` : "";
console.log((bad ? `overflow check: ${bad} slide(s) overflow` : "overflow check: all slides OK") + sparseNote);
if (jsonOut) writeFileSync(jsonOut, JSON.stringify({ size: [info.w, info.h], bottom_zone_px: IG, slides: results }, null, 2));
ws.close();
await cleanup();
process.exit(bad ? 3 : 0);
