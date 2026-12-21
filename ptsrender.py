"""Umumiy jadvalni rasm (PNG) qilib chizadi. Pillow bo'lmasa None qaytaradi (matn jadvali ishlatiladi)."""
import io
import os

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")

try:
    from PIL import Image, ImageDraw, ImageFont
    PIL_OK = True
except ImportError:  # pragma: no cover
    PIL_OK = False

_BOLD = [
    os.path.join(_DIR, "DejaVuSans-Bold.ttf"),  # botning o'zida: tizimga bog'liq emas
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
_REG = [
    os.path.join(_DIR, "DejaVuSans.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


def _font(paths, size):
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # eski Pillow
        return ImageFont.load_default()


def _fit(draw, text, font, max_w):
    if draw.textlength(text, font=font) <= max_w:
        return text
    while text and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…"


# Dizaynlar: (nomi, fon1, fon2, aksent, panel, qator, sarlavha-matn, TT rangi)
THEMES = {
    1: dict(name="Ko'k", c1=(4, 22, 66), c2=(0, 104, 205), accent=(46, 214, 76), panel=(0, 30, 90, 150),
            stripe=(0, 70, 170, 110), sub=(190, 215, 255), head=(200, 220, 255), tt=(255, 214, 80)),
    2: dict(name="Qora-oltin", c1=(8, 8, 8), c2=(52, 40, 10), accent=(255, 193, 7), panel=(20, 16, 4, 190),
            stripe=(110, 84, 12, 110), sub=(235, 210, 140), head=(255, 224, 130), tt=(255, 214, 80)),
    3: dict(name="Qizil", c1=(40, 0, 8), c2=(170, 14, 40), accent=(255, 255, 255), panel=(60, 0, 14, 160),
            stripe=(190, 30, 60, 110), sub=(255, 205, 210), head=(255, 220, 224), tt=(255, 228, 120)),
}
DEFAULT_DESIGN = 1


def render_image(title: str, host: str, rows, label: str = "OVERALL STANDINGS", design: int = 1,
                 notes: list[str] | None = None):
    if not PIL_OK:
        return None
    th = THEMES.get(design, THEMES[1])
    show_bonus = any(r["bonus"] for r in rows)
    W = 1200
    row_h = 66
    top = 330
    notes = [n for n in (notes or []) if n][:6]
    H = top + 90 + row_h * max(len(rows), 1) + 120 + (34 * len(notes) + 24 if notes else 0)

    img = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(img)
    c1, c2 = th['c1'], th['c2']
    for y in range(H):  # tik gradient fon
        t = y / max(H - 1, 1)
        px.line([(0, y), (W, y)], fill=tuple(int(c1[i] + (c2[i] - c1[i]) * (1 - abs(0.5 - t) * 2)) for i in range(3)))

    d = ImageDraw.Draw(img, "RGBA")
    f_title = _font(_BOLD, 72)
    f_host = _font(_REG, 34)
    f_label = _font(_BOLD, 34)
    f_head = _font(_BOLD, 30)
    f_row = _font(_BOLD, 34)

    d.text((W / 2, 70), host or " ", font=f_host, fill=th["sub"], anchor="mm")
    d.text((W / 2, 150), _fit(d, title.upper(), f_title, W - 120), font=f_title, fill="white", anchor="mm")
    d.text((70, 250), label, font=f_label, fill=th["accent"])

    x0, x1 = 60, W - 60
    d.rounded_rectangle([x0, top, x1, H - 90], radius=22, fill=th["panel"])
    d.rectangle([x0, top + 8, x0 + 10, H - 98], fill=th["accent"])
    d.rectangle([x1 - 10, top + 8, x1, H - 98], fill=th["accent"])

    cols = [("MP", 690), ("CD", 765), ("PP", 840), ("KP", 915)]
    if show_bonus:
        cols.append(("BN", 995))
        cols.append(("TT", 1075))
    else:
        cols.append(("TT", 1040))
    d.text((x0 + 45, top + 45), "POS", font=f_head, fill=th["head"], anchor="lm")
    d.text((x0 + 190, top + 45), "TEAM NAME", font=f_head, fill=th["head"], anchor="lm")
    for name, cx in cols:
        d.text((cx, top + 45), name, font=f_head, fill=th["head"], anchor="mm")

    y = top + 90
    for i, r in enumerate(rows):
        if i % 2 == 0:
            d.rectangle([x0 + 16, y, x1 - 16, y + row_h - 2], fill=th["stripe"])
        cy = y + row_h / 2
        d.text((x0 + 60, cy), f"{r['pos']:02d}", font=f_row, fill="white", anchor="mm")
        d.ellipse([x0 + 105, cy - 6, x0 + 117, cy + 6], fill=th["accent"])
        d.text((x0 + 190, cy), _fit(d, r["name"], f_row, 400), font=f_row, fill="white", anchor="lm")
        vals = {"MP": r["mp"], "CD": r["cd"], "PP": r["pp"], "KP": r["kp"], "BN": r["bonus"], "TT": r["tt"]}
        for name, cx in cols:
            v = vals[name]
            txt = f"{v:+d}" if name == "BN" else f"{v:02d}" if v >= 0 else str(v)
            if name in ("CD", "BN") and not v:
                txt = ""
            fill = th["tt"] if name == "TT" else "white"
            d.text((cx, cy), txt, font=f_row, fill=fill, anchor="mm")
        y += row_h

    f_note = _font(_REG, 26)
    ny = y + 28
    for note in notes:
        d.text((x0 + 45, ny), _fit(d, note, f_note, W - 240), font=f_note, fill=th["sub"], anchor="lm")
        ny += 34

    d.text((W / 2, H - 45), "POINTS CALCULATOR", font=_font(_REG, 26), fill=th["sub"], anchor="mm")

    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def render_fraggers(title: str, host: str, players, design: int = 1):
    """Top Fraggers rasmi. players: [(ism, kill)] eng ko'pidan boshlab."""
    if not PIL_OK:
        return None
    th = THEMES.get(design, THEMES[1])
    W, row_h, top = 1200, 110, 330
    H = top + row_h * max(len(players), 1) + 160
    img = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(img)
    c1, c2 = th["c1"], th["c2"]
    for y in range(H):
        t = y / max(H - 1, 1)
        px.line([(0, y), (W, y)], fill=tuple(int(c1[i] + (c2[i] - c1[i]) * (1 - abs(0.5 - t) * 2)) for i in range(3)))
    d = ImageDraw.Draw(img, "RGBA")
    f_title, f_host, f_label = _font(_BOLD, 72), _font(_REG, 34), _font(_BOLD, 40)
    f_row, f_num = _font(_BOLD, 44), _font(_BOLD, 56)
    d.text((W / 2, 70), host or " ", font=f_host, fill=th["sub"], anchor="mm")
    d.text((W / 2, 150), _fit(d, title.upper(), f_title, W - 120), font=f_title, fill="white", anchor="mm")
    d.text((W / 2, 250), f"TOP {len(players)} FRAGGERS", font=f_label, fill=th["accent"], anchor="mm")
    y = top
    for i, (name, kills) in enumerate(players, 1):
        d.rounded_rectangle([60, y, W - 60, y + row_h - 14], radius=18, fill=th["panel"] if i % 2 else th["stripe"])
        d.rectangle([60, y + 8, 72, y + row_h - 22], fill=th["accent"])
        cy = y + (row_h - 14) / 2
        d.text((130, cy), f"{i}", font=f_num, fill=th["tt"], anchor="mm")
        d.text((200, cy), _fit(d, name, f_row, 700), font=f_row, fill="white", anchor="lm")
        d.text((W - 110, cy), f"{kills} KILL", font=f_row, fill=th["tt"], anchor="rm")
        y += row_h
    d.text((W / 2, H - 50), "POINTS CALCULATOR", font=_font(_REG, 26), fill=th["sub"], anchor="mm")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# =====================================================================================
# FLOW HOST: yangi posterlar (Overall Standings va Top 5 Fraggers) + shrift fallback
# =====================================================================================

_CJK_PATHS = [  # (yo'l, ttc indeksi) - Noto Sans CJK: xitoycha/yaponcha/koreyscha
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
    ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", 2),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc", 2),
    ("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf", 0),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
]
_EXTRA_PATHS = [  # qo'shimcha belgilar/alifbolar (mavjud bo'lsa)
    ("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf", 0),
    ("/usr/share/fonts/truetype/noto/NotoSansSymbols-Regular.ttf", 0),
    ("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf", 0),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
]
_font_cache: dict = {}
_glyph_cache: dict = {}


def _fallback_chain(size: int, bold: bool = True):
    """[DejaVu (asosiy)] + CJK + qo'shimcha shriftlar (faqat mavjudlari)."""
    key = (size, bold)
    if key in _font_cache:
        return _font_cache[key]
    chain = [_font(_BOLD if bold else _REG, size)]
    for path, idx in _CJK_PATHS + _EXTRA_PATHS:
        if os.path.exists(path):
            try:
                chain.append(ImageFont.truetype(path, size, index=idx))
            except (OSError, ValueError):
                continue
    _font_cache[key] = chain
    return chain


def _has_glyph(font, ch: str) -> bool:
    key = (id(font), ch)
    if key in _glyph_cache:
        return _glyph_cache[key]
    if ch.isspace():
        ok = True
    else:
        try:
            m = font.getmask(ch)
            nd = font.getmask("\U0010FFFF")           # mavjud bo'lmagan belgi = .notdef (kvadrat)
            ok = bool(m.getbbox()) and (m.size != nd.size or bytes(m) != bytes(nd))
        except Exception:  # noqa: BLE001
            ok = False
    _glyph_cache[key] = ok
    return ok


def _runs(text: str, chain):
    """Matnni shriftlar bo'yicha bo'laklarga ajratadi. Hech bir shriftda yo'q belgi (kvadrat bo'lardi) tashlab yuboriladi."""
    out: list[list] = []
    for ch in text:
        font = next((f for f in chain if _has_glyph(f, ch)), None)
        if font is None:
            continue
        if out and out[-1][0] is font:
            out[-1][1] += ch
        else:
            out.append([font, ch])
    return out


def _tw(text: str, size: int, bold: bool = True) -> float:
    chain = _fallback_chain(size, bold)
    return sum(f.getlength(t) for f, t in _runs(text, chain))


def _fit_size(text: str, max_w: int, start: int, minimum: int = 14, bold: bool = True) -> int:
    size = start
    while size > minimum and _tw(text, size, bold) > max_w:
        size -= 2
    return size


def _draw_fb(d, xy, text: str, size: int, fill, bold: bool = True, anchor: str = "l"):
    """Shrift fallback bilan matn. anchor: l | m | r (gorizontal), vertikal markaz."""
    chain = _fallback_chain(size, bold)
    runs = _runs(text, chain)
    total = sum(f.getlength(t) for f, t in runs)
    x, y = xy
    if anchor == "m":
        x -= total / 2
    elif anchor == "r":
        x -= total
    for f, t in runs:
        d.text((x, y), t, font=f, fill=fill, anchor="lm")
        x += f.getlength(t)
    return total


def _wrap2(text: str, max_w: int, size: int, bold: bool = True, allow_char: bool = True) -> list[str]:
    """Sig'masa 2 qatorga bo'ladi (bo'shliq bo'yicha, bo'lmasa belgi bo'yicha)."""
    if _tw(text, size, bold) <= max_w:
        return [text]
    words = text.split(" ")
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if max(_tw(a, size, bold), _tw(b, size, bold)) <= max_w:
            best = [a, b]
            break
    if best:
        return best
    if not allow_char:
        return [text]
    n = len(text)
    for cut in range(n // 2, n):
        a, b = text[:cut], text[cut:]
        if _tw(a, size, bold) <= max_w and _tw(b, size, bold) <= max_w:
            return [a, b]
    return [text]


NAVY_TOP, NAVY_BOT = (3, 10, 30), (8, 28, 78)
NEON = (46, 140, 255)
NEON_SOFT = (22, 78, 170)


def _navy_canvas(W: int, H: int):
    img = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(img)
    for y in range(H):
        t = y / max(H - 1, 1)
        px.line([(0, y), (W, y)], fill=tuple(int(NAVY_TOP[i] + (NAVY_BOT[i] - NAVY_TOP[i]) * (1 - abs(0.5 - t) * 2)) for i in range(3)))
    d = ImageDraw.Draw(img, "RGBA")
    for k in range(6):                                   # yumshoq neon nurlar
        r = 380 + k * 60
        d.ellipse([W / 2 - r, -r * 0.55, W / 2 + r, r * 0.45], outline=(46, 140, 255, 14 + 4 * k), width=3)
    d.rectangle([0, 0, W, 8], fill=NEON + (255,))
    return img, d


def wd_label(week, day) -> str:
    parts = []
    if week not in (None, ""):
        parts.append(f"Week {int(week):02d}")
    if day not in (None, ""):
        parts.append(f"Day {int(day):02d}")
    return "  ·  ".join(parts)


def _poster_header(d, W: int, title: str, host: str, label_text: str, week=None, day=None, mlabel=None):
    _draw_fb(d, (W / 2, 70), "FLOW HOST", 34, (190, 215, 255), anchor="m")
    size = _fit_size(title.upper(), W - 260, 104, 40)
    _draw_fb(d, (W / 2, 175), title.upper(), size, NEON, anchor="m")
    wd = "  ·  ".join(x for x in (wd_label(week, day), mlabel) if x)
    if wd:
        _draw_fb(d, (W - 60, 60), wd, 34, "white", anchor="r")
    if host:
        _draw_fb(d, (60, 60), host, 28, (150, 180, 230), bold=False)
    _draw_fb(d, (W / 2, 275), "–  " + "  ".join(label_text) + "  –", 38, "white", anchor="m")


def render_overall_poster(title: str, host: str, rows, week=None, day=None, max_rows: int = 25, mlabel=None):
    """FLOW HOST - OVERALL STANDINGS. rows: ptscalc.standings() natijasi. POS | TEAM NAME | MP | CD | PP | KP | TT."""
    if not PIL_OK:
        return None
    rows = list(rows)[:max_rows]
    two = len(rows) > 13
    per = (len(rows) + 1) // 2 if two else len(rows)
    W, row_h, top = 2000 if two else 1300, 80, 360
    H = top + 70 + row_h * max(per, 1) + 130
    img, d = _navy_canvas(W, H)
    _poster_header(d, W, title, host, "OVERALL STANDINGS", week, day, mlabel)
    col_w = (W - 180) // 2 if two else W - 120
    for c in range(2 if two else 1):
        chunk = rows[c * per:(c + 1) * per]
        x0 = 60 + c * (col_w + 60)
        name_w = col_w - 90 - 5 * 84 - 40
        heads = [("MP", col_w - 5 * 84 + 42), ("CD", col_w - 4 * 84 + 42), ("PP", col_w - 3 * 84 + 42),
                 ("KP", col_w - 2 * 84 + 42), ("TT", col_w - 84 + 42)]
        _draw_fb(d, (x0 + 40, top + 30), "POS", 26, (150, 190, 255), anchor="m")
        _draw_fb(d, (x0 + 100, top + 30), "TEAM NAME", 26, (150, 190, 255))
        for h, cx in heads:
            _draw_fb(d, (x0 + cx, top + 30), h, 26, (150, 190, 255), anchor="m")
        y = top + 70
        for r in chunk:
            d.rounded_rectangle([x0, y, x0 + col_w, y + row_h - 8], radius=10, fill=(14, 34, 84, 235))
            d.rounded_rectangle([x0, y, x0 + 80, y + row_h - 8], radius=10, fill=NEON + (255,))
            cy = y + (row_h - 8) / 2
            _draw_fb(d, (x0 + 40, cy), f"{r['pos']:02d}", 34, "white", anchor="m")
            nm = r["name"]
            size = _fit_size(nm, name_w, 34, 16)
            while len(nm) > 1 and _tw(nm, size) > name_w:   # juda uzun nom: faqat shunda "…"
                nm = nm[:-2] + "…"
            _draw_fb(d, (x0 + 100, cy), nm, size, "white")
            vals = [r["mp"], r["cd"], r["pp"], r["kp"], r["tt"]]
            for (h, cx), v in zip(heads, vals):
                col = (255, 214, 80) if h == "TT" else "white"
                _draw_fb(d, (x0 + cx, cy), f"{v:02d}" if v >= 0 else str(v), 34, col, anchor="m")
            y += row_h
    d.rectangle([W / 2 - 300, H - 60, W / 2 + 300, H - 54], fill=NEON + (255,))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def render_fraggers_poster_navy(title: str, host: str, players, week=None, day=None, mlabel=None):
    """FLOW HOST - TOP 5 FRAGGERS. players: [{name, kills}] (eng ko'pidan). 5 ta karta: rank, nik, kill."""
    if not PIL_OK:
        return None
    players = list(players)[:5]
    n = max(len(players), 1)
    W, H = 1800, 1250
    img, d = _navy_canvas(W, H)
    _poster_header(d, W, title, host, f"TOP {len(players) or 5} FRAGGERS", week, day, mlabel)
    gap = 28
    cw = (W - 120 - gap * (n - 1)) // n
    top = 400
    for i, p in enumerate(players):
        x0 = 60 + i * (cw + gap)
        d.rounded_rectangle([x0, top, x0 + cw, top + 620], radius=22, fill=(10, 26, 70, 240),
                            outline=NEON + (255,), width=3)
        d.rounded_rectangle([x0 + 18, top + 18, x0 + cw - 18, top + 250], radius=16, fill=NEON_SOFT + (180,))
        _draw_fb(d, (x0 + cw / 2, top + 134), f"{i + 1:02d}", 118, "white", anchor="m")
        name = p["name"]
        maxw = cw - 40
        size = 46
        lines = [name]
        while size >= 20:
            lines = _wrap2(name, maxw, size, allow_char=False)
            if len(lines) <= 2 and all(_tw(ln, size) <= maxw for ln in lines):
                break
            size -= 2
        if size < 20:                                       # oxirgi chora: eng kichik o'lchamda belgi bo'yicha ikki qator
            size = 20
            lines = _wrap2(name, maxw, size, allow_char=True)
        ny = top + 340 - (size * 0.6 if len(lines) == 2 else 0)
        for k, ln in enumerate(lines[:2]):
            _draw_fb(d, (x0 + cw / 2, ny + k * (size + 8)), ln, size, "white", anchor="m")
        d.rectangle([x0 + 40, top + 440, x0 + cw - 40, top + 444], fill=NEON + (255,))
        _draw_fb(d, (x0 + cw / 2, top + 510), str(p["kills"]), 92, (255, 214, 80), anchor="m")
        _draw_fb(d, (x0 + cw / 2, top + 580), "KILLS", 30, (150, 190, 255), anchor="m")
    d.rectangle([W / 2 - 300, H - 70, W / 2 + 300, H - 64], fill=NEON + (255,))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------------------------
# Top 5 Fraggers: tayyor qolip (ocr_assets/top5-template.jpg) ustiga yozish (veb-generator dizayni)
# ---------------------------------------------------------------------------------------------
_TPL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr_assets", "top5-template.jpg")
_FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")


def _tpl_font(kind: str, size: int):
    """kind: anton | mont (ExtraBold). Topilmasa DejaVu Bold."""
    from PIL import ImageFont
    size = max(int(size), 8)
    try:
        if kind == "anton":
            return ImageFont.truetype(os.path.join(_FONT_DIR, "Anton-Regular.ttf"), size)
        f = ImageFont.truetype(os.path.join(_FONT_DIR, "Montserrat-VF.ttf"), size)
        try:
            f.set_variation_by_axes([800])
        except Exception:
            pass
        return f
    except OSError:
        return _font(_BOLD, size)


def _tpl_chain(kind: str, size: int):
    return [_tpl_font(kind, size)] + list(_fallback_chain(size, True))


def _tpl_width(text: str, kind: str, size: int) -> float:
    return sum(f.getlength(t) for f, t in _runs(text, _tpl_chain(kind, size)))


def _tpl_fit(text: str, kind: str, size: int, max_w: float, min_size: int = 14) -> int:
    while size > min_size and _tpl_width(text, kind, size) > max_w:
        size -= 1
    return size


def _tpl_text(img, text: str, cx: float, cy: float, size: int, max_w: float, kind="mont", fill=(255, 255, 255),
              rotate=False, glow=False, align="m", fill_grad=None, stroke=None):
    """Matnni (kerak bo'lsa kichraytirib) markaz/chap/o'ngga joylaydi; rotate=True: pastdan yuqoriga."""
    from PIL import Image, ImageDraw, ImageFilter
    text = (text or "").strip()
    if not text:
        return
    size = _tpl_fit(text, kind, size, max_w)
    chain = _tpl_chain(kind, size)
    runs = _runs(text, chain)
    tw = int(sum(f.getlength(t) for f, t in runs)) + 8
    th = int(size * 1.6)
    pad = int(size * 0.5)
    layer = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
    mask = Image.new("L", layer.size, 0)
    ld = ImageDraw.Draw(mask)
    x = pad + 4
    for f, t in runs:
        ld.text((x, pad + th / 2), t, font=f, fill=255, anchor="lm")
        x += f.getlength(t)
    if stroke:
        sm = Image.new("L", layer.size, 0)
        sd = ImageDraw.Draw(sm)
        x = pad + 4
        for f, t in runs:
            sd.text((x, pad + th / 2), t, font=f, fill=255, anchor="lm", stroke_width=max(2, int(size * 0.05)))
            x += f.getlength(t)
        so = Image.new("RGBA", layer.size, stroke)
        layer.paste(so, (0, 0), sm)
    if glow:
        sh = mask.filter(ImageFilter.GaussianBlur(size * 0.1)).point(lambda v: int(v * 0.45))
        sh_layer = Image.new("RGBA", layer.size, (0, 15, 60, 255))
        layer.paste(sh_layer, (0, int(size * 0.05)), sh)
    if fill_grad:
        grad = Image.new("RGBA", layer.size)
        gd = ImageDraw.Draw(grad)
        y0, y1 = pad + th / 2 - size * 0.45, pad + th / 2 + size * 0.45
        for yy in range(layer.size[1]):
            k = min(1, max(0, (yy - y0) / max(1, y1 - y0)))
            col = tuple(int(fill_grad[0][i] + (fill_grad[1][i] - fill_grad[0][i]) * k) for i in range(3)) + (255,)
            gd.line([(0, yy), (layer.size[0], yy)], fill=col)
        layer.paste(grad, (0, 0), mask)
    else:
        layer.paste(Image.new("RGBA", layer.size, tuple(fill) + (255,)), (0, 0), mask)
    if rotate:
        layer = layer.rotate(90, expand=True)
    lw, lh = layer.size
    if align == "l" and not rotate:
        px, py = int(cx - pad - 4), int(cy - lh / 2)
    elif align == "r" and not rotate:
        px, py = int(cx - lw + pad + 4), int(cy - lh / 2)
    else:
        px, py = int(cx - lw / 2), int(cy - lh / 2)
    img.alpha_composite(layer, (max(px, 0), max(py, 0))) if px >= 0 and py >= 0 else img.paste(layer, (px, py), layer)


def render_fraggers_poster(title: str, host: str, players, week=None, day=None, mlabel=None, style: str = "template",
                           left_text: str = "", right_text: str = ""):
    """Top 5 Fraggers posteri. Standart: tayyor qolip ustiga (veb-generatordagi kabi). style='navy' — eski dizayn."""
    if style == "navy" or not os.path.exists(_TPL_PATH):
        return render_fraggers_poster_navy(title, host, players, week, day, mlabel)
    from PIL import Image
    import io
    img = Image.open(_TPL_PATH).convert("RGBA")
    W, H = img.size
    NAVY = (10, 68, 130)
    # yuqori qism: tashkilotchi, sarlavha (2 qatorli gradient), Week/Day
    _tpl_text(img, (host or "").upper(), 0.49 * W, 0.027 * H, int(0.027 * W), 0.30 * W, "mont")
    wd = wd_label(week, day)
    if wd:
        _tpl_text(img, wd.upper().replace("  ·  ", " · "), 0.88 * W, 0.022 * H, int(0.024 * W), 0.20 * W, "mont")
    t = (title or "").strip().upper()
    if t:
        words = t.split()
        lines = [t]
        if len(words) >= 2 and len(t) > 11:
            best, bd = 1, 10 ** 9
            for i in range(1, len(words)):
                dd = abs(len(" ".join(words[:i])) - len(" ".join(words[i:])))
                if dd < bd:
                    bd, best = dd, i
            lines = [" ".join(words[:best]), " ".join(words[best:])]
        max_size = int((0.15 if len(lines) == 1 else 0.108) * W)
        size = min(_tpl_fit(ln, "anton", max_size, 0.50 * W) for ln in lines)
        gap = size * 0.9
        cy = 0.185 * H
        tops = [cy] if len(lines) == 1 else [cy - gap / 2, cy + gap / 2]
        pals = [((255, 255, 255), (185, 224, 255))] if len(lines) == 1 else [((255, 255, 255), (185, 224, 255)), ((88, 176, 255), (29, 111, 230))]
        for ln, y, pal in zip(lines, tops, pals):
            _tpl_text(img, ln, W / 2, y, size, 0.50 * W, "anton", glow=True, fill_grad=pal, stroke=(8, 40, 110, 217))
    fields = [
        {"name": (0.218, 0.791), "nw": 0.23, "k": (0.318, 0.868), "rot": False, "ks": 0.042},
        {"name": (0.515, 0.603), "nw": 0.15, "k": (0.400, 0.457), "rot": True, "ks": 0.036},
        {"name": (0.790, 0.603), "nw": 0.15, "k": (0.676, 0.457), "rot": True, "ks": 0.036},
        {"name": (0.515, 0.869), "nw": 0.15, "k": (0.400, 0.723), "rot": True, "ks": 0.036},
        {"name": (0.790, 0.869), "nw": 0.15, "k": (0.676, 0.723), "rot": True, "ks": 0.036},
    ]
    for i, p in enumerate(list(players)[:5]):
        f = fields[i]
        _tpl_text(img, str(p["name"]), f["name"][0] * W, f["name"][1] * H, int((0.029 if i == 0 else 0.0235) * W), f["nw"] * W,
                  "mont", glow=True)
        _tpl_text(img, str(p["kills"]), f["k"][0] * W, f["k"][1] * H, int(f["ks"] * W * 1.15), 0.04 * W, "anton", fill=NAVY,
                  rotate=f["rot"])
    if mlabel:
        _tpl_text(img, f"MATCH {mlabel}", 0.5 * W, 0.955 * H, int(0.0185 * W), 0.2 * W, "mont")
    if left_text:
        _tpl_text(img, left_text, 0.075 * W, 0.955 * H, int(0.0185 * W), 0.34 * W, "mont", align="l")
    if right_text:
        _tpl_text(img, right_text, 0.925 * W, 0.955 * H, int(0.0185 * W), 0.34 * W, "mont", align="r")
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=93, subsampling=0)    # PNG ~4 MB edi: sekin hostda yuborish uzoq davom etardi
    return out.getvalue()
