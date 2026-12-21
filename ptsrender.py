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
    if week not in (None, "", 0):
        parts.append(f"Week {int(week):02d}")
    if day not in (None, "", 0):
        parts.append(f"Day {int(day):02d}")
    return "  ·  ".join(parts)


def _poster_header(d, W: int, title: str, host: str, label_text: str, week=None, day=None):
    _draw_fb(d, (W / 2, 70), "FLOW HOST", 34, (190, 215, 255), anchor="m")
    size = _fit_size(title.upper(), W - 260, 104, 40)
    _draw_fb(d, (W / 2, 175), title.upper(), size, NEON, anchor="m")
    wd = wd_label(week, day)
    if wd:
        _draw_fb(d, (W - 60, 60), wd, 34, "white", anchor="r")
    if host:
        _draw_fb(d, (60, 60), host, 28, (150, 180, 230), bold=False)
    _draw_fb(d, (W / 2, 275), "–  " + "  ".join(label_text) + "  –", 38, "white", anchor="m")


def render_overall_poster(title: str, host: str, rows, week=None, day=None, max_rows: int = 25):
    """FLOW HOST - OVERALL STANDINGS. rows: ptscalc.standings() natijasi. POS | TEAM NAME | MP | CD | PP | KP | TT."""
    if not PIL_OK:
        return None
    rows = list(rows)[:max_rows]
    two = len(rows) > 13
    per = (len(rows) + 1) // 2 if two else len(rows)
    W, row_h, top = 2000 if two else 1300, 80, 360
    H = top + 70 + row_h * max(per, 1) + 130
    img, d = _navy_canvas(W, H)
    _poster_header(d, W, title, host, "OVERALL STANDINGS", week, day)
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


def render_fraggers_poster(title: str, host: str, players, week=None, day=None):
    """FLOW HOST - TOP 5 FRAGGERS. players: [{name, kills}] (eng ko'pidan). 5 ta karta: rank, nik, kill."""
    if not PIL_OK:
        return None
    players = list(players)[:5]
    n = max(len(players), 1)
    W, H = 1800, 1250
    img, d = _navy_canvas(W, H)
    _poster_header(d, W, title, host, f"TOP {len(players) or 5} FRAGGERS", week, day)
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
