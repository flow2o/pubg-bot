"""Guruh/kanal rasmi (avatar) chizadi: nomi yozilgan kvadrat rasm.

Orqa fon har safar boshqacha (7 xil uslub x 10 xil ranglar palitrasi x tasodifiy parametrlar),
yozuv uslubi esa HAR DOIM bir xil: qalin Anton shrift, oq rangli, biroz qiyshiq, yorug' nur va soya
bilan, tepasi va pastida ingichka chiziq. Pillow va numpy talab qilinadi (requirements.txt da bor).
"""
import io
import math
import os
import random
import re

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from slotparse import clean_name

SIZE = 640
_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
_ANTON = os.path.join(_DIR, "Anton-Regular.ttf")
_FALLBACK = [os.path.join(_DIR, "DejaVuSans-Bold.ttf"), "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]

# (dark, mid, light) ranglar
PALETTES = {
    "blue": ((4, 22, 84), (16, 84, 196), (120, 196, 255)),
    "purple": ((28, 8, 70), (104, 44, 190), (214, 150, 255)),
    "red": ((60, 4, 12), (190, 24, 40), (255, 140, 120)),
    "green": ((4, 44, 28), (18, 150, 84), (140, 255, 190)),
    "orange": ((70, 22, 2), (222, 100, 12), (255, 204, 110)),
    "teal": ((2, 40, 54), (8, 140, 160), (130, 240, 245)),
    "pink": ((64, 6, 52), (208, 40, 140), (255, 160, 220)),
    "gold": ((24, 18, 4), (150, 110, 20), (255, 224, 120)),
    "navy": ((2, 8, 36), (30, 52, 130), (150, 170, 240)),
    "cyan": ((2, 30, 70), (0, 150, 220), (150, 240, 255)),
}


def _np(c):
    return np.array(c, dtype=np.float32)


def _grid():
    ys, xs = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)
    return xs / SIZE, ys / SIZE


def _ramp(t, pal):
    """t (0..1) bo'yicha dark -> mid -> light."""
    d, m, l = (_np(c) for c in pal)
    t = np.clip(t, 0, 1)[..., None]
    lo = d + (m - d) * np.clip(t * 2, 0, 1)
    hi = m + (l - m) * np.clip(t * 2 - 1, 0, 1)
    return np.where(t < 0.5, lo, hi)


def _img(arr) -> Image.Image:
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


# ---------------------------------------------------------------- orqa fon uslublari

def bg_rays(pal, rng):
    x, y = _grid()
    ox, oy = rng.choice([(-0.1, -0.1), (1.1, -0.1), (0.5, -0.25), (-0.1, 0.5), (1.1, 0.6)])
    dist = np.hypot(x - ox, y - oy)
    base = _ramp(0.12 + 0.55 * (1 - np.clip(dist / 1.5, 0, 1)), pal)
    ang = np.arctan2(y - oy, x - ox)
    n = rng.randint(5, 9)
    beams = np.clip(np.sin(ang * n * 2 + rng.uniform(0, 6.28)) * 0.5 + 0.5, 0, 1) ** 3
    fade = np.clip(1 - dist / 1.3, 0, 1)
    return _img(base + (_np(pal[2]) * 0.42) * (beams * fade)[..., None])


def bg_diagonal(pal, rng):
    x, y = _grid()
    a = rng.uniform(0.6, 1.4) * rng.choice([-1, 1])
    t = (x * a + y) / (abs(a) + 1)
    t = t - t.min() if a > 0 else t - t.min()
    t = t / max(t.max(), 1e-6)
    base = _ramp(0.1 + 0.8 * t, pal)
    k = rng.randint(4, 9)
    band = (np.sin((x * a + y) * k * math.pi * 2 / (abs(a) + 1)) > 0.55).astype(np.float32) * 0.13
    return _img(base * (1 - band[..., None]) + _np(pal[2]) * band[..., None])


def bg_glow(pal, rng):
    x, y = _grid()
    cx, cy = rng.uniform(0.3, 0.7), rng.uniform(0.3, 0.7)
    d = np.hypot(x - cx, y - cy)
    base = _ramp(1 - np.clip(d / 0.85, 0, 1), pal)
    rings = (np.sin(d * rng.randint(18, 34)) * 0.5 + 0.5) ** 6 * 0.14
    return _img(base + _np(pal[2]) * rings[..., None])


def bg_grid(pal, rng):
    x, y = _grid()
    d = np.hypot(x - 0.5, y - 0.45)
    base = _ramp(0.65 - d * 0.9, pal)
    im = _img(base)
    dr = ImageDraw.Draw(im, "RGBA")
    step = SIZE // rng.randint(8, 14)
    col = tuple(pal[2]) + (46,)
    for i in range(0, SIZE + 1, step):
        dr.line([(i, 0), (i, SIZE)], fill=col, width=1)
        dr.line([(0, i), (SIZE, i)], fill=col, width=1)
    return im


def bg_lowpoly(pal, rng):
    x, y = _grid()
    t = np.clip((x + (1 - y)) / 2 + (np.hypot(x - .5, y - .5) * -0.3 + 0.15), 0, 1)
    base = _img(_ramp(0.1 + 0.8 * t, pal))
    n = rng.randint(5, 8)
    cell = SIZE / n
    pts = [[(i * cell + rng.uniform(-.3, .3) * cell, j * cell + rng.uniform(-.3, .3) * cell)
            for i in range(-1, n + 2)] for j in range(-1, n + 2)]
    dr = ImageDraw.Draw(base, "RGBA")
    for j in range(len(pts) - 1):
        for i in range(len(pts[0]) - 1):
            a, b, c, d = pts[j][i], pts[j][i + 1], pts[j + 1][i + 1], pts[j + 1][i]
            for tri in ((a, b, c), (a, c, d)):
                shade = rng.randint(-26, 30)
                col = (255, 255, 255, shade) if shade > 0 else (0, 0, 0, -shade)
                dr.polygon(tri, fill=col)
    return base


def bg_bokeh(pal, rng):
    x, y = _grid()
    im = _img(_ramp(0.15 + 0.5 * (1 - y) * 0.9 + 0.1 * x, pal))
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    dr = ImageDraw.Draw(layer)
    for _ in range(rng.randint(14, 26)):
        r = rng.randint(24, 96)
        cx, cy = rng.randint(0, SIZE), rng.randint(0, SIZE)
        dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=tuple(pal[2]) + (rng.randint(22, 70),))
    layer = layer.filter(ImageFilter.GaussianBlur(5))
    return Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB")


def bg_waves(pal, rng):
    x, y = _grid()
    out = _ramp(0.12 + 0.5 * (1 - y), pal)
    for k in range(rng.randint(3, 5)):
        amp = rng.uniform(0.03, 0.08)
        base_y = 0.35 + 0.14 * k
        wave = base_y + amp * np.sin(x * rng.uniform(5, 11) + rng.uniform(0, 6.28))
        mask = (y > wave).astype(np.float32)[..., None]
        tone = _ramp(np.full_like(x, 0.25 + 0.14 * k), pal)
        out = out * (1 - mask * 0.55) + tone * mask * 0.55
    return _img(out)


STYLES = [bg_rays, bg_diagonal, bg_glow, bg_grid, bg_lowpoly, bg_bokeh, bg_waves]


def _finish(im: Image.Image, rng) -> Image.Image:
    """Chetlarini qoraytirish (vinyetka) va yengil donadorlik."""
    x, y = _grid()
    v = 1 - 0.38 * np.clip((np.hypot(x - .5, y - .5) - 0.3) / 0.55, 0, 1) ** 1.5
    a = np.asarray(im, dtype=np.float32) * v[..., None]
    noise = np.random.default_rng(rng.randint(0, 10 ** 6)).normal(0, 2.2, a.shape[:2])[..., None]
    return _img(a + noise)


# ---------------------------------------------------------------- yozuv (uslubi doim bir xil)

def _clean_title(title: str) -> str:
    t = clean_name(title or "")
    t = re.sub(r"\s+", " ", t).strip()
    return (t or "CHAT").upper()[:60]


def _font(path, size):
    return ImageFont.truetype(path, size)


def _supports(font, text) -> bool:
    try:
        nd = font.getmask("\ue000").getbbox()
        return all(ch.isspace() or font.getmask(ch).getbbox() != nd for ch in text)
    except Exception:
        return False


def _pick_font_path(text):
    try:
        if _supports(_font(_ANTON, 100), text):
            return _ANTON
    except OSError:
        pass
    for p in _FALLBACK:
        if os.path.exists(p):
            return p
    return _ANTON


def _layouts(words):
    """Matnni 1..4 qatorga bo'lish variantlari (qatorlar soni bo'yicha muvozanatli)."""
    out = []
    for n in range(1, min(4, len(words)) + 1):
        target = math.ceil(sum(len(w) for w in words) / n)
        lines, cur = [], ""
        for w in words:
            if cur and len(cur) + 1 + len(w) > target and len(lines) < n - 1:
                lines.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        lines.append(cur)
        out.append(lines)
    return out


def _fit(text, path, box_w, box_h):
    best = None
    for lines in _layouts(text.split()):
        lo, hi = 24, 230
        while lo < hi:   # eng katta sig'adigan o'lcham
            mid = (lo + hi + 1) // 2
            f = _font(path, mid)
            wmax = max(f.getlength(l) for l in lines)
            asc = f.getbbox("H")[3]
            total = asc * len(lines) + int(mid * 0.18) * (len(lines) - 1)
            if wmax <= box_w and total <= box_h:
                lo = mid
            else:
                hi = mid - 1
        if best is None or lo > best[0]:
            best = (lo, lines)
    return best


def _text_layer(text) -> Image.Image:
    """Qiyshiq oq yozuv + yorug'lik + soya: RGBA qatlam (SIZE x SIZE)."""
    path = _pick_font_path(text)
    f0 = _font(path, 100)
    nd = f0.getmask("\ue000").getbbox()
    text = "".join(ch for ch in text if ch.isspace() or f0.getmask(ch).getbbox() != nd)   # shriftda yo'q belgilar tushiriladi
    text = re.sub(r"\s+", " ", text).strip() or "CHAT"
    size, lines = _fit(text, path, SIZE * 0.80, SIZE * 0.56)
    f = _font(path, size)
    asc = f.getbbox("H")[3]
    gap = int(size * 0.18)
    total = asc * len(lines) + gap * (len(lines) - 1)
    y0 = (SIZE - total) // 2

    mask = Image.new("L", (SIZE, SIZE), 0)
    dr = ImageDraw.Draw(mask)
    ys = []
    for i, ln in enumerate(lines):
        w = f.getlength(ln)
        y = y0 + i * (asc + gap)
        dr.text(((SIZE - w) / 2, y), ln, font=f, fill=255, anchor="la")
        ys.append(y)
    # qiyshiqlik (italic) — har doim bir xil
    sh = 0.16
    mask = mask.transform(mask.size, Image.AFFINE, (1, sh, -sh * (y0 + total / 2), 0, 1, 0), resample=Image.BICUBIC)

    glow = mask.filter(ImageFilter.GaussianBlur(16))
    glow = glow.point(lambda v: min(255, int(v * 1.6)))
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    layer.paste(Image.new("RGBA", (SIZE, SIZE), (150, 215, 255, 255)), (0, 0), glow.point(lambda v: int(v * 0.85)))
    shadow = ImageChops.offset(mask, 0, 9).filter(ImageFilter.GaussianBlur(5))
    layer.paste(Image.new("RGBA", (SIZE, SIZE), (0, 8, 40, 255)), (0, 0), shadow.point(lambda v: int(v * 0.55)))
    edge = ImageChops.offset(mask, 0, 5)                       # pastki "qalinlik" qirrasi
    layer.paste(Image.new("RGBA", (SIZE, SIZE), (126, 150, 196, 255)), (0, 0), edge)
    # oq -> och ko'k vertikal gradient
    top, bot = y0, y0 + total
    g = np.zeros((SIZE, SIZE, 4), dtype=np.uint8)
    t = np.clip((np.arange(SIZE) - top) / max(bot - top, 1), 0, 1)[:, None]
    g[..., 0] = (255 - 40 * t).astype(np.uint8)
    g[..., 1] = (255 - 22 * t).astype(np.uint8)
    g[..., 2] = 255
    g[..., 3] = 255
    layer.paste(Image.fromarray(g, "RGBA"), (0, 0), mask)
    # ingichka gorizontal chiziqlar (matn bloki tepasi va pastida)
    ld = ImageDraw.Draw(layer, "RGBA")
    for yy in (top - int(size * 0.22), bot + int(size * 0.2)):
        for xx in range(0, SIZE):
            k = 1 - abs(xx - SIZE / 2) / (SIZE / 2)
            ld.point((xx, yy), fill=(255, 255, 255, int(150 * min(1, k * 2.2))))
    return layer


def render(title: str, seed: int | None = None, style: int | None = None, palette: str | None = None) -> bytes:
    """Nomi bo'yicha rasm (JPEG bayt). `seed`siz har safar boshqacha."""
    rng = random.Random(seed)
    pal = PALETTES[palette] if palette in PALETTES else rng.choice(list(PALETTES.values()))
    fn = STYLES[style % len(STYLES)] if style is not None else rng.choice(STYLES)
    bg = _finish(fn(pal, rng), rng).convert("RGBA")
    bg = Image.alpha_composite(bg, _text_layer(_clean_title(title))).convert("RGB")
    buf = io.BytesIO()
    bg.save(buf, "JPEG", quality=92)
    return buf.getvalue()
