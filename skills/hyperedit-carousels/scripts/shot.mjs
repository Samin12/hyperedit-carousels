// Photograph a web page, or one element or sentence on it, for a proof slide.
//
//   node shot.mjs <url> <out.png> --chrome <path> [--width 560] [--height N] [--css "sel" | --find "text"] [--js]
//
// Scripts are off unless --js: cookie banners and pop-ups never load, and most articles, repos and docs still
// render. Pictures are taken at 3x, so a phone-width column stays sharp on a 1080 px slide. Prints one JSON line:
// the page's title, the final address, what was photographed and its size. Needs Node 22+, no packages.

import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const args = process.argv.slice(2);
const opt = (n, d) => (args.includes(n) ? args[args.indexOf(n) + 1] : d);
const [url, out] = args;
const width = Number(opt("--width", 560)), css = opt("--css"), find = opt("--find"), js = args.includes("--js");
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
  await S("Emulation.setScriptExecutionDisabled", { value: !js });
  await S("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 3, mobile: false });
  let status = 0;
  const first = event("Network.responseReceived", 20000).then((e) => { status = e?.response?.status ?? 0; });
  const loaded = event("Page.loadEventFired", 25000);
  const nav = await S("Page.navigate", { url });
  if (nav.errorText) throw new Error(`${url}: ${nav.errorText}`);
  await loaded;
  await first;
  await run(async () => { await document.fonts.ready; await Promise.all([...document.images].slice(0, 80).map((i) => i.decode().catch(() => {}))); });
  if (js) await new Promise((r) => setTimeout(r, 800)); // let the page's own scripts settle
  const box = css || find ? await run((css, find) => {
    let el = css ? document.querySelector(css) : null;
    if (!el && find) {
      const flat = (t) => t.replace(/\s+/g, " ").trim().toLowerCase(), want = flat(find);
      const hits = [...document.body.querySelectorAll("*")].filter((e) => flat(e.textContent).includes(want) && e.getClientRects().length);
      el = hits.sort((a, b) => a.textContent.length - b.textContent.length)[0];
    }
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: r.x + scrollX, y: r.y + scrollY, width: r.width, height: r.height, text: el.innerText.trim().slice(0, 400) };
  }, css ?? null, find ?? null) : { x: 0, y: 0, width, height };
  if (!box) await finish(2, `shot: nothing on the page (status ${status}) matches ${css ? `--css ${css}` : `"${find}"`}${js ? "" : ". Try --js if the page needs scripts"}`);
  const pad = css || find ? 6 : 0;
  const clip = { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad), width: box.width + pad * 2, height: Math.min(box.height + pad * 2, 2400), scale: 1 };
  const { data } = await S("Page.captureScreenshot", { format: "png", captureBeyondViewport: true, clip });
  writeFileSync(out, Buffer.from(data, "base64"));
  if (status >= 400) await finish(1, `shot: the page answered ${status}, so this is probably its error page and no proof; look at ${out} and try another address`);
  const page = await run(() => ({ title: document.title, address: location.href }));
  await finish(0, JSON.stringify({ file: out, status, ...page, pixels: [Math.round(clip.width * 3), Math.round(clip.height * 3)], text: box.text }));
} catch (e) {
  await finish(1, "shot: " + e.message);
}
