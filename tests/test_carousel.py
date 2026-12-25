"""Checks for the carousel engine. Services are replaced by stand-in commands, so nothing is called or spent.

    python3 -m unittest discover tests            (needs Node 22+, ffmpeg and HyperFrames' Chrome for the render tests)
"""
import contextlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1] / "skills/hyperedit-carousels"
sys.path.insert(0, str(ROOT / "scripts"))
import build_deck  # noqa: E402
import carousel  # noqa: E402
import render  # noqa: E402

STAND_IN = """#!/bin/sh
# stand-in for %(name)s: notes the call, waits for $TOGETHER calls to be running, writes the file it is asked for
echo "%(name)s $*" > "$CALLS/%(name)s.$$"
n=0
while [ "$(ls "$CALLS" | wc -l)" -lt "${TOGETHER:-0}" ]; do
  n=$((n+1)); [ $n -gt 600 ] && echo "still alone after a minute" >&2 && exit 1
  sleep 0.1
done
[ -n "$FAIL" ] && case "$*" in *"$FAIL"*) echo "$FAIL_WITH" >&2; exit 1;; esac
while [ $# -gt 0 ]; do [ "$1" = --out ] && out=$2; shift; done
[ -n "$out" ] && cp "%(give)s" "$out"
%(say)s
"""


def png(path, w=64, h=80, rgb=(200, 80, 40), tags=()):
    raw = b"".join(b"\0" + bytes(rgb) * w for _ in range(h))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + b"".join(chunk(k, d) for k, d in tags) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


def quiet(fn, *a):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn(*a)
    return code, out.getvalue() + err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="carousel test "))  # a space in the path on purpose
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.post = self.tmp / "post"
        self.post.mkdir()
        self.env = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.env)))

    def stand_ins(self):
        bin_ = self.tmp / "bin"
        bin_.mkdir()
        (self.tmp / "calls").mkdir()
        (self.tmp / "src").mkdir()  # inkling-tweet keeps this check in src/, next to its bin/
        (self.tmp / "src/voice_gate_v5.py").write_text("def voice_gate_v5(text, context):\n    return 1, []\n")
        (self.tmp / "draft.txt").write_text("A draft.\n")
        ok = """echo '{"ok": true, "errors": []}'"""
        for name, give, say in (("samin-voice", self.tmp / "draft.txt", ok), ("inkling-tweet", self.tmp / "draft.txt", ok),
                                ("gemini-api", png(self.tmp / "art.png"), "echo wrote")):
            f = bin_ / name
            f.write_text(STAND_IN % dict(name=name, give=give, say=say))
            f.chmod(0o755)
        os.environ.update(PATH=f"{bin_}:{os.environ['PATH']}", CALLS=str(self.tmp / "calls"))

    def calls(self, word=""):
        return [f for f in (self.tmp / "calls").glob("*") if word in f.name]


class Plan(Base):
    def test_reads_sections_and_defaults(self):
        (self.post / "plan.md").write_text("# KEY\n\n## 1\nvoice: Three lines.\n- a fact\n- another\nscene: A city\nat night.\n"
                                           "## Slide 2\nscene: A couch.\n## 03\nscene full 1:1: A vault.\n## caption\nvoice: Short.\n- a fact\n")
        plan = carousel.read_plan(self.post)
        self.assertEqual(list(plan), ["01", "02", "03", "caption"])
        self.assertEqual(plan["01"]["voice"], "task: Three lines.\n- a fact\n- another\n")
        self.assertEqual((plan["01"]["kind"], plan["01"]["ratio"], plan["01"]["scene"]), ("cover", "4:5", "A city at night."))
        self.assertEqual((plan["02"]["kind"], plan["02"]["ratio"]), ("cut", "16:9"))
        self.assertEqual((plan["03"]["kind"], plan["03"]["ratio"]), ("full", "1:1"))

    def test_the_first_slide_is_the_cover_wherever_the_caption_stands(self):
        (self.post / "plan.md").write_text("## caption\nvoice: Short.\n- a fact\n## 01\nvoice: Three lines.\n- a fact\nscene: A city.\n## 02\nscene: A couch.\n")
        plan = carousel.read_plan(self.post)
        self.assertEqual([(plan[s]["kind"], plan[s]["ratio"]) for s in ("01", "02")], [("cover", "4:5"), ("cut", "16:9")])

    def test_a_fact_may_start_with_voice_or_scene(self):
        (self.post / "plan.md").write_text("## 01\nvoice: Three lines.\nVoice: it can read aloud.\nScene: it knows where you are.\nscene cover: A city.\n## 02\nVoice: Two.\n- a fact\n")
        plan = carousel.read_plan(self.post)
        self.assertEqual(plan["01"]["voice"], "task: Three lines.\nVoice: it can read aloud.\nScene: it knows where you are.\n")
        self.assertEqual(plan["01"]["scene"], "A city.")
        self.assertEqual(plan["02"]["voice"], "task: Two.\n- a fact\n", "a section may still open with a capital")

    def test_slide_text_leaves_other_peoples_posts_out(self):
        text = carousel.slide_text({"fields": {"head": "The *bill?*", "tail": "$30.", "body": "One. Two.", "tweets": [{"text": "not mine"}], "keyword": "KEY"}})
        self.assertEqual(text, "The bill?\n\n$30.\n\nOne.\n\nTwo.\n\nComment KEY for the guide.")


class Proof(Base):
    TWEET = {"id": "20", "text": "Hello there.", "likes": 1234, "views": 56789, "created_timestamp": 1792000000,
             "author": {"screen_name": "Ann", "name": "Ann", "avatar_url": "https://x/a_normal.jpg"}}

    def xpost(self, answer):
        def fetch(url):
            if isinstance(answer, str) and "api." in url:
                raise SystemExit(f"could not fetch {url}: {answer}")
            return json.dumps(answer).encode()
        with mock.patch.object(carousel, "fetch", fetch):
            return quiet(carousel.main, ["xpost", str(self.post), "https://x.com/ann/status/20"])

    def test_xpost_gives_a_card(self):
        code, out = self.xpost({"tweet": self.TWEET})
        self.assertEqual(code, 0)
        self.assertIn('"stats": "1,234 likes · 56,789 views"', out)
        self.assertIn('"text": "Hello there."', out)

    def test_xpost_gives_an_articles_title_and_preview(self):
        article = {"title": "How it works", "preview_text": "It starts\nwith a bug."}
        code, out = self.xpost({"tweet": {**self.TWEET, "text": "https://x.com/i/article/9", "article": article}})
        self.assertEqual(code, 0)
        self.assertIn("X article: How it works\nit opens with: It starts with a bug.\n", out)
        self.assertIn('"text": "How it works"', out)
        self.assertIn('"text": "Read this:"', self.xpost({"tweet": {**self.TWEET, "text": "Read this: https://t.co/x", "article": article}})[1])

    def test_xpost_leaves_out_a_count_x_does_not_give(self):
        code, out = self.xpost({"tweet": {**self.TWEET, "views": None}})
        self.assertEqual(code, 0)
        self.assertIn("no count of views", out)
        self.assertIn('"stats": "1,234 likes"', out)
        few = {k: v for k, v in self.TWEET.items() if k not in ("likes", "views")}
        self.assertIn('"stats": ""', self.xpost({"tweet": few})[1])

    def test_xpost_says_in_one_line_that_a_post_is_gone(self):
        for answer in ({"code": 404, "tweet": None}, {"code": 404}, "HTTP Error 404: Not Found", "HTTP Error 401: Unauthorized"):
            with self.assertRaises(SystemExit) as stop:
                self.xpost(answer)
            self.assertIn("deleted, private or mistyped", str(stop.exception))
            self.assertNotIn("\n", str(stop.exception))
        with self.assertRaises(SystemExit) as stop:
            self.xpost("timed out")
        self.assertIn("timed out", str(stop.exception))

    def test_shot_saves_one_plain_name_in_the_proof_folder(self):
        with mock.patch.object(carousel.subprocess, "run", return_value=mock.Mock(returncode=0)) as run, \
                mock.patch.object(build_deck, "chrome_path", return_value="chrome"):
            for name in ("hero", "hero.png", "Hero.PNG"):
                self.assertEqual(carousel.main(["shot", str(self.post), "https://example.com", name]), 0)
                self.assertEqual(Path(run.call_args[0][0][3]).name.lower(), "hero.png")
            run.reset_mock()
            for name in ("a/b", "../hero", "..", ".png", ""):
                with self.assertRaises(SystemExit) as stop:
                    carousel.main(["shot", str(self.post), "https://example.com", name])
                self.assertIn("not a plain file name", str(stop.exception))
            run.assert_not_called()


class Draft(Base):
    PLAN = "## 01\nvoice: Cover.\n- f\nscene cover: A.\n## 02\nvoice: Two.\n- f\nscene cut: B.\n## 03\nvoice: Three.\n- f\nscene full: C.\n## caption\nvoice: Cap.\n- f\n"

    def draft(self, *args):
        return quiet(carousel.main, ["draft", str(self.post), *args])

    def test_runs_side_by_side_then_only_what_changed(self):
        self.stand_ins()
        (self.post / "plan.md").write_text(self.PLAN)
        os.environ["TOGETHER"] = "7"  # every stand-in waits until all seven have started
        self.assertEqual(self.draft()[0], 0)
        del os.environ["TOGETHER"]
        self.assertEqual(len(self.calls()), 7)
        self.assertIn("nothing changed", self.draft()[1])
        self.assertEqual(len(self.calls()), 7)
        (self.post / "plan.md").write_text(self.PLAN.replace("scene cut: B.", "scene cut: B, but at night."))
        self.assertEqual(self.draft()[0], 0)
        self.assertEqual(len(self.calls()), 8)
        self.assertTrue((self.post / "work/art/scene-02.v1.png").is_file(), "the version before is kept")
        self.draft("--redo", "caption")
        self.assertEqual(len(self.calls("samin-voice")), 5)
        self.assertTrue((self.post / "work/voice/caption.v1.md").is_file())

    def test_a_failure_is_reported_and_tried_again_next_time(self):
        self.stand_ins()
        (self.post / "plan.md").write_text(self.PLAN)
        os.environ.update(FAIL=" C. ", FAIL_WITH="HTTP 503 overloaded")
        code, out = self.draft("--art-only")
        self.assertEqual(code, 1)
        self.assertIn("scene 03: FAILED: HTTP 503", out)
        self.assertEqual(len(self.calls("gemini-api")), 4, "one retry for the scene that failed")
        os.environ["FAIL"] = ""
        self.assertEqual(self.draft("--art-only")[0], 0)
        self.assertEqual(len(self.calls("gemini-api")), 5, "only the failed scene runs again")

    def test_a_refused_key_is_not_retried(self):
        self.stand_ins()
        (self.post / "plan.md").write_text("## 01\nscene cover: A.\n")
        os.environ.update(FAIL="A.", FAIL_WITH="HTTP 403 forbidden")
        self.assertEqual(self.draft()[0], 1)
        self.assertEqual(len(self.calls()), 1)


class Build(Base):
    def test_colour_tags_go_and_pixels_stay(self):
        src = png(self.tmp / "tagged.png", tags=[(b"cICP", b"\x01\x01\x00\x01"), (b"gAMA", struct.pack(">I", 51020)), (b"pHYs", b"\0" * 9)])
        build_deck.copy_asset(src, self.tmp / "copy.png")
        a, b = src.read_bytes(), (self.tmp / "copy.png").read_bytes()
        self.assertNotIn(b"cICP", b)
        self.assertNotIn(b"gAMA", b)
        self.assertIn(b"pHYs", b)
        self.assertEqual(a[a.index(b"IDAT"):], b[b.index(b"IDAT"):])

    def deck(self, slides, **more):
        png(self.post / "assets/a.png", 160, 90)
        (self.post / "deck.json").write_text(json.dumps({"slides": slides, **more}))

    def test_every_news_layout_builds_from_its_required_fields(self):
        text = {"label": "L", "head": "Head", "body": "Body"}
        self.deck([{"layout": "news-cover", "fields": {"bg": "assets/a.png", "line1": "A", "accent_line": "B", "line3": "C"}},
                   {"layout": "news-scene", "fields": {**text, "mascot": "assets/a.png", "framed": True, "focus": "50% 12%"}},
                   {"layout": "news-proof", "fields": {**text, "mascot": "assets/a.png", "preview": "assets/a.png"}},
                   {"layout": "news-proof", "fields": {**text, "mascot": "assets/a.png", "wide": True, "numbers": [{"value": "9", "unit": "u"}]}},
                   {"layout": "news-post", "fields": {**text, "mascot": "assets/a.png", "framed": True, "tweets": [
                       {"avatar": "assets/a.png", "name": "N", "handle": "@n", "posted": "Dec 1", "text": "T", "stats": "1 like"}]}},
                   {"layout": "news-cta", "fields": {**text, "keyword": "KEY"}}])
        quiet(build_deck.build, self.post, ROOT / "brand")
        page = (self.post / "build/index.html").read_text()
        self.assertIn("<b>05</b>", page, "slides number themselves")
        self.assertIn("pal-signs.png", page, "the closing slide brings its own character")
        self.assertIn("object-position:50% 12%", page)
        self.assertNotIn("{{", page)
        self.assertNotIn("data-defaults", page)

    def test_a_brand_folder_without_mascots_or_news_layouts_still_works(self):
        brand = self.tmp / "brand"
        (brand / "layouts").mkdir(parents=True)
        shutil.copy2(ROOT / "brand/tokens.css", brand)
        shutil.copytree(ROOT / "brand/fonts", brand / "fonts")
        shutil.copy2(ROOT / "brand/layouts/layouts.css", brand / "layouts")
        self.deck([{"layout": "news-cta", "fields": {"label": "L", "head": "H", "body": "B", "keyword": "KEY"}}])
        quiet(build_deck.build, self.post, brand)
        self.assertIn(".l-news", (self.post / "build/index.html").read_text())

    def test_help_names_every_field_of_the_news_layouts(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            carousel.main(["--help"])
        notes = {f.stem: re.match(r"<!--\s*(.*?)\s*-->(.*)", f.read_text(), re.S).groups() for f in (ROOT / "brand/layouts").glob("news-*.html")}
        self.assertEqual(len(notes), 5)
        for name, (note, page) in notes.items():
            self.assertIn(note, out.getvalue())
            told = set(re.findall(r"\w+", note + (notes["news-scene"][0] if "as news-scene" in note else "")))
            used = re.findall(r"\{\{(?:img:|list:)?\.?(\w+)\}\}", page) + re.findall(r'data-if(?:-not)?="\.?(\w+)"', page)
            self.assertEqual(set(used) - told, set(), f"{name}: fields its comment does not name")

    def test_the_check_says_what_a_wide_proof_leaves_out(self):
        self.deck([{"layout": "news-proof", "fields": {"label": "L", "head": "H", "body": "B", "wide": True, "preview": "assets/a.png", "preview2": "assets/a.png", "bubble": "Hey."}}])
        out = quiet(build_deck.build, self.post, ROOT / "brand")[1]
        for field in ("preview2", "bubble"):
            self.assertIn(f"field '{field}' is given but the layout does not use it", out)

    def test_false_means_absent(self):
        f = build_deck.Fields({"framed": False, "zero": 0, "yes": True}, "x")
        self.assertEqual([f.has(k) for k in ("framed", "zero", "yes")], [False, True, True])


@unittest.skipUnless(shutil.which("node") and shutil.which("ffmpeg"), "needs node and ffmpeg")
class Render(Build):
    SCENE = {"label": "L", "head": "Two words", "tail": "*here.*", "body": "One short line.", "detail": "And another.", "mascot": "assets/a.png", "tip": "A tip."}

    def test_check_failure_keeps_the_last_good_set(self):
        self.deck([{"layout": "news-scene", "fields": self.SCENE}, {"layout": "news-cta", "fields": {"label": "L", "head": "H", "body": "B", "keyword": "KEY"}}])
        args = [str(self.post), "--stills", "--check", "--brand", str(ROOT / "brand")]
        self.assertEqual(quiet(render.main, args)[0], 0)
        good = (self.post / "out/slide-01.png").read_bytes()
        self.assertEqual(struct.unpack(">II", good[16:24]), (1080, 1350))
        self.deck([{"layout": "news-scene", "fields": {**self.SCENE, "tip": "word " * 200}}, {"layout": "news-cta", "fields": {"label": "L", "head": "H", "body": "B", "keyword": "KEY"}}])
        self.assertEqual(quiet(render.main, args)[0], 3)
        self.assertEqual((self.post / "out/slide-01.png").read_bytes(), good)
        self.assertTrue((self.post / "build/.snap/slide-01.png").is_file(), "the failing version can be looked at")
        self.assertNotEqual((self.post / "build/.snap/slide-01.png").read_bytes(), good)

    def pictures(self):
        """Every slide of the deck as raw RGB, 1080 x 1350."""
        code, out = quiet(render.main, [str(self.post), "--stills", "--check", "--brand", str(ROOT / "brand")])
        self.assertEqual(code, 0, out)
        return [subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
                for f in sorted((self.post / "out").glob("slide-*.png"))]

    def seen(self, raw, rgb):
        """Width and height of the area painted in this colour."""
        run, row = bytes(rgb) * 12, 1080 * 3
        rows = [raw[y * row:(y + 1) * row] for y in range(1350)]
        hit = [(r.find(run) // 3, r.rfind(run) // 3 + 12) for r in rows if run in r]
        return max(b for _, b in hit) - min(a for a, _ in hit), len(hit)

    def test_pictures_get_the_room_their_shape_needs(self):
        blue, green = (20, 60, 220), (20, 160, 60)
        png(self.post / "assets/screen.png", 1600, 900, blue)
        png(self.post / "assets/strip.png", 900, 200, blue)
        png(self.post / "assets/wide.png", 1584, 672, green)
        png(self.post / "assets/square.png", 1024, 1024, green)
        text = {**self.SCENE, "framed": True}
        proof = {**text, "wide": True, "no_cursor": True, "mascot": "assets/wide.png"}
        post = {**text, "tweets": [{"avatar": "assets/a.png", "name": "N", "handle": "@n", "posted": "Dec 1", "text": "T", "stats": "1 like"}]}
        self.deck([{"layout": "news-proof", "fields": {**proof, "preview": "assets/screen.png"}},
                   {"layout": "news-proof", "fields": {**proof, "preview": "assets/strip.png"}},
                   {"layout": "news-post", "fields": {**post, "mascot": "assets/square.png"}},
                   {"layout": "news-post", "fields": {**post, "mascot": "assets/wide.png"}}])
        screen, strip, square, wide = self.pictures()
        (w, h), (_, scene) = self.seen(screen, blue), self.seen(screen, green)
        self.assertGreater(w, 500, "a 16:9 screenshot under a scene is big enough to read")
        self.assertAlmostEqual(w / h, 16 / 9, delta=.05)
        self.assertGreater(scene, 180, "the scene keeps a third of the room")
        self.assertGreater(self.seen(strip, blue)[0], 900, "a strip of text runs the full width")
        w, h = self.seen(square, green)
        self.assertLess(w / h, 1.5, "a square scene is not cropped to a strip")
        self.assertGreater(self.seen(wide, green)[0], 920)

    def test_a_cue_at_the_right_stays_clear_of_a_head_on_the_left(self):
        cover = {"bg": "assets/a.png", "line1": "AI just built", "accent_line": "a 3D city", "line3": "from one photo.", "cue_at": "right"}
        cues = [{}, {"sub": "You can walk in and move the sun."}, {"sub": "You can walk in", "sub2": "and move the sun."}]
        self.deck([{"layout": "news-cover", "fields": {**cover, **c}} for c in cues])
        head = [b"".join(raw[y * 1080 * 3:(y * 1080 + 475) * 3] for y in range(560, 1250)) for raw in self.pictures()]
        self.assertTrue(head[0] == head[1] == head[2], "nothing of the cue is left of the middle")

    def test_ship_refuses_problems_then_delivers(self):
        self.stand_ins()
        cta = {"layout": "news-cta", "fields": {"label": "L", "head": "H", "body": "B", "keyword": "KEY"}}
        self.deck([{"layout": "news-scene", "fields": self.SCENE}, cta], caption="Short.\n\nFollow me.")
        code, out = quiet(carousel.main, ["ship", str(self.post)])
        self.assertNotEqual(code, 0)
        self.assertIn("should ask for the comment KEY", out)
        self.assertFalse((self.post / "slide-01.png").exists())
        self.deck([{"layout": "news-scene", "fields": self.SCENE}, cta], caption="Short.\n\nComment KEY for the guide.")
        code, out = quiet(carousel.main, ["ship", str(self.post)])
        self.assertEqual(code, 0, out)
        for name in ("slide-01.png", "slide-02.png", "contact.jpg", "caption.txt", "qc.json"):
            self.assertTrue((self.post / name).is_file(), name)

    def test_a_post_made_by_hand_keeps_its_layouts_and_its_copy(self):
        self.stand_ins()
        shutil.copytree(ROOT / "brand/layouts", self.post / "brand/layouts")
        own = self.post / "brand/layouts/news-cta.html"
        (self.post / "brand/layouts/my-cta.html").write_text(own.read_text())
        for folder in ("mascots", "fonts"):
            if (ROOT / "brand" / folder).is_dir():
                shutil.copytree(ROOT / "brand" / folder, self.post / "brand" / folder)
        for f in (ROOT / "brand").glob("*.*"):
            shutil.copy2(f, self.post / "brand" / f.name)
        self.deck([{"layout": "news-scene", "fields": self.SCENE}, {"layout": "my-cta", "fields": {"label": "L", "head": "H", "body": "B", "keyword": "KEY"}}])
        mine = "# My notes\n\nKeep this.\n\n## Caption\n\nWritten by hand.\n\nComment KEY for the guide.\n"
        (self.post / "copy.md").write_text(mine)
        for _ in range(2):
            code, out = quiet(carousel.main, ["render", str(self.post)])
            self.assertEqual(code, 0, out)
            self.assertEqual((self.post / "out/caption.txt").read_text().strip(), "Written by hand.\n\nComment KEY for the guide.")
        self.assertEqual([f.read_text() for f in (self.post / "work/older").iterdir()], [mine])


if __name__ == "__main__":
    unittest.main()
