#!/usr/bin/env python3
"""Render a post's slides with HyperFrames.

    python render.py <post_dir> [--stills | --video] [--only 3] [--brand <brand_dir>] [--no-build] [--check]
                     [--engine fast|hyperframes]

Builds <post>/build/ first (build_deck.py), then:
  --stills  out/slide-01.png ... a snapshot of each slide near its end, at full size. Taken in the same
            browser pass as the overflow check (about 2 s). --engine hyperframes uses `hyperframes snapshot`
            instead (about 10 s, same pixels).
  --video   out/slide-01.mp4 ... each slide's window rendered to H.264 (CRF 14, 30 fps)
  (neither: deck.json "output", default stills)
Then out/contact.jpg (all slides in a grid) and out/caption.txt (the "## Caption" section of copy.md).
Prints every output path. Python 3.9+, standard library only. Needs Node 22+ (npx); ffmpeg optional.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_deck  # noqa: E402


def run(cmd: list[str], what: str) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        tail = "\n".join((r.stdout + "\n" + r.stderr).strip().splitlines()[-25:])
        raise build_deck.BuildError(f"{what} failed (exit {r.returncode}):\n{tail}")
    return r


def json_from(text: str) -> dict:
    i = text.find("{")
    if i < 0:
        raise ValueError("no JSON in output")
    return json.loads(text[i:])


def fast_stills(build: Path, slides: list[dict], out_dir: Path) -> tuple[list[Path], int]:
    """Check and photograph every slide in one browser launch. Returns (pictures, overflow exit code)."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    code = build_deck.run_overflow(build, shots=out_dir)
    if code not in (0, 3):
        raise build_deck.BuildError(f"could not photograph the slides (exit {code})")
    shots = [out_dir / f"slide-{s['n']:02d}.png" for s in slides]
    missing = [p.name for p in shots if not p.is_file()]
    if missing:
        raise build_deck.BuildError(f"no picture for {', '.join(missing)}")
    return shots, code


def snapshot(build: Path, times: list[float], out_dir: Path) -> list[Path]:
    """HyperFrames snapshot at exact times. Returns the PNG paths in the order of `times`."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    at = ",".join(f"{t:.3f}" for t in times)
    r = run(build_deck.npx_cmd() + ["snapshot", str(build), "--at", at, "--no-end", "-o", str(out_dir), "--json"],
            "hyperframes snapshot")
    frames = json_from(r.stdout).get("frames", [])
    if len(frames) != len(times):
        raise build_deck.BuildError(f"snapshot returned {len(frames)} frames for {len(times)} times")
    frames.sort(key=lambda f: f["time"])
    return [Path(f["path"]) for f in frames]


def render_video(build: Path, start: float, end: float, dest: Path) -> None:
    run(build_deck.npx_cmd() + ["render", str(build), "--start", f"{start:g}", "--end", f"{end:g}",
                                "--fps", "30", "--crf", "14", "--format", "mp4", "-o", str(dest), "--quiet"],
        f"hyperframes render {dest.name}")
    if not dest.is_file() or dest.stat().st_size == 0:
        raise build_deck.BuildError(f"render produced no file at {dest}")


def probe_duration(path: Path) -> float | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return None


def contact_sheet(images: list[Path], dest: Path, work: Path, bg: str = "0xE6E1D8") -> bool:
    """Grid of all slides with ffmpeg. Returns False when ffmpeg is missing."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not images:
        return False
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    for i, p in enumerate(images, 1):
        shutil.copy2(p, work / f"{i:03d}.png")
    n = len(images)
    cols = n if n <= 4 else (4 if n <= 8 else 5)
    rows = math.ceil(n / cols)
    vf = f"scale=360:-2:flags=lanczos,tile={cols}x{rows}:padding=16:margin=28:color={bg}"
    r = subprocess.run([ffmpeg, "-y", "-v", "error", "-framerate", "1", "-i", str(work / "%03d.png"),
                        "-vf", vf, "-frames:v", "1", "-q:v", "2", str(dest)], capture_output=True, text=True)
    return r.returncode == 0 and dest.is_file()


def last_frame(video: Path, at: float, dest: Path) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    r = subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", f"{at:.3f}", "-i", str(video), "-frames:v", "1", str(dest)],
                       capture_output=True, text=True)
    return r.returncode == 0 and dest.is_file()


def caption(post: Path, out: Path) -> Path | None:
    cm = post / "copy.md"
    if not cm.is_file():
        return None
    text = cm.read_text(encoding="utf-8")
    m = re.search(r"^##[ \t]+Caption[ \t]*#*[ \t]*$(.*?)(?=^#{1,2}[ \t]|\Z)", text, re.M | re.S | re.I)
    if not m or not m.group(1).strip():
        return None
    dest = out / "caption.txt"
    dest.write_text(m.group(1).strip() + "\n", encoding="utf-8")
    return dest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Render a post's slides with HyperFrames into <post>/out/.")
    ap.add_argument("post_dir")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--stills", action="store_true", help="PNG per slide (default when deck.json says stills)")
    g.add_argument("--video", action="store_true", help="MP4 per slide")
    ap.add_argument("--only", type=int, help="render just this slide number (1-based)")
    ap.add_argument("--brand", help="brand folder (default: <post>/../../brand, else the starter layouts)")
    ap.add_argument("--no-build", action="store_true", help="use the existing build/ as is")
    ap.add_argument("--check", action="store_true", help="run lint + the overflow check before rendering")
    ap.add_argument("--engine", choices=("fast", "hyperframes"), default="fast",
                    help="how stills are taken: fast (default) or HyperFrames' own snapshot command")
    a = ap.parse_args(argv)

    post = Path(a.post_dir).resolve()
    build = post / "build"
    out = post / "out"
    t0 = time.time()
    try:
        if a.no_build:
            mpath = build / "manifest.json"
            if not mpath.is_file():
                raise build_deck.BuildError(f"--no-build but {mpath} does not exist")
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        else:
            manifest = build_deck.build(post, a.brand, a.only)
        mode = "video" if a.video else "stills" if a.stills else manifest.get("output", "stills")
        fast = mode == "stills" and a.engine == "fast"
        shots: list[Path] = []
        picked = [s for s in manifest["slides"] if a.only is None or s["n"] == a.only]
        lint = build_deck.start_lint(build) if a.check else None
        t_shots = time.time()
        overflow = 0
        if fast:
            try:
                shots, overflow = fast_stills(build, picked, build / ".snap")
            except build_deck.BuildError as e:
                print(f"render: {e}; using HyperFrames' snapshot instead", file=sys.stderr)
                fast = False
        if a.check:
            if not fast:
                overflow = build_deck.run_overflow(build)
            lint_errors = build_deck.run_lint(build, lint)
            if overflow or lint_errors:
                print("render: --check found problems; fix them (or render without --check)", file=sys.stderr)
                if shots:  # out/ keeps the last good set; look at these to see the problem
                    print(f"  pictures of this version, not in out/: {build / '.snap'}", file=sys.stderr)
                return 3

        if mode not in ("stills", "video"):
            raise build_deck.BuildError(f"deck.json output must be stills or video, got {mode!r}")
        slides = manifest["slides"]
        if a.only is not None:
            slides = [s for s in slides if s["n"] == a.only]
            if not slides:
                raise build_deck.BuildError(f"slide {a.only} is not in the build (rebuild without --no-build)")
        out.mkdir(parents=True, exist_ok=True)
        if a.only is None:  # a full render replaces the old set of the same kind
            for old in out.glob("slide-*.png" if mode == "stills" else "slide-*.mp4"):
                old.unlink()
        written: list[Path] = []

        if mode == "stills":
            if not fast:
                t_shots = time.time()
                shots = snapshot(build, [s["still_at"] for s in slides], build / ".snap")
            for s, shot in zip(slides, shots):
                dest = out / f"slide-{s['n']:02d}.png"
                shutil.copy2(shot, dest)
                written.append(dest)
            print(f"stills: {len(written)} in {time.time() - t_shots:.1f}s")
        else:
            for s in slides:
                t = time.time()
                dest = out / f"slide-{s['n']:02d}.mp4"
                render_video(build, s["start"], s["end"], dest)
                d = probe_duration(dest)
                want = s["end"] - s["start"]
                extra = f", {d:.2f}s" if d is not None else ""
                if d is not None and abs(d - want) > 0.1:
                    build_deck.warn(f"{dest.name} is {d:.2f}s, expected {want:g}s")
                print(f"video: {dest.name} in {time.time() - t:.1f}s{extra}")
                written.append(dest)

        # contact sheet: every slide in out/, not just the ones rendered now
        sheet = out / "contact.jpg"
        sheet.unlink(missing_ok=True)  # the one before must not stand in for this one if making it fails
        sheet_note = None
        if mode == "stills":
            frames = sorted(out.glob("slide-*.png"))
        else:
            frames = []
            fdir = build / ".contact-frames"
            fdir.mkdir(parents=True, exist_ok=True)
            for v in sorted(out.glob("slide-*.mp4")):
                d = probe_duration(v) or manifest["seconds"]
                f = fdir / (v.stem + ".png")
                if last_frame(v, max(0.0, d - 0.25), f):
                    frames.append(f)
        if contact_sheet(frames, sheet, build / ".contact"):
            pass
        else:
            # no ffmpeg: HyperFrames snapshot makes its own grid of the frames it takes
            try:
                made = build / ".snap" / "contact-sheet.jpg"
                if not (mode == "stills" and made.is_file()):
                    times = [s["still_at"] for s in manifest["slides"]]
                    snap_dir = build / ".snap-sheet"
                    snapshot(build, times, snap_dir)
                    made = snap_dir / "contact-sheet.jpg"
                if made.is_file():
                    shutil.copy2(made, sheet)
                    sheet_note = "contact sheet from HyperFrames snapshot (ffmpeg not found)"
                else:
                    sheet_note = "no contact sheet: ffmpeg not found and HyperFrames made no grid"
            except build_deck.BuildError as e:
                sheet_note = f"no contact sheet: {e}"
        cap = caption(post, out)
    except build_deck.BuildError as e:
        print(f"render: error: {e}", file=sys.stderr)
        return 1

    print(f"done in {time.time() - t0:.1f}s")
    for p in written:
        print(f"  {p}")
    if sheet.is_file():
        print(f"  {sheet}")
    if sheet_note:
        print(f"  note: {sheet_note}")
    if cap:
        print(f"  {cap}")
    else:
        print("  note: no '## Caption' section in copy.md, so no caption.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
