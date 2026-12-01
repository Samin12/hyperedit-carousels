#!/usr/bin/env python3
"""Push a rendered hyperedit-carousels deck straight into Draftfeed as a native carousel item.

Usage:
    python3 push_draftfeed.py <post_dir> --title "..." --topic "..." [--pillar workflows] [--via built] [--angle "..."]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

DEFAULT_API = "http://127.0.0.1:8787"
DEFAULT_DRAFTFEED = Path.home() / "SaminOS" / "Projects" / "draftfeed"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Push a rendered carousel to Draftfeed.")
    ap.add_argument("post_dir", help="Post directory containing out/slide-*.png and out/caption.txt")
    ap.add_argument("--title", required=True, help="Carousel title")
    ap.add_argument("--topic", required=True, help="Short topic label")
    ap.add_argument("--pillar", default=None, help="Optional content pillar id (e.g. workflows, agents, creative-ai)")
    ap.add_argument("--via", default="built", help="Source chip (built, github, video, format, channel)")
    ap.add_argument("--angle", default="", help="One-line Why angle")
    ap.add_argument("--api", default=os.environ.get("DRAFTFEED_API_URL", DEFAULT_API))
    ap.add_argument("--draftfeed-dir", default=str(DEFAULT_DRAFTFEED))
    a = ap.parse_args(argv)

    post = Path(a.post_dir).resolve()
    out = post / "out"
    slides = sorted(out.glob("slide-*.png"))
    if not slides:
        print(f"error: no slide-*.png found in {out}. Run render.py first.", file=sys.stderr)
        return 1

    caption_path = out / "caption.txt"
    if not caption_path.is_file():
        print(f"error: missing {caption_path}. Put ## Caption in copy.md and render first.", file=sys.stderr)
        return 1
    caption = caption_path.read_text(encoding="utf-8").strip()

    deck_path = post / "deck.json"
    w, h = 1080, 1350
    if deck_path.is_file():
        deck = json.loads(deck_path.read_text(encoding="utf-8"))
        sz = deck.get("size")
        if isinstance(sz, list) and len(sz) == 2:
            w, h = int(sz[0]), int(sz[1])

    df_dir = Path(a.draftfeed_dir).resolve()
    media_dir = df_dir / "server" / "media"
    if not media_dir.is_dir():
        print(f"error: Draftfeed media dir not found: {media_dir}", file=sys.stderr)
        return 1

    stamp = hex(int(time.time()))[2:]
    slug = "".join(ch if ch.isalnum() else "_" for ch in post.name.lower())[:28].strip("_")
    media_entries = []
    for i, slide in enumerate(slides, 1):
        fname = f"cr_{slug}_{stamp}_{i:02d}.png"
        dest = media_dir / fname
        shutil.copy2(slide, dest)
        os.chmod(dest, 0o644)
        media_entries.append({
            "type": "image",
            "url": f"/media/{fname}",
            "width": w,
            "height": h,
            "alt": f"{a.title} — Slide {i}/{len(slides)}",
        })

    payload = {
        "kind": "carousel",
        "title": a.title,
        "text": caption,
        "topic": a.topic,
        "media": media_entries,
    }
    req = urllib.request.Request(
        f"{a.api.rstrip('/')}/items",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        item = json.loads(resp.read().decode("utf-8"))

    item_id = item["id"]
    db_path = df_dir / "server" / "data.db"
    if db_path.is_file() and (a.pillar or a.via or a.angle):
        con = sqlite3.connect(str(db_path))
        cur = con.cursor()
        updates = []
        vals = []
        if a.pillar:
            updates.append("pillar = ?")
            vals.append(a.pillar)
        if a.via:
            updates.append("via = ?")
            vals.append(a.via)
        if a.angle:
            updates.append("angle = ?")
            vals.append(a.angle)
        vals.append(item_id)
        cur.execute(f"UPDATE items SET {', '.join(updates)} WHERE id = ?", vals)
        con.commit()
        con.close()

    print(f"pushed {item_id} ({len(media_entries)} slides) to {a.api}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
