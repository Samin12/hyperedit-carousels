#!/usr/bin/env python3
"""Everything a carousel needs besides the ideas: drafts, scenes, proof, layout, checks and delivery.

    carousel.py draft  <post_dir>              write every draft and paint every scene in plan.md, all at once
    carousel.py xpost  <post_dir> <url>        fetch an X post: author, avatar, counts, ready for a news-post slide
    carousel.py shot   <post_dir> <url> <name> photograph a page, or one element or sentence on it
    carousel.py render <post_dir>              build, check the layout and the copy, take the slides (about 3 s)
    carousel.py ship   <post_dir>              copy the set you looked at next to deck.json, with qc.json. It delivers only
                                               what the last clean render made; after any change, render and look again

plan.md, one section per slide plus the caption:

    ## 01
    voice: Three short cover lines and a 5-9 word consequence. News pattern "They just did".
    - World Labs introduced Martel on December 21.
    - It builds a 3D city from one photo.
    scene cover: Samin on the left, chest up, amazed, holding a printed photo. On the right a glowing
    city rises out of it.
    ## 02
    voice: ...
    scene cut 16:9: ...
    ## caption
    voice: ...

`voice:` is the task, the bullets under it are the only facts the writer gets. `scene` is one of
    cover  4:5, fills the slide, top half left empty for the headline
    cut    on white, sits cut out on the paper (16:9 unless you give another ratio). Whole figures: a waist-up one ends in a flat cut
    full   a whole scene with a background, shown in a frame (set "framed": true on the slide)
and only needs what happens in it: who the characters are and how the art looks is added for you.
Edit plan.md and run `draft` again to redo just what changed. Nothing is overwritten: the version before
moves to work/. Pictures land in assets/scene-01.png, drafts in work/voice/01.md.

deck.json: {"caption": "...", "slides": [{"layout": "news-scene", "fields": {...}}]}. The news-* layouts need
no CSS. Their fields and what fits are listed below; a ? means it can be left out.

Python 3.9+, standard library only.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime
import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_deck  # noqa: E402
import render  # noqa: E402

BRAND = HERE.parent / "brand"
SCENE_RATIO = {"cover": "4:5", "cut": "16:9", "full": "16:9"}
VOICE_JOBS, ART_JOBS = 10, 8  # these wait on a service, so run them side by side
VOICE_TIME, ART_TIME = 600, 180  # seconds one call may take


# ------------------------------------------------------------------ plan.md

def read_plan(post: Path) -> dict[str, dict]:
    path = post / "plan.md"
    if not path.is_file():
        raise SystemExit(f"no plan.md in {post} (see carousel.py --help for its shape)")
    out: dict[str, dict] = {}
    at: dict = {}
    wrong = []
    cur, part = None, None
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        head = re.match(r"^##\s+(?:slide\s+)?([\w-]+)", line, re.I)
        voice = re.match(r"^voice:\s*(.*)$", line, re.I)
        scene = re.match(r"^scene(?:\s+(cover|cut|full))?(?:\s+(\d+:\d+))?\s*:\s*(.*)$", line, re.I)
        if head:
            sid = head.group(1).lower()
            sid = f"{int(sid):02d}" if sid.isdigit() else sid
            if sid in out:
                wrong.append((n, f"section {sid} is already on line {at[sid]}; give this one its own number"))
            cur, part = {}, None
            out.setdefault(sid, cur)
            at.setdefault(sid, n)
        elif cur is None or not line.strip():
            continue
        elif voice or scene:
            part = "voice" if voice else "scene"
            if part in cur:
                wrong.append((n, f"this section already has a {part}: line; keep one, start a new section, or begin the line with - if it is a fact"))
            cur[part] = [voice.group(1) if voice else scene.group(3)]
            at[sid, part] = n
            if scene:
                kind = (scene.group(1) or ("cover" if sid == "01" else "cut")).lower()
                cur["kind"], cur["ratio"] = kind, scene.group(2) or SCENE_RATIO[kind]
        elif part is None or misspelled(line, cur):
            wrong.append((n, f"\"{line.strip()[:40]}\" is not a key; start the line with voice: or scene [cover|cut|full] [16:9]: (or with - if it is a fact)"))
            part = "unread"
            cur[part] = [line]
        else:
            cur[part].append(line.strip())
    wrong += [(at[sid], f"section {sid} is empty; give it a voice: or scene: line with words after it, or remove it") for sid, sec in out.items() if not sec]
    wrong += [(at[sid, k], f"this {k}: line has nothing after it; say what you want there, or remove the line")
              for sid, sec in out.items() for k in ("voice", "scene") if k in sec and not " ".join(sec[k]).strip()]
    if not out:
        wrong.append((1, "there is no section; start each slide with a line like ## 01"))
    if wrong:
        raise SystemExit("plan.md: nothing was written or painted; fix this and run draft again\n" + "\n".join(f"  line {n}: {why}" for n, why in sorted(wrong)))
    for sec in out.values():
        if "voice" in sec:
            sec["voice"] = "task: " + "\n".join(sec["voice"]).strip() + "\n"
        if "scene" in sec:
            sec["scene"] = " ".join(sec["scene"]).strip()
    return out


def meant(word: str) -> str | None:
    """voice or scene when `word` is that, or that with one letter missing, added or changed or its letters mixed up."""
    for key in ("voice", "scene"):
        longer = max(word, key, key=len)
        slip = sorted(word) == sorted(key) or min(word, key, key=len) in {longer[:i] + longer[i + 1:] for i in range(len(longer))} \
            or len(word) == len(key) and sum(a != b for a, b in zip(word, key)) == 1
        if word == key or slip and word not in ("vice", "voices", "voiced", "scenes", "scent", "scone"):
            return key
    return None


def misspelled(line: str, sec: dict) -> bool:
    """True for "voic: ...", "scene wide: ...", "scene cover A city" or "- scene cover: ...", which would otherwise join the brief above it."""
    mark, word, rest = re.match(r"([-*_>\s]*)([a-z]*)(.*)", line, re.I).groups()
    key = meant(word.lower())
    if not key:
        return False
    kind = key == "scene" and re.match(r"\s+(?:cover|cut|full|\d+:\d+)\b", rest, re.I)
    colon = re.match(r"(?:\s+[\w:]+){0,%d}[*_\s]*:(?:[*_\s]|$)" % (2 if key == "scene" else 0), rest)
    if colon and (kind or not mark.strip()):
        return True
    return bool(colon or kind) and key not in sec  # with that key already there, "- Voice: it talks back" is a fact


def digest(*parts) -> str:
    return hashlib.sha256("\0".join(str(p) for p in parts).encode()).hexdigest()[:16]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path) -> dict:
    """What an earlier run saved; {} when there is none or it was cut off halfway."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    new.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(new, path)


def need(*tools: str) -> None:
    missing = [t for t in tools if not shutil.which(t)]
    if missing:
        raise SystemExit(f"nothing was started, because {' and '.join(missing)} cannot be found; install it or add its folder to PATH, then run this again")


def run_tool(cmd: list[str], limit: int) -> subprocess.CompletedProcess:
    """Run one tool for one job. If it cannot start or takes too long it comes back as failed, so only that job fails."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=limit, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        why = f"timed out after {limit} s"
    except OSError as e:
        why = f"could not start {cmd[0]}: {e.strerror}"
    return subprocess.CompletedProcess(cmd, 1, "", why)


def set_aside(path: Path, folder: Path) -> Path | None:
    """Move the version before into work/ as name.v1, name.v2, ... Returns where it went."""
    if not path.is_file():
        return None
    folder.mkdir(parents=True, exist_ok=True)
    n = 1
    while (folder / f"{path.stem}.v{n}{path.suffix}").exists():
        n += 1
    return Path(shutil.move(str(path), folder / f"{path.stem}.v{n}{path.suffix}"))


# ------------------------------------------------------------------ draft

def write_voice(post: Path, sid: str, brief: str, engine: str) -> tuple[bool, str]:
    d = post / "work/voice"
    d.mkdir(parents=True, exist_ok=True)
    facts, out = d / f"{sid}.facts.md", d / f"{sid}.md"
    facts.write_text(brief, encoding="utf-8")
    set_aside(out, d)
    r = run_tool(["samin-voice", "write", "x-post", "--engine", engine, "--facts", str(facts),
                  "--caller", "carousel", "--out", str(out)], VOICE_TIME)
    (d / f"{sid}.log").write_text(r.stderr, encoding="utf-8")
    if r.returncode or not out.is_file():
        return False, (r.stderr.strip().splitlines() or ["no output"])[-1][:200]
    return True, out.read_text(encoding="utf-8").strip()


def paint(post: Path, sid: str, sec: dict, style: dict) -> tuple[bool, str]:
    out, log = post / f"assets/scene-{sid}.png", post / "work/art"
    out.parent.mkdir(parents=True, exist_ok=True)
    log.mkdir(parents=True, exist_ok=True)
    prompt = " ".join([style["characters"], style[sec["kind"]], sec["scene"], style["always"]])
    new = log / f"scene-{sid}.new.png"
    cmd = ["gemini-api", "image", prompt, "--aspect-ratio", sec["ratio"], "--image-size", "1K",
           "--output-mime-type", "image/png", "--out", str(new)]
    for ref in style["references"][sec["kind"]]:
        cmd += ["-i", str(BRAND / ref)]
    err = ""
    for attempt in range(2):
        r = run_tool(cmd, ART_TIME)
        err = (r.stderr or r.stdout).strip()
        if r.returncode == 0 and new.is_file():
            if sec["kind"] == "cover":
                lower(new)
            set_aside(out, log)
            shutil.move(str(new), out)
            write_json(log / f"scene-{sid}.json", {
                "file": str(out.relative_to(post)), "sha256": sha(out.read_bytes()), "prompt": prompt,
                "ratio": sec["ratio"], "references": style["references"][sec["kind"]],
                "made": datetime.datetime.now().isoformat(timespec="seconds")})
            return True, str(out.relative_to(post))
        if re.search(r"\b(400|401|403)\b|invalid|safety|quota|could not start", err, re.I):
            break  # trying the same thing again will not help
        time.sleep(2)
    return False, (err.splitlines() or ["no output"])[-1][:200]


def lower(cover: Path) -> None:
    """A painted cover can end in a flat dark band, and its hard edge shows above the handle strip. Move the picture down until the
    edge lies in the strip's own shadow, the last 4%. The top is empty and just as dark, and it lies under the headline."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(cover), "-vf", "scale=480:ih:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True).stdout
    rows = [raw[i:i + 480] for i in range(0, len(raw), 480)]
    band = next((n for n, row in enumerate(reversed(rows)) if max(row) > 48 or max(row) - min(row) > 24), 0)  # any detail ends the band
    down = band - len(rows) * 4 // 100
    if len(rows) * .01 < down < len(rows) * .2:
        moved = cover.with_name("lower." + cover.name)
        if not subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(cover), "-vf", f"crop=iw:ih-{down}:0:0,pad=iw:ih+{down}:0:{down}:color=0x0A0A0C",
                               "-frames:v", "1", str(moved)]).returncode:
            moved.replace(cover)


# a person asked for in part, on plain paper: the picture then ends in a flat cut across the body
PART = re.compile(r"\b(?:waist|chest|knees?|shoulders?|hips?|thighs?)[ -](?:up|high|height)\b|\bbust\b|\bclose[ -]?up\b", re.I)


def scene_style(post: Path) -> dict:
    """brand/scene-style.json, with any key of it replaced by the one in a brand folder beside the posts."""
    style = {}
    for path in (BRAND / "scene-style.json", post.parent.parent / "brand/scene-style.json"):
        try:
            style.update(json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {})
        except (ValueError, TypeError) as e:
            raise SystemExit(f"nothing was started, because {path} is not a JSON object ({e}); fix it and run draft again")
    return style


def draft(a) -> int:
    post = Path(a.post_dir).resolve()
    plan = read_plan(post)
    state_path = post / "work/draft.json"
    state = read_json(state_path)
    redo = {f"{int(r):02d}" if r.isdigit() else r.lower() for r in a.redo}
    if redo - plan.keys():
        raise SystemExit(f"--redo: plan.md has no section {', '.join(sorted(redo - plan.keys()))}; it has {', '.join(plan)}")
    voice, art = {}, {}
    for sid, sec in plan.items():
        if "voice" in sec and not a.art_only:
            h = digest(sec["voice"], a.engine)
            if sid in redo or state.get(f"voice:{sid}") != h or not (post / f"work/voice/{sid}.md").is_file():
                voice[sid] = h
        if "scene" in sec and not a.voice_only:
            h = digest(sec["scene"], sec["kind"], sec["ratio"])
            if sid in redo or state.get(f"scene:{sid}") != h or not (post / f"assets/scene-{sid}.png").is_file():
                art[sid] = h
    if not voice and not art:
        print("nothing changed in plan.md (use --redo 05 to do one again)")
        return 0
    need(*["samin-voice"] * bool(voice), *["gemini-api"] * bool(art))
    style = scene_style(post) if art else {}

    # pending until it succeeds, so a stopped or failed --redo is done again by the next plain run
    for key in [f"voice:{s}" for s in voice] + [f"scene:{s}" for s in art]:
        state.pop(key, None)
    write_json(state_path, state)
    t0, failed = time.time(), 0
    pools = cf.ThreadPoolExecutor(VOICE_JOBS), cf.ThreadPoolExecutor(ART_JOBS)
    done: dict[tuple, tuple] = {}
    try:
        jobs = {pools[0].submit(write_voice, post, s, plan[s]["voice"], a.engine): ("voice", s, h) for s, h in voice.items()}
        jobs |= {pools[1].submit(paint, post, s, plan[s], style): ("scene", s, h) for s, h in art.items()}
        for f in cf.as_completed(jobs):
            kind, sid, h = jobs[f]
            ok, text = f.result()
            done[kind, sid] = (ok, text, time.time() - t0)
            if ok:
                state[f"{kind}:{sid}"] = h
                write_json(state_path, state)
            failed += not ok
    finally:
        for pool in pools:
            pool.shutdown(cancel_futures=True)  # when a run stops, what has not started yet never does
    for (kind, sid), (ok, text, _) in sorted(done.items(), key=lambda kv: (kv[0][0] != "voice", kv[0][1])):
        if kind == "voice":
            print(f"[{sid}] {text if ok else 'FAILED: ' + text}\n")
        else:
            part = ok and plan[sid]["kind"] == "cut" and PART.search(plan[sid]["scene"])
            print(f"scene {sid}: {text if ok else 'FAILED: ' + text}" + (f"  LOOK: you asked for \"{part[0]}\", and on plain paper a body ends in a flat cut there. "
                  "Ask for the whole figure, hide the cut behind furniture, or make it scene full" if part else ""))
    if art:
        pics = [post / f"assets/scene-{s}.png" for s, sec in plan.items() if "scene" in sec and (post / f"assets/scene-{s}.png").is_file()]
        sheet = post / "work/art/sheet.jpg"
        if pics and scene_sheet(pics, sheet):
            print(f"all scenes on one sheet, in slide order: {sheet}")
    for kind, n in (("voice", len(voice)), ("scene", len(art))):
        if n:
            print(f"{n} {'drafts' if kind == 'voice' else 'scenes'} in {max(t for (k, _), (_, _, t) in done.items() if k == kind):.0f}s")
    return 1 if failed else 0


def scene_sheet(pics: list[Path], dest: Path) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    cols = min(4, len(pics))
    chain = "".join(f"[{i}:v]scale=460:460:force_original_aspect_ratio=decrease,pad=476:476:(ow-iw)/2:(oh-ih)/2:0x8c8c8c[p{i}];" for i in range(len(pics)))
    layout = "|".join(f"{(i % cols) * 476}_{(i // cols) * 476}" for i in range(len(pics)))
    chain += "".join(f"[p{i}]" for i in range(len(pics)))
    chain += f"xstack=inputs={len(pics)}:layout={layout}:fill=0x8c8c8c" if len(pics) > 1 else "null"
    cmd = [ffmpeg, "-y", "-v", "error"]
    for p in pics:
        cmd += ["-i", str(p)]
    return subprocess.run(cmd + ["-filter_complex", chain, "-frames:v", "1", "-q:v", "3", str(dest)]).returncode == 0


# ------------------------------------------------------------------ proof

def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except OSError as e:
        raise SystemExit(f"could not fetch {url}: {e}")


def xpost(a) -> int:
    post = Path(a.post_dir).resolve()
    m = re.search(r"(?:x|twitter)\.com/([^/]+)/status/(\d+)", a.url)
    if not m:
        raise SystemExit("give the link to one X post: https://x.com/<name>/status/<id>")
    try:
        raw = fetch(f"https://api.fxtwitter.com/{m.group(1)}/status/{m.group(2)}")
        tw = json.loads(raw).get("tweet")
    except (SystemExit, ValueError) as e:
        if not re.search("HTTP Error 40[14]", str(e)):  # 401 private, 404 gone
            raise SystemExit(f"{e}. Try again in a minute.")
        tw = None
    if not tw:
        raise SystemExit(f"no post at {a.url}: it is deleted, private or mistyped. Open the link, then use another post.")
    proof = post / "assets/proof"
    proof.mkdir(parents=True, exist_ok=True)
    (proof / f"x-{tw['id']}.json").write_bytes(raw)
    who = tw["author"]
    avatar = proof / f"x-{who['screen_name'].lower()}.jpg"
    avatar.write_bytes(fetch(re.sub(r"_(?:normal|bigger|mini)\.", "_400x400.", who["avatar_url"])))
    for i, ph in enumerate((tw.get("media") or {}).get("photos") or [], 1):
        (proof / f"x-{tw['id']}-{i}.jpg").write_bytes(fetch(ph["url"]))
        print(f"picture: assets/proof/x-{tw['id']}-{i}.jpg ({ph.get('width')}x{ph.get('height')})")
    when = datetime.datetime.fromtimestamp(tw["created_timestamp"]).strftime("%b %-d, %Y")
    text, article = tw.get("text") or "", tw.get("article")
    if article:
        print(f"this post is an X article: {article.get('title')}\nit opens with: {' '.join((article.get('preview_text') or '').split())}")
        text = re.sub(r"\s*https?://\S+$", "", text) or article.get("title") or text  # the post itself is often only the link
    missing = [k for k in ("likes", "views") if tw.get(k) is None]
    if missing:
        print(f"X gives no count of {' or '.join(missing)} for this post, so the card leaves it out.")
    card = {"avatar": str(avatar.relative_to(post)), "name": who["name"], "handle": "@" + who["screen_name"], "posted": when,
            "text": text, "stats": " · ".join(f"{tw[k]:,} {k}" for k in ("likes", "views") if k not in missing),
            "verified": bool((who.get("verification") or {}).get("verified"))}
    print("for the slide's \"tweets\" (shorten text only by cutting, and keep it in quotation marks):")
    print(json.dumps(card, ensure_ascii=False, indent=1))
    return 0


def shot(a) -> int:
    post = Path(a.post_dir).resolve()
    name = re.sub(r"\.png$", "", a.name, flags=re.I)
    if not name or re.search(r"[/\\]|\.\.", name):
        raise SystemExit(f'"{a.name}" is not a plain file name. Give a word like pricing: the picture is saved as assets/proof/pricing.png.')
    out = post / "assets/proof" / f"{name}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [shutil.which("node") or "node", str(HERE / "shot.mjs"), a.url, str(out), "--chrome", build_deck.chrome_path(), "--width", str(a.width)]
    for flag, v in (("--css", a.css), ("--find", a.find), ("--height", a.height)):
        if v:
            cmd += [flag, str(v)]
    if a.js:
        cmd.append("--js")
    return subprocess.run(cmd).returncode


# ------------------------------------------------------------------ copy checks

def plain(v) -> str:
    return re.sub(r"\*+", "", str(v)).strip()


SENTENCES = [("line1", "accent_line", "line3"), ("sub", "sub2"), ("head", "tail", "title"), ("body", "detail"), ("bubble",), ("tip",)]
NOT_LABELS = {"keyword", "bubble_at", "cue_at", "arrow", "focus", *(k for keys in SENTENCES for k in keys)}  # the middle four place things
QUOTED = re.compile(r"tweet|^quote\d*(_text|_author|_role)?$|headline|excerpt|article_title|^author_|byline")
FILE = re.compile(r"\.(png|jpe?g|webp|gif|svg|avif|mp4|webm|mov|m4v)$", re.I)


def slide_labels(s: dict) -> str:
    """The short words around the sentences: section and preview labels, kicker, figures with their unit, signs, a handle.
    Every field that is not a sentence, a setting, a file or a quote counts, so a layout's own fields are not missed."""
    def words(v) -> str:
        if isinstance(v, dict):
            v = " ".join(filter(None, map(words, v.values())))
        return "" if v is None or isinstance(v, (bool, list)) or FILE.search(str(v)) else plain(v)

    out = []
    for k, v in s.get("fields", {}).items():
        if k in NOT_LABELS or QUOTED.search(k) or (k == "num" and str(v).isdigit()):
            continue
        out += map(words, v if isinstance(v, list) else [v])
    return "\n\n".join(filter(None, out))


LISTED = ("step|tip|fix|rule|part|slide|item|day|stage|phase|number|no|lesson|mistake|test|service|level|round|lock|model|reason|question|"
          "idea|trick|way|tool|prompt|chapter|sign|habit|skill|example|option|myth|move")
PLACE = re.compile(rf"\b((?:{LISTED}) +)(?:\d\d? +of +\d\d?|\d)(?= *(?:·|$))|(?:^|(?<=·)) *\d\d? +of +\d\d?(?= *(?:·|$))", re.I | re.M)


def slide_figures(s: dict) -> str:
    """The labels as the figure check reads them. "Fix 4 · Auto tests" and "Step 3 of 5" are places in a list, not figures. "Costs 9" is a figure,
    and numbers[] holds figures only."""
    f = s.get("fields", {})
    return PLACE.sub(r"\1", slide_labels({"fields": {**f, "numbers": None}})) + "\n\n" + slide_labels({"fields": {"numbers": f.get("numbers")}})


def slide_text(s: dict) -> str:
    """Every word written for one slide. Other people's posts are left out: they are quoted, not written."""
    return "\n\n".join(filter(None, [slide_labels(s), slide_sentences(s)]))


def slide_sentences(s: dict) -> str:
    """The headline and the lines under it, in reading order: what the voice checks judge."""
    f = s.get("fields", {})
    parts = [" ".join(plain(f[k]) for k in keys if f.get(k)) for keys in SENTENCES]
    if f.get("keyword"):
        parts.append(f"Comment {plain(f['keyword'])} for the guide.")
    # one sentence per line: on a slide each stands on its own, and the checks read a line as one idea
    return "\n\n".join(line for p in parts if p for line in re.split(r"(?<=[.!?”])\s+(?=[A-Z0-9“$])", p))


def known_facts(post: Path) -> str:
    """What the figures on the slides may come from: plan.md, facts.md and the saved proof."""
    known = [p.read_text(encoding="utf-8", errors="ignore") for p in (post / "plan.md", post / "facts.md") if p.is_file()]
    for p in sorted((post / "assets/proof").glob("*.json")):
        tw = read_json(p).get("tweet")
        if isinstance(tw, dict):  # a saved X post vouches for what its card shows, not for its ids, times and other counts
            who = tw.get("author") or {}
            day = datetime.datetime.fromtimestamp(tw["created_timestamp"]).strftime("%b %-d, %Y") if tw.get("created_timestamp") else ""
            known.append(f"{who.get('name')} @{who.get('screen_name')} {day}\n{tw.get('text')}\n{tw.get('likes')} likes {tw.get('views')} views")
        else:
            known.append(p.read_text(encoding="utf-8", errors="ignore"))
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", "\n".join(known)).strip()  # the number check splits "19,250" on its comma


def check_copy(post: Path, deck: dict) -> list[str]:
    """Every slide and the caption through the three voice checks. Returns the problems found."""
    d = post / "work/voice"
    d.mkdir(parents=True, exist_ok=True)
    texts = {f"slide {i:02d}": slide_sentences(s) for i, s in enumerate(deck["slides"], 1)}
    labels = {f"slide {i:02d}": slide_figures(s) for i, s in enumerate(deck["slides"], 1)}
    caption = (deck.get("caption") or "").strip()
    problems = []
    if caption:
        texts["caption"] = caption
    else:
        problems.append('caption: deck.json has no "caption"')
    context = known_facts(post)
    tool = shutil.which("inkling-tweet")
    if tool:  # voice_gate_v5 is a module of that tool, not a command
        sys.path.insert(0, str(Path(tool).resolve().parents[1] / "src"))
    try:
        gate = importlib.import_module("voice_gate_v5").voice_gate_v5
    except ImportError:
        gate = None
        problems.append("voice_gate_v5: not found beside inkling-tweet, so that check did not run")

    def one(item):
        name, text = item
        path = d / f"final-{name.replace('slide ', '')}.txt"
        path.write_text(text + "\n", encoding="utf-8")
        found = []
        for tool, cmd in (("samin-voice", ["samin-voice", "check", "x-post", str(path), "--json"]),
                          ("inkling", ["inkling-tweet", "check", str(path), "--format", "x-post", "--json"])):
            r = run_tool(cmd, VOICE_TIME)
            try:
                res = json.loads(r.stdout)
                why = res.get("errors") or res.get("violations")
                finished = r.returncode == 0 if res["ok"] is True else bool(why)
            except (ValueError, KeyError, AttributeError):
                finished = False
            if not finished:
                found.append(f"{name}: {tool} check did not finish (exit {r.returncode}), run render again: {(r.stderr or r.stdout).strip()[-160:]}")
            elif res["ok"] is not True:
                found.append(f"{name}: {tool}: {json.dumps(why, ensure_ascii=False)[:300]}")
        if gate:
            score, bad = gate(text, context)
            # a label is no sentence, so of all the rules only the one about figures nobody gave applies
            made_up = [b for b in gate(labels.get(name, ""), context)[1] if re.match(r"invented_(num|pct|dollar|multiplier)", str(b))]
            if score != 1 or bad or made_up:
                bad = [*bad, *made_up]
                found.append(f"{name}: voice_gate_v5: {json.dumps(bad, ensure_ascii=False, default=str)[:300]}")
        return found

    with cf.ThreadPoolExecutor(10) as pool:
        for found in pool.map(one, texts.items()):
            problems += found
    last = deck["slides"][-1].get("fields", {})
    keyword = plain(last.get("keyword", ""))
    if not keyword:
        problems.append("last slide: no keyword (it must be a news-cta or pp-agent-cta slide)")
    elif caption and not re.search(rf"comment\s+{re.escape(keyword)}\b[^\n]*$", caption, re.I):
        problems.append(f"caption: its last line should ask for the comment {keyword}")
    return problems


def write_copy_md(post: Path, deck: dict, last: str | None) -> str:
    """Write copy.md from the deck and return its hash. `last` is the hash of the one this command wrote before:
    a file that is neither that one nor the new one has somebody's edits, so it is kept."""
    path = post / "copy.md"
    lines = [f"# {post.name}", "<!-- written from deck.json by carousel.py -->"]
    for i, s in enumerate(deck["slides"], 1):
        lines += [f"## Slide {i:02d}", slide_text(s)]
        lines += [f"{t.get('name', '')} {t.get('handle', '')}: {t.get('text', '')}" for t in s.get("fields", {}).get("tweets") or [] if isinstance(t, dict)]
    lines += ["## Caption", (deck.get("caption") or "").strip()]
    new = ("\n\n".join(lines) + "\n").encode()
    if path.is_file() and sha(path.read_bytes()) not in (last, sha(new)):
        kept = set_aside(path, post / "work/older")
        print(f"copy.md was not the version this command wrote last, so it is kept as {kept.relative_to(post)}; make changes in deck.json")
    path.write_bytes(new)
    return sha(new)


def own_brand(post: Path) -> Path:
    """A post made before the news layouts keeps its own copies of the layouts it uses."""
    return post / "brand" if (post / "brand/layouts").is_dir() else BRAND


# ------------------------------------------------------------------ render and ship

def texts(v) -> list[str]:
    """Every text value in a deck."""
    if isinstance(v, (dict, list)):
        return [t for x in (v.values() if isinstance(v, dict) else v) for t in texts(x)]
    return [v] if isinstance(v, str) else []


def inputs(post: Path, brand: Path) -> dict[str, str]:
    """The hash of every file that shapes the slides or says what they may claim. Paths inside the post are relative, so it can move."""
    def name(p: Path) -> str:
        return str(p.relative_to(post) if p.is_relative_to(post) else p)

    named = [t.strip() for t in texts(read_json(post / "deck.json"))]  # a picture may sit outside assets/
    files = [post / n for n in ("deck.json", "post.css", "facts.md", "plan.md", "copy.md", *named)]
    for folder in (post / "assets", brand, BRAND):  # what the brand folder lacks comes from this skill's own
        files += (p for p in folder.rglob("*") if not p.name.startswith("."))  # .DS_Store and the like; one the deck names counts
    return {"brand": name(brand), **{name(p): sha(p.read_bytes()) for p in files if os.path.isfile(p)}}


def outputs(post: Path, deck: dict) -> dict[str, bytes]:
    names = [*(f"slide-{i:02d}.png" for i in range(1, len(deck["slides"]) + 1)), "contact.jpg", "caption.txt"]
    return {n: (post / "out" / n).read_bytes() for n in names if (post / "out" / n).is_file()}


def incomplete(deck: dict, files: dict[str, bytes]) -> str:
    """What is wrong with the set in out/, or nothing: every file there, every slide the right size, no picture twice."""
    slides = [f"slide-{i:02d}.png" for i in range(1, len(deck["slides"]) + 1)]
    if gone := [n for n in (*slides, "contact.jpg", "caption.txt") if not files.get(n)]:
        return f"out/ has no {', '.join(gone)}"
    same: dict[bytes, str] = {}
    for n in slides:
        size = [int.from_bytes(files[n][16:20], "big"), int.from_bytes(files[n][20:24], "big")]
        if size != deck.get("size", [1080, 1350]):
            return f"{n} is {size[0]}x{size[1]}, not the size of the deck"
        if files[n] in same:
            return f"{n} is the same picture as {same[files[n]]}"
        same[files[n]] = n
    return ""


def keep_edits(post: Path, files: list[Path], known: dict, who: str) -> None:
    """Move every file that is not what `who` wrote there last into work/older, and say so. `known` holds the hashes of what it wrote."""
    kept = [f"{p.name} as {set_aside(p, post / 'work/older').name}" for p in files if p.is_file() and sha(p.read_bytes()) != known.get(p.name)]
    if kept:
        print(f"{who}: kept in work/older, because {who} has no record of writing them: {', '.join(kept)}. Make changes in deck.json")


def changed(before: dict, now: dict) -> str:
    names = sorted(k for k in {*before, *now} if before.get(k) != now.get(k))
    return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")


def last_render(post: Path) -> dict:
    """work/checks.json: the inputs of the last render, what it wrote to out/, and whether every check passed."""
    seen = read_json(post / "work/checks.json")
    return seen if isinstance(seen.get("inputs"), dict) and isinstance(seen.get("outputs"), dict) else {"inputs": {}, "outputs": {}}


def load_deck(post: Path) -> dict:
    try:
        deck = json.loads((post / "deck.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"no deck.json in {post}")
    except ValueError as e:
        raise SystemExit(f"deck.json is not valid JSON: {e}")
    slides = deck.get("slides") if isinstance(deck, dict) else None
    if not isinstance(slides, list) or not slides:
        raise SystemExit('deck.json has no slides; write it as {"caption": "...", "slides": [{"layout": "news-scene", "fields": {...}}]}')
    for i, s in enumerate(slides, 1):
        if not (isinstance(s, dict) and isinstance(s.get("fields", {}), dict)):
            raise SystemExit(f'deck.json: slide {i} is not written as {{"layout": "news-scene", "fields": {{...}}}}; fix it and run this again')
    if not isinstance(deck.get("caption") or "", str):
        raise SystemExit("deck.json: the caption is not text; put it in one pair of quotation marks")
    copy = post / "copy.md"
    if not (deck.get("caption") or "").strip() and copy.is_file():  # where hand-made posts keep it
        found = re.search(r"^##\s+Caption\s*\n+(.+?)(?=^## |\Z)", copy.read_text(encoding="utf-8"), re.M | re.S | re.I)
        deck["caption"] = found[1].strip() if found else ""
    return deck


def render_post(a) -> int:
    post = Path(a.post_dir).resolve()
    brand = Path(a.brand or own_brand(post)).resolve()
    before = inputs(post, brand)
    deck, seen = load_deck(post), last_render(post)
    need("samin-voice", "inkling-tweet", "node")
    checks, out = post / "work/checks.json", post / "out"
    before["copy.md"] = write_copy_md(post, deck, seen["inputs"].get("copy.md"))
    write_json(checks, {"inputs": before, "outputs": seen["outputs"], "clean": False})  # now, so a stopped render knows its own copy.md
    keep_edits(post, [*sorted(out.glob("slide-*.png")), out / "contact.jpg", out / "caption.txt"], seen["outputs"], "render")
    with cf.ThreadPoolExecutor(1) as pool:
        copy = pool.submit(check_copy, post, deck)
        code = render.main([str(post), "--stills", "--check", "--brand", str(brand)])
        problems = copy.result()
    print("copy: " + ("all checks pass" if not problems else f"{len(problems)} problem(s)"))
    for p in problems:
        print("  " + p)
    if not known_facts(post):
        print("  note: figures could not be checked, because this post has no plan.md, facts.md or saved proof; put its facts in facts.md and render again")
    wrote = seen["outputs"]
    if not code:
        caption = (deck.get("caption") or "").strip()
        if caption:  # from the deck: in copy.md a caption line that starts with # looks like the next heading
            (out / "caption.txt").write_text(caption + "\n", encoding="utf-8")
        files = outputs(post, deck)
        wrote = {n: sha(d) for n, d in files.items()}
        if wrong := incomplete(deck, files):
            print(f"render: {wrong}, so this render does not count; fix that and run render again", file=sys.stderr)
            code = 1
    moved = changed(before, inputs(post, brand))
    if moved:
        print(f"render: {moved} changed while the slides were being made, so this render does not count; run render again", file=sys.stderr)
    code = code or (4 if problems else 1 if moved else 0)
    write_json(checks, {"inputs": before, "outputs": wrote, "clean": not code})
    return code


def ship(a) -> int:
    post = Path(a.post_dir).resolve()
    seen, deck, why = last_render(post), load_deck(post), ""
    files = outputs(post, deck)
    if not seen.get("clean"):
        why = "there is no render yet that passed every check"
    elif moved := changed(seen["inputs"], inputs(post, Path(a.brand or post / seen["inputs"]["brand"]).resolve())):
        why = f"{moved} changed since the last render"
    elif moved := changed(seen["outputs"], {n: sha(d) for n, d in files.items()}):
        why = f"{moved} in out/ is not what the checked render wrote; if you edited it, put the change in deck.json"
    if why:
        print(f"ship: nothing delivered, because {why}. Run `carousel.py render`, look at out/contact.jpg, then ship again.", file=sys.stderr)
        return 1
    delivered = [*sorted(post.glob("slide-*.png")), post / "contact.jpg", post / "caption.txt"]
    last_ship = read_json(post / "qc.json").get("sha256")
    keep_edits(post, delivered, last_ship if isinstance(last_ship, dict) else {}, "ship")
    set_aside(post / "qc.json", post / "work/older")  # it vouches for the set before; the new one is written last
    for old in post.glob("slide-*.png"):
        if old.name not in files:
            set_aside(old, post / "work/older")
    for name, data in files.items():
        (post / name).write_bytes(data)
    slides, last = len(deck["slides"]), deck["slides"][-1].get("fields", {})
    write_json(post / "qc.json", {
        "made": datetime.datetime.now().isoformat(timespec="seconds"), "slides": slides, "size": deck.get("size", [1080, 1350]),
        "keyword": plain(last.get("keyword", "")), "layout": "no overflow, lint clean", "copy": "samin-voice, inkling and voice_gate_v5 pass on every slide and the caption",
        "published": False, "sha256": seen["outputs"],
        "art": [read_json(p) for p in sorted((post / "work/art").glob("scene-*.json"))]})
    print(f"delivered: {post}")
    print("cover: " + slide_text(deck["slides"][0]).replace("\n\n", " / "))
    print(f"slides: {slides}   keyword: {plain(last.get('keyword', ''))}\ncaption:\n{(post / 'caption.txt').read_text(encoding='utf-8').strip()}")
    return 0


def layout_fields() -> str:
    """The comment at the top of each news layout: its fields and what fits."""
    order = ("cover", "scene", "proof", "post", "cta")
    return "\n\n".join(re.match(r"<!--\s*(.*?)\s*-->", (BRAND / f"layouts/news-{n}.html").read_text(encoding="utf-8"), re.S)[1] for n in order)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=f"{__doc__}\n{layout_fields()}", formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="draft | xpost | shot | render | ship")
    p = sub.add_parser("draft", help="write the drafts and paint the scenes in plan.md")
    p.add_argument("post_dir")
    p.add_argument("--redo", nargs="*", default=[], metavar="ID", help="do these again although plan.md did not change")
    p.add_argument("--voice-only", action="store_true")
    p.add_argument("--art-only", action="store_true")
    p.add_argument("--engine", default="tinker", help="samin-voice engine (default tinker, as the skill asks)")
    p.set_defaults(run=draft)
    p = sub.add_parser("xpost", help="fetch one X post for a news-post slide")
    p.add_argument("post_dir")
    p.add_argument("url")
    p.set_defaults(run=xpost)
    p = sub.add_parser("shot", help="photograph a web page into assets/proof/<name>.png")
    p.add_argument("post_dir")
    p.add_argument("url")
    p.add_argument("name")
    p.add_argument("--css", help="just this element")
    p.add_argument("--find", help="just the smallest element that holds this text")
    p.add_argument("--width", type=int, default=560, help="page width in CSS px (default 560: a phone-readable column)")
    p.add_argument("--height", type=int, help="picture height when shooting the top of the page (default: width)")
    p.add_argument("--js", action="store_true", help="let the page run scripts (off by default: no cookie banners)")
    p.set_defaults(run=shot)
    for name, fn, text in (("render", render_post, "build, check and take the slides"), ("ship", ship, "deliver the last clean render, if nothing changed since")):
        p = sub.add_parser(name, help=text)
        p.add_argument("post_dir")
        p.add_argument("--brand", help="brand folder (default: the post's own, or this skill's)")
        p.set_defaults(run=fn)
    a = ap.parse_args(argv)
    try:
        return a.run(a)
    except build_deck.BuildError as e:
        print(f"carousel: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
