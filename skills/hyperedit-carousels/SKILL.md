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

Samin's locked carousel design system — seamless with `hyperedit-reels` on his Instagram/X grid while keeping `pixel-pal-carousel`'s giant, cute, scroll-stopping scale.

> Read `references/design-system.md` for every hex value, typography scale, built-in mascot pose, and layout field contract, and `references/copywriting-hooks.md` for proven top-of-funnel hook formats, funnel pacing, and `inkling-tweet` / `voice_gate_v5` anti-AI-slop rules.

## Locked Rules (Never Break)

1. **Real material only.** Start from something Samin actually built, shipped, tested, or found (a repo, app, video, `last30days` research, notes, or real numbers). Zero invented metrics, zero generic topic filler.
2. **Top-of-funnel pain hook first → calm technical walkthrough.**
   - **Slide 1 (`cover`)** MUST use a proven high-swipe hook format that pinpoints a universal pain (burning tokens, hitting limits, wasted hours) with **ZERO developer jargon** (no `grep`, `PostToolUse`, `worktree`, etc. on the cover).
   - **Slide 1's cover illustration MUST be custom-generated (Nano Banana / `image-generator`) to visually match the exact pain and feeling of the hook** (e.g. stressed mascot slumped over a red low-battery laptop for usage limits, tangled chaos for messy prompts — never recycle a generic happy popcorn image when the hook is about pain). Keep the top 45% clean dark `#0A0A0A` for the huge 3-line headline and zero baked-in text inside the artwork.
   - **Slide 2** adds plain-English context so anyone immediately understands *why* the pain happens before easing into the concrete settings/commands on Slides 4–6.
   - Draft copy through `inkling-tweet` / `samin-voice --engine tinker` and pass `voice_gate_v5` (`1.0`, `0` violations) on every slide + caption.
3. **True Pixel-Pal scale on HyperEdit drafting paper.**
   - **Slide 1 (`cover`):** Full-bleed cozy dark pixel night room (`mascots/cover-night-room.jpg`), massive 3-line `Source Serif 4 Bold` headline (`118px / 146px clay / 118px`), hand-drawn cream double underline, handwritten-feel sub-line + curved arrow pointing to the giant mascot.
   - **Interior slides (`pp-scene`, `pp-tweets`):** Exact `hyperedit-reels` ivory drafting-paper grid (`#EFEDE5`, 36px/180px grid + warm compass arc), `108px` `Schibsted Grotesk` heavy headline (3-6 words) with ONE key word popped in a `Source Serif 4 Bold` clay `#D97757` block, `41px` short body (1-2 lines max, ~10-18 words), giant lower hero stage (`420-520px` tall), big `106px` pale-clay tip-box footer.
4. **Always show real proof & previews.** Include at least:
   - 1-2 real app/UI/code screenshots framed in HyperEdit clay selection handles + `Claude` cursor (`pp-scene` with `preview`), and/or GIFs where supported.
   - 1 real verified X tweet proof slide (`pp-tweets`) with real avatars, handles, verbatim quotes, and real like/view counts (pull from Draftfeed's DB `~/SaminOS/Projects/draftfeed/server/data.db` or live X).
5. **Cute 8-bit Samin + Claude Pixel-Pal duo on every slide.** Pair the small 8-bit Samin character with the Claude mascot (`mascots/duo-builder.png`, `mascots/duo-idea.png`, `mascots/duo-point.png`, `mascots/duo-win.png`) across hero/preview slides, plus solo Claude sprites (`mascots/pal-guide.png` on tweets, `mascots/pal-signs.png` on the CTA). `build_deck.py` resolves `mascots/` from this skill's `brand/` folder automatically.
6. **Mandatory final slide (`pp-agent-cta`).** The last slide ALWAYS uses `pp-agent-cta` with `mascots/pal-signs.png`: giant mascot holding two crisp signs (**`SEND TO AGENT`** + **`COMMENT <KEYWORD>`**), plus a **BIG bottom banner** that ALWAYS repeats **`COMMENT <KEYWORD> FOR THE GUIDE`** (never put `@SaminXD` or a follow promo in the bottom box).
7. **Bottom IG strip on every slide.** Built into every layout automatically: `[IG icon] @samin_yasar12` on the left, `*save for later* [bookmark icon]` on the right (override via optional `handle` field).
8. **Caption through `samin-voice --engine tinker`.** Always open line 1 on a top-of-funnel pain (zero jargon), draft via `samin-voice write x-post --engine tinker --facts ...`, pass both `samin-voice check x-post` and `inkling-tweet check --format x-post` (0 errors, blank line between lines, ends with `Comment <KEYWORD>`). Never post automatically.

## Workflow (Start to Finish)

Let `$SKILL` be this skill's folder (directory containing this `SKILL.md`).

### Step 1: Gather real material, screenshots & tweet proof
Create a working post folder (e.g. `~/SaminOS/Projects/samin-content-team/posts/<YYYY-MM-DD>-<slug>/`) with `assets/`:
- Save real app/UI/repo screenshots into `assets/` (e.g. `assets/preview-*.png`). Crop cleanly so no placeholder/dummy text appears.
- Pull 1-2 real verified X tweets backing the angle (e.g. from `~/SaminOS/Projects/draftfeed/server/data.db`) and download their avatars into `assets/avatar-*.jpg`.
- Write `facts.md` listing every claim and number with its exact source.

### Step 2: Draft slide copy & caption
- Plan **6-7 slides**:
  1. `cover` — Hook (3 short lines, middle line in clay, sub-line cue)
  2. `pp-scene` (solo mascot + pixel bubble) — The problem / setup
  3. `pp-scene` (with real `preview` screenshot + mascot) — Show it working
  4. `pp-scene` (with real `preview` screenshot + mascot) — Key workflow / gate
  5. `pp-tweets` — Real verified X tweet proof + glasses mascot
  6. `pp-scene` (solo mascot + pixel bubble) — The unfair advantage / how to apply
  7. `pp-agent-cta` — Mandatory final slide (`SEND TO AGENT` + `COMMENT <KEYWORD>`)
- Draft the caption via `samin-voice write x-post --facts caption-facts.md` and run `samin-voice check x-post`. Put the passing caption under `## Caption` in `copy.md`.
- Keep every interior headline to **3-6 words**, body to **1-2 short lines**, bubble to **1 short punchy sentence**, and tip-box to **1 short line**. Mark `*word*` for the clay highlight word and `**bold**` for bold emphasis.

### Step 3: Write `deck.json`, check overflow & render
Write `<post_dir>/deck.json` using the layout schemas in `references/design-system.md`. Built-in mascots resolve directly from `$SKILL/brand/mascots/`:
- `mascots/cover-night-room.jpg` (cover background)
- `mascots/pal-builder.png`, `mascots/pal-swipe.png`, `mascots/pal-point.png`, `mascots/pal-guide.png`, `mascots/pal-night.png`, `mascots/pal-idea.png`, `mascots/pal-chill.png`, `mascots/pal-agent.png`
- `mascots/pal-signs.png` (final dual-sign CTA mascot)

Run the overflow check and render:
```bash
python3 "$SKILL/scripts/build_deck.py" "<post_dir>" --check
python3 "$SKILL/scripts/render.py" "<post_dir>" --stills
# Optional animated 7-second MP4 slides:
# python3 "$SKILL/scripts/render.py" "<post_dir>" --video
```
Outputs land in `<post_dir>/out/`: `slide-01.png` ... `slide-0N.png`, `contact.jpg`, `caption.txt`.

### Step 4: Inspect every slide by eye (MANDATORY)
Open `<post_dir>/out/contact.jpg` AND zoom into individual slides (`slide-01.png`, preview slides, tweet slide, final CTA slide). Verify:
- Zero clipped text, zero overlaps between mascot hands and tweet/preview text, single-line preview pills, centered text inside both wooden CTA signs.
- Zero typos, zero AI slop phrases, zero placeholder/dummy text inside screenshots.
- Fix any issue and re-render (`--only <n>`) before showing Samin or pushing to Draftfeed.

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
