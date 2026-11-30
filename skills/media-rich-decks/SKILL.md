---
name: media-rich-decks
description: Use when building image/video-centered PPTX decks.
---

# Media-rich decks (图片/视频为中心)

User's standing format for event/observation decks: images and video ARE the content, text supports. Cover and closing = full-bleed image with dark overlay; content slides = one dominant visual per point (photo or embedded clip), text condensed to short bullet cards. This skill covers the end-to-end build; use `news-photo-sourcing` for photo hunting and the bundled `powerpoint` skill for pptxgenjs/chart gotchas.

## Procedure

1. **Scope from the user's page-by-page outline**, and identify the target audience FIRST — it dictates every wording choice (a 初中生 deck is not a 新闻稿 deck).
2. **Photos**: follow `news-photo-sourcing` — grid vision-QA every batch, rename files by true content, reject AI-redrawn shots.
   - When the user swaps a page's image (`换成 XX`), pick the shot whose subject matches the REQUESTED role, verify with image_info, then rebuild — don't assume the current file is right. If the requested subject is a NAMED cultural/traditional item (a 歌舞伎剧目, a specific actor), visual resemblance is not enough: verify the defining elements (white mane wig + 隈取 + costume for 《连狮子》), and if none of the on-hand photos show them, search by the actor/剧目 name (see news-photo-sourcing) instead of re-using a look-alike frame the user already rejected.
3. **Video**: source from Bilibili and cut segments — see `references/bilibili-video-extraction.md` (yt-dlp is blocked there; browser-CDP + m4s + ffmpeg is the working path).
4. **Build with pptxgenjs** (`LAYOUT_WIDE` = 13.33×7.5):
   - Card rows: compute card width and gap so the LAST card satisfies x + w ≤ 13.33 — a width that fits four cards visually can still overflow on the right edge.
   - Keep images below the title zone (y ≥ ~1.0); a strip of thumbnails at y≈0.2 covers the title.
   - **Size each frame to the SOURCE image's aspect ratio — measure first with PIL** (`python3 -c "from PIL import Image; print(Image.open(f).size)"`). A wide shot (map, panorama, ~2.6:1) stuffed into a portrait frame renders vertically stretched even with `sizing:{type:'contain'}` (LibreOffice's PDF render ignores the contain bounding box). A narrow strip (2:1) blown into a 6.6-wide box looks mushy. Wide images become full-width banners (h ≈ w / src_ratio) with the text cards moved below as a horizontal row — the image keeps its true ratio and the page stays balanced.
   - Embed clips with `addMedia({ path, x, y, w, h })`. There is NO posterFrame support: the clip renders as a black player box in PDF/LibreOffice. That's expected — warn the user that playback requires opening the .pptx in PowerPoint/WPS.
   - **User asks to drop a video for a still (换成图片 / 视频画面被拉长)**: delete the `addMedia` call and embed a frame as a normal image. Audience complaint "视频被水平拉扯" is the same addMedia artifact as the black box (first frame stretched to the box) — the fix is a still, not resizing.
   - **User asks to skip a clip's irrelevant head (跳过开头)**: cut with `ffmpeg -ss T -i in.mp4 -c copy out.mp4` (stream-copy ≈ instant; keyframe-snapped is fine at scene boundaries, re-encode only for a frame-exact cut).
5. **QA loop** (mandatory, every iteration): rebuild → `soffice --headless --convert-to pdf deck.pptx` → `pdftoppm -png -r 120 deck.pdf page` → vision grid per page checking overflow/overlap/title-collision → fix → rebuild. Re-QA only the slides you changed when re-iterating.
6. **Wording version-restore: "用 XX 版的文字和风格,图片不用动" means a TEXT-ONLY swap.** Always keep the previous generator script (v1/gen.js) archived when building the media version — the user's final wording choice is often the EARLIER formal version, not the simplified one. On restore, patch only text strings (titles, headers, card bodies, captions, notes) back to v1 wording; leave every addImage/addMedia call and layout coordinate untouched. v1 镜鉴-style wording is denser than v2's short cards: re-QA each page for overflow after the swap and shrink font sizes / bump frame heights wherever v2 frames were sized for short text (P2 card row, summary box, right-column rows all needed font reductions this class).

## Audience wording (user preference)

When the target is 初中生: 口语化短句, 小学生能懂的说法; drop 新闻/学术 vocab (镜鉴、官僚惯性、经费承压、信任赤字...). Plain words for numbers keep impact (`等超十个小时`, not `滞留十余小时`). For any potentially offensive topic (e.g. noting volunteer age), state the fact plainly AND add an explicit non-discrimination line — 绝对不能显得歧视.

- **Counts in cover/subtitle text must match the deck's real section count** — a subtitle like `十个侧切面` on a deck with 5 content pages gets flagged by the user as 夸张. Count the actual pages/sections and put that number in, or keep it vague (`几个侧面`).
- **Closing taglines (金句): plain couplet-style short lines, not pseudo-literary vocab.** The user rejects 文绉绉 words and syntactically broken collocations: `互相体面` is a 病句 (体面 is not a verb), `镜鉴` is 拗口 — both got vetoed even though 镜鉴 came from the v1 wording the user had asked to restore. A restore request covers style/structure, not immunity from word-level editing; expect the user to keep polishing returned lines. Accepted shape this class: parallel two-line 对仗 (`省钱不是错,省掉体验才是错。/ 愿每一场大会,既算得清账,也暖得了心。`).
- **When asked to polish a tagline, OUTPUT 3–5 candidate lines and let the user pick BEFORE patching the deck** — the user explicitly asked for sample lines first (`先输出样句看看`), then chose one. Patching a single invented version and then iterating wastes a cycle; offer samples, apply the pick, rebuild, QA the changed page, deliver.

## Pitfalls

- **Choose frames and find cut points with ONE labelled contact grid**: `ffmpeg -v error -ss T -i clip.mp4 -frames:v 1 -q:v 2 /tmp/f_T.jpg` at ~3s steps → stitch thumbnails into a grid with PIL, captioning each tile with its second → one image_info call reports both the most representative frame AND the numeric second where the relevant segment starts (e.g. volunteer footage appears at 18s). Avoids a vision call per frame.
- **Verify the .pptx media bag after a video→still swap**: `zipfile`-list `ppt/media/` — a stale `addMedia` call leaves the mp4 packaged even when the QA render of the slide looks fine. Media list should shrink to the clips still genuinely embedded.
- **Replacing a layout block via patch leaves the OLD code surviving** → duplicate visuals on the slide (seen twice this class). Delete the old block in the same patch, then vision-QA that page.
- patch `old_string` containing Chinese curly quotes (" " ' ' — 中文引号) fails as if JSON-escaped; read_file the exact source lines first and copy them byte-for-byte.
- Video-as-black-box in PDF is a render artifact, not a defect — deliver the .pptx and say so explicitly.
- A filename taken from a source slug lies: it can be a social-media post screenshot or video thumbnail, not the scene it names. Verify with vision before embedding (see news-photo-sourcing).
- If a P2-style "wide map in a tall box" gets flagged by the user as 挤压/拉伸, the fix is layout, not library: measure the src ratio and turn it into a full-width banner + bottom card row (see step 4). Do not keep shrinking the contain box — LibreOffice ignores it and the render still stretches.
- "图片不用动" (keep the images) alongside a wording restore still means re-verify: restore moves text around cards sized for the other version's wording, so text-overflow is the regression to scan for, not the media.
