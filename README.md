# HyperEdit Carousels

Samin Yasar's locked carousel design system & Claude Code skill — fusing **`pixel-pal-carousel`**'s giant, cute, scroll-stopping scale seamlessly onto **`hyperedit-reels`**' ivory drafting-paper canvas (`Source Serif 4 Bold` clay blocks + `Schibsted Grotesk`, 36px/180px grid, clay selection handles, and the `Claude` cursor).

<img src="examples/draftfeed-carousel/contact.jpg" alt="Example 7-slide HyperEdit Carousel contact sheet" width="900">

## What makes this style

- **Cozy Dark Pixel-Pal Cover (`cover`):** Full-bleed pixel night room with the headphone-wearing Pixel-Pal in a beanbag, giant 3-line `Source Serif 4 Bold` headline (`118px / 146px clay / 118px`), double underline scribble, and curved arrow.
- **Seamless HyperEdit Reels Drafting Paper (`pp-scene`, `pp-tweets`):** Exact `#EFEDE5` ivory drafting paper with 36px/180px grid + warm compass arc, `108px` `Schibsted Grotesk` headlines with `#D97757` clay serif highlight blocks, `41px` short copy, and `106px` pale-clay tip-boxes.
- **Real Previews & Verified Tweet Proof:** Real app/UI screenshots inside HyperEdit clay selection frames with the `Claude` cursor, plus real verified X tweet cards (`pp-tweets`) with avatars and real engagement counts.
- **Cute 8-Bit Claude Pixel-Pal Mascots:** 10 ready-to-use transparent pixel-art sprites built directly into `skills/hyperedit-carousels/brand/mascots/`.
- **Mandatory Final Dual-Sign CTA (`pp-agent-cta`):** Giant Pixel-Pal holding two wooden signs — **`SEND TO AGENT`** + **`COMMENT <KEYWORD>`** to get the guide.
- **IG Save Bar on Every Slide:** `[IG] @samin_yasar12` left + `*save for later* [bookmark]` right.
- **One-Command Draftfeed Push:** `scripts/push_draftfeed.py` uploads all rendered PNGs directly into Draftfeed's native **Carousels** tab.

## Install

In Claude Code:
```bash
/plugin install hyperedit-carousels --marketplace Samin12/hyperedit-carousels
```

Or clone and symlink locally:
```bash
git clone https://github.com/Samin12/hyperedit-carousels.git
ln -s "$(pwd)/hyperedit-carousels/skills/hyperedit-carousels" ~/.claude/skills/hyperedit-carousels
```

## Quick Use

```bash
# 1. Check overflow and lint
python3 skills/hyperedit-carousels/scripts/build_deck.py path/to/post --check

# 2. Render 1080x1350 PNG slides + contact.jpg + caption.txt
python3 skills/hyperedit-carousels/scripts/render.py path/to/post --stills

# 3. Push straight to Draftfeed (native carousel kind)
python3 skills/hyperedit-carousels/scripts/push_draftfeed.py path/to/post \
  --title "Your carousel title" --topic "Your topic" --pillar workflows
```

Requirements: Python 3.9+, Node 22+ (`npx hyperframes@0.9.13`), `ffmpeg` (optional for `contact.jpg`).
