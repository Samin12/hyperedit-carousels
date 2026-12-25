# Copywriting, Top-of-Funnel Hooks & Funnel Arc

Every `hyperedit-carousels` deck must earn the swipe from a **top-of-funnel audience** first, then calmly walk them into the real workflow and setup.

## 1. Slide 1 (`cover`) = Proven Hook Format + Real Pain (ZERO Jargon)

Never open a carousel with developer jargon (`grep`, `PostToolUse`, `git worktree`, `auto-compact`, `MCP`, `CLI flags`) that a general AI builder or creator doesn't immediately recognize.

Open with a **pain they already feel** (hitting usage limits, burning tokens, AI forgetting instructions, wasted hours rewriting prompts, messy edits) using a **proven high-swipe hook format**:

| Format | Pattern | Example Cover (`line1` / `accent_line` / `line3`) |
|---|---|---|
| **Why-pain / hidden leak** | `Why your [thing] [pain]` | `Why your` / `Claude limit` / `runs out so fast.` |
| **Pain callout question** | `[Painful frustration]?` | `Hitting your` / `Claude limit` / `way too fast?` |
| **Mistake / leak** | `The mistake [causing pain]` | `The mistake` / `burning your` / `Claude tokens.` |
| **Platform shift + payoff** | `This [tool] update fixes [pain]` | `This Claude` / `setting stops` / `burning tokens.` |
| **Contrarian habit** | `Overthinking [habit] wastes [pain]` | `Overthinking` / `video prompts` / `wastes hours.` |

His saved viral hook formats, with the test a cover should pass: `~/SaminOS/Projects/content-team/plugins/content-team/skills/copywriter/hooks.md`.

Sub-line (`sub`) promises the calm payoff in 4–6 plain words (e.g. `3 simple fixes that save tokens`).

### Cover Photo Rule: Always Visualize the Exact Pain & Feeling
Never default to a generic happy mascot image on Slide 1. Generate a **custom 4:5 pixel-art cover via Nano Banana (`image-generator`)** styled after `mascots/cover-night-room.jpg` (same chunky 8-bit clay `#D97757` mascot, solid `#0A0A0A` dark top 45% for headline legibility, zero baked-in text) where the mascot and scene **visually embody the exact emotion of the hook**. `carousel.py draft` paints it from the `scene cover:` line in `plan.md`, so describe the picture there:
- *Usage limit running out* → stressed mascot with hands on head staring at a red empty-battery glow on the laptop + pixel hourglass.
- *Prompting blind / wasted hours* → tired mascot buried in rejected drafts / red X screens late at night.
- *Breakthrough / calm workflow win* → relieved mascot leaning back while glowing checkmarks run on screen.

## 2. Funnel Progression Across Slides (Top-of-Funnel → Calm Technical Setup)

1. **Slide 1 (`cover`):** Top-of-funnel pain + proven hook format. Zero jargon.
2. **Slide 2 (`01` — Context in plain English):** Explain *why* the pain happens in everyday language before naming any commands, files, or technical terms. Make the reader think *"oh, THAT'S why this keeps happening to me."*
3. **Slide 3 (`02` — Verified proof / what shifted):** Real X tweets + real numbers proving builders are talking about this right now.
4. **Slides 4–6 (`03–05` — Calm, bite-sized steps):** Ease into the actual settings, files, and commands one clear idea per slide, always translating technical terms into plain English.
5. **Slide 7 (`06` — Mandatory Dual-Sign CTA):** `SEND TO AGENT` + `COMMENT <KEYWORD>`, with the automatic BIG bottom banner **`COMMENT <KEYWORD> FOR THE GUIDE`** (never put `@SaminXD` or a follow promo at the bottom).

## 3. Anti-AI-Slop Rules (`inkling-tweet` + `voice_gate_v5`)

- Draft lesson lines and captions through **`inkling-tweet`** (`poseljacob/Inkling-2-Mini-tweet-v5` on Tinker) and **`samin-voice write x-post --engine tinker`**.
- `carousel.py` does both steps: `draft` writes the lines, `render` checks them. No second round by hand.
- Verify **every slide + caption** passes **`voice_gate_v5`** (`score == 1.0`, `0` violations):
  - Zero `"not X, it's Y"` / `"stop X, start Y"` antithesis patterns.
  - Zero copywriter crutches (`"The #1 reason..."`, `"Here's how..."`, `"What if you..."`, `"Fix:"`, `"Verdict:"`, `"That's it."`, `"still underrated"`).
  - Zero hype words (`"Steal this"`, `"100% free"`, `"game-changer"`, `"seamlessly"`).
  - Zero invented durations, counts, or multipliers (never claim *"in 10 seconds"* or *"10x faster"* unless directly verified in `facts.md`).
- Caption line 1 must ALSO start top-of-funnel on the pain (zero jargon on line 1), pass `samin-voice check x-post` (`PASS`) and `inkling-tweet check --format x-post` (`OK`), and end with `Send this carousel to your agent` + `Comment <KEYWORD> for the setup guide`.
