---
name: sprite-sheet-animation
description: "Use when generating sprite animations: PIL, ffmpeg, Godot."
---

# Procedural sprite-sheet animation (PIL + ffmpeg → Godot/2D game)

Generate looping character animations (walk cycles, idle bounces) AND static game props (carrot, house, pickups) as code-drawn frames: PIL vector shapes for the sprite, numpy for frame-diff QA, ffmpeg for preview GIF/MP4, transparent-PNG sprite sheets + single PNGs for game engines (Godot 2D verified). The user's game asset pipeline: rabbit-style mascot, 2–4 directions, matching props.

## Core pipeline

1. **Draw the sprite with vector shapes, not emoji/bitmap** — PIL cannot load NotoColorEmoji.ttf (`invalid pixel size` on truetype). Every character element is an ellipse/line: head, ears, body, legs, eyes, nose, blush. Palette: white body + gray outline `(200,195,210)` + pink `(255,200,215)` accents.
2. **Anchor all symmetric features to the character center `cx`** — features must use BOTH negative and positive offsets: eyes at `cx-20s..cx-14s` AND `cx+14s..cx+20s`, blush at `cx-9s..cx-2s` AND `cx+2s..cx+9s`. Writing only positive offsets (`cx+5..11`, `cx+14..20`) puts every feature on the right side of the face — vision QA reports "五官整体右偏" even though the head circle looks symmetric. Head bbox `cx±24s` defines the symmetry frame; check your eye/nose/blush spans are mirrored about it.
3. **Animate by parameterizing the draw function**: `ear_swing` (rotation wobble), `body_squash` (step compression), `leg_bounce` (alternating leg lift via `4*sin(squash*π)`). One draw function + per-frame parameter values = the whole cycle.
4. **Walk cycle math — 8 frames is a 4-pose cycle repeated**: `phase = (t/NF)*2π*2` with NF=8 gives 4 unique poses (frames 0,2,4,6 identical; 1==5, 3==7) because the sine repeats. That is CORRECT for a walk loop (one leg swing = 4 frames), not a bug — but say so explicitly when the user sees "repeated frames", and offer a non-symmetric waveform if they want 8 distinct poses.
5. **Two output formats, two purposes**:
   - Preview: GIF (`frames[0].save(..., save_all=True, duration=1000//FPS, loop=0)`) or MP4 — show motion fast.
   - Game asset: ONE transparent-PNG sprite sheet per animation, frames pasted left-to-right (`sheet.paste(frame, (i*FW, 0), frame)`), frame size a power of 2 (256×256), RGBA with `(0,0,0,0)` background. Games do NOT consume GIF/MP4.

## Static game props (carrots, houses, pickups) — user's rounded-style rules

Same pipeline (PIL vector shapes, transparent RGBA, 256×256, palette + `(200,195,210)` outline) with two rules the user enforces strictly:

1. **圆角 everywhere for cuteness, BUT keep the structural silhouette crisp** — round the DETAILS (root tip, shoulders, leaves, door, roof dome), never the silhouette. A carrot must stay a tapered cone: nested-ellipse bodies (each layer a slightly smaller ellipse) over-round into a blob and get rejected as worse than the sharp version. "不该圆滑的地方不要圆滑": the cone taper and the house walls stay angular/tapered; the root and shoulders get the arcs.
2. **Root round, not pointy** — a tapered polygon body whose bottom is a plain V tip looks wrong; close the polygon with a semicircular root. Simplest robust shape: ONE continuous closed curve = cosine-tapered sides + semicircular tip + rounded shoulder arc, so there is never a visible seam. Separate ellipse "glued" onto a polygon base ALWAYS reads as a seam ("拼接感") — don't do polygon base + round tip as two shapes.

## Building-piece layering (painter's algorithm in PIL)

PIL draws in call order — later calls cover earlier ones. For a house: **draw chimney BEFORE roof, roof BEFORE body, body BEFORE door/windows**. This makes the roof cover the chimney's base (chimney visibly pierces the roof slope) and the body cover the roof's bottom edge. Rules that fix "roof floating above house" / "roof drawn on top of chimney":
- The overlapping-FRONT element is drawn LAST: roof covers chimney base → chimney first. Body covers roof bottom → roof first (whole order: lawn → chimney+smoke → roof → body → door → windows).
- Roof bottom edge must be SAME WIDTH as the body top and sit deep enough that the body really covers it. Two PIL geometry facts decide the depth:
  - `pieslice(bbox, 180, 360)`'s flat chord edge is the horizontal line through the bbox CENTER (`(y0+y1)/2`), NOT the bbox bottom `y1`. Put the chord at y=140 with a bbox like `[70,54,186,226]` (center-y = (54+226)/2 = 140). Tuning only the bbox bottom while keeping the top fixed silently leaves the chord where it was — that is exactly the "roof floats 27px above the body" bug that survives coordinate tweaks.
  - `rounded_rectangle` corners recede by `radius`: at x=x0 the boundary is at `y0+radius`. The chord must sit deeper than that at the corner columns or the roof's two corners float (radius 30 → corners bottom at y0+30; width-safe with radius 16 whose corners bottom at y0+16).
A separate brim ellipse or a wider/narrower roof still reads as a floating cap.
- Draw the thing that must LOOK pierced INTO a surface first, so the surface covers its insertion point.

Full working recipe (carrot body curve, outline inflation, round-line caps, checkerboard QA helper, house coordinates): `references/pil-drawn-props.md`.

## QA: verify frame differences with numpy, not vision

- Extract a preview frame `ffmpeg -y -v error -i anim.gif -vf "select=eq(n\,5)" -vframes 1 frame.png` and send it to image_info ONLY for sprite correctness (face symmetry, limb placement, clipping).
- Vision model will claim "all 8 frames identical" on animation sheets — it compares visually and misses sub-pixel/pose shifts. Proven wrong this way: frames differed by 754–1227 px but vision said they were copies. AUTHORITATIVE check is pixel diff:
  ```python
  import numpy as np; from PIL import Image
  arr = np.array(Image.open(sheet).convert("RGBA")); FW = 256
  frames = [arr[:, i*FW:(i+1)*FW] for i in range(8)]
  [(i,j,(frames[i]!=frames[j]).any(axis=2).sum()) for i in range(8) for j in range(i+1,8)]
  ```
  Frame pairs with 0 differing pixels are real duplicates; nonzero = the pose animates. Report counts, not impressions.
- When vision QA and your pixel checks DISAGREE (or both loop), dump the actual pixels as a color-classified ASCII grid — rows sampled every few px, one char per color class (orange='R', white='.', green='g', transparent=' '), for the x range of interest. It shows gaps, seams, and paint order exactly and ends the guessing. Proven: a gap check that counted "any opaque pixel in the column band" reported NO gap while a 27px transparent band sat between roof and body — the roof's own pixels satisfied the check. The correct support check is: per column, find the LOWEST opaque pixel of the top element, then assert the 4px BELOW it are opaque. The element's own color cannot fake that.
- Vision QA on a multi-part GIF: the FIRST frame may be a label/title frame (text instead of the sprite) — check what frame N is before judging sprite quality.

## ffmpeg conversions

- GIF→MP4: do NOT pass `-framerate` — the GIF demuxer rejects it (`Option framerate not found`); GIF carries its own timing. Use `ffmpeg -y -v error -i in.gif -movflags +faststart -pix_fmt yuv420p out.mp4`. `-pix_fmt yuv420p` is required for player compatibility.
- Always capture ffmpeg stderr (`capture_output=True, text=True`) and print it on nonzero returncode — the first attempt printed "MP4 done" while all conversions silently failed. Check returncode per file, never a batch "done" message.
- Frame count proof: for PNG renders count files (`ls | wc -l`), and check file timestamps; a stale render from an earlier build can masquerade as the current one.

## Godot 2D integration (the consumer)

- SpriteFrames: drop the sheet PNG into `res://assets/`, `AnimatedSprite2D` → `SpriteFrames` → new animation `walk` → add frames "from sprite sheet", `Hframes = N` (frames per row), speed ~8 FPS, loop on.
- Left/right = ONE sheet + `flip_h` (`if velocity.x < 0: flip_h = true`). Do not generate a left-facing sheet.
- Up/down are the decision point — side-view sprite can't show real up/down facing:
  - Simple: reuse the side-view sheet for all 4 directions (top-down/pixel-game style; fine for prototypes).
  - Complete: generate a back-view pose for up (ears, tail, no face) and keep front/side for down — distinct art per direction.
- Sprite sheets must have transparent background and consistent 2^n frame cells or Godot's grid slicing misaligns.

## Pitfalls

- Scripts that write with ABSOLUTE paths (e.g. `/home/user1/rabbit_*.gif`) land outside the script's own directory — `ls` in the workdir shows nothing while the files exist in the parent. Check the absolute path in the generator before declaring files missing.
- The first rendered frame of a labeled GIF is the label, and vision QA on it tells you about the label. Always render/QA a frame that actually contains the sprite.
- Rebuilding after a fix: delete stale frames first (`rm -f slide-*.png`) or an old render at the same filename gets mistaken for the new output.
- Static props: prove transparency to the user with a CHECKERBOARD composite (32px gray/white grid canvas + `alpha_composite(prop)`), then send BOTH the checkerboard verification and the raw transparent PNG. Feishu/previewers render transparent PNGs against white — the checkerboard is the only way the user sees the alpha actually works.
- PIL import: use `from PIL import Image, ImageDraw` at the top of the module. `__import__('PIL.ImageDraw', fromlist=['ImageDraw'])` returns the module fine but `ImageDraw.Draw` then fails with `AttributeError: type object 'ImageDraw' has no attribute 'Draw'` — the name is shadowed.
- PIL `line()` has SQUARE caps; for round-capped strokes (stems, window crosses, antennae) draw the line plus a circle at each endpoint (`round_line` helper) — square caps read as needle-sharp and break the rounded style.
- Vision QA on multi-shape scenes: ask explicitly about LAYERING ("does the chimney look like it pierces the roof, or is it floating?") — the model spots seam/floating/flattening issues on a composition that a bare "is it cute?" prompt will not report.
- Outline technique for closed curves: draw the curve inflated by ~3px along vertex normals in edge color, then the original curve in fill color. Auto-detect inflate direction (normal sign) by comparing polygon areas — inflate out sign makes area larger, the other shrinks it.
- When hand-drawn aesthetic iterations keep getting rejected, offer image_generate (text-to-image, wan2.7-image etc.) as a style-comparison draft — the user welcomes the option, with two rules: ONE image per asset (separate prompts for carrot, house, ...), never one combined scene for several assets — the user requests them separately; and AI sprite-sheet grids are unreliable, so KEEP the procedural 6×6 template for character animation sheets and use AI only for single static props.
- Generated output has a near-solid background: probe four corners with PIL (colors within a few units = keyable). Full key-out recipe (corner-color threshold + feather band → alpha-bbox crop → 92% scale into 256×256 canvas → checkerboard QA): `references/pil-drawn-props.md` § 'AI-generated prop cutout'.
- image_info can time out on 2048px image-gen output — resize to ~768px before analyzing; that alone fixes the timeout. If vision still fails, don't block delivery: PIL-probe (size/mode/corner colors) + send the image to the user to judge with their own eyes.
- Godot repo asset naming: PascalCase matching existing files (Player.png → add Carrot.png, BunnyHouse.png); commit into `assets/sprites/` (the repo's single asset dir).
