---
name: hyperedit-carousels
description: >
  Samin's locked Instagram/X carousel style ("hyperedit-carousels"): merges true Pixel-Pal
  scale (giant 108-146px headlines, big 41px copy, 340-520px cute 8-bit Claude Pixel-Pal
  mascots, pixel speech bubbles, big pale-clay tip-boxes) seamlessly onto the HyperEdit Reels
  ivory drafting-paper grid (#EFEDE5, 36px/180px grid, Source Serif 4 Bold clay #D97757 blocks,
  Schibsted Grotesk, clay selection handles, Claude cursor). Always includes real app/UI
  preview screenshots and verified X tweet proof cards, ends with the mandatory dual-sign
  "Send to Agent + Comment <KEYWORD>" final slide, carries the @samin_yasar12 / save for later
  bottom strip, renders 1080x1350 PNGs (or 7s MP4 slides) via HyperFrames, and pushes straight
  to Draftfeed. Use whenever Samin asks to make a carousel, Instagram/X slide deck, Pixel-Pal
  carousel, or add a carousel to Draftfeed.
---

# HyperEdit Carousels

**Make every post with `scripts/carousel.py`, also when you're in a hurry:** write `plan.md`, run `draft`, write `deck.json`, run `render`, look at the slides, run `ship`. It writes the copy, paints the scenes, builds, checks and delivers, so don't write scripts of your own for any of that. `--help` shows both files. The steps are under Workflow.

Samin's locked carousel design system — seamless with `hyperedit-reels` on his Instagram/X grid while keeping `pixel-pal-carousel`'s giant, cute, scroll-stopping scale.

> Read `references/design-system.md` for every hex value, typography scale, built-in mascot pose, and layout field contract (those are the older `cover` and `pp-*` layouts; the `news-*` fields are at the top of each layout file), and `references/copywriting-hooks.md` for proven top-of-funnel hook formats, funnel pacing, and `inkling-tweet` / `voice_gate_v5` anti-AI-slop rules.

## Locked Rules (Never Break)

1. **Real material only.** Start from something Samin actually built, shipped, tested, or found (a repo, app, video, `last30days` research, notes, or real numbers). Zero invented metrics, zero generic topic filler.
2. **Top-of-funnel pain hook first → calm technical walkthrough.**
   - **Slide 1 (`news-cover`)** MUST use a proven high-swipe hook format that pinpoints a universal pain (burning tokens, hitting limits, wasted hours) with **ZERO developer jargon** (no `grep`, `PostToolUse`, `worktree`, etc. on the cover).
   - **Slide 1's cover illustration MUST be custom-generated (Nano Banana / `image-generator`; `carousel.py draft` paints it from your plan) to visually match the exact pain and feeling of the hook** (e.g. stressed mascot slumped over a red low-battery laptop for usage limits, tangled chaos for messy prompts — never recycle a generic happy popcorn image when the hook is about pain). Keep the top 45% clean dark `#0A0A0A` for the huge 3-line headline and zero baked-in text inside the artwork.
   - **Slide 2** adds plain-English context so anyone immediately understands *why* the pain happens before easing into the concrete settings/commands on Slides 4–6.
   - Draft copy through `inkling-tweet` / `samin-voice --engine tinker` and pass `voice_gate_v5` (`1.0`, `0` violations) on every slide + caption.
3. **True Pixel-Pal scale on HyperEdit drafting paper.**
   - **Slide 1 (`news-cover`):** Full-bleed cozy dark pixel night room (`mascots/cover-night-room.jpg`), massive 3-line `Source Serif 4 Bold` headline (`118px / 146px clay / 118px`), hand-drawn cream double underline, handwritten-feel sub-line + curved arrow pointing to the giant mascot.
   - **Interior slides (`news-scene`, `news-proof`, `news-post`):** Exact `hyperedit-reels` ivory drafting-paper grid (`#EFEDE5`, 36px/180px grid + warm compass arc), `108px` `Schibsted Grotesk` heavy headline (3-6 words) with ONE key word popped in a `Source Serif 4 Bold` clay `#D97757` block, `41px` short body (1-2 lines max, ~10-18 words), giant lower hero stage (`420-520px` tall), big `106px` pale-clay tip-box footer.
4. **Always show real proof & previews.** Include at least:
   - 1-2 real app/UI/code screenshots framed in HyperEdit clay selection handles + `Claude` cursor (`news-proof`), and/or GIFs where supported.
   - 1 real verified X tweet proof slide (`news-post`) with real avatars, handles, verbatim quotes, and real like/view counts (pull from Draftfeed's DB `~/SaminOS/Projects/draftfeed/server/data.db` or live X).
5. **Cute 8-bit Samin + Claude Pixel-Pal duo on every slide.** Pair the small 8-bit Samin character with the Claude mascot (`mascots/duo-builder.png`, `mascots/duo-idea.png`, `mascots/duo-point.png`, `mascots/duo-win.png`) across hero/preview slides, plus solo Claude sprites (`mascots/pal-guide.png` on tweets, `mascots/pal-signs.png` on the CTA). `build_deck.py` resolves `mascots/` from this skill's `brand/` folder automatically. On a new post `carousel.py draft` paints the two into each scene; use these pictures where a slide has no scene.
6. **Mandatory final slide (`news-cta`).** The last slide ALWAYS uses `news-cta` with `mascots/pal-signs.png`: giant mascot holding two crisp signs (**`SEND TO AGENT`** + **`COMMENT <KEYWORD>`**), plus a **BIG bottom banner** that ALWAYS repeats **`COMMENT <KEYWORD> FOR THE GUIDE`** (never put `@SaminXD` or a follow promo in the bottom box).
7. **Bottom IG strip on every slide.** Built into every layout automatically: `[IG icon] @samin_yasar12` on the left, `*save for later* [bookmark icon]` on the right (override via optional `handle` field).
8. **Caption through `samin-voice --engine tinker`.** Always open line 1 on a top-of-funnel pain (zero jargon), draft via `samin-voice write x-post --engine tinker --facts ...`, pass both `samin-voice check x-post` and `inkling-tweet check --format x-post` (0 errors, blank line between lines, ends with `Comment <KEYWORD>`). `carousel.py draft` writes it and `render` runs both checks. Never post automatically.

## Workflow (Start to Finish)

Let `$SKILL` be this skill's folder (directory containing this `SKILL.md`) and `C="$SKILL/scripts/carousel.py"`. `python3 "$C" --help` shows the shape of `plan.md` and `deck.json`. Read files with `jq` or a saved script: inline `python3 -c` can be blocked, and the rest of that command is lost with it.

### Step 1: Proof and facts
Work in a post folder (e.g. `~/SaminOS/Projects/samin-content-team/posts/<YYYY-MM-DD>-<slug>/`).
- `python3 "$C" xpost <post_dir> <link>` fetches an X post with its author, avatar and counts. `python3 "$C" shot <post_dir> <url> <name>` photographs a page, or one element (`--css`) or sentence (`--find`) on it.
- Write `facts.md`: every claim and number with its exact source.

### Step 2: One plan, one draft command
- Write `plan.md`: a section per slide (6-8) plus `## caption` (under 280 characters in all, or the check fails). Each has a `voice:` brief with its facts, and a `scene` saying only what happens in the picture. The art style, the character sheet and the reference pictures are added for you.
- `python3 "$C" draft <post_dir>` writes every draft and paints every scene at once (about half a minute). Change a section and run it again to redo only that one.
- Keep every interior headline to **3-6 words**, body to **1-2 short lines**, bubble to **1 short punchy sentence**, and tip-box to **1 short line**. Mark `*word*` for the clay highlight word and `**bold**` for bold emphasis.

### Step 3: deck.json, then render
- Look at `work/art/sheet.jpg`. Write `deck.json` with the built-in layouts `news-cover`, `news-scene`, `news-proof`, `news-post` and `news-cta`. The first lines of `$SKILL/brand/layouts/<name>.html` list each one's fields.
- They need no CSS. Do not copy layouts or CSS from older posts, and do not write your own art, voice, build, check or delivery scripts. If one slide really needs a tweak, put it in `post.css` beside `deck.json`.
- `python3 "$C" render <post_dir>` builds the slides, checks the layout and the copy (samin-voice, inkling and voice_gate_v5) and takes the pictures in about 3 seconds. Moving slides, only when asked: `python3 "$SKILL/scripts/render.py" "<post_dir>" --brand "$SKILL/brand" --video` (7-second MP4s).

### Step 4: Look, fix, deliver (MANDATORY)
Open `out/contact.jpg` (each slide is at feed size there) and zoom into the cover, the proof slides and any slide you are unsure of. Verify:
- Zero clipped text, zero overlaps, the cover cue clear of faces and pointing at the right thing, both signs readable.
- Zero typos, zero AI slop phrases, zero placeholder/dummy text inside screenshots, no stray lettering in the art.
- Fix, render again, then `python3 "$C" ship <post_dir>`: it delivers only what the last clean `render` checked, copies the set beside `deck.json` with `qc.json`, and prints what to report back. If anything changed since, it delivers nothing: render, look and ship again.

### Step 5: Push to Draftfeed (when requested)
Draftfeed supports native `carousel` items (up to 20 slides, **Carousels** tab + **For you**). Push with one command:
```bash
python3 "$SKILL/scripts/push_draftfeed.py" "<post_dir>" \
  --title "Steal my private X feed for AI drafts" \
  --topic "Draftfeed" \
  --pillar workflows \
  --via built \
  --angle "7-slide Pixel-Pal x HyperEdit carousel"
```
This copies all `out/slide-*.png` into `~/SaminOS/Projects/draftfeed/server/media/` with unique cache-busted filenames, inserts the native `carousel` item via `POST http://127.0.0.1:8787/items`, and sets pillar/via/angle metadata. Nothing posts to X or Instagram.
