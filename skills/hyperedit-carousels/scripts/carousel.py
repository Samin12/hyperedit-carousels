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
    cut    on white, sits cut out on the paper (16:9 unless you give another ratio)
    full   a whole scene with a background, shown in a frame (set "framed": true on the slide)
and only needs what happens in it: who the characters are and how the art looks is added for you.
Edit plan.md and run `draft` again to redo just what changed. Nothing is overwritten: the version before
moves to work/. Pictures land in assets/scene-01.png, drafts in work/voice/01.md.

deck.json: {"caption": "...", "slides": [{"layout": "news-scene", "fields": {...}}]}. The news-* layouts need
no CSS; each one lists its fields at the top of brand/layouts/<name>.html.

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
                wrong.append((n, f"this section already has a {part}: line; keep one, or start a new section"))
            cur[part] = [voice.group(1) if voice else scene.group(3)]
            at[sid, part] = n
            if scene:
                kind = (scene.group(1) or ("cover" if len(out) == 1 else "cut")).lower()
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
    style = scene_style(post)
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
            print(f"scene {sid}: {text if ok else 'FAILED: ' + text}")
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
    raw = fetch(f"https://api.fxtwitter.com/{m.group(1)}/status/{m.group(2)}")
    tw = json.loads(raw)["tweet"]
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
    card = {"avatar": str(avatar.relative_to(post)), "name": who["name"], "handle": "@" + who["screen_name"], "posted": when,
            "text": tw["text"], "stats": f"{tw['likes']:,} likes · {tw['views'] or 0:,} views",
            "verified": bool((who.get("verification") or {}).get("verified"))}
    print("for the slide's \"tweets\" (shorten text only by cutting, and keep it in quotation marks):")
    print(json.dumps(card, ensure_ascii=False, indent=1))
    return 0


def shot(a) -> int:
    post = Path(a.post_dir).resolve()
    out = post / "assets/proof" / f"{a.name}.png"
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


def check_copy(post: Path, deck: dict) -> list[str]:
    """Every slide and the caption through the three voice checks. Returns the problems found."""
    d = post / "work/voice"
    d.mkdir(parents=True, exist_ok=True)
    texts = {f"slide {i:02d}": slide_sentences(s) for i, s in enumerate(deck["slides"], 1)}
    labels = {f"slide {i:02d}": slide_labels(s) for i, s in enumerate(deck["slides"], 1)}
    caption = (deck.get("caption") or "").strip()
    problems = []
    if caption:
        texts["caption"] = caption
    else:
        problems.append('caption: deck.json has no "caption"')
    known = [p.read_text(encoding="utf-8", errors="ignore") for p in
             [post / "plan.md", post / "facts.md", *sorted((post / "assets/proof").glob("*.json"))] if p.is_file()]
    context = re.sub(r"(?<=\d),(?=\d{3}\b)", "", "\n".join(known))  # the number check splits "19,250" on its comma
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
            r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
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
            # a label is no sentence, so of all the rules only the one about figures nobody gave applies; "Tip 3" is a place, not a figure
            label = re.sub(r"\b(tip|step|part|rule|level|round|reason) \d+", r"\1", labels.get(name, ""), flags=re.I)
            made_up = [b for b in gate(label, context)[1] if re.match(r"invented_(num|pct|dollar|multiplier)", str(b))]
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
        lines += [f"{t['name']} {t['handle']}: {t['text']}" for t in s.get("fields", {}).get("tweets", [])]
    lines += ["## Caption", (deck.get("caption") or "").strip()]
    new = ("\n\n".join(lines) + "\n").encode()
    if path.is_file() and sha(path.read_bytes()) not in (last, sha(new)):
        kept = set_aside(path, post / "work/older")
        print(f"copy.md had changes that were not in deck.json: that version is now {kept.relative_to(post)}; make changes in deck.json")
    path.write_bytes(new)
    return sha(new)


def own_brand(post: Path) -> Path:
    """A post made before the news layouts keeps its own copies of the layouts it uses."""
    return post / "brand" if (post / "brand/layouts").is_dir() else BRAND


# ------------------------------------------------------------------ render and ship

def inputs(post: Path, brand: Path) -> dict[str, str]:
    """The hash of every file that shapes the slides or says what they may claim."""
    deck = post / "deck.json"
    text = deck.read_text(encoding="utf-8") if deck.is_file() else ""
    named = [n for n in re.findall(r'"([^"\\\n]{1,120})"', text) if FILE.search(n)]  # a picture may sit outside assets/
    files = [post / n for n in ("deck.json", "post.css", "facts.md", "plan.md", "copy.md", *named)]
    for folder in (post / "assets", brand, BRAND):  # what the brand folder lacks comes from this skill's own
        files += folder.rglob("*")
    return {"brand": str(brand), **{str(p.relative_to(post) if p.is_relative_to(post) else p): sha(p.read_bytes())
                                    for p in files if p.is_file() and not p.name.startswith(".")}}


def outputs(post: Path, deck: dict) -> dict[str, bytes]:
    names = [*(f"slide-{i:02d}.png" for i in range(1, len(deck["slides"]) + 1)), "contact.jpg", "caption.txt"]
    return {n: (post / "out" / n).read_bytes() for n in names if (post / "out" / n).is_file()}


def changed(before: dict, now: dict) -> str:
    names = sorted(k for k in {*before, *now} if before.get(k) != now.get(k))
    return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")


def last_render(post: Path) -> dict:
    """work/checks.json: the inputs of the last render, and its outputs when every check passed."""
    try:
        seen = json.loads((post / "work/checks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    return seen if isinstance(seen.get("inputs"), dict) else {"inputs": {}, "outputs": {}}


def load_deck(post: Path) -> dict:
    try:
        deck = json.loads((post / "deck.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"no deck.json in {post}")
    except ValueError as e:
        raise SystemExit(f"deck.json is not valid JSON: {e}")
    copy = post / "copy.md"
    if not (deck.get("caption") or "").strip() and copy.is_file():  # where hand-made posts keep it
        found = re.search(r"^##\s+Caption\s*\n+(.+?)(?=^## |\Z)", copy.read_text(encoding="utf-8"), re.M | re.S | re.I)
        deck["caption"] = found[1].strip() if found else ""
    return deck


def render_post(a) -> int:
    post = Path(a.post_dir).resolve()
    brand = Path(a.brand or own_brand(post)).resolve()
    before = inputs(post, brand)
    deck = load_deck(post)
    before["copy.md"] = write_copy_md(post, deck, last_render(post)["inputs"].get("copy.md"))
    with cf.ThreadPoolExecutor(1) as pool:
        copy = pool.submit(check_copy, post, deck)
        code = render.main([str(post), "--stills", "--check", "--brand", str(brand)])
        problems = copy.result()
    print("copy: " + ("all checks pass" if not problems else f"{len(problems)} problem(s)"))
    for p in problems:
        print("  " + p)
    moved = changed(before, inputs(post, brand))
    if moved:
        print(f"render: {moved} changed while the slides were being made, so this render does not count; run render again", file=sys.stderr)
    code = code or (4 if problems else 1 if moved else 0)
    (post / "work").mkdir(exist_ok=True)
    (post / "work/checks.json").write_text(json.dumps({
        "inputs": before, "outputs": {} if code else {n: sha(d) for n, d in outputs(post, deck).items()},
        "copy_problems": problems}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return code


def ship(a) -> int:
    post = Path(a.post_dir).resolve()
    seen, deck, why = last_render(post), load_deck(post), ""
    files = outputs(post, deck)
    if not seen["outputs"]:
        why = "there is no render yet that passed every check"
    elif moved := changed(seen["inputs"], inputs(post, Path(a.brand or seen["inputs"]["brand"]).resolve())):
        why = f"{moved} changed since the last render"
    elif moved := changed(seen["outputs"], {n: sha(d) for n, d in files.items()}):
        why = f"{moved} in out/ changed since the render that was checked"
    if why:
        print(f"ship: nothing delivered, because {why}. Run `carousel.py render`, look at out/contact.jpg, then ship again.", file=sys.stderr)
        return 1
    slides = [n for n in files if n.startswith("slide-")]
    if len(files) != len(deck["slides"]) + 2:
        print(f"ship: nothing delivered, because out/ holds only {', '.join(files)}; run render again and read what it says", file=sys.stderr)
        return 1
    same = {}
    for n in slides:
        size = [int.from_bytes(files[n][16:20], "big"), int.from_bytes(files[n][20:24], "big")]
        if size != deck.get("size", [1080, 1350]):
            print(f"ship: {n} is {size[0]}x{size[1]}", file=sys.stderr)
            return 1
        if files[n] in same:
            print(f"ship: {n} is the same picture as {same[files[n]]}", file=sys.stderr)
            return 1
        same[files[n]] = n
    set_aside(post / "qc.json", post / "work/older")  # it vouches for the set before; the new one is written last
    for old in post.glob("slide-*.png"):
        if old.name not in files:
            set_aside(old, post / "work/older")
    for name, data in files.items():
        (post / name).write_bytes(data)
    first, last = deck["slides"][0]["fields"], deck["slides"][-1]["fields"]
    art = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((post / "work/art").glob("scene-*.json"))]
    (post / "qc.json").write_text(json.dumps({
        "made": datetime.datetime.now().isoformat(timespec="seconds"), "slides": len(slides), "size": deck.get("size", [1080, 1350]),
        "keyword": plain(last.get("keyword", "")), "layout": "no overflow, lint clean", "copy": "samin-voice, inkling and voice_gate_v5 pass on every slide and the caption",
        "published": False, "sha256": seen["outputs"], "art": art}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"delivered: {post}")
    print("cover: " + slide_text({"fields": first}).replace("\n\n", " / "))
    print(f"slides: {len(slides)}   keyword: {plain(last.get('keyword', ''))}\ncaption:\n{(post / 'caption.txt').read_text(encoding='utf-8').strip()}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
