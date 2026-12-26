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
import threading
import time
import unittest
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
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


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(path, w=64, h=80, rgb=(200, 80, 40), tags=()):
    raw = b"".join(b"\0" + bytes(rgb) * w for _ in range(h))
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
        # a stand-in that cannot start would hand over to the next one on PATH, so no folder with a real one stays on it
        rest = [d for d in os.environ["PATH"].split(":") if not any(Path(d, f.name).exists() for f in bin_.iterdir())]
        os.environ.update(PATH=":".join([str(bin_), *rest]), CALLS=str(self.tmp / "calls"))

    def calls(self, word=""):
        return [f for f in (self.tmp / "calls").glob("*") if word in f.name]

    def deck(self, slides, **more):
        png(self.post / "assets/a.png", 160, 90)
        (self.post / "deck.json").write_text(json.dumps({"slides": slides, **more}))

    def stops(self, *args):
        """Run a command that must refuse in one sentence, and give that sentence back."""
        with self.assertRaises(SystemExit) as stop:
            quiet(carousel.main, list(args))
        self.assertNotIn("\n", str(stop.exception))
        return str(stop.exception)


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

    def test_a_mistake_in_the_plan_names_its_line_and_starts_nothing(self):
        self.stand_ins()
        good = "## 01\nvoice: A. Two things\nto say: this and that.\n- Prices: up.\nscene cover: B.\n"
        for text, line, why in ((good + "## 1\nvoice: C.\n", 6, "section 01 is already on line 1"),
                                (good + "## 02\nvoic: C.\n", 7, '"voic: C." is not a key'),
                                (good + "Secne cut 16:9: C.\n", 6, "is not a key"),
                                (good + "scene wide: C.\n", 6, "is not a key"),
                                (good + "##02\nvoice: C.\n", 7, "already has a voice: line"),
                                (good + "## 02\n\n## 03\nvoice: C.\n", 6, "section 02 is empty"),
                                (good + "## 02\nvoice:\n", 7, "this voice: line has nothing after it"),
                                ("## 01\nvoice: A.\nscene cover:\n## 02\nvoice: B.\n", 3, "this scene: line has nothing after it"),
                                ("## 01\nvoice: A.\n- a fact\nsence cover: B.\n", 4, '"sence cover: B." is not a key'),
                                ("## 01\nvoice: A.\nscene cover A city\n", 3, '"scene cover A city" is not a key'),
                                ("## 01\nvoice: A.\n**scene cover:** B.\n", 3, "is not a key"),
                                ("## 01\nvoice: A.\n- scene cover: B.\n", 3, "is not a key"),
                                ("## 01\nscene: A.\n- voice: B.\n", 3, "is not a key"),
                                (good + "  scene cut: C.\n", 6, "is not a key"),
                                ("# KEY\n", 1, "there is no section")):
            (self.post / "plan.md").write_text(text)
            with self.assertRaises(SystemExit) as stop:
                quiet(carousel.main, ["draft", str(self.post)])
            self.assertRegex(str(stop.exception), rf"nothing was written[^\n]*\n  line {line}: .*{re.escape(why)}[^\n]*$")
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.post / "work").exists())
        (self.post / "plan.md").write_text(good)
        self.assertEqual(carousel.read_plan(self.post)["01"]["voice"], "task: A. Two things\nto say: this and that.\n- Prices: up.\n")

    def test_ordinary_words_in_a_brief_are_no_mistakes(self):
        brief = ("Three lines.\nScience: how it changed.\nInvoice: 30 dollars.\nVoices: two.\nScenes: many\nDevice: a phone\nSince: 2024\nChoice: yours\nSense: some"
                 "\n- Voice: it talks back.\n- Voice mode: 3 languages.\nVoice mode: on by default.")
        (self.post / "plan.md").write_text(f"## 01\nvoice: {brief}\nscene cover: A room\nfull of light, then the\nscene full of people.\n")
        plan = carousel.read_plan(self.post)["01"]
        self.assertEqual(plan["voice"], f"task: {brief}\n")
        self.assertEqual(plan["scene"], "A room full of light, then the scene full of people.")
        for word in "sence secne scence sceen scen scnee csene sene vocie vioce voic voce voise vocce".split():
            self.assertTrue(carousel.misspelled(word + ": x", {}), word)

    def test_the_first_slide_is_the_cover_wherever_the_caption_stands(self):
        (self.post / "plan.md").write_text("## caption\nvoice: Short.\n- a fact\n## 01\nvoice: Three lines.\n- a fact\nscene: A city.\n## 02\nscene: A couch.\n")
        plan = carousel.read_plan(self.post)
        self.assertEqual([(plan[s]["kind"], plan[s]["ratio"]) for s in ("01", "02")], [("cover", "4:5"), ("cut", "16:9")])

    def test_a_fact_that_starts_with_voice_or_scene_needs_a_dash(self):
        plan = "## 01\nvoice: Three lines.\n%sVoice: it can read aloud.\nscene cover: A city.\n"
        (self.post / "plan.md").write_text(plan % "")
        with self.assertRaises(SystemExit) as stop:
            carousel.read_plan(self.post)
        self.assertRegex(str(stop.exception), r"line 3: .*begin the line with - if it is a fact")
        (self.post / "plan.md").write_text(plan % "- ")
        self.assertEqual(carousel.read_plan(self.post)["01"]["voice"], "task: Three lines.\n- Voice: it can read aloud.\n")

    def test_slide_text_leaves_other_peoples_posts_out(self):
        text = carousel.slide_text({"fields": {"head": "The *bill?*", "tail": "$30.", "body": "One. Two.", "tweets": [{"text": "not mine"}], "keyword": "KEY"}})
        self.assertEqual(text, "The bill?\n\n$30.\n\nOne.\n\nTwo.\n\nComment KEY for the guide.")


class CopyChecks(Base):
    DECK = {"caption": "Hi.\n\nComment KEY for the guide.", "slides": [{"layout": "news-cta", "fields": {"label": "L", "head": "H", "body": "B", "keyword": "KEY"}}]}

    def test_a_check_that_did_not_finish_is_a_problem(self):
        self.stand_ins()
        tool = self.tmp / "bin/samin-voice"
        self.assertEqual(carousel.check_copy(self.post, self.DECK), [])
        for say in ("echo '{\"ok\": true}'; echo boom >&2; exit 9", "echo '[]'; echo boom >&2", "echo '{}'; echo boom >&2", "echo '{\"ok\": false}'; echo boom >&2; exit 1", "echo boom >&2; exit 1"):
            tool.write_text("#!/bin/sh\n" + say + "\n")
            found = carousel.check_copy(self.post, self.DECK)
            self.assertEqual(len(found), 2, say)
            self.assertIn("slide 01: samin-voice check did not finish", found[0])
            self.assertIn("boom", found[0])
        tool.write_text("""#!/bin/sh\necho '{"ok": false, "errors": ["a dash"]}'\nexit 1\n""")
        self.assertEqual(carousel.check_copy(self.post, self.DECK)[0], 'slide 01: samin-voice: ["a dash"]')
        tool.write_text("#!/no/such/shell\n")
        self.assertIn("could not start samin-voice", carousel.check_copy(self.post, self.DECK)[0])
        tool.write_text("#!/bin/sh\nexec sleep 20\n")
        with mock.patch.object(carousel, "VOICE_TIME", 1):
            self.assertIn("timed out after 1 s", carousel.check_copy(self.post, self.DECK)[0])

    def test_a_label_is_checked_for_made_up_figures_only(self):
        self.stand_ins()
        def gate(text, context):  # as the real one: short text and dashes are faults, and so is a figure the facts do not have
            bad = ["too_short"] * (len(text) < 35) + ["slop:em_dash"] * ("–" in text)
            bad += [f"invented_num:{n}" for n in re.findall(r"\d+", text) if n not in context]
            return (0 if bad else 1), bad
        (self.post / "facts.md").write_text("The survey ran Dec 17-19. 73% of adults said yes.")
        body = "A sentence long enough for the gate to be happy with it."
        slides = [{"layout": "news-proof", "fields": {"num": "04", "label": "Fix 5 · Survey", "head": "Most said yes.", "body": body, "preview_label": "Dec 17–19",
                                                      "numbers": [{"value": "73%", "unit": "of adults"}]}},
                  {"layout": "news-cta", "fields": {"label": "L", "head": "H", "body": body, "keyword": "KEY"}}]
        deck = {"caption": body + "\n\nComment KEY for the guide.", "slides": slides}
        with mock.patch.dict(sys.modules, voice_gate_v5=mock.Mock(voice_gate_v5=gate)):
            self.assertEqual(carousel.check_copy(self.post, deck), [])
            slides[0]["fields"]["numbers"][0]["value"] = "91%"
            self.assertEqual(carousel.check_copy(self.post, deck), ['slide 01: voice_gate_v5: ["invented_num:91"]'])

    def test_a_place_in_a_list_is_no_figure(self):
        def figures(**fields):
            return re.findall(r"\d+", carousel.slide_figures({"fields": fields}))
        for label in ("Fix 4 · Auto tests", "Mistake 5", "Get ready · Step 6", "Step 3 of 5", "Service 3 of 12  ·  Emails", "LESSON 8 · X", "04 of 5"):
            self.assertEqual(figures(label=label), [], label)
        for label in ("Up 4% · Week", "Raised $4", "Now 4x · Faster", "Took 4K", "Took 4 M", "Fix 40", "4 states", "Fix 4 bugs", "Fix 4.5", "Step 3 of 5%", "Opus-5",
                      "Saved 5 · Today", "Costs 9", "Picked by 9 of 10", "Dec 4"):
            self.assertNotEqual(figures(label=label), [], label)
        self.assertEqual(figures(label="Fix", kicker="7"), ["7"], "the next label is no part of this one")
        self.assertEqual(figures(label="Tip 4", numbers=[{"value": "9", "unit": "Now 8"}]), ["9", "8"])

    def test_a_saved_x_post_vouches_for_what_its_card_shows(self):
        proof = self.post / "assets/proof"
        proof.mkdir(parents=True)
        (proof / "x-1.json").write_text(json.dumps({"code": 200, "tweet": {
            "id": "777", "text": "We cut it to 41 ms.", "author": {"name": "Studio 54", "screen_name": "s54", "followers": 888}, "likes": 19250, "views": None,
            "retweets": 999, "created_timestamp": 1798200000, "media": {"photos": [{"width": 1666}]}}}))
        facts = carousel.known_facts(self.post)
        for given in ("41 ms", "Studio 54", "@s54", "19250 likes", "Dec 2", "2026"):
            self.assertIn(given, facts)
        for other in ("777", "888", "999", "1666", "1798200000"):
            self.assertNotIn(other, facts)
        (proof / "page.json").write_text('{"price": "$1,200"}')
        self.assertIn("$1200", carousel.known_facts(self.post), "other proof counts whole")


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

    def test_a_cover_that_ends_in_a_dark_band_is_moved_down_over_it(self):
        def picture(band):
            rows = [(10, 10, 12)] * 400 + [(200, 80, 40)] * (600 - band) + [(12, 12, 14)] * band
            raw = b"".join(b"\0" + bytes(rgb) * 80 for rgb in rows)
            path = png(self.tmp / f"cover{band}.png", 80, 1000)
            data = path.read_bytes()
            path.write_bytes(data[:data.index(b"IDAT") - 4] + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
            return path

        def light(path):
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
            return [raw[y * 80 + 40] > 60 for y in range(len(raw) // 80)]
        for band, first, last in ((100, 460, 959), (45, 400, 954), (0, 400, 999)):
            path = picture(band)
            before = path.read_bytes()
            carousel.lower(path)
            bright = light(path)
            self.assertEqual((len(bright), bright.index(True), len(bright) - 1 - bright[::-1].index(True)), (1000, first, last), band)
            self.assertEqual(path.read_bytes() == before, band < 50)
        path = picture(100)  # a small bright thing in the band is part of the picture
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-vf", "drawbox=x=30:y=960:w=1:h=10:color=white:t=fill", str(self.tmp / "detail.png")], check=True)
        kept = (self.tmp / "detail.png").read_bytes()
        carousel.lower(self.tmp / "detail.png")
        self.assertEqual((self.tmp / "detail.png").read_bytes(), kept)
        dark = png(self.tmp / "dark.png", 80, 1000, (10, 10, 12)).read_bytes()
        carousel.lower(self.tmp / "dark.png")
        self.assertEqual((self.tmp / "dark.png").read_bytes(), dark)

    def test_a_person_in_part_on_plain_paper_gets_a_note(self):
        self.stand_ins()
        (self.post / "plan.md").write_text("## 01\nscene cover: Samin, chest up.\n## 02\nscene cut: A waist-up shot of Samin.\n## 03\nscene cut: Samin at a door.\n"
                                           "## 04\nscene full: Samin, waist up.\n")
        code, out = self.draft("--art-only")
        self.assertEqual(code, 0, out)
        self.assertEqual([line[:9] for line in out.splitlines() if "LOOK" in line], ["scene 02:"])
        self.assertIn('you asked for "waist-up"', out)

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

    def test_a_redo_that_failed_or_was_stopped_is_done_again_by_a_plain_run(self):
        self.stand_ins()
        (self.post / "plan.md").write_text(self.PLAN)
        self.assertEqual(self.draft()[0], 0)
        os.environ.update(FAIL=" C. ", FAIL_WITH="HTTP 403 forbidden")
        self.assertEqual(self.draft("--art-only", "--redo", "02", "03")[0], 1)
        os.environ["FAIL"] = ""
        before = len(self.calls())
        self.assertEqual(self.draft()[0], 0)
        self.assertEqual(len(self.calls()), before + 1, "only the redo that failed")
        with mock.patch.object(carousel, "write_voice", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.draft("--voice-only", "--redo", "02")
        self.assertEqual(self.draft()[0], 0)
        self.assertEqual(len(self.calls()), before + 2, "only the redo that was stopped")
        self.assertIn("nothing changed", self.draft()[1])

    def test_redo_of_a_section_that_is_not_there(self):
        self.stand_ins()
        (self.post / "plan.md").write_text(self.PLAN)
        self.assertEqual(self.stops("draft", str(self.post), "--redo", "3", "9"), "--redo: plan.md has no section 09; it has 01, 02, 03, caption")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.draft("--voice-only")[0], 0)
        self.assertEqual(self.draft("--voice-only", "--redo", "Caption")[0], 0)
        self.assertEqual(len(self.calls()), 5)

    def test_a_missing_tool_is_named_before_anything_starts(self):
        self.stand_ins()
        (self.post / "plan.md").write_text(self.PLAN)
        (self.tmp / "bin/gemini-api").unlink()
        with mock.patch.dict(os.environ, PATH=str(self.tmp / "bin")):
            self.assertIn("nothing was started, because gemini-api cannot be found", self.stops("draft", str(self.post)))
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.post / "work").exists())
        self.assertEqual(self.draft("--voice-only")[0], 0, "drafts alone do not need it")

    def test_a_tool_that_does_not_start_or_never_ends_fails_its_own_job(self):
        self.stand_ins()
        (self.post / "plan.md").write_text(self.PLAN)
        tool = self.tmp / "bin/samin-voice"
        works = tool.read_text()
        tool.write_text("#!/no/such/shell\n")
        code, out = self.draft()
        self.assertEqual(code, 1)
        self.assertIn("[01] FAILED: could not start samin-voice", out)
        self.assertIn("scene 01: assets/scene-01.png", out)
        tool.write_text("#!/bin/sh\nexec sleep 20\n")
        with mock.patch.object(carousel, "VOICE_TIME", 1):
            self.assertIn("[01] FAILED: timed out after 1 s", self.draft()[1])
        tool.write_text(works)
        self.assertEqual(self.draft()[0], 0)
        self.assertEqual(len(self.calls("gemini-api")), 3, "the scenes were kept")

    def test_a_run_that_stops_starts_nothing_more(self):
        self.stand_ins()
        (self.post / "plan.md").write_text(self.PLAN)
        begun = []
        def write(post, sid, *rest):
            begun.append(sid)
            if len(begun) == 1:
                raise KeyboardInterrupt
            time.sleep(0.3)
            return True, "x"
        with mock.patch.object(carousel, "VOICE_JOBS", 1), mock.patch.object(carousel, "write_voice", write), self.assertRaises(KeyboardInterrupt):
            self.draft("--voice-only")
        time.sleep(1)
        self.assertLessEqual(len(begun), 2)

    def test_half_written_state_counts_as_none(self):
        self.stand_ins()
        (self.post / "plan.md").write_text(self.PLAN)
        (self.post / "work").mkdir()
        for text in ('{"voice:01": "ab', "[]"):
            (self.post / "work/draft.json").write_text(text)
            self.assertEqual(self.draft("--voice-only")[0], 0)
            self.assertIn("nothing changed", self.draft("--voice-only")[1])

    def test_a_brand_folder_beside_the_posts_describes_the_characters(self):
        self.stand_ins()
        (self.post / "plan.md").write_text("## 01\nscene cover: A.\n")
        said = lambda: json.loads((self.post / "work/art/scene-01.json").read_text())
        public = json.loads((ROOT / "brand/scene-style.json").read_text())
        self.assertEqual(self.draft()[0], 0)
        self.assertEqual(said()["prompt"], " ".join([public["characters"], public["cover"], "A.", public["always"]]))
        self.assertEqual(said()["references"], public["references"]["cover"])
        self.post = self.tmp / "team/posts/one"
        own = self.tmp / "team/brand/scene-style.json"
        for folder in (self.post, own.parent):
            folder.mkdir(parents=True)
        (self.post / "plan.md").write_text("## 01\nscene cover: A.\n")
        own.write_text('{"characters": "Reference 1 is Zork, a green robot."}')
        self.assertEqual(self.draft()[0], 0)
        self.assertEqual(said()["prompt"], " ".join(["Reference 1 is Zork, a green robot.", public["cover"], "A.", public["always"]]))
        own.write_text('{"characters": ')
        self.assertIn("scene-style.json is not a JSON object", self.stops("draft", str(self.post), "--redo", "1"))

    def test_a_refused_key_is_not_retried(self):
        self.stand_ins()
        (self.post / "plan.md").write_text("## 01\nscene cover: A.\n")
        os.environ.update(FAIL="A.", FAIL_WITH="HTTP 403 forbidden")
        self.assertEqual(self.draft()[0], 1)
        self.assertEqual(len(self.calls()), 1)


class Ship(Base):
    """render and ship with a stand-in for the pictures: what counts as checked, and what gets delivered."""
    CTA = {"layout": "news-cta", "fields": {"label": "L", "head": "H", "body": "B", "keyword": "KEY"}}
    DELIVERED = ("slide-01.png", "slide-02.png", "contact.jpg", "caption.txt", "qc.json")

    def setUp(self):
        super().setUp()
        self.stand_ins()
        (self.tmp / "bin/node").symlink_to("samin-voice")  # render asks for it, and here it never runs
        self.during = lambda: None  # what happens to the post while the slides are being made
        pictures = mock.patch.object(carousel.render, "main", self.pictures)
        pictures.start()
        self.addCleanup(pictures.stop)
        png(self.post / "assets/a.png")
        png(self.post / "b.png")
        for name, text in (("facts.md", "f"), ("plan.md", "p"), ("post.css", "c")):
            (self.post / name).write_text(text)
        self.write([{"layout": "news-cover", "fields": {"bg": "b.png", "line1": "A", "accent_line": "B", "line3": "C"}}, self.CTA])

    def write(self, slides, caption="Hi.\n\nComment KEY for the guide."):
        (self.post / "deck.json").write_text(json.dumps({"slides": slides, "caption": caption}))

    def cover(self, **fields):
        return {"layout": "news-cover", "fields": {"bg": "b.png", "line1": "A", "accent_line": "B", "line3": "C", **fields}}

    def pictures(self, argv):
        out = self.post / "out"
        for i in (1, 2):
            png(out / f"slide-{i:02d}.png", 1080, 1350, (i, 0, 0))
        (out / "contact.jpg").write_bytes(b"sheet")
        render.caption(self.post, out)
        self.during()
        return 0

    def run_(self, *args):
        return quiet(carousel.main, [args[0], str(self.post), *args[1:]])

    def refuses(self, name, *args):
        code, out = self.run_("ship", *args)
        self.assertEqual(code, 1, name)
        self.assertIn(name, out)
        self.assertIn("Run `carousel.py render`, look at out/contact.jpg, then ship again", out)
        self.assertEqual([n for n in self.DELIVERED if (self.post / n).exists()], [])

    def test_only_what_was_checked_is_delivered(self):
        self.refuses("no render yet")
        brand = self.tmp / "brand"
        shutil.copytree(ROOT / "brand", brand)
        for path in (*(self.post / n for n in ("deck.json", "post.css", "facts.md", "plan.md", "copy.md", "b.png", "assets/a.png", "out/slide-01.png", "out/contact.jpg", "out/caption.txt")),
                     brand / "tokens.css"):
            self.assertEqual(self.run_("render", "--brand", str(brand))[0], 0)
            good = path.read_bytes()
            path.write_bytes(good + b" ")
            self.refuses(path.name)
            path.write_bytes(good)
        self.refuses("brand", "--brand", str(ROOT / "brand"))
        (self.post / "assets/.DS_Store").write_bytes(b"x")  # opening the folder is no change
        code, out = self.run_("ship")
        self.assertEqual(code, 0, out)
        qc = json.loads((self.post / "qc.json").read_text())
        for name in self.DELIVERED[:-1]:
            self.assertEqual((self.post / name).read_bytes(), (self.post / "out" / name).read_bytes())
            self.assertEqual(qc["sha256"][name], carousel.sha((self.post / name).read_bytes()))

    def test_a_render_whose_inputs_moved_does_not_count(self):
        facts = self.post / "facts.md"
        self.during = lambda: facts.write_text("other")
        code, out = self.run_("render")
        self.assertEqual(code, 1)
        self.assertIn("facts.md changed while the slides were being made", out)
        facts.write_text("f")  # back as it was: the pictures may still come from the other version
        self.refuses("no render yet that passed")

    def test_qc_is_written_last(self):
        self.run_("render")
        self.assertEqual(self.run_("ship")[0], 0)
        self.write([{"layout": "news-cover", "fields": {"bg": "b.png", "line1": "New", "accent_line": "B", "line3": "C"}}, self.CTA])
        self.run_("render")
        with mock.patch.object(Path, "write_bytes", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.run_("ship")
        self.assertFalse((self.post / "qc.json").exists(), "a delivery that stopped halfway has nothing vouching for it")

    def test_edits_to_copy_md_are_kept(self):
        copy, older = self.post / "copy.md", self.post / "work/older"
        self.run_("render")
        self.write([self.CTA, self.CTA])
        self.run_("render")
        self.assertFalse(older.exists(), "its own last version needs no keeping")
        edited = copy.read_text() + "\nA line by hand.\n"
        copy.write_text(edited)
        code, out = self.run_("render")
        self.assertIn("copy.md was not the version this command wrote last, so it is kept as work/older/copy.v1.md; make changes in deck.json", out)
        self.assertEqual((older / "copy.v1.md").read_text(), edited)
        self.assertNotIn("A line by hand.", copy.read_text())
        self.run_("render")
        self.assertEqual(len(list(older.iterdir())), 1)

    def test_a_stopped_render_knows_its_own_copy_md(self):
        self.run_("render")
        self.write([self.cover(line1="New"), self.CTA])
        self.during = mock.Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            self.run_("render")
        self.during = lambda: None
        self.refuses("no render yet that passed")
        self.write([self.cover(line1="Newer"), self.CTA])
        self.assertNotIn("copy.md was not", self.run_("render")[1])

    def test_edits_in_out_are_kept(self):
        older = self.post / "work/older"
        self.run_("render")
        (self.post / "out/caption.txt").write_text("His own line.\n")
        png(self.post / "out/slide-01.png", 1080, 1350, (9, 9, 9))
        (self.post / "out/slide-07.png").write_bytes(b"a spare")
        code, out = self.run_("ship")
        self.assertEqual(code, 1)
        self.assertIn("caption.txt, slide-01.png in out/ is not what the checked render wrote; if you edited it, put the change in deck.json. Run `carousel.py render`", out)
        code, out = self.run_("render")
        self.assertEqual(code, 0, out)
        self.assertIn("render: kept in work/older, because render has no record of writing them: slide-01.png as slide-01.v1.png, slide-07.png as slide-07.v1.png, "
                      "caption.txt as caption.v1.txt. Make changes in deck.json\n", out)
        self.assertEqual((older / "caption.v1.txt").read_text(), "His own line.\n")
        self.assertEqual((older / "slide-07.v1.png").read_bytes(), b"a spare")
        self.assertEqual(self.run_("ship")[0], 0)

    def test_what_a_render_with_problems_wrote_is_no_edit(self):
        with mock.patch.object(carousel, "check_copy", return_value=["slide 01: x"]):
            for _ in range(2):
                code, out = self.run_("render")
                self.assertEqual(code, 4)
                self.assertNotIn("kept in work/older", out)
        self.refuses("no render yet that passed")
        self.assertEqual(set(json.loads((self.post / "work/checks.json").read_text())), {"inputs", "outputs", "clean"})

    def test_edits_beside_the_deck_are_kept(self):
        self.run_("render")
        self.assertNotIn("kept", self.run_("ship")[1])
        self.assertNotIn("kept", self.run_("ship")[1], "its own last delivery needs no keeping")
        (self.post / "caption.txt").write_text("His own line.\n")
        code, out = self.run_("ship")
        self.assertEqual(code, 0)
        self.assertIn("ship: kept in work/older, because ship has no record of writing them: caption.txt as caption.v1.txt. Make changes in deck.json", out)
        self.assertEqual((self.post / "work/older/caption.v1.txt").read_text(), "His own line.\n")
        self.assertEqual((self.post / "caption.txt").read_bytes(), (self.post / "out/caption.txt").read_bytes())

    def test_a_set_that_is_not_whole_does_not_count(self):
        out = self.post / "out"
        for during, why in ((lambda: (out / "contact.jpg").unlink(), "out/ has no contact.jpg"),
                            (lambda: (out / "slide-02.png").unlink(), "out/ has no slide-02.png"),
                            (lambda: shutil.copy2(out / "slide-01.png", out / "slide-02.png"), "slide-02.png is the same picture as slide-01.png"),
                            (lambda: png(out / "slide-02.png", 100, 1350), "slide-02.png is 100x1350, not the size of the deck")):
            self.during = during
            code, text = self.run_("render")
            self.assertEqual(code, 1)
            self.assertIn(f"render: {why}, so this render does not count; fix that and run render again", text)
            self.refuses("no render yet that passed")

    def test_a_post_that_moved_with_its_own_brand_folder_still_ships(self):
        shutil.copytree(ROOT / "brand", self.post / "brand")
        self.run_("render")
        self.post = Path(shutil.copytree(self.post, self.tmp / "elsewhere"))
        code, out = self.run_("ship")
        self.assertEqual(code, 0, out)

    def test_a_picture_with_any_name_counts(self):
        (self.post / "assets").mkdir(exist_ok=True)
        for name in ("caf\u00e9.png", "p" * 150 + ".png", 'a "b".png', "x.bmp", "assets/.photo.png"):
            self.write([self.cover(bg=name), self.CTA])
            png(self.post / name)
            self.assertEqual(self.run_("render")[0], 0)
            png(self.post / name, rgb=(1, 2, 3))
            self.refuses("changed since the last render")

    def test_finder_files_in_assets_change_nothing(self):
        (self.post / "assets").mkdir(exist_ok=True)
        self.assertEqual(self.run_("render")[0], 0)
        (self.post / "assets/.DS_Store").write_bytes(b"seen in Finder")
        self.assertEqual(self.run_("ship")[0], 0)

    def test_a_caption_line_with_a_hash_arrives_whole(self):
        caption = "Three rules.\n\n# 1 rule\n## 2 rules\n#ai\n\nComment KEY for the guide."
        self.write([self.cover(), self.CTA], caption)
        self.assertEqual(self.run_("render")[0], 0)
        self.assertEqual((self.post / "out/caption.txt").read_text(), caption + "\n")

    def test_a_post_without_facts_gets_a_note_and_still_ships(self):
        note = "figures could not be checked, because this post has no plan.md, facts.md or saved proof"
        self.assertNotIn(note, self.run_("render")[1])
        for name in ("facts.md", "plan.md"):
            (self.post / name).unlink()
        code, out = self.run_("render")
        self.assertEqual(code, 0)
        self.assertIn(note, out)
        self.assertEqual(self.run_("ship")[0], 0)

    def test_render_names_a_missing_tool_before_it_starts(self):
        (self.tmp / "bin/inkling-tweet").unlink()
        with mock.patch.dict(os.environ, PATH=str(self.tmp / "bin")):
            self.assertIn("nothing was started, because inkling-tweet cannot be found", self.stops("render", str(self.post)))
        self.assertFalse((self.post / "copy.md").exists())

    def test_a_deck_with_the_wrong_shape_gets_one_sentence(self):
        for text, why in (("{}", "no slides"), ("[]", "no slides"), ('{"slides": {}}', "no slides"), ('{"slides": [', "not valid JSON"),
                          ('{"slides": [{"layout": "a", "fields": {}}, "b"]}', "slide 2 is not written as"), ('{"slides": [{"fields": []}]}', "slide 1 is not written as"),
                          ('{"slides": [{"layout": "a"}], "caption": ["Hi"]}', "the caption is not text")):
            (self.post / "deck.json").write_text(text)
            for command in ("render", "ship"):
                self.assertIn(why, self.stops(command, str(self.post)))


class Build(Base):
    def test_colour_tags_go_and_pixels_stay(self):
        src = png(self.tmp / "tagged.png", tags=[(b"cICP", b"\x01\x01\x00\x01"), (b"gAMA", struct.pack(">I", 51020)), (b"pHYs", b"\0" * 9)])
        build_deck.copy_asset(src, self.tmp / "copy.png")
        a, b = src.read_bytes(), (self.tmp / "copy.png").read_bytes()
        self.assertNotIn(b"cICP", b)
        self.assertNotIn(b"gAMA", b)
        self.assertIn(b"pHYs", b)
        self.assertEqual(a[a.index(b"IDAT"):], b[b.index(b"IDAT"):])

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

    def test_slide_text_holds_every_word_of_every_news_layout(self):
        """Fill every field a layout's page shows with its own word, build it, and compare what a reader sees with slide_text."""
        files, settings = {"bg", "logo", "mascot", "preview", "preview2", "scene", "backdrop"}, {"bubble_at", "cue_at", "arrow", "focus"}
        switches = {"framed", "wide", "no_cursor"}
        ours = set("comment for the guide claude save for later".split())  # printed by the layouts themselves
        layouts = sorted((ROOT / "brand/layouts").glob("news-*.html"))
        self.assertGreaterEqual(len(layouts), 5)
        slides, seen_in = [], []
        for path in layouts:
            page = re.sub(r"<!--.*?-->", "", path.read_text(), flags=re.S)
            names = set(re.findall(r"\{\{(?:img:|list:)?(\w+)\}\}", page)) | set(re.findall(r'data-if(?:-not)?="(\w+)"', page))
            words = {n: f"{n.replace('_', '')}word" for n in names - files - settings - switches}
            if "tweets" in words:
                words["tweets"] = [{"avatar": "assets/a.png", **{k: f"quoted{k}" for k in ("name", "handle", "posted", "text", "stats")}}]
            if "numbers" in words:
                words["numbers"] = [{"value": "73%", "unit": "unitone"}, {"value": "4.5x", "unit": "unittwo"}]
            for on in [(), *[(sw,) for sw in sorted(names & switches)], ("backdrop",) * ("backdrop" in names)]:
                fields = {**words, **{n: "assets/a.png" for n in names & files - {"backdrop"}}, **{sw: "assets/a.png" if sw == "backdrop" else True for sw in on}}
                if on == ("wide",):
                    del fields["bubble"]  # that shape has no room for one
                slides.append({"layout": path.stem, "fields": fields})
        self.deck(slides)
        quiet(build_deck.build, self.post, ROOT / "brand")
        page = (self.post / "build/index.html").read_text()
        shown = re.findall(r'<section id="s\d+".*?</section>', page, re.S)
        self.assertEqual(len(shown), len(slides))
        def bag(text):
            return {w for w in re.sub(r"[·›✳.]+(?=\s|$)|&#?\w+;", " ", text).lower().split() if not w.startswith("quoted")} - ours
        for slide, html in zip(slides, shown):
            visible = bag(re.sub(r"<svg.*?</svg>|<[^>]+>", " ", html, flags=re.S))
            self.assertEqual(visible, bag(carousel.slide_text(slide)), slide)

    def test_labels_of_older_layouts_count_and_quotes_and_files_do_not(self):
        text = carousel.slide_text({"fields": {"kicker": "BREAKING / DEC 18", "num": "02", "line1": "One", "proof_label": "LIVE · DEC 8", "proof": "assets/p.png", "sign_left": "SEND TO",
                                               "quote": "“theirs”", "quote2_label": "The report", "tweet_text": "theirs", "headline": "Theirs", "checks": [{"n": 1, "action": "Click it."}], "framed": True}})
        self.assertEqual(carousel.slide_text({"fields": {"line1": "One", "line3": "two", "tip": "Three."}}), "One two\n\nThree.")
        self.assertEqual(text, "BREAKING / DEC 18\n\nLIVE · DEC 8\n\nSEND TO\n\nThe report\n\n1 Click it.\n\nOne")

    def test_a_brand_folder_without_mascots_or_news_layouts_still_works(self):
        brand = self.tmp / "brand"
        (brand / "layouts").mkdir(parents=True)
        shutil.copy2(ROOT / "brand/tokens.css", brand)
        shutil.copytree(ROOT / "brand/fonts", brand / "fonts")
        shutil.copy2(ROOT / "brand/layouts/layouts.css", brand / "layouts")
        self.deck([{"layout": "news-cta", "fields": {"label": "L", "head": "H", "body": "B", "keyword": "KEY"}}])
        quiet(build_deck.build, self.post, brand)
        self.assertIn(".l-news", (self.post / "build/index.html").read_text())

    def lint(self, exit_code, out, err=""):
        class Done:
            returncode = exit_code
            def communicate(self):
                return out, err
        return quiet(build_deck.run_lint, self.post, Done())

    def test_a_lint_that_did_not_finish_is_not_a_clean_one(self):
        def said(*found, **more):
            return json.dumps({"ok": not found, "findings": [{"severity": s, "code": c, "message": "M"} for s, c in found], **more})
        for code, out, err in ((1, said(error={"message": "No composition found"}), ""), (1, '{"error": "failed"}', ""), (0, "{}", ""),
                               (0, '{"findings": "none"}', ""), (0, "[]", ""), (-9, said(), "killed"), (1, said(), "out of memory"), (7, said(("error", "x")), "")):
            n, text = self.lint(code, out, err)
            self.assertEqual(n, 1, (code, out))
            self.assertIn("did not finish", text)
            self.assertIn(err, text)
        self.assertEqual(self.lint(0, "a banner\n" + said(("warning", "x")))[0], 0)
        self.assertEqual(self.lint(1, said(("error", "x"), ("error", "y")))[0], 2)
        hint = next(iter(build_deck.LINT_IGNORE))
        self.assertEqual(self.lint(0, said(("warning", hint))), (0, "lint: 0 error(s), 0 warning(s)\n"))
        self.assertEqual(self.lint(1, said(("error", hint)))[0], 0, "the Studio hint never counts, however it is graded")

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

    def test_only_a_verified_author_gets_the_blue_check(self):
        for verified, checks in ((True, 1), (False, 0), (None, 0)):
            self.deck([{"layout": "news-post", "fields": {"label": "L", "head": "H", "body": "B", "mascot": "assets/a.png", "tweets": [
                {"avatar": "assets/a.png", "name": "N", "handle": "@n", "posted": "Dec 1", "text": "T", "stats": "1 like", "verified": verified}]}}])
            quiet(build_deck.build, self.post, ROOT / "brand")
            self.assertEqual((self.post / "build/index.html").read_text().count('fill="#1d9bf0"'), checks, verified)

    def test_an_overflow_check_says_run_again_only_when_nothing_else_will_check(self):
        failed = mock.Mock(returncode=1)
        hyperframes = self.tmp / "hf"
        (hyperframes / "dist").mkdir(parents=True)
        (hyperframes / "dist/deterministicFonts-1.js").write_text("")
        with mock.patch.multiple(build_deck, chrome_path=lambda: "c", installed_hyperframes=lambda: (hyperframes, "x")), \
                mock.patch.object(build_deck.shutil, "which", return_value="node"), mock.patch.object(build_deck.subprocess, "run", return_value=failed):
            self.assertEqual(quiet(build_deck.run_overflow, self.post, self.tmp / "shots"), (1, ""))
            self.assertIn("run it again", quiet(build_deck.run_overflow, self.post)[1])

    def test_the_contact_sheet_before_never_stands_in_for_a_new_one(self):
        shot = png(self.post / "build/.snap/slide-01.png")
        (self.post / "out").mkdir()
        (self.post / "out/contact.jpg").write_bytes(b"old")
        manifest = {"slides": [{"n": 1, "still_at": 1}], "seconds": 7}
        with mock.patch.object(build_deck, "build", return_value=manifest), mock.patch.multiple(
                render, fast_stills=lambda *a: ([shot], 0), contact_sheet=lambda *a: False, snapshot=mock.Mock(side_effect=build_deck.BuildError("none"))):
            self.assertEqual(quiet(render.main, [str(self.post), "--stills"])[0], 0)
        self.assertTrue((self.post / "out/slide-01.png").is_file())
        self.assertFalse((self.post / "out/contact.jpg").exists())


@unittest.skipUnless(shutil.which("node") and shutil.which("ffmpeg"), "needs node and ffmpeg")
class Render(Base):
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
        code, out = quiet(carousel.main, ["render", str(self.post)])
        self.assertEqual(code, 4)
        self.assertIn("should ask for the comment KEY", out)
        self.assertEqual(quiet(carousel.main, ["ship", str(self.post)])[0], 1)
        self.assertFalse((self.post / "slide-01.png").exists())
        self.deck([{"layout": "news-scene", "fields": self.SCENE}, cta], caption="Short.\n\nComment KEY for the guide.")
        for command in ("render", "ship"):
            code, out = quiet(carousel.main, [command, str(self.post)])
            self.assertEqual(code, 0, out)
        for name in ("slide-01.png", "slide-02.png", "contact.jpg", "caption.txt", "qc.json"):
            self.assertTrue((self.post / name).is_file(), name)

    def test_an_error_page_is_no_proof(self):
        class Page(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(404 if self.path == "/gone" else 200)
                self.end_headers()
                self.wfile.write({"/empty": b"<p></p>", "/fades": b"<h1 id=a style='opacity:0;transition:opacity .5s'>Hello</h1>"
                                  b"<script>setTimeout(() => { a.style.opacity = 1 }, 1500)</script>", "/late": b"<p id=a></p><script>a.remove(); setTimeout(() => "
                                  b"{ document.body.innerHTML = '<h1 id=a>Hello</h1>' }, 2500)</script>"}.get(self.path, b"<h1>Hello</h1>"))
            def log_message(self, *a):
                pass
        server = HTTPServer(("127.0.0.1", 0), Page)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for page, code in (("there", 0), ("gone", 1)):
            pic = self.tmp / f"{page}.png"
            r = subprocess.run(["node", str(ROOT / "scripts/shot.mjs"), f"http://127.0.0.1:{server.server_port}/{page}", str(pic), "--chrome", build_deck.chrome_path()],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, code, r.stderr)
            self.assertTrue(pic.is_file(), "the picture is kept for a look")
        self.assertIn("the page answered 404", r.stderr)
        for page, code, says in (("fades", 0, '"pixels"'), ("empty", 1, "one flat colour")):
            r = subprocess.run(["node", str(ROOT / "scripts/shot.mjs"), f"http://127.0.0.1:{server.server_port}/{page}", str(self.tmp / f"{page}.png"), "--chrome", build_deck.chrome_path()],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)
            self.assertIn(says, r.stdout + r.stderr)
        for more in (["--js"], []):  # without --js the first look finds an empty line there, and the second try has to wait for the new one
            r = subprocess.run(["node", str(ROOT / "scripts/shot.mjs"), f"http://127.0.0.1:{server.server_port}/late", str(self.tmp / "late.png"),
                                "--chrome", build_deck.chrome_path(), "--css", "#a", *more], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('"text":"Hello"', r.stdout)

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
