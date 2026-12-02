# HyperEdit Carousels — Design System & Layout Contracts

Exact tokens, typography scale, mascot library, and `deck.json` schemas for `hyperedit-carousels`.

## 1. Visual Tokens (`brand/tokens.css`)

| Role | Value | Matches |
|---|---|---|
| Ivory drafting paper | `#EFEDE5` (highlight `#FAF9F5`, 36px minor / 180px major grid + warm clay compass arc) | `hyperedit-reels` backdrop |
| Dark cover bg | `#0A0A0A` / `#141413` | `pixel-pal-carousel` cover |
| Cream cover ink | `#F5F2ED` | `pixel-pal-carousel` cover |
| Ink | `#141413` | `hyperedit-reels` |
| Slate body | `#3D3D3A` | `hyperedit-reels` |
| Muted | `#66655F` | `hyperedit-reels` |
| Claude clay accent | `#D97757` (filled serif blocks, selection handles, Claude cursor, mascot) | `hyperedit-reels` |
| Deep clay text | `#BF5D3C` (readable accent text on paper/bubbles/chips) | `hyperedit-reels` |
| Pale clay wash | `#F9ECE6` (section chips + bottom tip-boxes) | `pixel-pal-carousel` |
| Display serif | `Source Serif 4` Bold (`fonts/SourceSerif4.ttf`) | `hyperedit-reels` |
| Primary sans | `Schibsted Grotesk` 500–900 (`fonts/SchibstedGrotesk.ttf`) | `hyperedit-reels` |

## 2. True Pixel-Pal Scale (`1080×1350`)

- **Cover headline:** `118px` cream / `146px` clay / `118px` cream (`Source Serif 4 Bold`), hand-drawn cream+clay double underline, `40px` tilted sub-line + curved arrow.
- **Interior section chip:** `28px` bold inside `#F9ECE6` pill (`padding: 13px 28px`).
- **Interior headline:** `108px` `Schibsted Grotesk` Black (`line-height: 1.03`), `*word*` becomes a rounded `#D97757` clay block with white `Source Serif 4 Bold`. Keep to 3–6 words.
- **Interior body:** `41px` medium (`#3D3D3A`), 1–2 short lines (~10–18 words max).
- **Hero stage:** `420–520px` tall lower area holding either:
  - Real screenshot preview (`520px` tall in `#D97757` selection frame + white square handles + `Claude` cursor) beside a `340px` Pixel-Pal + pixel-bordered speech bubble, OR
  - Giant `430px` Pixel-Pal under a wide pixel-bordered speech bubble, OR
  - 2 real verified X tweet proof cards + `215px` glasses Pixel-Pal.
- **Tip-box footer:** `106px` min-height `#F9ECE6` pill, `46px` clay spark `✳`, `34px` bold-accent tip text.
- **Bottom IG strip (automatic on every slide):** `[IG icon] @samin_yasar12` left + `*save for later* [bookmark icon]` right.

## 3. Built-In Mascots (`brand/mascots/`)

Reference directly in `deck.json` as `"mascots/<file>"` — no need to copy into post folders.

| File | Best beat |
|---|---|
| `mascots/cover-night-room.jpg` | Slide 1 dark cozy bedroom cover background (headphone Pixel-Pal in beanbag + glowing laptop + crescent moon window) |
| `mascots/pal-builder.png` | Yellow hard hat + silver wrench + gear (problem / building / fixing) |
| `mascots/pal-swipe.png` | Holding smartphone with green checkmark + floating heart (approve / swipe / delight) |
| `mascots/pal-point.png` | Happy eyes pointing eagerly right (showing off a preview / tour guide) |
| `mascots/pal-guide.png` | Pixel glasses + bar-chart clipboard (real proof / tweets / numbers) |
| `mascots/pal-night.png` | Blue nightcap + glowing moon + alarm clock (overnight / scheduled / 3:40 AM loops) |
| `mascots/pal-idea.png` | Red hero cape + arms raised under glowing lightbulb (eureka / blueprint / win) |
| `mascots/pal-chill.png` | Headphones + pixel laptop + steaming coffee (chill / setup) |
| `mascots/pal-agent.png` | Holding glowing sealed envelope + sparkles (guide / DM / handoff) |
| `mascots/pal-signs.png` | Holding two blank wooden signs — used by `pp-agent-cta` for `SEND TO AGENT` + `COMMENT <KEYWORD>` |
| `mascots/duo-builder.png` | **8-bit Samin + Claude duo:** puzzled Samin scratching head + builder Claude with hard hat, wrench & gear (problem / hidden leak) |
| `mascots/duo-idea.png` | **8-bit Samin + Claude duo:** confident thumbs-up Samin + lightbulb + red-cape Claude (Fix 1 / breakthrough) |
| `mascots/duo-point.png` | **8-bit Samin + Claude duo:** smiling Samin pointing toward preview + waving Claude (showing off a file/preview) |
| `mascots/duo-win.png` | **8-bit Samin + Claude duo:** Samin holding green-checkmark phone + cheering Claude with pixel heart (final fix / win) |

## 4. Layout Field Contracts (`deck.json`)

### `cover`
```json
{
  "layout": "cover",
  "fields": {
    "bg": "mascots/cover-night-room.jpg",
    "line1": "Steal my",
    "accent_line": "private X feed",
    "line3": "for AI drafts.",
    "sub": "no auto-posting, learns your voice",
    "handle": "@samin_yasar12"
  }
}
```
(`handle` is optional; defaults to `@samin_yasar12`.)

### `pp-scene` (solo mascot OR real screenshot preview + mascot)
```json
{
  "layout": "pp-scene",
  "fields": {
    "num": "02",
    "label": "Real bookmarks",
    "title": "Draft from *1,810* bookmarks.",
    "body": "Every 4 hours it pulls my X bookmarks and GitHub repos. One tap drafts a quote or take.",
    "preview": "assets/preview-bookmarks.png",
    "preview_label": "Live app preview",
    "mascot": "mascots/pal-swipe.png",
    "bubble": "One tap turns any bookmark into a draft in *my voice.*",
    "tip": "Real proof beats made-up ideas **every time.**"
  }
}
```
Omit `preview` and `preview_label` for the giant solo mascot + wide pixel speech bubble variant.

### `pp-tweets` (real verified X tweet proof)
```json
{
  "layout": "pp-tweets",
  "fields": {
    "num": "04",
    "label": "Why builders are switching",
    "title": "Local agents *win.*",
    "body": "People are running real workflows on their own Mac and approving from their phone.",
    "tweets": [
      {
        "avatar": "assets/avatar-1.jpg",
        "name": "Elia De Leo",
        "handle": "@eliadele",
        "text": "Verbatim tweet text...",
        "stats": "1.1K likes · 56K views"
      }
    ],
    "mascot": "mascots/pal-guide.png",
    "tip": "My Mac holds **2,213 drafts** locally."
  }
}
```

### `pp-agent-cta` (mandatory final slide)
```json
{
  "layout": "pp-agent-cta",
  "fields": {
    "num": "06",
    "label": "Try the loop",
    "title": "Send this to your *agent.*",
    "body": "Drop this post into Claude Code to build it, or comment **DRAFTFEED** for the setup guide.",
    "mascot": "mascots/pal-signs.png",
    "sign_left": "SEND TO AGENT",
    "keyword": "DRAFTFEED"
  }
}
```
The bottom banner is rendered automatically in BIG type from `keyword` as **`COMMENT <KEYWORD> FOR THE GUIDE`** (never put `@SaminXD` or a follow promo in the bottom box).
