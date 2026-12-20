"""Umumiy jadvalni rasm (PNG) qilib chizadi. Pillow bo'lmasa None qaytaradi (matn jadvali ishlatiladi)."""
import io

try:
    from PIL import Image, ImageDraw, ImageFont
    PIL_OK = True
except ImportError:  # pragma: no cover
    PIL_OK = False

_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
_REG = [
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


def render_image(title: str, host: str, rows, label: str = "OVERALL STANDINGS"):
    if not PIL_OK:
        return None
    show_bonus = any(r["bonus"] for r in rows)
    W = 1200
    row_h = 66
    top = 330
    H = top + 90 + row_h * max(len(rows), 1) + 120

    img = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(img)
    c1, c2 = (4, 22, 66), (0, 104, 205)
    for y in range(H):  # tik gradient fon
        t = y / max(H - 1, 1)
        px.line([(0, y), (W, y)], fill=tuple(int(c1[i] + (c2[i] - c1[i]) * (1 - abs(0.5 - t) * 2)) for i in range(3)))

    d = ImageDraw.Draw(img, "RGBA")
    f_title = _font(_BOLD, 72)
    f_host = _font(_REG, 34)
    f_label = _font(_BOLD, 34)
    f_head = _font(_BOLD, 30)
    f_row = _font(_BOLD, 34)

    d.text((W / 2, 70), host or " ", font=f_host, fill=(190, 215, 255), anchor="mm")
    d.text((W / 2, 150), _fit(d, title.upper(), f_title, W - 120), font=f_title, fill="white", anchor="mm")
    d.text((70, 250), label, font=f_label, fill=(46, 214, 76))

    x0, x1 = 60, W - 60
    d.rounded_rectangle([x0, top, x1, H - 90], radius=22, fill=(0, 30, 90, 150))
    d.rectangle([x0, top + 8, x0 + 10, H - 98], fill=(46, 214, 76))
    d.rectangle([x1 - 10, top + 8, x1, H - 98], fill=(46, 214, 76))

    cols = [("MP", 690), ("CD", 765), ("PP", 840), ("KP", 915)]
    if show_bonus:
        cols.append(("BN", 995))
        cols.append(("TT", 1075))
    else:
        cols.append(("TT", 1040))
    d.text((x0 + 45, top + 45), "POS", font=f_head, fill=(200, 220, 255), anchor="lm")
    d.text((x0 + 190, top + 45), "TEAM NAME", font=f_head, fill=(200, 220, 255), anchor="lm")
    for name, cx in cols:
        d.text((cx, top + 45), name, font=f_head, fill=(200, 220, 255), anchor="mm")

    y = top + 90
    for i, r in enumerate(rows):
        if i % 2 == 0:
            d.rectangle([x0 + 16, y, x1 - 16, y + row_h - 2], fill=(0, 70, 170, 110))
        cy = y + row_h / 2
        d.text((x0 + 60, cy), f"{r['pos']:02d}", font=f_row, fill="white", anchor="mm")
        d.ellipse([x0 + 105, cy - 6, x0 + 117, cy + 6], fill=(46, 214, 76))
        d.text((x0 + 190, cy), _fit(d, r["name"], f_row, 400), font=f_row, fill="white", anchor="lm")
        vals = {"MP": r["mp"], "CD": r["cd"], "PP": r["pp"], "KP": r["kp"], "BN": r["bonus"], "TT": r["tt"]}
        for name, cx in cols:
            v = vals[name]
            txt = f"{v:+d}" if name == "BN" else f"{v:02d}" if v >= 0 else str(v)
            if name in ("CD", "BN") and not v:
                txt = ""
            fill = (255, 214, 80) if name == "TT" else "white"
            d.text((cx, cy), txt, font=f_row, fill=fill, anchor="mm")
        y += row_h

    d.text((W / 2, H - 45), "POINTS CALCULATOR", font=_font(_REG, 26), fill=(170, 200, 255), anchor="mm")

    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
