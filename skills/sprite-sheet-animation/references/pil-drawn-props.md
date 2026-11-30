# PIL-drawn game props — working recipe (carrot + bunny house, 256×256)

All shapes use the same palette as the rabbit: fill + `EDGE=(200,195,210)` outline (carrot uses its own `ORANGE_D`). Canvas is RGBA `(0,0,0,0)`.

## Helpers

```python
from PIL import Image, ImageDraw   # always plain top-level import — no __import__ hacks

def new_canvas():
    return Image.new("RGBA", (256, 256), (0, 0, 0, 0))

# PIL line() has square caps — add endpoint circles for round caps (stems, crosses)
def round_line(d, pts, fill, width):
    d.line(pts, fill=fill, width=width)
    r = width / 2
    for x, y in pts:
        d.ellipse([x - r, y - r, x + r, y + r], fill=fill)

# closed polygon area — used to auto-detect inflate direction
import math

def _poly_area(pts):
    a = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]; x1, y1 = pts[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return abs(a) / 2

# expand a closed point list by d px along vertex normals (sign flips direction)
def inflate(pts, d, sign=1):
    n = len(pts)
    out = []
    for i in range(n):
        x0, y0 = pts[i]
        xa, ya = pts[(i - 1) % n]
        xb, yb = pts[(i + 1) % n]
        vx, vy = xb - xa, yb - ya
        L = math.hypot(vx, vy) or 1
        nx, ny = -vy / L, vx / L
        out.append((x0 + nx * d * sign, y0 + ny * d * sign))
    return out

# two-layer outline for any closed curve: inflated edge color, then fill color
body = carrot_body_points()
out = inflate(body, 3)
if _poly_area(out) < _poly_area(body):   # wrong normal sign => squeeze, flip it
    out = inflate(body, 3, sign=-1)
d.polygon(out, fill=EDGE)
d.polygon(body, fill=ORANGE)
```

## Carrot body — single continuous closed curve (no seams, root round, cone crisp)

Cosine-tapered sides (shoulder width → root width) + semicircular root tip: everything is
one closed curve, so there is no polygon-base/ellipse-tip seam. Top half rendered as a
shoulder arc (no flat lid). Sketch tuned to 256px frame, `cx=128`:

```python
def carrot_body_points():
    cx, top_y, bottom_y = 128, 118, 206
    top_half_w, bot_half_w = 40, 15   # root half-width == root radius => tangent, no bump
    root_r, rise = 15, 14
    pts, seg = [], 80
    # top: right->left shoulder arc (arc of ellipse, rise px high)
    for i in range(41):
        x = cx + top_half_w - 2 * top_half_w * i / 40
        y = top_y - rise * math.sqrt(max(0.0, 1 - ((x - cx) / top_half_w) ** 2))
        pts.append((x, y))
    # left side: top->root, width cos-tapers from top_half_w down to bot_half_w
    for i in range(seg + 1):
        u = i / seg
        y = top_y + (bottom_y - top_y) * u
        w = bot_half_w + (top_half_w - bot_half_w) * (math.cos(math.pi * u) + 1) / 2
        pts.append((cx - w, y))
    # root: semicircle left->right (radius root_r == bot_half_w so it joins tangentially)
    for i in range(31):
        a = math.pi - math.pi * i / 30
        pts.append((cx + root_r * math.cos(a), bottom_y + root_r * math.sin(a)))
    # right side: root->top mirror
    for i in range(seg + 1):
        u = 1 - i / seg
        y = top_y + (bottom_y - top_y) * u
        w = bot_half_w + (top_half_w - bot_half_w) * (math.cos(math.pi * u) + 1) / 2
        pts.append((cx + w, y))
    return pts
```

Leaves: 3 flat ellipses sitting directly on the shoulder (NO stem line — a stem poking out
below the leaf block reads as a floating gray stick; the body covers the joint instead).
Stripes follow the taper: arc boxes get narrower with each lower row, endpoints inside the
cone (compute half-width w(y) first, keep stripe ~8px inside). Highlight = small ellipse
offset to the light side.

## Bunny house — exact painting order (back → front) and coordinates

```
lawn ellipse -> chimney + smoke -> roof dome -> leaf tuft -> body -> door -> windows
```

Ordering rule: the front-most element is drawn LAST. The roof must cover the chimney's
base (chimney looks like it pierces the slope) and the body must cover the roof's bottom
edge.

```python
# lawn: two stacked ellipses
# chimney (BEFORE roof): body rounded_rect [162,36,178,112] r=7; cap ellipse [156,26,184,42];
#   smoke circles up-right (194,32,7) (206,22,9) (218,13,7)
# roof: pieslice([70,54,186,226], 180, 360) — SAME width as body top (70..186).
#   pieslice(180,360) flat chord = horizontal line through bbox CENTER (y0+y1)/2, NOT y1.
#   Here center-y = (54+226)/2 = 140 → chord sits at y=140, dome apex y=54.
#   Body rounded_rect r=16: corners bottom at 122+16=138 < 140 → body covers the chord
#   across the FULL width. (r=30 corners bottom at 152 → both roof corners float.)
# leaf tuft: 3 small ellipses at dome apex
# body: rounded_rect [70,122,186,224] r=16 WHITE + EDGE outline  (corner low point = top+r;
#   must stay < roof chord y=140 or the roof's corners float)
# door: vertical ellipse centered, knob circle; windows: circle + round_line cross
```

Chimney placement gotcha: near the roof edge, most of the barrel hides behind the dome and
the cap ends up level with the roof line → reads "roof drawn on top of chimney". Raise the
chimney and move it slightly inward so cap + upper barrel clearly clear the slope, only the
root stays covered.

## Transparency QA (send both images)

```python
def checkerboard(png_path, out_path):   # 32px gray/white grid under the prop
    img = Image.open(png_path).convert("RGBA")
    bg = Image.new("RGBA", (256, 256))
    dd = ImageDraw.Draw(bg)
    for x in range(0, 256, 32):
        for y in range(0, 256, 32):
            c = (200, 200, 200, 255) if (x // 32 + y // 32) % 2 == 0 else (255, 255, 255, 255)
            dd.rectangle([x, y, x + 31, y + 31], fill=c)
    bg.alpha_composite(img)
    bg.save(out_path)
```

Deliver the checkerboard composite (proves alpha) AND the raw transparent PNG (the actual
asset) as separate attachments.

## AI-generated prop cutout (image_generate → transparent PNG)

Generate with a solid background named in the prompt ("pure beige background", square aspect), then:

1. Shrink the 2048px output to ~768px BEFORE image_info — 2048px times out the vision API, 768 works.
2. Key out: corner-sample the background color; per-pixel color-distance below `bg_thresh` → alpha 0, inside a `feather` band → partial alpha, else keep.
3. Crop to the alpha bounding box, then scale the content to 92% of the 256×256 canvas and center it (keep aspect ratio — never stretch).
4. Checkerboard QA + deliver both attachments (see Transparency QA above).

```python
def cutout(src, dst, bg_thresh=42, feather=2, canvas=256):
    img = Image.open(src).convert("RGBA")
    w, h = img.size; px = img.load()
    corners = [px[i, j] for i in (0, w - 1) for j in (0, h - 1)]
    bg = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0)); opx = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a < 40: continue
            d = ((r - bg[0]) ** 2 + (g - bg[1]) ** 2 + (b - bg[2]) ** 2) ** 0.5
            if d < bg_thresh: continue
            elif d < bg_thresh + feather:
                opx[x, y] = (r, g, b, int(a * (d - bg_thresh) / feather))
            else:
                opx[x, y] = (r, g, b, a)
    bbox = out.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
    if bbox: out = out.crop(bbox)
    cw, ch = out.size; scale = (canvas * 0.92) / max(cw, ch)
    nw, nh = max(1, int(cw * scale)), max(1, int(ch * scale))
    out = out.resize((nw, nh), Image.LANCZOS)
    canv = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    canv.paste(out, ((canvas - nw) // 2, (canvas - nh) // 2), out)
    canv.save(dst)
```

## Geometry ground truth — ASCII pixel profile

When vision QA contradicts your checks (or keeps flagging the same seam), dump the real
pixels instead of arguing: classify each pixel to one char (transparent=' ', roof-orange='R',
white='.', green='g', else '+') and print rows every few px across the x range of interest.
A transparent band between stacked shapes is visible at a glance:

```python
def cls(r, g, b, a):
    if a < 40: return ' '
    if r > 200 and g > 100 and b < 140: return 'R'
    if r > 240 and g > 235: return '.'
    if g > 150 and g > r and g > b: return 'g'
    return '+'
for y in range(40, 172, 3):
    print(f'{y:3d} ' + ''.join(cls(*px[x, y]) for x in range(62, 200, 2)))
```

Support check — "any opaque pixel in the column band" false-positives on the top element's
own color (it reported NO gap across a 27px transparent band between roof and body); verify
BELOW the top element's lowest edge instead:

```python
bad = []
for x in range(70, 187):
    lowest = max((y for y in range(110, 165) if px[x, y][3] > 200), default=None)
    if lowest is None or all(px[x, yy][3] < 40 for yy in range(lowest + 1, lowest + 5)):
        bad.append(x)
```
