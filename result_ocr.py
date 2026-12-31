"""PUBG Mobile screenshotlarini LOKAL o'qish (Tesseract + OpenCV). Hech qanday AI API ishlatilmaydi.

`ocr.py` (lobby ID) bilan aralashmaydi. Bu modul faqat ikki turdagi ekranni o'qiydi:

  * ROSTER  - "Remaining 40 Team 11": slot raqami (08, 09 ...) va 4 tagacha o'yinchi nomi;
  * RESULT  - o'yin tugagach: placement raqami (yoki Top1 uchun crown) + o'yinchilar + "N eliminations".

Ish tartibi (har rasm uchun):
  1. yuklash, format/hajm tekshiruvi, EXIF burish, balandlikni 1080 ga keltirish;
  2. faqat matn piksellarini ajratib (oq/kulrang) qora-oq "matn rasmi" yasash;
  3. "eliminations" so'zi orqali ustunlarni topish (bir marta Tesseract);
  4. har ustundagi qatorlarni piksel tahlili bilan topish, jamoa bloklariga bo'lish
     (qora ajratgich / fon o'zgarishi / oraliq masofa bo'yicha);
  5. placement/slot raqamini katta glif sifatida alohida o'qish; crown = Top1;
  6. har nikni alohida kesib o'qish (eng yaxshi til to'plamini tanlab);
  7. kill raqamini alohida o'qish: glif kengligi + teshik soni + shablon + Tesseract ovozi
     + "elimination"/"eliminations" (birlik/ko'plik) tekshiruvi.

Muhim tamoyil: o'qilmagan qiymat hech qachon jim 0 ga aylantirilmaydi - `kills=None` bo'lib hostga ko'rsatiladi.
"""
from __future__ import annotations

import collections
import hashlib
import io
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageOps
from pytesseract import Output

os.environ.setdefault("OMP_THREAD_LIMIT", "1")   # Tesseract: bir qo'ng'iroq = bitta yadro (parallelni o'zimiz boshqaramiz)
log = logging.getLogger("result_ocr")

BASE_H = 1080                      # barcha o'lchamlar shu balandlikka keltirilgan rasmga nisbatan
MAX_PIXELS = 40_000_000            # bundan katta rasm rad etiladi (xotira himoyasi)
MAX_BYTES = 20 * 1024 * 1024
MIN_SIDE = 480
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "BMP"}
WORKERS = max(1, min(4, os.cpu_count() or 1))
_pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="ocr")

# Nik uchun til to'plamlari: avval 'eng', ishonch past bo'lsa qolganlari sinaladi.
WEAK_CONF = 35          # shundan past ishonchli nik qatorlarigina boshqa yozuvlarda (rus/xitoy/fransuz) qayta o'qiladi
NAME_LANGS = ("eng", "eng+rus", "chi_sim+eng", "fra+eng")
_AVAILABLE_LANGS: set[str] | None = None
_name_cache: dict[str, tuple[str, float]] = {}
_NAME_CACHE_MAX = 4000
_cache_lock = threading.Lock()


# ----------------------------------------------------------------------------------------------
# natija tuzilmalari
# ----------------------------------------------------------------------------------------------

@dataclass
class Row:
    name: str = ""
    name_conf: float = 0.0           # 0..100 (Tesseract)
    kills: int | None = None         # None = o'qilmadi (0 emas!)
    kills_ok: bool = False           # ishonchli o'qilganmi
    kill_note: str = ""
    y: int = 0
    clipped: bool = False            # ekran chetida kesilgan qator
    crop_hash: str = ""
    kill_glyphs: list = field(default_factory=list)   # (asbob) raqam glif binarylari


@dataclass
class Block:
    kind: str                        # 'roster' | 'result'
    number: int | None               # slot (roster) yoki placement (result); crown -> 1
    number_ok: bool
    crown: bool
    rows: list[Row]
    col: int
    y0: int
    y1: int
    partial: bool = False            # raqami ko'rinmaydigan (kesilgan) blok
    num_glyphs: list = field(default_factory=list)

    @property
    def players(self) -> list[Row]:
        return [r for r in self.rows if r.name.strip()]


@dataclass
class Page:
    sha: str
    kind: str                        # 'roster' | 'result' | 'unknown'
    blocks: list[Block] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0
    width: int = 0
    height: int = 0


class OcrError(Exception):
    """Foydalanuvchiga ko'rsatsa bo'ladigan xato."""


# ----------------------------------------------------------------------------------------------
# yuklash
# ----------------------------------------------------------------------------------------------

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_image(data: bytes) -> np.ndarray:
    """Baytlardan BGR rasm: format/hajm tekshiruvi, EXIF burish, balandlik = 1080."""
    if not data:
        raise OcrError("Bo'sh fayl.")
    if len(data) > MAX_BYTES:
        raise OcrError(f"Fayl juda katta (>{MAX_BYTES // 1024 // 1024} MB).")
    try:
        im = Image.open(io.BytesIO(data))
        fmt = (im.format or "").upper()
        if fmt not in ALLOWED_FORMATS:
            raise OcrError(f"Rasm formati qo'llab-quvvatlanmaydi ({fmt or '?'}).")
        if im.width * im.height > MAX_PIXELS:
            raise OcrError("Rasm o'lchami juda katta.")
        im = ImageOps.exif_transpose(im).convert("RGB")
    except OcrError:
        raise
    except Exception as err:  # noqa: BLE001
        raise OcrError("Rasmni ochib bo'lmadi.") from err
    arr = np.asarray(im)[:, :, ::-1].copy()
    h, w = arr.shape[:2]
    if min(h, w) < MIN_SIDE:
        raise OcrError("Rasm juda kichik (screenshot to'liq o'lchamda bo'lishi kerak).")
    if h > w:  # PUBG gorizontal; vertikal bo'lsa burib ko'ramiz
        arr = cv2.rotate(arr, cv2.ROTATE_90_CLOCKWISE)
        h, w = arr.shape[:2]
    if h != BASE_H:
        f = BASE_H / h
        interp = cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC
        arr = cv2.resize(arr, (max(1, round(w * f)), BASE_H), interpolation=interp)
    return arr


def enhance_contrast(img: np.ndarray) -> np.ndarray:
    """Zaxira variant (faqat asosiy o'qish muvaffaqiyatsiz bo'lganda).

    Qorong'i rasmda yorqinlik chiziqli cho'ziladi (oq matn yana oq bo'ladi); aks holda CLAHE.
    """
    top = float(np.percentile(img.max(axis=2), 99.5))
    if 20 < top < 215:
        return np.clip(img.astype(np.float32) * (250.0 / top), 0, 255).astype(np.uint8)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[..., 0] = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(lab[..., 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


# ----------------------------------------------------------------------------------------------
# piksel maskalari
# ----------------------------------------------------------------------------------------------

def _channels(img):
    b, g, r = (img[..., i].astype(np.int16) for i in range(3))
    mn = np.minimum(np.minimum(b, g), r)
    mx = np.maximum(np.maximum(b, g), r)
    return b, g, r, mn, mx


class Masks:
    def __init__(self, img: np.ndarray):
        b, g, r, mn, mx = _channels(img)
        self.white = (mn > 185).astype(np.uint8)                          # nik va katta raqamlar
        self.text = (mn > 110).astype(np.uint8)                           # oq + kulrang (hisoblagich)
        self.gray = ((mn > 112) & (mx - mn < 24) & (mx < 200)).astype(np.uint8)  # "N eliminations"
        self.gold = ((r > 150) & (g > 90) & (b < 120) & (r - b > 70)).astype(np.uint8)
        self.lum = ((b + g + r) / 3).astype(np.float32)
        self.bright = (mx > 70).astype(np.uint8)
        self.bright_lo = (mx > 48).astype(np.uint8)                          # roster rangli raqamlari
        # katta glif (placement/slot raqami) komponentlarini nik maskasidan chiqarib tashlash uchun
        n, lab, st, _ = cv2.connectedComponentsWithStats(self.white, connectivity=8)
        big = np.zeros(n, dtype=bool)
        for i in range(1, n):
            if st[i, cv2.CC_STAT_HEIGHT] >= 34:
                big[i] = True
        self.white_small = self.white.copy()
        self.white_small[big[lab]] = 0
        self.white_big = (self.white & (~self.white_small.astype(bool))).astype(np.uint8)


def text_image(img: np.ndarray) -> np.ndarray:
    """Faqat matn piksellari qoldirilgan qora-oq rasm (fon/gradient olib tashlangan)."""
    mn = img.min(axis=2)
    m = (mn > 110).astype(np.uint8) * 255
    m = cv2.GaussianBlur(m, (3, 3), 0)
    return 255 - m


# ----------------------------------------------------------------------------------------------
# sahifa turi va ustunlar
# ----------------------------------------------------------------------------------------------

@dataclass
class Col:
    xr: int                           # hisoblagich so'zining o'ng chegarasi
    wp: int                           # ko'plik "eliminations" so'zi kengligi
    anchors: list[tuple[int, int, int, str]]   # (x, y, w, text)
    left_limit: int = 0
    right_limit: int = 99999

    @property
    def xl(self) -> int:
        return self.xr - self.wp


_ANCHOR = re.compile(r"limin", re.I)


def detect_kind(img: np.ndarray, m: Masks) -> str:
    """Result ekranida tepada katta PUBG MOBILE logotipi (oltin) bor; roster'da yo'q."""
    h, w = m.gold.shape
    strip = m.gold[10:int(h * 0.20), int(w * 0.35):int(w * 0.65)]
    return "result" if strip.mean() > 0.08 else "roster"


def find_columns(timg: np.ndarray) -> list[Col]:
    d = pytesseract.image_to_data(timg, lang="eng", config="--psm 11", output_type=Output.DICT)
    anchors = []
    for i, t in enumerate(d["text"]):
        if t and _ANCHOR.search(t) and d["width"][i] >= 60:
            anchors.append((d["left"][i], d["top"][i], d["width"][i], t))
    if not anchors:
        return []
    med_w = float(np.median([a[2] for a in anchors]))
    anchors = [a for a in anchors if a[2] >= 0.8 * med_w]
    groups: list[list] = []
    for a in sorted(anchors, key=lambda a: a[0] + a[2]):
        xr = a[0] + a[2]
        if groups and abs(xr - np.median([g[0] + g[2] for g in groups[-1]])) <= 8:
            groups[-1].append(a)
        else:
            groups.append([a])
    cols = []
    for g in groups:
        xr = int(round(np.median([a[0] + a[2] for a in g])))
        wp = int(max(a[2] for a in g))
        cols.append(Col(xr=xr, wp=wp, anchors=g))
    cols.sort(key=lambda c: c.xr)
    for i, c in enumerate(cols):
        c.left_limit = cols[i - 1].xr + 6 if i else 0
        c.right_limit = cols[i + 1].xl - 10 if i + 1 < len(cols) else 99999
    return cols


# ----------------------------------------------------------------------------------------------
# qatorlar va bloklar
# ----------------------------------------------------------------------------------------------

def _bands(profile: np.ndarray, thr: int, min_h: int, merge_gap: int = 2) -> list[tuple[int, int]]:
    out, s = [], None
    for y, v in enumerate(profile):
        if v > thr and s is None:
            s = y
        elif v <= thr and s is not None:
            out.append((s, y))
            s = None
    if s is not None:
        out.append((s, len(profile)))
    merged: list[list[int]] = []
    for a, b in out:
        if merged and a - merged[-1][1] <= merge_gap:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged if b - a >= min_h]


def _clusters_x(mask: np.ndarray, x0: int, gap: int = 1) -> list[tuple[int, int]]:
    p = mask.sum(axis=0) > 0
    out, st, last = [], None, 0
    for i, v in enumerate(p):
        if v:
            if st is None:
                st = i
            last = i
        elif st is not None and i - last > gap + 1:
            out.append((x0 + st, x0 + last))
            st = None
    if st is not None:
        out.append((x0 + st, x0 + last))
    return out


@dataclass
class _RowGeo:
    y0: int                     # hisoblagich qatori
    y1: int
    ny0: int                    # nik chegaralari (kengaytirilgan)
    ny1: int
    nx0: int = 0
    nx1: int = 0
    clipped: bool = False


def _column_rows(m: Masks, col: Col, kind: str) -> tuple[list[_RowGeo], int]:
    """Ustundagi qatorlar va nik chap chegarasi."""
    H, W = m.gray.shape
    cx0 = max(0, col.xl - 75)
    cx1 = min(W, col.xr + 4)
    prof = m.text[:, cx0:cx1].sum(axis=1)
    bands = _bands(prof, thr=5, min_h=9, merge_gap=3)
    if not bands:
        return [], 0
    hs = [b - a for a, b in bands]
    med_h = float(np.median(hs))
    # sarlavha ("Remaining 40 Team 11") kabi katta matnlar qator emas
    bands = [(a, b) for a, b in bands if (b - a) <= 1.8 * med_h]
    if not bands:
        return [], 0
    name_x1 = col.xl - 46
    name_x0 = max(0, col.left_limit)
    geos = []
    for a, b in bands:
        clipped = (b - a) < 0.6 * med_h or a <= 2 or b >= H - 2
        geos.append(_RowGeo(a, b, max(0, a - 9), min(H, b + 9), clipped=clipped))
    lefts = []
    for g in geos:
        sub = m.white_small[g.ny0:g.ny1, name_x0:name_x1]
        xs = np.where(sub.sum(axis=0) > 0)[0]
        g.nx0 = name_x0 + int(xs[0]) if len(xs) else -1
        g.nx1 = name_x0 + int(xs[-1]) if len(xs) else -1
        if len(xs):
            lefts.append(g.nx0)
    if not lefts:
        return geos, name_x0
    cnt = collections.Counter(int(round(x / 4)) * 4 for x in lefts)
    mode_x = cnt.most_common(1)[0][0]
    # moda chap chegaradan ancha chapdagi shovqin (dekor) ni kesamiz
    for g in geos:
        sub = m.white_small[g.ny0:g.ny1, max(name_x0, mode_x - 8):name_x1]
        xs = np.where(sub.sum(axis=0) > 0)[0]
        base = max(name_x0, mode_x - 8)
        g.nx0 = base + int(xs[0]) if len(xs) else -1
        g.nx1 = base + int(xs[-1]) if len(xs) else -1
    return geos, mode_x


def _split_blocks(m: Masks, geos: list[_RowGeo], name_left: int, kind: str) -> list[list[_RowGeo]]:
    """Qatorlarni jamoa bloklariga bo'ladi (oraliq masofa + fon/ajratgich o'zgarishi)."""
    if not geos:
        return []
    centers = [(g.y0 + g.y1) / 2 for g in geos]
    diffs = [centers[i + 1] - centers[i] for i in range(len(geos) - 1)]
    pitch = float(np.median(diffs)) if diffs else 60.0
    if diffs:
        small = [d for d in diffs if d < 1.25 * min(diffs)]
        pitch = float(np.median(small)) if small else pitch
    x0, x1 = max(0, name_left - 14), max(1, name_left - 5)
    blocks = [[geos[0]]]
    for i in range(1, len(geos)):
        prev, cur = geos[i - 1], geos[i]
        gap = diffs[i - 1]
        boundary = gap > 1.2 * pitch
        if not boundary and kind == "result":
            ya, yb = prev.y1 + 2, cur.y0 - 2
            if yb > ya:
                ref = float(np.median(m.lum[prev.y0:prev.y1, x0:x1]))
                strip = m.lum[ya:yb, x0:x1].mean(axis=1)
                if len(strip) and (np.abs(strip - ref).max() > 5.0 or strip.min() < 0.35 * max(ref, 1)):
                    boundary = True
        if boundary:
            blocks.append([cur])
        else:
            blocks[-1].append(cur)
    return blocks


# ----------------------------------------------------------------------------------------------
# raqamlar (placement / slot) va kill glifi
# ----------------------------------------------------------------------------------------------

_BANK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr_assets", "digit_bank.npz")
_bank: dict | None = None
GLYPH_SHAPE = (24, 16)   # (balandlik, kenglik)


def _norm_glyph(binary: np.ndarray) -> np.ndarray:
    ys, xs = np.where(binary > 0)
    if len(ys) == 0:
        return np.zeros(GLYPH_SHAPE, np.float32)
    c = binary[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32)
    return cv2.resize(c, (GLYPH_SHAPE[1], GLYPH_SHAPE[0]), interpolation=cv2.INTER_AREA)


def _holes(binary: np.ndarray) -> int:
    b = cv2.copyMakeBorder((binary > 0).astype(np.uint8) * 255, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    b = cv2.resize(b, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
    cnts, hier = cv2.findContours(b, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return 0
    return sum(1 for i, h in enumerate(hier[0]) if h[3] != -1 and cv2.contourArea(cnts[i]) > 12)


def _load_bank() -> dict:
    global _bank
    if _bank is None:
        _bank = {}
        try:
            z = np.load(_BANK_PATH)
            for k in z.files:
                _bank[k] = z[k]
        except Exception:  # noqa: BLE001
            log.info("digit_bank.npz topilmadi: faqat Tesseract ishlatiladi")
    return _bank


def classify_digit(binary: np.ndarray, tess_vote: str = "", font: str = "c") -> tuple[int | None, float, str]:
    """Bitta raqam glifi: (qiymat | None, ishonch 0..1, izoh).

    binary: oq glif = 1. font: 'c' = hisoblagich, 'p' = placement, 's' = roster slot raqami.
    Tesseract natijasi (bo'sh bo'lishi mumkin) shablon va shakl (teshik soni, kenglik) bilan tekshiriladi.
    """
    h, w = binary.shape
    ratio = w / max(h, 1)
    holes = _holes(binary)
    best, best_score = None, 0.0
    bank = _load_bank()
    if bank:
        g = _norm_glyph(binary)
        a = g.flatten()
        for key, tpl in bank.items():
            d, f = key.split("_")[:2]
            if f != font:
                continue
            for t in (tpl if tpl.ndim == 3 else tpl[None]):
                b = t.flatten()
                den = np.linalg.norm(a - a.mean()) * np.linalg.norm(b - b.mean())
                sc = float(np.dot(a - a.mean(), b - b.mean()) / den) if den > 1e-6 else 0.0
                if sc > best_score:
                    best, best_score = int(d), sc
    tv = int(tess_vote) if tess_vote.isdigit() else None
    if font == "c" and ratio < 0.34:       # hisoblagichda juda tor glif = "1"
        if tv in (None, 1) and holes == 0:
            return 1, 0.95, ""
        return None, 0.0, "tor glif, Tesseract boshqacha o'qidi"
    if best is not None and best_score >= 0.90 and (tv is None or tv == best):
        return best, 0.95, ""                # shablon juda mos
    if tv is not None and font != "c":
        # placement/slot: Tesseract faqat shablon tasdiqlasa qabul qilinadi (noto'g'ri raqamdan None yaxshi)
        if best == tv and best_score > 0.75:
            return tv, 0.85, ""
        return None, 0.0, "raqam shablon bilan tasdiqlanmadi"
    if tv is not None:
        if font == "c" and tv == 1:
            return None, 0.0, "1 deb o'qildi, lekin glif keng"
        if best is not None and best != tv and best_score > 0.88:
            return None, 0.0, f"Tesseract {tv}, shablon {best}"
        return tv, 0.9 if (best == tv and best_score > 0.75) else 0.75, ""
    # Tesseract hech narsa o'qimadi: "0" ni faqat shakl bilan tasdiqlaymiz (teshik=1 va shablon mos)
    if best == 0 and best_score > 0.80 and holes == 1:
        return 0, 0.9, ""
    if best is not None and best_score > 0.88:
        return best, 0.8, ""
    return None, 0.0, "raqam aniqlanmadi"


_digit_cache: dict[bytes, str] = {}


def _tess_digit(binary: np.ndarray) -> str:
    """Bitta glifni Tesseract bilan o'qish (natija glif shakli bo'yicha keshlanadi)."""
    key = _norm_glyph(binary).astype(np.float16).tobytes() + bytes([min(binary.shape[0], 255)])
    with _cache_lock:
        if key in _digit_cache:
            return _digit_cache[key]
    val = _tess_digit_raw(binary)
    with _cache_lock:
        _digit_cache[key] = val
    return val


def read_glyph(binary: np.ndarray, font: str) -> tuple[int | None, float, str]:
    """Avval shablon banki (tez); ishonch past bo'lsa Tesseract ovozi bilan tekshiriladi."""
    v, c, why = classify_digit(binary, "", font)
    if v is not None and c >= 0.9 and _bank_hit(binary, font) >= 0.92:
        return v, c, why
    return classify_digit(binary, _tess_digit(binary), font)


def _bank_hit(binary: np.ndarray, font: str) -> float:
    bank = _load_bank()
    if not bank:
        return 0.0
    a = _norm_glyph(binary).flatten()
    best = 0.0
    for key, tpl in bank.items():
        if key.split("_")[1] != font:
            continue
        for t in (tpl if tpl.ndim == 3 else tpl[None]):
            b = t.flatten()
            den = np.linalg.norm(a - a.mean()) * np.linalg.norm(b - b.mean())
            if den > 1e-6:
                best = max(best, float(np.dot(a - a.mean(), b - b.mean()) / den))
    return best


def _tess_digit_raw(binary: np.ndarray) -> str:
    """Bitta glifni bir nechta kattalashtirish bilan o'qib ovoz berish."""
    votes = collections.Counter()
    pad = 6
    for sc in (4, 6):
        g = cv2.copyMakeBorder((binary > 0).astype(np.uint8) * 255, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
        g = cv2.resize(g, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
        g = cv2.GaussianBlur(g, (5, 5), 0)
        g = cv2.copyMakeBorder(255 - g, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
        for psm in (10, 13):
            t = pytesseract.image_to_string(
                g, lang="eng", config=f"--psm {psm} -c tessedit_char_whitelist=0123456789").strip()
            if t.isdigit() and len(t) == 1:
                votes[t] += 1
    if not votes:
        return ""
    top, n = votes.most_common(1)[0]
    return top if n >= 2 or len(votes) == 1 else ""


def _glyph_masks(mask: np.ndarray, x0: int, x1: int, y0: int, y1: int, min_h: int, gap: int):
    """[x0:x1]x[y0:y1] ichidagi glif komponentlari (chapdan o'ngga): [(binary, (x,y,w,h))]."""
    sub = mask[y0:y1, x0:x1]
    n, lab, st, _ = cv2.connectedComponentsWithStats(sub, connectivity=8)
    comps = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if h >= min_h and a >= 12:
            comps.append((x, y, w, h, i))
    comps.sort()
    return sub, lab, comps


def read_kills(m: Masks, col: Col, g: _RowGeo, plural_w: int) -> tuple[int | None, bool, str, list]:
    """Qator oxiridagi 'N eliminations' dan N ni o'qiydi. (kills, ishonchli, izoh)."""
    cx0, cx1 = max(0, col.xl - 75), col.xr + 3
    y0, y1 = max(0, g.y0 - 3), g.y1 + 3
    cl = _clusters_x(m.text[y0:y1, cx0:cx1], cx0, gap=1)
    if len(cl) < 3:
        return None, False, "hisoblagich o'qilmadi", []
    gaps = [(cl[i + 1][0] - cl[i][1] - 1, i) for i in range(len(cl) - 1)]
    gmax, gi = max(gaps)
    if gmax < 5:
        return None, False, "raqam va so'z ajralmadi", []
    digs, word = cl[:gi + 1], cl[gi + 1:]
    word_w = word[-1][1] - word[0][0] + 1
    singular = word_w <= 0.93 * plural_w
    # glif(lar)ni o'qish
    vals, conf_all, note, glyphs = [], True, "", []
    for (xa, xb) in digs:
        sub = m.text[y0:y1, xa:xb + 1]
        ys = np.where(sub.sum(axis=1) > 0)[0]
        if len(ys) == 0:
            return None, False, "raqam glifi yo'q", glyphs
        glyph = sub[ys[0]:ys[-1] + 1, :]
        glyphs.append(glyph.copy())
        v, c, why = read_glyph(glyph, "c")
        if v is None:
            return None, False, why, glyphs
        vals.append(v)
        conf_all = conf_all and c >= 0.75
    n = int("".join(map(str, vals)))
    if singular and n != 1:
        return None, False, f"'elimination' (1) lekin raqam {n}", glyphs
    if (not singular) and n == 1:
        return None, False, "'eliminations' (ko'plik) lekin raqam 1", glyphs
    return n, conf_all, note, glyphs


# ----------------------------------------------------------------------------------------------
# nik o'qish
# ----------------------------------------------------------------------------------------------

def _langs_available() -> set[str]:
    global _AVAILABLE_LANGS
    if _AVAILABLE_LANGS is None:
        try:
            _AVAILABLE_LANGS = set(pytesseract.get_languages(config=""))
        except Exception:  # noqa: BLE001
            _AVAILABLE_LANGS = {"eng"}
    return _AVAILABLE_LANGS


def _usable(lang: str) -> bool:
    av = _langs_available()
    return all(p in av for p in lang.split("+"))


def _name_image(img: np.ndarray, m: Masks, g: _RowGeo) -> np.ndarray | None:
    if g.nx0 < 0:
        return None
    x0, x1 = max(0, g.nx0 - 4), g.nx1 + 5
    sub = img[g.ny0:g.ny1, x0:x1]
    if sub.size == 0:
        return None
    mn = sub.min(axis=2).astype(np.float32)
    t = np.clip((mn - 90) * (255.0 / 150.0), 0, 255).astype(np.uint8)      # oq matn yorqin
    t = cv2.resize(t, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    t = 255 - t
    return cv2.copyMakeBorder(t, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=255)


def _tess_line(timg: np.ndarray, lang: str) -> tuple[str, float]:
    d = pytesseract.image_to_data(timg, lang=lang, config="--psm 7 --oem 1", output_type=Output.DICT)
    words, confs, weights = [], [], []
    for t, c in zip(d["text"], d["conf"]):
        t = (t or "").strip()
        if not t:
            continue
        words.append(t)
        try:
            cf = float(c)
        except (TypeError, ValueError):
            cf = 0.0
        confs.append(max(cf, 0.0) * len(t))
        weights.append(len(t))
    if not words:
        return "", 0.0
    return " ".join(words), sum(confs) / max(sum(weights), 1)


def _cjk(s: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in s)


def _cyr(s: str) -> bool:
    return any("\u0400" <= ch <= "\u04ff" for ch in s)


def read_name(timg: np.ndarray) -> tuple[str, float, str]:
    """(matn, ishonch 0..100, crop_hash). Natija nik bo'yicha keshlanadi."""
    h = hashlib.sha1(timg.tobytes()).hexdigest()
    with _cache_lock:
        hit = _name_cache.get(h)
    if hit:
        return hit[0], hit[1], h
    best, best_c = _tess_line(timg, "eng")
    if best_c < 50:                      # juda past ishonch: boshqa yozuvlar (ruscha/xitoycha/fransuzcha) sinaladi
        for lang in NAME_LANGS[1:]:
            if not _usable(lang):
                continue
            t, c = _tess_line(timg, lang)
            script_win = (_cjk(t) and not _cjk(best)) or (_cyr(t) and not _cyr(best))
            if t and (c >= best_c + 15 or (script_win and c >= 65)):
                best, best_c = t, c
    best = re.sub(r"\s+", " ", best).strip()
    with _cache_lock:
        if len(_name_cache) > _NAME_CACHE_MAX:
            _name_cache.clear()
        _name_cache[h] = (best, best_c)
    return best, best_c, h


def _stack(timgs: list[np.ndarray]):
    """Bir nechta qator rasmini bitta uzun rasmga yig'adi. Qaytaradi (rasm, [(y0, y1)])."""
    W = max(t.shape[1] for t in timgs)
    gap = 60
    spans, parts, y = [], [], 0
    for t in timgs:
        pad = np.full((t.shape[0], W - t.shape[1]), 255, np.uint8)
        parts.append(np.hstack([t, pad]))
        spans.append((y, y + t.shape[0]))
        parts.append(np.full((gap, W), 255, np.uint8))
        y += t.shape[0] + gap
    return np.vstack(parts), spans


def _tess_batch(timgs: list[np.ndarray], lang: str) -> list[tuple[str, float]]:
    """Hamma qator rasmlari uchun BITTA Tesseract chaqiruvi (jarayon ochish xarajati bir marta)."""
    big, spans = _stack(timgs)
    d = pytesseract.image_to_data(big, lang=lang, config="--psm 6 --oem 1", output_type=Output.DICT)
    rows = [[] for _ in timgs]
    for i, t in enumerate(d["text"]):
        t = (t or "").strip()
        if not t:
            continue
        cy = d["top"][i] + d["height"][i] / 2
        for k, (a, b) in enumerate(spans):
            if a - 20 <= cy < b + 30:
                try:
                    cf = float(d["conf"][i])
                except (TypeError, ValueError):
                    cf = 0.0
                rows[k].append((d["left"][i], t, max(cf, 0.0)))
                break
    out = []
    for ws in rows:
        if not ws:
            out.append(("", 0.0))
            continue
        ws.sort()
        wt = sum(len(t) for _, t, _ in ws)
        out.append((" ".join(t for _, t, _ in ws), sum(c * len(t) for _, t, c in ws) / max(wt, 1)))
    return out


def read_names(timgs: list[np.ndarray]) -> list[tuple[str, float, str]]:
    """read_name ning ommaviy varianti: keshdan olinadi, qolganlari bitta chaqiruvda o'qiladi,
    ishonchi past qatorlar boshqa tillarda (har til uchun yana bitta chaqiruv) qayta o'qiladi."""
    hs = [hashlib.sha1(t.tobytes()).hexdigest() for t in timgs]
    res: list = [None] * len(timgs)
    todo = []
    with _cache_lock:
        for i, h in enumerate(hs):
            hit = _name_cache.get(h)
            if hit:
                res[i] = (hit[0], hit[1], h)
            else:
                todo.append(i)
    if todo:
        got = _tess_batch([timgs[i] for i in todo], "eng")
        best = {i: list(g) for i, g in zip(todo, got)}
        weak = [i for i in todo if best[i][1] < WEAK_CONF]
        for lang in NAME_LANGS[1:]:
            if not weak or not _usable(lang):
                continue
            alt = _tess_batch([timgs[i] for i in weak], lang)
            for i, (t, c) in zip(weak, alt):
                b, bc = best[i]
                script_win = (_cjk(t) and not _cjk(b)) or (_cyr(t) and not _cyr(b))
                if script_win:
                    ok = c >= 80 and len(t) >= 3
                else:
                    ok = c >= bc + 15
                if t and ok:
                    best[i] = [t, c]
            weak = [i for i in weak if best[i][1] < WEAK_CONF]
        for i in todo:            # juda qisqa/bo'sh natija: bitta qatorli rejim (psm 7) aniqroq
            if len(re.sub(r"\W", "", best[i][0])) <= 2:
                t1, c1 = _tess_line(timgs[i], "eng")
                if len(re.sub(r"\W", "", t1)) > len(re.sub(r"\W", "", best[i][0])) or c1 > best[i][1] + 10:
                    best[i] = [t1, c1]
        with _cache_lock:
            if len(_name_cache) > _NAME_CACHE_MAX:
                _name_cache.clear()
            for i in todo:
                t, c = best[i]
                t = re.sub(r"\s+", " ", t).strip()
                _name_cache[hs[i]] = (t, c)
                res[i] = (t, c, hs[i])
    return res


# ----------------------------------------------------------------------------------------------
# raqamni (slot / placement) o'qish
# ----------------------------------------------------------------------------------------------

def block_extent(m: Masks, name_left: int, y0: int, y1: int) -> int:
    """Blokning pastki chegarasi: nik chap tomonidagi fon rangi o'zgarmaguncha (ajratgich) pastga yuradi.
    Bitta o'yinchili blok ham to'liq balandlikda chiziladi, raqami esa blok markazida turadi."""
    H = m.lum.shape[0]
    x0, x1 = max(0, name_left - 14), max(1, name_left - 5)
    ref = float(np.median(m.lum[y0:y1, x0:x1]))
    tol = max(3.0, 0.12 * ref)
    y = y1
    while y < H - 1 and abs(float(m.lum[y + 1, x0:x1].mean()) - ref) <= tol and y - y1 < 400:
        y += 1
    return y


def read_block_number(m: Masks, kind: str, col: Col, name_left: int, y0: int, y1: int
                      ) -> tuple[int | None, bool, bool, list]:
    """(raqam, ishonchli, crown). Raqam ko'rinmasa None."""
    zone_w = 215 if kind == "result" else 95
    x0 = max(col.left_limit, name_left - zone_w)
    x1 = max(x0 + 1, name_left - 6)
    if kind == "result":
        y1 = block_extent(m, name_left, y0, y1)
    ya, yb = max(0, y0 - 6), min(m.white.shape[0], y1 + 6)
    if kind == "result":
        gf = float(m.gold[ya:yb, x0:x1].mean())
        if 0.012 < gf < 0.20:            # qora fonda oltin crown/qanot belgisi = Top 1
            return 1, True, True, []
    if kind == "result":
        mask = m.white_big
    else:   # roster raqamlari rangli va xira: past chegara + yopish
        mask = (m.bright_lo & (1 - m.white_small)).astype(np.uint8)
        pass
    sub, lab, comps = _glyph_masks(mask, x0, x1, ya, yb, min_h=30, gap=12)
    comps = [c for c in comps if c[2] <= 60 and 30 <= c[3] <= 90]
    if not comps:
        return None, False, False, []
    digits, ok, glyphs = [], True, []
    comps.sort(key=lambda c: c[0])
    # bir-biriga yaqin glifni bitta raqamga guruhlash (masalan "1 0")
    group = [comps[0]]
    for c in comps[1:]:
        if c[0] - (group[-1][0] + group[-1][2]) <= 40:
            group.append(c)
    for (x, y, w, h, i) in group:
        glyphs.append((lab[y:y + h, x:x + w] == i).astype(np.uint8))
    font = "p" if kind == "result" else "s"
    for glyph in glyphs:
        v, c, _ = read_glyph(glyph, font)
        if v is None:
            return None, False, False, glyphs
        digits.append(v)
        ok = ok and c >= 0.75
    return int("".join(map(str, digits))), ok, False, glyphs


# ----------------------------------------------------------------------------------------------
# asosiy funksiya
# ----------------------------------------------------------------------------------------------

def read_screenshot(data: bytes) -> Page:
    t0 = time.time()
    sha = sha256(data)
    img = load_image(data)
    m = Masks(img)
    kind = detect_kind(img, m)
    page = Page(sha=sha, kind=kind, height=img.shape[0], width=img.shape[1])
    cols = find_columns(text_image(img))
    if not cols:          # zaxira variant: xira/qorong'i rasm uchun kontrastni oshirib qayta urinish
        alt = enhance_contrast(img)
        alt_m = Masks(alt)
        alt_cols = find_columns(text_image(alt))
        if alt_cols:
            img, m, cols = alt, alt_m, alt_cols
            kind = page.kind = detect_kind(img, m)
            page.warnings.append("Rasm xira: kontrast oshirib o'qildi, natijani tekshiring.")
    if not cols:
        page.kind = "unknown"
        page.warnings.append("Bu screenshotda jamoa ro'yxati yoki natija topilmadi.")
        page.seconds = time.time() - t0
        return page
    jobs = []
    for ci, col in enumerate(cols):
        geos, name_left = _column_rows(m, col, kind)
        if not geos:
            continue
        for bi, grp in enumerate(_split_blocks(m, geos, name_left, kind)):
            jobs.append((ci, col, name_left, grp))
    # nik rasmlarini tayyorlab, parallel o'qiymiz
    keys, timgs = [], []
    for ji, (ci, col, name_left, grp) in enumerate(jobs):
        for ri, g in enumerate(grp):
            timg = _name_image(img, m, g)
            if timg is not None:
                keys.append((ji, ri))
                timgs.append(timg)
    name_res = {}
    for i in range(0, len(timgs), 24):          # har 24 qator = 1 Tesseract chaqiruvi
        for k, r in zip(keys[i:i + 24], read_names(timgs[i:i + 24])):
            name_res[k] = r
    plural_w = {ci: col.wp for ci, col in enumerate(cols)}
    for ji, (ci, col, name_left, grp) in enumerate(jobs):
        rows = []
        for ri, g in enumerate(grp):
            row = Row(y=(g.y0 + g.y1) // 2, clipped=g.clipped)
            nr = name_res.get((ji, ri))
            if nr is not None:
                row.name, row.name_conf, row.crop_hash = nr
            if kind == "result":
                k, ok, note, gl = read_kills(m, col, g, plural_w[ci])
                row.kills, row.kills_ok, row.kill_note, row.kill_glyphs = k, ok, note, gl
                if g.clipped:
                    row.kills_ok = False
                    row.kill_note = "qator ekran chetida kesilgan"
            rows.append(row)
        y0 = min(g.y0 for g in grp)
        y1 = max(g.y1 for g in grp)
        num, num_ok, crown, ngl = read_block_number(m, kind, col, name_left, y0, y1)
        partial = num is None and not crown
        page.blocks.append(Block(kind=kind, number=num, number_ok=num_ok, crown=crown, rows=rows,
                                 col=ci, y0=y0, y1=y1, partial=partial, num_glyphs=ngl))
    if not page.blocks:
        page.warnings.append("Qatorlar aniqlanmadi.")
    page.seconds = time.time() - t0
    return page


def read_many(datas: list[bytes]) -> list[Page | OcrError]:
    """Bir nechta rasm (har biri alohida). Bir xil rasm qayta o'qilmaydi."""
    seen: dict[str, Page | OcrError] = {}
    out = []
    for d in datas:
        key = sha256(d)
        if key not in seen:
            try:
                seen[key] = read_screenshot(d)
            except OcrError as err:
                seen[key] = err
        out.append(seen[key])
    return out
