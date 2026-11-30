---
name: scripted-deck-pipeline
description: "Use when generating/iterating slide decks with vision QA."
---

# Scripted Deck Pipeline

Building/iterating a deck from a generator script (`node gen.js` + pptxgenjs): the build→render→QA loop, the stale-artifact trap, and CJK typography QA. Load the bundled `powerpoint` skill alongside this one — it carries the pptxgenjs API footguns, font rules, and the exact `validate.py` / `soffice.py` / `pdftoppm` commands. This skill carries the ORDER, the gates, and what to QA that the API docs don't tell you.

## The pipeline, in order (gates bolded)

1. Edit the generator. **If you rewrote the generator, grep it for `writeFile` before running anything.** A full rewrite regularly loses the final `p.writeFile({fileName}).then(...)` line — node then exits 0 with no output and no error.
2. **Gate: output must contain pptxgenjs's `WROTE <file>` line.** No `WROTE` = the file on disk is the PREVIOUS deck. Every downstream step (validate.py, soffice, pdftoppm, vision QA) silently runs on the stale file and you QA phantom slides — this burned several rounds before being caught. Backup check: file mtime/size changed, and rendered slide count matches the new structure (`ls slide-*.png | wc -l` for a `-png` render).
3. `node gen.js` → validate (schema) → soffice convert to PDF → `rm -f slide-*` → pdftoppm render. The `rm` is mandatory: stale renders from the prior run get QA'd otherwise. **`pdftoppm -png` writes `.png` files, not `.jpg`** — count `slide-*.png` and `pdfinfo <deck>.pdf | grep Pages` must agree, or you are QA'ing leftover images from an older page count.
   - soffice hang fallback: the wrapper script can stall past any timeout (LibreOffice profile lock). When it does, `pkill -f soffice` and convert directly with a fresh profile: `timeout 120 soffice --headless --norestore --convert-to pdf --outdir <dir> <deck>.pptx -env:UserInstallation=file:///tmp/lo_prof_qa` — a per-conversion temp profile avoids the stuck-user-profile lock entirely.
4. `image_info` EVERY slide, with targeted questions per slide — "any 1-2 char orphan lines?", "any word split across lines?", "paired cards equal height?". vision reliably reports these; reading your own code does not.
5. Patch the generator, and rerun the WHOLE chain (steps 3-4) — not just pdftoppm. **Read the patch diff the tool returns** before rebuilding: a wholesale line replacement can silently drop a declaration (`const asks = [...]` mangled into `rows: [...]` broke a page mid-session).
6. Loop until clean. A companion slide-by-slide Q&A log (hook/one-liner/transition per page) is a deliverable for 路演-style decks, and must be REWRITTEN when the narrative restructure changes page order.

## Current-events/news decks: verify facts BEFORE they reach a slide

- When the user names specific facts in a news/current-events deck (a delay of "14 小时", "3 块肉", a 91-year-old volunteer), web_search each claim before generating — do not carry user-stated numbers or prior-session summaries onto slides unverified.
- When public reporting disagrees with the user's stated figure, ship the verified figure WITH attribution ("有媒体报道…") and flag the discrepancy in the delivery note; silently printing the user's unverified number makes the deck wrong, silently correcting it without saying so erodes trust.
- Open with a verification pass, not the generator: search the key claims in parallel, keep only what multiple independent sources confirm, and let the slide content fall out of what passed.

## CJK typography QA checklist (Chinese decks — check these every round)

- **孤字/孤行 (orphan lines): never ship a line ending in 1-2 characters** — dangling `签约`, `试点`, `正）`, `骤降` are the most common Chinese-deck defect. Fix by shortening the sentence, or insert a manual `\n` at a phrase boundary so the engine doesn't drop the tail.
- **断词 (word split across a break): CJK engines break anywhere.** Compound terms that must stay whole — `人工抽查`, `质量统一`, `人日/件`, `数据采集与治理` — get cut mid-word (`人工/抽查`). When a fixed-width column can't hold the longest line whole, shorten the CONTENT or reword; shrinking font below ~12pt on a dark card is a readability floor, not a fix.
- **Number ranges and units: an en-dash range (`100–120 件`) can break right after the dash** — prefer `~` or keep the column wide enough to hold the whole token.
- **Manual two-line titles: break at a phrase boundary yourself** (`数据采集与治理\n成本骤降`) instead of letting the engine strand the last 1-2 characters on their own line.
- **Card parity: paired summary cards must be SAME height with the SAME inner y-offsets, and a label row (`主攻: …`) must exist in BOTH cards or neither.** Per-card tuning produces one card 676px tall next to a 426px one — vision calls it instantly.
- **Screenshot placeholders for phone screenshots must be NARROW VERTICAL boxes** (~w 1.9 × h 3.4, ≈9:16), centered in their column — a wide box reads as a desktop shot and misaligns with the adjacent market card. Leave them visibly labeled and tell the user what to supply.
- **Dark panels: bullet indentation eats usable width** — account for it when sizing columns under 4" wide.
- **Vision misreads CJK at 60dpi render — arbitrate with pdftotext before "fixing" a flagged typo.** image_info on a 60dpi pdftoppm render will misread similar CJK glyphs (报门 vs 抠门, 具内 vs 县内 were both false flags). When vision reports a suspicious character, check `pdftotext <deck>.pdf - | grep <word>` — the PDF text layer is ground truth from the generator. Only patch the generator when the text layer confirms the typo; a false flag "fixed" by rewriting correct content introduces a real bug.

## Layout-collision QA (round 2+ of vision QA)

- **Right-column stacked cards vs bottom-row cards: compute extents before rendering.**
  When a page has BOTH a right column of small stat cards AND a bottom row of wide
  cards, the collision is pure arithmetic: card N's bottom edge = `sy + (N-1)*step +
  height`. If that exceeds the bottom row's `y`, they overlap and vision shows one
  card laid on top of another. Fix the numbers (shrink height/step or move the rows),
  then RE-RENDER — patching the generator without regenerating leaves the old deck.
- **Occlusion is not overlap: a text column can sit under a card on the other half of
  the slide.** Long auxiliary columns (dates, labels) run rightward until they hit a
  card placed at some x-range. Give the column an explicit bounded width
  (`x` + `w` so right edge < card's `x` minus a gap) instead of relying on default
  text width.
- **Dark-page footer/auxiliary text: start lighter than you think.** On a dark
  background, secondary text at ~#8CA3D9 reads thin at 8-9pt; bump small aux/footer
  lines toward ~#C9D5F2-level lightness, then re-render to confirm legibility.

## This user's standing deck conventions (BP/路演 decks)

- 严谨数字保真: concrete figures are the evidence (`0.08 元/回合`, `48 件`, `≤1 人日/件`) — never paraphrase them away when compressing a slide.
- 判断点 (decision gates, e.g. 第 6 个月 = 自立判断点) are kept as banner rows; they are the spine of the pitch.
- 技术术语全部去掉 in customer-facing pages: `DINOv2 / ASR / TTS` become `识别 / 语音 / 对话`-style plain language.
- Project narrative + terminology conventions: see `references/bp-deck-conventions.md`.

## Student campaign / personal award decks (user conventions)

- **Merge every split stat into ONE headline number.** Two parallel counts on one slide (校赛 2金4银5铜 + 个人 1金1银3铜) read as a contradiction — the audience asks "为什么有两个奖牌数据". Ship their sum (3金 5银 8铜) as the big figure with a one-line scope qualifier; keep sub-breakdowns only if there is a single primary category.
- **Verify competition-level terminology with the user before asserting 校级/市区级/全国.** Sport leagues have exact level names and a wrong label gets corrected (阳光联赛/城市业余联赛-type events are 市区级, not 校级). Derive the label from the competition names in the source material, not from an assumption about who organized it; when repurposing a school award deck, ask or flag the level rather than printing 校级.
- **Extract real award photos from the supplied source deck instead of iconography.** The user asks for actual medal/certificate shots ("摘取一些奖牌的照片"). Source decks usually carry them: unzip the source .pptx, dump `ppt/media/`, build a labelled contact sheet with PIL (4-across, filename per tile), classify all 13+ images with ONE image_info call, then crop the chosen shot to the card ratio with PIL and embed `sizing:{type:'cover'}`. A photo of the real medal beats a medal icon.
- **State the student's grade/class on the cover AND the sign-off once known** (初中预备年级/六年级) — it is volunteered after the first draft and silently omitting it looks careless.
- **Proofread quoted source text when repurposing it** — a typo inside the source quote (城市业务业余联赛 → 城市业余联赛) becomes yours if you copy it.

## pptxgenjs footguns beyond the bundled powerpoint skill

- **`addText(stringArray, ...)` throws `TypeError: Cannot create property 'options' on string`** — a plain array of strings is rejected; pass an array of `{ text, options }` objects. Helper: map y,`AR(items, pt)`-style to `items.map((t,i) => ({ text: t, options: { breakLine: i < items.length - 1, paraSpaceAfter: pt ?? 8 } }))`, then `addText(AR(lines), {...})`.
- **`line: { type: "none" }` is not valid** — pptxgenjs logs `"none" is not a valid scheme color or hex RGB! "000000" used instead` and draws a BLACK border (or a ternary resolving to `"none"` does the same). For a borderless shape, omit the `line` key entirely (branch the options object so the no-border shape has no line property).
