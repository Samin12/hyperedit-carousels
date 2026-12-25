// Photograph a web page, or one element or sentence on it, for a proof slide.
//
//   node shot.mjs <url> <out.png> --chrome <path> [--width 560] [--height N] [--css "sel" | --find "text"] [--js]
//
// Scripts are off unless --js: cookie banners and pop-ups never load, and most articles, repos and docs still
// render. It waits until a page without a video stands still (5 s at most), so nothing is caught fading in. When the
// picture is blank even then, it tries again with scripts on.
// Pictures are taken at 3x, so a phone-width column stays sharp on a 1080 px slide. Prints one JSON line:
// the page's title, the final address, what was photographed and its size. Needs Node 22+, no packages.

import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const args = process.argv.slice(2);
const opt = (n, d) => (args.includes(n) ? args[args.indexOf(n) + 1] : d);
const [url, out] = args;
const width = Number(opt("--width", 560)), css = opt("--css"), find = opt("--find");
let js = args.includes("--js");
const height = Number(opt("--height", Math.round(width * 1.0)));
const profile = mkdtempSync(join(tmpdir(), "carousel-shot-"));
const proc = spawn(opt("--chrome"), ["--headless", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
  "--hide-scrollbars", "--disable-gpu", "--force-color-profile=srgb", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const gone = new Promise((r) => proc.once("exit", r));
const finish = async (code, line) => {
  if (line) (code ? console.error : console.log)(line);
  proc.kill("SIGKILL");
  await Promise.race([gone, new Promise((r) => setTimeout(r, 1000))]);
  try { rmSync(profile, { recursive: true, force: true, maxRetries: 3 }); } catch {}
  process.exit(code);
};
setTimeout(() => finish(1, "shot: gave up after 45 s"), 45000).unref();

try {
  const wsUrl = await new Promise((res, rej) => {
    let buf = "";
    proc.stderr.on("data", (d) => { const m = (buf += d).match(/DevTools listening on (ws:\/\/\S+)/); if (m) res(m[1]); });
    proc.on("exit", () => rej(new Error("Chrome did not start")));
  });
  const ws = new WebSocket(wsUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error("no connection to Chrome")); });
  let id = 0;
  const pending = new Map(), waiting = [];
  ws.onmessage = ({ data }) => {
    const m = JSON.parse(data);
    if (m.id) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); }
    else for (const w of [...waiting]) if (w.method === m.method) { waiting.splice(waiting.indexOf(w), 1); w.res(m.params); }
  };
  const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
    pending.set(++id, { res, rej });
    ws.send(JSON.stringify({ id, method, params, sessionId }));
  });
  const event = (method, ms) => Promise.race([new Promise((res) => waiting.push({ method, res })), new Promise((r) => setTimeout(r, ms))]);
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const S = (m, p) => send(m, p, sessionId);
  const run = async (fn, ...a) => {
    const r = await S("Runtime.evaluate", { expression: `(${fn})(...${JSON.stringify(a)})`, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  await S("Page.enable");
  await S("Network.enable");
  await S("Network.setUserAgentOverride", { userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36", acceptLanguage: "en-US,en" });
  await S("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 3, mobile: false });
  let status = 0;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const open = async () => {
    await S("Emulation.setScriptExecutionDisabled", { value: !js });
    const first = event("Network.responseReceived", 20000).then((e) => { status = e?.response?.status ?? 0; });
    const loaded = event("Page.loadEventFired", 25000);
    const nav = await S("Page.navigate", { url });
    if (nav.errorText) throw new Error(`${url}: ${nav.errorText}`);
    await loaded;
    await first;
    await run(async () => { await document.fonts.ready; await Promise.all([...document.images].slice(0, 80).map((i) => i.decode().catch(() => {}))); });
    await run(() => { // no play bar over a video
      const s = new CSSStyleSheet();
      s.replaceSync("video::-webkit-media-controls { display: none !important }");
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, s];
    });
    if (js) await sleep(800); // let the page's own scripts settle
  };
  const findBox = (scroll) => css || find ? run((css, find, scroll) => {
    let el = css ? document.querySelector(css) : null;
    if (!el && find) {
      const flat = (t) => t.replace(/\s+/g, " ").trim().toLowerCase(), want = flat(find);
      const hits = [...document.body.querySelectorAll("*")].filter((e) => flat(e.textContent).includes(want) && e.getClientRects().length);
      el = hits.sort((a, b) => a.textContent.length - b.textContent.length)[0];
    }
    if (!el) return null;
    if (scroll) el.scrollIntoView({ block: "center", behavior: "instant" }); // some pages only show what has been scrolled to
    const r = el.getBoundingClientRect();
    return { x: r.x + scrollX, y: r.y + scrollY, width: r.width, height: r.height, text: el.innerText.trim().slice(0, 400) };
  }, css ?? null, find ?? null, scroll) : { x: 0, y: 0, width, height };
  let box, clip;
  // takes the picture and says whether there is anything on it (one flat colour is not proof of anything)
  const take = async (scroll) => {
    box = await findBox(scroll);
    for (let n = 0; !box && js && n < 12; n++) { await sleep(400); box = await findBox(scroll); } // its scripts may still be adding it
    if (!box) return finish(2, `shot: nothing on the page (status ${status}) matches ${css ? `--css ${css}` : `"${find}"`}${js ? "" : ". Try --js if the page needs scripts"}`);
    const pad = css || find ? 6 : 0;
    clip = { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad), width: box.width + pad * 2, height: Math.min(box.height + pad * 2, 2400), scale: 1 };
    const tries = await run(() => !!document.querySelector("video")) ? 1 : 12; // a page with a video never stands still
    let data, before;
    for (let n = 0; n < tries && (data !== before || !data); n++) {
      if (data) await sleep(400);
      before = data;
      ({ data } = await S("Page.captureScreenshot", { format: "png", captureBeyondViewport: true, clip }));
    }
    writeFileSync(out, Buffer.from(data, "base64"));
    return run(async (b64) => {
      const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      const c = new OffscreenCanvas(240, 240).getContext("2d");
      c.drawImage(await createImageBitmap(new Blob([bytes])), 0, 0, 240, 240);
      const d = c.getImageData(0, 0, 240, 240).data;
      let marks = 0;
      for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - d[0]) + Math.abs(d[i + 1] - d[1]) + Math.abs(d[i + 2] - d[2]) > 40) marks++;
      return marks > 40;
    }, data);
  };
  await open();
  let seen = await take(false);
  if (!seen) { await sleep(2500); seen = await take(true); }
  if (!seen && !js) { js = true; await open(); await take(true); await sleep(2500); seen = await take(true); }
  if (status >= 400) await finish(1, `shot: the page answered ${status}, so this is probably its error page and no proof; look at ${out} and try another address`);
  if (!seen) await finish(1, `shot: the picture is one flat colour, also with scripts on; look at ${out}, then try another part of the page with --find or --css`);
  const page = await run(() => ({ title: document.title, address: location.href }));
  await finish(0, JSON.stringify({ file: out, status, ...page, pixels: [Math.round(clip.width * 3), Math.round(clip.height * 3)], text: box.text }));
} catch (e) {
  await finish(1, "shot: " + e.message);
}
