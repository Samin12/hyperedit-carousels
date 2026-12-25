#!/usr/bin/env python3
"""Build a post's deck.json into a HyperFrames project (post/build/).

    python build_deck.py <post_dir> [--brand <brand_dir>] [--only 3] [--check]

Reads <post>/deck.json and the brand's layouts/*.html, layouts/*.css (layouts.css
first), tokens.css and fonts/. A <post>/post.css is added last, for this post only. Writes <post>/build/: index.html (one root composition,
one section per slide), hyperframes.json, package.json, manifest.json, the
post assets the slides use, the brand's fonts and tokens, and vendor/gsap.min.js.

--check also runs HyperFrames lint and the overflow check (overflow_check.mjs)
at the end state of every slide.

The page sets --safe-bottom (120px on a 9:16 deck, else 0px) for layouts' CSS, and
runs data-fit="<max lines>" (shrink text until it fits, never breaking a word).

Exit codes: 0 ok, 1 build error (message says what), 2 bad arguments,
3 built fine but --check found overflow or lint errors.
Python 3.9+, standard library only.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

HF_PKG = "hyperframes@0.9.13"
HERE = Path(__file__).resolve().parent
EDITOR = HERE.parent
STARTER = EDITOR / "brand"
VENDOR_GSAP = EDITOR / "vendor" / "gsap.min.js"
FPS = 30
IG_BOTTOM = 120  # px at the bottom the Instagram UI covers on a 9:16 reel / story
TALL = 1.7       # height / width at or above this is a 9:16 deck (only those get the bottom zone)

ANIMS = {"rise", "fade", "pop", "wipe", "type", "grow", "count"}
ANIM_DEFAULT_DUR = {"rise": 0.7, "fade": 0.6, "pop": 0.5, "wipe": 0.7, "grow": 0.9, "count": 1.0, "type": None}
VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v"}
LINT_IGNORE = {"nested_structure_needs_subcomposition"}


class BuildError(Exception):
    pass


def warn(msg: str) -> None:
    print(f"  warning: {msg}", file=sys.stderr)


def note(msg: str) -> None:
    print(f"  note: {msg}")


# ---------------------------------------------------------------- tiny HTML scanner

TAG_RE = re.compile(
    r"<!--.*?-->|<(/?)([a-zA-Z][a-zA-Z0-9:-]*)((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.S
)
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def _attr(attrs: str, name: str):
    """Value of attribute `name` in an attribute string, '' if present without value, None if absent."""
    m = re.search(r"(?:^|\s)" + re.escape(name) + r"(?:\s*=\s*(\"([^\"]*)\"|'([^']*)'|([^\s>\"']+)))?(?=[\s/>]|$)", attrs)
    if not m:
        return None
    if m.group(1) is None:
        return ""
    return next(g for g in (m.group(2), m.group(3), m.group(4)) if g is not None)


def _drop_attr(attrs: str, name: str) -> str:
    return re.sub(r"\s" + re.escape(name) + r"(?:\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>\"']+))?(?=[\s/>]|$)", "", attrs)


def element_end(s: str, start: int) -> int:
    """`start` is the '<' of an opening tag. Returns the index just past its matching close tag."""
    first = TAG_RE.match(s, start)
    if not first or first.group(0).startswith("<!--") or first.group(1):
        raise BuildError(f"internal: no opening tag at {start}")
    name = first.group(2).lower()
    if name in VOID or first.group(3).rstrip().endswith("/"):
        return first.end()
    depth = 0
    for m in TAG_RE.finditer(s, start):
        if m.group(0).startswith("<!--"):
            continue
        n = m.group(2).lower()
        if n in VOID or (not m.group(1) and m.group(3).rstrip().endswith("/")):
            continue
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return m.end()
    raise BuildError(f"unclosed <{name}> in layout (check the HTML is well formed)")


def in_tag(s: str, pos: int) -> bool:
    """True when position `pos` sits inside a tag (an attribute value), not in text."""
    return s.rfind("<", 0, pos) > s.rfind(">", 0, pos)


def opening_tags(s: str, attr: str):
    """Yield (match) for every opening tag carrying attribute `attr`."""
    for m in TAG_RE.finditer(s):
        if m.group(0).startswith("<!--") or m.group(1):
            continue
        if _attr(m.group(3), attr) is not None:
            yield m


# ---------------------------------------------------------------- field values

def present(v) -> bool:
    """Whether a value counts as given, for a slide's fields and a list item's alike: false, null and empty do not, 0 does."""
    return v is not None and v is not False and v not in ("", [], {})


class Fields:
    def __init__(self, fields: dict, where: str):
        self.f = fields
        self.where = where
        self.used: set[str] = set()

    def has(self, path: str) -> bool:
        try:
            return present(self._get(path))
        except KeyError:
            return False

    def get(self, path: str, what: str):
        try:
            v = self._get(path)
        except KeyError:
            raise BuildError(f"{self.where}: the layout uses {what} but deck.json gives no field '{path}'")
        if v is None:
            raise BuildError(f"{self.where}: the layout uses {what} but field '{path}' is null")
        return v

    def _get(self, path: str):
        self.used.add(path.split(".")[0])
        cur = self.f
        for part in path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                raise KeyError(path)
        return cur


def _inline(p: str) -> str:
    p = " ".join(p.split())  # single newlines and runs of spaces become one space
    p = p.replace("\\*", "\x00")
    p = html.escape(p, quote=True)
    p = re.sub(r"\*\*\*(.+?)\*\*\*", r"<b><em>\1</em></b>", p)
    p = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", p)
    p = re.sub(r"\*(?!\s)(.+?)(?<!\s)\*", r"<em>\1</em>", p)
    return p.replace("\x00", "*")


def format_text(value) -> str:
    """deck.json text -> HTML: *em* (accent), **bold**, blank line = new <p>, everything else escaped."""
    s = str(value).replace("\r\n", "\n")
    paras = [p for p in re.split(r"\n[ \t]*\n", s.strip()) if p.strip()]
    if len(paras) <= 1:
        return _inline(paras[0]) if paras else ""
    return "".join(f"<p>{_inline(p)}</p>" for p in paras)


def plain_attr(value) -> str:
    """deck.json text for use inside an attribute: markers stripped, escaped."""
    s = " ".join(str(value).split()).replace("\\*", "\x00").replace("*", "").replace("\x00", "*")
    return html.escape(s, quote=True)


# ---------------------------------------------------------------- template engine

PH_RE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")


class Slide:
    def __init__(self, n: int, layout: str, fields: dict, ctx: "Build"):
        self.n = n
        self.layout = layout
        self.where = f"slide {n} ({layout})"
        self.fields = Fields(fields, self.where)
        self.ctx = ctx

    # data-if / data-if-not --------------------------------------------------
    def apply_conditions(self, s: str, has) -> str:
        """Remove elements whose data-if field is empty / data-if-not field is present.
        `has(key)` answers presence; keys it cannot answer (returns None) are left for a later pass."""
        pos = 0
        while True:
            hit = None
            for m in TAG_RE.finditer(s, pos):
                if m.group(0).startswith("<!--") or m.group(1):
                    continue
                for a in ("data-if", "data-if-not"):
                    key = _attr(m.group(3), a)
                    if key is not None:
                        ok = has(key.strip())
                        if ok is not None:
                            hit = (m, a, ok)
                            break
                if hit:
                    break
            if not hit:
                return s
            m, a, ok = hit
            keep = ok if a == "data-if" else not ok
            if keep:
                new_tag = f"<{m.group(2)}{_drop_attr(m.group(3), a)}>"
                s = s[: m.start()] + new_tag + s[m.end():]
                pos = m.start()
            else:
                end = element_end(s, m.start())
                s = s[: m.start()] + s[end:]
                pos = m.start()

    # {{list:field}} -----------------------------------------------------------
    def expand_lists(self, s: str) -> str:
        while True:
            m = re.search(r"\{\{\s*list:\s*([^{}\s]+)\s*\}\}", s)
            if not m:
                return s
            key = m.group(1)
            items = self.fields.get(key, "{{list:%s}}" % key)
            if not isinstance(items, list):
                raise BuildError(f"{self.where}: {{{{list:{key}}}}} needs a list, got {type(items).__name__}")
            token_in_tag = in_tag(s, m.start())
            # remove the token (in an attribute it leaves an empty value behind, harmless)
            s = s[: m.start()] + s[m.end():]
            # the template: the data-each element whose tag holds the token, else the first one after it
            tpl = None
            if token_in_tag:
                lt = s.rfind("<", 0, m.start())
                tm = TAG_RE.match(s, lt)
                if tm and _attr(tm.group(3), "data-each") is not None:
                    tpl = tm
            if tpl is None:
                for tm in opening_tags(s[m.start():], "data-each"):
                    tpl = TAG_RE.match(s, m.start() + tm.start())
                    break
            if tpl is None:
                raise BuildError(f"{self.where}: {{{{list:{key}}}}} has no element marked data-each after it")
            start, end = tpl.start(), element_end(s, tpl.start())
            template = s[start:end]
            stagger = _attr(tpl.group(3), "data-stagger")
            stagger_f = float(stagger) if stagger not in (None, "") else 0.0
            out = []
            for i, item in enumerate(items):
                inst = self._instance(template, item, i, key, stagger_f)
                out.append(inst)
            s = s[:start] + "".join(out) + s[end:]

    def _instance(self, template: str, item, i: int, key: str, stagger: float) -> str:
        where = f"{self.where} {key}[{i}]"
        # mark the copy: data-each -> data-i
        tm = TAG_RE.match(template, 0)
        attrs = _drop_attr(_drop_attr(tm.group(3), "data-each"), "data-stagger")
        inst = f"<{tm.group(2)}{attrs} data-i=\"{i}\">" + template[tm.end():]

        def item_has(k: str):
            if not k.startswith("."):
                return None
            if k == ".":
                return present(item)
            return isinstance(item, dict) and present(item.get(k[1:]))

        inst = self.apply_conditions(inst, item_has)

        def item_val(k: str, what: str):
            if k == ".":
                if isinstance(item, (dict, list)):
                    raise BuildError(f"{where}: item is an object; the layout's {what} needs a plain text item (use {{{{.key}}}})")
                return item
            if not isinstance(item, dict):
                raise BuildError(f"{where}: item is text but the layout's {what} reads key '{k[1:]}' (give objects)")
            if item.get(k[1:]) is None:
                raise BuildError(f"{where}: the layout uses {what} but the item has no '{k[1:]}'")
            return item[k[1:]]

        def sub(m):
            expr = m.group(1).strip()
            if expr.startswith("img:."):
                return self.ctx.asset(item_val(expr[4:], "{{%s}}" % expr), where, expr[4:])
            if expr.startswith("."):
                v = item_val(expr, "{{%s}}" % expr)
                return plain_attr(v) if in_tag(inst, m.start()) else format_text(v)
            return m.group(0)  # slide-level placeholder, filled later

        inst = PH_RE.sub(sub, inst)
        if stagger:
            inst = re.sub(r"(\sdata-at\s*=\s*\")([0-9.]+)(\")",
                          lambda m: f"{m.group(1)}{float(m.group(2)) + i * stagger:.3f}{m.group(3)}", inst)
        return inst

    # whole slide --------------------------------------------------------------
    def render(self, layout_html: str, start: float, seconds: float, track: int) -> tuple[str, str | None]:
        s = re.sub(r"<!--.*?-->", "", layout_html, flags=re.S).strip()
        f = self.fields
        # values the deck may leave out: data-defaults='{...}' on the layout's <section>, and the slide number
        first = TAG_RE.match(s, 0)
        defaults = _attr(first.group(3), "data-defaults") if first and not first.group(1) else None
        if defaults:
            try:
                f.f = {**json.loads(defaults), **f.f}
            except ValueError:
                raise BuildError(f"layout '{self.layout}': data-defaults is not valid JSON: {defaults}")
            f.used.update(json.loads(defaults))
            s = f"<{first.group(2)}{_drop_attr(first.group(3), 'data-defaults')}>" + s[first.end():]
        if "{{num}}" in s and "num" not in f.f:
            f.f = {**f.f, "num": f"{self.n - 1:02d}"}
        s = self.apply_conditions(s, lambda k: None if k.startswith(".") else f.has(k))
        s = self.expand_lists(s)

        def sub(m):
            expr = m.group(1).strip()
            if expr.startswith("img:"):
                key = expr[4:].strip()
                return self.ctx.asset(f.get(key, "{{%s}}" % expr), self.where, key)
            if expr.startswith("list:"):
                raise BuildError(f"{self.where}: stray {{{{{expr}}}}}")
            if not expr or not re.fullmatch(r"[A-Za-z_][\w-]*(\.[\w-]+)*", expr):
                raise BuildError(f"{self.where}: unknown placeholder {{{{{expr}}}}} in layout '{self.layout}'")
            v = f.get(expr, "{{%s}}" % expr)
            if isinstance(v, (list, dict)):
                raise BuildError(f"{self.where}: field '{expr}' is a {type(v).__name__}; "
                                 f"the layout's {{{{{expr}}}}} needs text (lists go through {{{{list:{expr}}}}})")
            return plain_attr(v) if in_tag(s, m.start()) else format_text(v)

        s = PH_RE.sub(sub, s)
        left = PH_RE.search(s)
        if left:
            raise BuildError(f"{self.where}: placeholder {left.group(0)} left over (items outside a data-each?)")

        # the root section
        m = TAG_RE.match(s, 0)
        if not m or m.group(1) or m.group(2).lower() != "section":
            raise BuildError(f"layout '{self.layout}': must be ONE <section class=\"slide l-{self.layout}\"> root")
        if element_end(s, 0) != len(s):
            raise BuildError(f"layout '{self.layout}': content after the root </section>; a layout is one <section>")
        attrs = m.group(3)
        cls = _attr(attrs, "class") or ""
        if "slide" not in cls.split():
            raise BuildError(f"layout '{self.layout}': the root <section> needs class=\"slide l-{self.layout}\"")
        bg_video = _attr(attrs, "data-bg-video")
        attrs = _drop_attr(_drop_attr(_drop_attr(attrs, "class"), "id"), "data-bg-video")
        classes = cls.split() + ["clip"] + (["has-bg-video"] if bg_video else [])
        sid = f"s{self.n:02d}"
        root = (f"<section id=\"{sid}\" class=\"{' '.join(classes)}\" data-slide=\"{self.n}\" "
                f"data-layout=\"{html.escape(self.layout)}\" data-start=\"{start:g}\" data-duration=\"{seconds:g}\" "
                f"data-track-index=\"{track}\"{attrs}>")
        s = root + s[m.end():]

        video = None
        if bg_video is not None:
            if not bg_video:
                raise BuildError(f"{self.where}: data-bg-video is empty")
            if Path(bg_video).suffix.lower() not in VIDEO_EXT:
                warn(f"{self.where}: data-bg-video '{bg_video}' does not look like a video file")
            video = (f"<video id=\"{sid}-bg\" class=\"bgv\" src=\"{bg_video}\" muted loop playsinline "
                     f"data-start=\"{start:g}\" data-duration=\"{seconds:g}\" data-track-index=\"0\"></video>")

        self._check_anims(s, seconds)
        for k in self.fields.f:
            if k not in self.fields.used:
                warn(f"{self.where}: field '{k}' is given but the layout does not use it")
        return s, video

    def _check_anims(self, s: str, seconds: float) -> None:
        for m in opening_tags(s, "data-anim"):
            a = m.group(3)
            kind = (_attr(a, "data-anim") or "").strip()
            if kind not in ANIMS:
                raise BuildError(f"{self.where}: data-anim=\"{kind}\" is not one of {'|'.join(sorted(ANIMS))}")
            for k in ("data-at", "data-dur"):
                v = _attr(a, k)
                if v is not None:
                    try:
                        float(v)
                    except ValueError:
                        raise BuildError(f"{self.where}: {k}=\"{v}\" is not a number of seconds")
            at = float(_attr(a, "data-at") or 0)
            dur = _attr(a, "data-dur")
            dur = float(dur) if dur else (ANIM_DEFAULT_DUR.get(kind) or 0)
            if at + dur > seconds - 0.25:
                warn(f"{self.where}: a '{kind}' animation ends at {at + dur:.2f}s, after the still is taken "
                     f"({seconds - 0.25:.2f}s); it will not have finished")


# ---------------------------------------------------------------- build

BASE_CSS = """
*, *::before, *::after { box-sizing: border-box; }
html, body { margin: 0; padding: 0; width: %(w)dpx; height: %(h)dpx; overflow: hidden; background: var(--bg, #fff); }
:root { --w: %(w)dpx; --h: %(h)dpx; --safe-bottom: %(safe)dpx; }
#root { position: relative; width: 100%%; height: 100%%; overflow: hidden; background: var(--bg, #fff); }
#root > .slide { position: absolute; left: 0; top: 0; width: var(--w); height: var(--h); margin: 0; overflow: hidden; }
#root > .bgv { position: absolute; left: 0; top: 0; width: var(--w); height: var(--h); object-fit: cover; }
#root > .slide.has-bg-video { background: transparent !important; }
.slide img { display: block; }
"""

RUNTIME_JS = r"""
(function () {
  window.__timelines = window.__timelines || {};
  var tl = gsap.timeline({ paused: true });
  var DEF = __DEFAULTS__;
  var slides = Array.prototype.slice.call(document.querySelectorAll("#root > section.slide"));

  // data-scale: numbers in the same slide become --scale 0..1 against the largest one
  slides.forEach(function (s) {
    var els = Array.prototype.slice.call(s.querySelectorAll("[data-scale]"));
    var nums = els.map(function (el) { var m = String(el.getAttribute("data-scale")).replace(/,/g, "").match(/-?\d*\.?\d+/); return m ? Math.abs(parseFloat(m[0])) : 0; });
    var max = Math.max.apply(null, nums.concat([0]));
    els.forEach(function (el, i) { el.style.setProperty("--scale", max > 0 ? (nums[i] / max).toFixed(4) : "0"); });
  });

  // data-fit="<max lines>": shrink the text from its CSS size until it fits that many lines and its
  // box (never wider than the box, so no word has to break). data-fit-min="<px>" is the floor
  // (default 40% of the CSS size). Runs now and again once the fonts have loaded.
  function fitOne(el) {
    el.style.fontSize = "";
    var cs = getComputedStyle(el);
    var base = parseFloat(cs.fontSize) || 16;
    var maxLines = parseInt(el.getAttribute("data-fit"), 10) || 0;
    var min = parseFloat(el.getAttribute("data-fit-min")) || base * 0.4;
    var fits = function () {
      var c = getComputedStyle(el);
      if (el.scrollWidth > el.clientWidth + 1) return false;
      // the text itself against the content box (scrollWidth can hide a run into the end padding)
      var inner = el.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight);
      var r = document.createRange();
      r.selectNodeContents(el);
      var scale = el.offsetWidth ? el.getBoundingClientRect().width / el.offsetWidth : 1;
      var widest = 0;
      Array.prototype.forEach.call(r.getClientRects(), function (x) { widest = Math.max(widest, x.width); });
      if (scale > 0 && widest / scale > inner + 1) return false;
      if (maxLines > 0) {
        var lh = parseFloat(c.lineHeight);
        if (!isFinite(lh)) lh = parseFloat(c.fontSize) * 1.2;
        var h = el.scrollHeight - parseFloat(c.paddingTop) - parseFloat(c.paddingBottom);
        if (Math.round(h / lh) > maxLines) return false;
      }
      return true;
    };
    var size = base;
    for (var i = 0; i < 60 && !fits(); i++) {
      size = Math.max(min, size * 0.95);
      el.style.fontSize = size.toFixed(2) + "px";
      if (size <= min) break;
    }
  }
  function fitAll() {
    Array.prototype.forEach.call(document.querySelectorAll("#root [data-fit]"), fitOne);
  }
  fitAll();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fitAll);

  // --shape on a picture's box: its width / height, so a layout can size the frame to the picture
  window.addEventListener("load", function () {
    Array.prototype.forEach.call(document.querySelectorAll("#root .n-framed > img, #root .n-shot-wide > img"), function (img) {
      if (img.naturalHeight) img.parentNode.style.setProperty("--shape", (img.naturalWidth / img.naturalHeight).toFixed(4));
    });
  });

  function textNodes(el) {
    var out = [], w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) out.push(w.currentNode);
    return out;
  }
  // split text into per-character spans (words kept unbreakable) for "type"
  function splitChars(el) {
    var chars = [];
    textNodes(el).forEach(function (n) {
      if (!n.nodeValue.trim()) return;
      var frag = document.createDocumentFragment();
      n.nodeValue.split(/(\s+)/).forEach(function (part) {
        if (!part) return;
        if (/^\s+$/.test(part)) { frag.appendChild(document.createTextNode(part)); return; }
        var word = document.createElement("span");
        word.style.whiteSpace = "nowrap";
        Array.from(part).forEach(function (ch) {
          var c = document.createElement("span");
          c.textContent = ch;
          word.appendChild(c);
          chars.push(c);
        });
        frag.appendChild(word);
      });
      n.parentNode.replaceChild(frag, n);
    });
    return chars;
  }
  function counter(el) {
    var node = textNodes(el).filter(function (n) { return /\d/.test(n.nodeValue); })[0];
    if (!node) return null;
    var m = node.nodeValue.match(/^([\s\S]*?)(-?\d[\d,]*\.?\d*)([\s\S]*)$/);
    if (!m) return null;
    var pre = m[1], num = m[2], suf = m[3];
    var dec = (num.split(".")[1] || "").length, comma = num.indexOf(",") >= 0;
    var target = parseFloat(num.replace(/,/g, ""));
    var fmt = function (v) {
      var t = comma ? v.toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec }) : v.toFixed(dec);
      return pre + t + suf;
    };
    var cur = 0;
    var proxy = {};
    Object.defineProperty(proxy, "v", { get: function () { return cur; }, set: function (x) { cur = x; node.nodeValue = fmt(x); } });
    node.nodeValue = fmt(0);
    return { proxy: proxy, target: target };
  }

  slides.forEach(function (s) {
    var base = parseFloat(s.getAttribute("data-start")) || 0;
    var els = Array.prototype.slice.call(s.querySelectorAll("[data-anim]"));
    if (s.hasAttribute("data-anim")) els.unshift(s);
    var auto = 0;
    els.forEach(function (el) {
      var kind = el.getAttribute("data-anim");
      var d = DEF[kind] || DEF.fade;
      var atAttr = el.getAttribute("data-at");
      var at = atAttr !== null && atAttr !== "" ? parseFloat(atAttr) : 0.1 + 0.12 * (auto++);
      var durAttr = el.getAttribute("data-dur");
      var dur = durAttr !== null && durAttr !== "" ? parseFloat(durAttr) : d[0];
      var t = base + at;
      if (kind === "rise") {
        tl.fromTo(el, { y: 40, opacity: 0 }, { y: 0, opacity: 1, duration: dur, ease: d[1] }, t);
      } else if (kind === "fade") {
        tl.fromTo(el, { opacity: 0 }, { opacity: 1, duration: dur, ease: d[1] }, t);
      } else if (kind === "pop") {
        tl.fromTo(el, { scale: 0.85, opacity: 0 }, { scale: 1, opacity: 1, duration: dur, ease: d[1] }, t);
      } else if (kind === "wipe") {
        tl.fromTo(el, { clipPath: "inset(0% 100% 0% 0%)" }, { clipPath: "inset(0% 0% 0% 0%)", duration: dur, ease: d[1] }, t);
        tl.set(el, { clipPath: "none" }, t + dur);
      } else if (kind === "grow") {
        var y = el.getAttribute("data-axis") === "y";
        tl.fromTo(el, y ? { scaleY: 0, transformOrigin: "50% 100%" } : { scaleX: 0, transformOrigin: "0% 50%" },
                      y ? { scaleY: 1, duration: dur, ease: d[1] } : { scaleX: 1, duration: dur, ease: d[1] }, t);
      } else if (kind === "count") {
        var c = counter(el);
        if (c) tl.fromTo(c.proxy, { v: 0 }, { v: c.target, duration: dur, ease: d[1] }, t);
      } else if (kind === "type") {
        var chars = splitChars(el);
        if (chars.length) {
          if (durAttr === null || durAttr === "") dur = Math.min(2.5, Math.max(0.4, chars.length / 30));
          tl.fromTo(chars, { opacity: 0 }, { opacity: 1, duration: 0.001, ease: "none", stagger: dur / chars.length }, t);
        }
      }
    });
  });

  window.__timelines["main"] = tl;
})();
"""


COLOUR_TAGS = {b"cICP", b"cHRM", b"gAMA"}


def copy_asset(src: Path, dest: Path) -> None:
    """Copy a picture into the build. A PNG frame cut from a video carries BT.709 colour tags; Chrome
    honours them and paints the photo about 9 levels darker than its own pixels. HyperFrames ignores
    them, so drop them from the build's copy and both ways of taking the still agree."""
    if src.suffix.lower() == ".png":
        data = src.read_bytes()
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            parts, i, dropped = [data[:8]], 8, False
            while i + 8 <= len(data):
                n = int.from_bytes(data[i:i + 4], "big")
                kind = data[i + 4:i + 8]
                if kind == b"IDAT":  # tags only count before the pixels
                    break
                if kind in COLOUR_TAGS:
                    dropped = True
                else:
                    parts.append(data[i:i + 12 + n])
                i += 12 + n
            if dropped:
                dest.write_bytes(b"".join(parts) + data[i:])
                shutil.copystat(src, dest)
                return
    shutil.copy2(src, dest)


class Build:
    def __init__(self, post: Path, brand: Path, out: Path):
        self.post = post
        self.brand = brand
        self.out = out
        self.copied: dict[Path, str] = {}

    def asset(self, value, where: str, key: str) -> str:
        """Copy a post asset into build/assets and return its path relative to build/index.html."""
        if not isinstance(value, str) or not value.strip():
            raise BuildError(f"{where}: field '{key}' must be a file path relative to the post folder")
        v = value.strip()
        if re.match(r"^[a-z]+://", v, re.I) or v.startswith("data:"):
            raise BuildError(f"{where}: field '{key}' is a URL ({v}); download it into the post's assets/ first "
                             "(renders may not fetch from the network)")
        src = (self.post / v).resolve()
        if not src.is_file():
            # the brand folder next to the posts may have no mascots; this skill always does
            brand_src = next((b for b in ((self.brand / v).resolve(), (STARTER / v).resolve()) if b.is_file()), None)
            if brand_src:
                src = brand_src
            else:
                raise BuildError(f"{where}: field '{key}' points at a missing asset: {v} (looked in {self.post} and {self.brand})")
        if src in self.copied:
            return self.copied[src]
        try:
            rel = src.relative_to((self.post / "assets").resolve())
            dest_rel = Path("assets") / rel
        except ValueError:
            dest_rel = Path("assets") / "_ext" / src.name
            n = 2
            while (self.out / dest_rel).exists():
                dest_rel = Path("assets") / "_ext" / f"{src.stem}-{n}{src.suffix}"
                n += 1
        dest = self.out / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        copy_asset(src, dest)
        url = quote(dest_rel.as_posix())
        self.copied[src] = url
        return url

    def css_with_urls(self, css_path: Path) -> str:
        """Read a brand CSS file; copy every relative url(...) it uses into build/ at the same
        path relative to the brand folder, and rewrite the url so it resolves from build/index.html."""
        css = css_path.read_text(encoding="utf-8")

        def fix(m):
            raw = m.group(2).strip()
            if re.match(r"^([a-z]+:|#|/)", raw, re.I):
                return m.group(0)
            src = (css_path.parent / raw.split("?")[0].split("#")[0]).resolve()
            if not src.is_file():
                raise BuildError(f"{css_path.name}: url({raw}) points at a missing file ({src})")
            try:
                rel = src.relative_to(self.brand.resolve())
            except ValueError:
                rel = Path("brand-ext") / src.name
            dest = self.out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                shutil.copy2(src, dest)
            return f'url("{quote(rel.as_posix())}")'

        return re.sub(r"url\(\s*(['\"]?)([^'\")]+)\1\s*\)", fix, css)


def find_brand(post: Path, brand_arg: str | None) -> Path:
    if brand_arg:
        b = Path(brand_arg).resolve()
    else:
        cand = (post / ".." / ".." / "brand").resolve()
        if (cand / "layouts").is_dir():
            b = cand
        else:
            b = STARTER
            note(f"no brand/layouts next to the post ({cand}); using the starter layouts in {STARTER}")
    if not (b / "layouts").is_dir():
        raise BuildError(f"brand folder {b} has no layouts/ folder")
    if not (b / "tokens.css").is_file():
        raise BuildError(f"brand folder {b} has no tokens.css")
    return b


def build(post_dir, brand_dir=None, only=None) -> dict:
    """Build <post>/build/. Returns the manifest dict. Raises BuildError."""
    post = Path(post_dir).resolve()
    deck_path = post / "deck.json"
    if not deck_path.is_file():
        raise BuildError(f"no deck.json in {post}")
    try:
        deck = json.loads(deck_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise BuildError(f"deck.json is not valid JSON: {e}")
    brand = find_brand(post, brand_dir)

    size = deck.get("size", [1080, 1350])
    if not (isinstance(size, list) and len(size) == 2 and all(isinstance(x, int) and x > 0 for x in size)):
        raise BuildError(f"deck.json size must be [width, height] in pixels, got {size!r}")
    w, h = size
    seconds = deck.get("seconds", 7)
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        raise BuildError(f"deck.json seconds must be a positive number, got {seconds!r}")
    seconds = float(seconds)
    slides_in = deck.get("slides")
    if not isinstance(slides_in, list) or not slides_in:
        raise BuildError("deck.json has no slides")
    if only is not None and not (1 <= only <= len(slides_in)):
        raise BuildError(f"--only {only}: the deck has {len(slides_in)} slides")

    layouts_dir = brand / "layouts"
    available = sorted(p.stem for p in layouts_dir.glob("*.html"))

    out = post / "build"
    # keep HyperFrames' own state (.hyperframes) between builds, replace the rest
    if out.exists():
        for child in out.iterdir():
            if child.name == ".hyperframes":
                continue
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    out.mkdir(parents=True, exist_ok=True)
    b = Build(post, brand, out)

    picked = [(i + 1, sl) for i, sl in enumerate(slides_in) if only is None or i + 1 == only]
    sections, videos, manifest_slides = [], [], []
    for k, (n, sl) in enumerate(picked):
        if not isinstance(sl, dict) or "layout" not in sl:
            raise BuildError(f"slide {n}: needs a \"layout\"")
        lid = str(sl["layout"])
        lpath = layouts_dir / f"{lid}.html"
        if not lpath.is_file() and lid.startswith("news-"):
            lpath = STARTER / "layouts" / f"{lid}.html"  # styled only by news.css, so it fits any brand folder
        if not lpath.is_file():
            raise BuildError(f"slide {n}: unknown layout '{lid}'. Layouts in {layouts_dir}: {', '.join(available) or '(none)'}")
        fields = sl.get("fields", {})
        if not isinstance(fields, dict):
            raise BuildError(f"slide {n}: \"fields\" must be an object")
        start = k * seconds
        sec, vid = Slide(n, lid, fields, b).render(lpath.read_text(encoding="utf-8"), start, seconds, k + 1)
        sections.append(sec)
        if vid:
            videos.append(vid)
            sections[-1] = vid + "\n" + sec
        manifest_slides.append({
            "n": n, "layout": lid, "start": round(start, 3), "end": round(start + seconds, 3),
            "still_at": round(start + seconds - 0.2, 3),
        })

    total = len(picked) * seconds
    tokens_css = b.css_with_urls(brand / "tokens.css")
    layouts_css_path = layouts_dir / "layouts.css"
    if not layouts_css_path.is_file():
        warn(f"{layouts_css_path} is missing; slides get no layout styling")
    sheets = sorted(layouts_dir.glob("*.css"), key=lambda c: (c.name != "layouts.css", c.name))
    if any(m["layout"].startswith("news-") for m in manifest_slides) and not (layouts_dir / "news.css").is_file():
        sheets.append(STARTER / "layouts/news.css")
    layouts_css = "\n".join(b.css_with_urls(c) for c in sheets)
    if (post / "post.css").is_file():
        layouts_css += "\n/* ---- this post only (post.css) ---- */\n" + (post / "post.css").read_text(encoding="utf-8")
    # keep plain copies next to index.html for people reading the build
    (out / "tokens.css").write_text(tokens_css, encoding="utf-8")
    (out / "layouts.css").write_text(layouts_css, encoding="utf-8")

    if not VENDOR_GSAP.is_file():
        raise BuildError(f"missing {VENDOR_GSAP}")
    (out / "vendor").mkdir(exist_ok=True)
    shutil.copy2(VENDOR_GSAP, out / "vendor" / "gsap.min.js")

    defaults = {k: [ANIM_DEFAULT_DUR[k] or 1.0, e] for k, e in {
        "rise": "power3.out", "fade": "power1.out", "pop": "back.out(1.7)", "wipe": "power3.inOut",
        "grow": "power3.out", "count": "power2.out", "type": "none"}.items()}
    title = html.escape(f"{post.name} deck")
    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width={w}, height={h}" />
<title>{title}</title>
<script src="vendor/gsap.min.js"></script>
<style>
/* ---- brand tokens (brand/tokens.css) ---- */
{tokens_css}
/* ---- editor base ---- */
{BASE_CSS % {"w": w, "h": h, "safe": IG_BOTTOM if h / w >= TALL else 0}}
/* ---- layouts (brand/layouts/layouts.css) ---- */
{layouts_css}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{total:g}" data-width="{w}" data-height="{h}" data-fps="{FPS}">
{chr(10).join(sections)}
</div>
<script>
{RUNTIME_JS.replace("__DEFAULTS__", json.dumps(defaults))}
</script>
</body>
</html>
"""
    (out / "index.html").write_text(doc, encoding="utf-8")
    (out / "hyperframes.json").write_text(json.dumps({
        "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
        "registry": "https://raw.githubusercontent.com/heygen-com/hyperframes/main/registry",
        "paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"},
        "media": {"autoProxy": True},
    }, indent=2) + "\n", encoding="utf-8")
    (out / "package.json").write_text(json.dumps({
        "name": "content-team-deck", "private": True, "type": "module",
        "scripts": {
            "dev": f"npx --yes {HF_PKG} preview",
            "check": f"npx --yes {HF_PKG} check",
            "render": f"npx --yes {HF_PKG} render",
        },
    }, indent=2) + "\n", encoding="utf-8")
    manifest = {
        "post": str(post), "brand": str(brand), "size": [w, h], "seconds": seconds, "fps": FPS,
        "duration": total, "output": deck.get("output", "stills"), "only": only, "slides": manifest_slides,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"built {len(picked)} slide(s), {w}x{h}, {total:g}s -> {out / 'index.html'}")
    return manifest


# ---------------------------------------------------------------- checks

def installed_hyperframes() -> tuple[Path, str] | None:
    """(folder, command file) of the pinned HyperFrames that npx has already installed, if any."""
    version = HF_PKG.rsplit("@", 1)[1]
    for pkg in sorted((Path.home() / ".npm/_npx").glob("*/node_modules/hyperframes/package.json")):
        try:
            meta = json.loads(pkg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        entry = meta.get("bin")
        entry = entry.get("hyperframes") if isinstance(entry, dict) else entry
        if meta.get("version") == version and entry and (pkg.parent / entry).is_file():
            return pkg.parent, entry
    return None


def npx_cmd() -> list[str]:
    """How to run the pinned HyperFrames. npx spends about a second finding a package it already has,
    so run its installed copy directly and fall back to npx (which installs it) when there is none."""
    node, found = shutil.which("node"), installed_hyperframes()
    if node and found:
        return [node, str(found[0] / found[1])]
    exe = shutil.which("npx") or shutil.which("npx.cmd")
    if not exe:
        raise BuildError("npx not found: install Node.js 22+ (https://nodejs.org)")
    return [exe, "--yes", HF_PKG]


CHROME_CACHE = Path.home() / ".cache" / "hyperedit-carousels" / f"chrome-{HF_PKG.replace('@', '-')}.txt"


def chrome_path() -> str:
    try:  # asking HyperFrames takes about a second; the answer only changes when Chrome is reinstalled
        known = CHROME_CACHE.read_text(encoding="utf-8").strip()
        if known and os.path.isfile(known):
            return known
    except OSError:
        pass
    found = _ask_chrome_path()
    try:
        CHROME_CACHE.parent.mkdir(parents=True, exist_ok=True)
        CHROME_CACHE.write_text(found + "\n", encoding="utf-8")
    except OSError:
        pass
    return found


def _ask_chrome_path() -> str:
    for sub in ("path", "ensure"):
        r = subprocess.run(npx_cmd() + ["browser", sub], capture_output=True, text=True, encoding="utf-8", errors="replace")
        for line in reversed((r.stdout + "\n" + r.stderr).splitlines()):
            line = line.strip().strip("│└◇ ").strip()
            if line and os.path.isfile(line):
                return line
    raise BuildError("could not find HyperFrames' Chrome (try: npx --yes hyperframes@0.9.13 browser ensure)")


def start_lint(build_dir: Path) -> subprocess.Popen:
    return subprocess.Popen(npx_cmd() + ["lint", str(build_dir), "--json"], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")


def run_lint(build_dir: Path, started: subprocess.Popen | None = None) -> int:
    """Lint the build. Pass a `start_lint` process to collect one that ran beside something else."""
    proc = started or start_lint(build_dir)
    out, err = proc.communicate()
    try:
        data = json.loads(out[out.index("{"):])
        findings = data["findings"]
        failed = data.get("error") or proc.returncode != int(any(f["severity"] == "error" for f in findings))
    except (ValueError, KeyError, TypeError):
        failed = True
    if failed:  # it exits 0 when clean and 1 when it lists errors; anything else means it did not lint the page
        print(f"lint: HyperFrames lint did not finish (exit {proc.returncode}), so the layout is not checked; run it again. It said:")
        print(out[-2000:], err[-2000:])
        return 1
    # one root composition with a section per slide is the Editor's design; this Studio-timeline hint does not apply
    findings = [f for f in findings if f.get("code") not in LINT_IGNORE]
    errs = [f for f in findings if str(f.get("severity", "")).lower() == "error"]
    warns = [f for f in findings if str(f.get("severity", "")).lower() == "warning"]
    print(f"lint: {len(errs)} error(s), {len(warns)} warning(s)")
    for f in errs + warns:
        print(f"  {f.get('severity')}: {f.get('code') or f.get('rule')}: {f.get('message')}")
    return len(errs)


def run_overflow(build_dir: Path, shots: Path | None = None) -> int:
    """Check every slide's end state. With `shots`, also save slide-NN.png there from the same page."""
    node = shutil.which("node")
    if not node:
        raise BuildError("node not found: install Node.js 22+")
    script = HERE / "overflow_check.mjs"
    cmd = [node, str(script), str(build_dir / "index.html"), "--chrome", chrome_path(),
           "--json-out", str(build_dir / "overflow.json")]
    if shots:
        found = installed_hyperframes()
        fonts = sorted((found[0] / "dist").glob("deterministicFonts-*.js")) if found else []
        if not fonts:
            raise BuildError(f"{HF_PKG} is not installed yet")
        cmd += ["--shots", str(shots), "--fonts", str(fonts[0])]
    sys.stdout.flush()
    code = subprocess.run(cmd).returncode
    if code not in (0, 3) and not shots:  # with shots, render.py goes on to check the layout without them
        print(f"overflow check: did not finish (exit {code}), so the layout is not checked; run it again", file=sys.stderr)
    return code


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build a post's deck.json into a HyperFrames project at <post>/build/.")
    ap.add_argument("post_dir")
    ap.add_argument("--brand", help="brand folder (default: <post>/../../brand, else the starter layouts)")
    ap.add_argument("--only", type=int, help="build just this slide number (1-based)")
    ap.add_argument("--check", action="store_true", help="also run HyperFrames lint and the overflow check")
    a = ap.parse_args(argv)
    try:
        build(a.post_dir, a.brand, a.only)
        if a.check:
            bdir = Path(a.post_dir).resolve() / "build"
            lint = start_lint(bdir)
            overflow = run_overflow(bdir)
            lint_errors = run_lint(bdir, lint)
            if lint_errors or overflow:
                return 3
    except BuildError as e:
        print(f"build_deck: error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
