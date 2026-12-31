"""Skrinshotdan lobby ID ni o'qish (Tesseract).

Aniqlik uchun nima qilinadi:
- rasm kattalashtiriladi (Telegram rasmni siqib kichraytiradi, raqamlar mayda bo'lib qoladi);
- bir nechta variant tayyorlanadi: oddiy, teskari (och yozuv / to'q fon), qora-oq (Otsu);
- har variant bir necha rejimda (psm) o'qiladi, natijalar ovoz berish yo'li bilan solishtiriladi;
- "ID" / "Room" so'zi yonidagi 7 xonali raqam ustun qo'yiladi;
- O/I/l/S/B kabi raqamga o'xshash harflar tuzatiladi.
Natija: eng ehtimolli ID va (xato bo'lsa tanlash uchun) boshqa nomzodlar.
"""
import hashlib
import io
import logging
import re
from dataclasses import dataclass, field

ID_LENS = (6, 7, 8)
PREFERRED_LEN = 7
MAX_ALTERNATIVES = 3
LOW_CONFIDENCE = 0.6

_DIGITS = re.compile(r"(?<!\d)\d{6,8}(?!\d)")
_LOOKALIKE_TOKEN = re.compile(r"[0-9OoDQIil|!ZzSsGbTBgq]{6,8}")
_LOOKALIKE = str.maketrans({
    "O": "0", "o": "0", "D": "0", "Q": "0",
    "I": "1", "i": "1", "l": "1", "|": "1", "!": "1",
    "Z": "2", "z": "2", "S": "5", "s": "5",
    "G": "6", "b": "6", "T": "7", "B": "8", "g": "9", "q": "9",
})
_KEYWORD = re.compile(r"(?<![a-z])(id|room|lobby)(?![a-z])|xona|комнат")


@dataclass
class OcrResult:
    ok: bool = False                      # Tesseract ishladimi
    candidates: list[str] = field(default_factory=list)  # eng yaxshisidan boshlab

    confidence: float = 0.0               # 0..1: variantlar kelishuvi (haqiqat kafolati emas)
    sha: str = ""                         # screenshot sha256

    @property
    def best(self) -> str | None:
        return self.candidates[0] if self.candidates else None

    @property
    def uncertain(self) -> bool:
        return not self.best or len(self.best) != PREFERRED_LEN or self.confidence < LOW_CONFIDENCE


def _otsu_threshold(gray) -> int:
    """Otsu usuli bilan qora-oq chegarasi (numpy kerak emas, faqat Pillow)."""
    hist = gray.histogram()[:256]
    total = sum(hist)
    sum_all = sum(i * c for i, c in enumerate(hist))
    w_b = sum_b = 0
    best, thr = -1.0, 127
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best:
            best, thr = between, t
    return thr


def _variants(data: bytes):
    """Tesseract uchun rasm variantlarini ketma-ket beradi (kerak bo'lganda yaratadi)."""
    from PIL import Image, ImageOps

    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img).convert("RGB")
    w, h = img.size
    longest = max(w, h)
    scale = 1.0
    if longest < 2400:
        scale = min(3.0, 2400 / longest)
    elif longest > 3200:
        scale = 3200 / longest
    if abs(scale - 1.0) > 0.05:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)

    gray = ImageOps.autocontrast(img.convert("L"), cutoff=1)
    yield "gray", gray
    yield "invert", ImageOps.invert(gray)
    thr = _otsu_threshold(gray)
    binary = gray.point(lambda p, t=thr: 255 if p > t else 0)
    yield "binary", binary
    yield "binary_invert", ImageOps.invert(binary)


def _word_candidates(text: str) -> list[str]:
    out = _DIGITS.findall(text)
    if not out:
        # "I234567", "l234S67" kabi raqamga o'xshash harflar aralashgan so'zlar
        if _LOOKALIKE_TOKEN.fullmatch(text) and sum(c.isdigit() for c in text) >= 4:
            fixed = text.translate(_LOOKALIKE)
            if fixed.isdigit():
                out = _DIGITS.findall(fixed)
    return out


def _scan(data_dict) -> dict[str, float]:
    """Bitta Tesseract natijasidan {nomzod: ball} (har nomzod bir marta hisoblanadi)."""
    lines: dict[tuple, list[tuple[str, float]]] = {}
    for i, raw in enumerate(data_dict["text"]):
        text = (raw or "").strip()
        if not text:
            continue
        try:
            conf = float(data_dict["conf"][i])
        except (TypeError, ValueError):
            conf = 50.0
        if conf < 0:
            conf = 50.0
        key = (data_dict["block_num"][i], data_dict["par_num"][i], data_dict["line_num"][i])
        lines.setdefault(key, []).append((text, conf))

    found: dict[str, float] = {}
    prev_kw = False
    for key in sorted(lines):
        words = lines[key]
        line_text = " ".join(t for t, _ in words).lower()
        kw_here = bool(_KEYWORD.search(line_text))
        for text, conf in words:
            for cand in _word_candidates(text):
                w = 1.0
                if len(cand) == PREFERRED_LEN:
                    w += 1.0
                if kw_here:
                    w += 1.5
                elif prev_kw:
                    w += 0.8
                score = w * (0.4 + 0.6 * conf / 100.0)
                if score > found.get(cand, 0.0):
                    found[cand] = score
        prev_kw = kw_here
    return found


def _ranked(votes: dict[str, int], scores: dict[str, float]) -> list[str]:
    return sorted(scores, key=lambda c: (scores[c] + votes[c] * 0.5), reverse=True)


def _confidence(votes: dict[str, int], scores: dict[str, float]) -> float:
    order = _ranked(votes, scores)
    if not order:
        return 0.0
    top = order[0]
    second = scores[order[1]] if len(order) > 1 else 0.0
    return round(scores[top] / (scores[top] + second) * min(1.0, votes[top] / 4), 2)


def _result(worked: bool, votes, scores, data: bytes) -> OcrResult:
    return OcrResult(ok=worked, candidates=_ranked(votes, scores)[: 1 + MAX_ALTERNATIVES],
                     confidence=_confidence(votes, scores), sha=hashlib.sha256(data).hexdigest())


def read_id(data: bytes) -> OcrResult:
    """Rasm baytlaridan lobby ID nomzodlarini topadi (sinxron, thread'da chaqiring)."""
    try:
        import pytesseract
        from pytesseract import Output
    except ImportError:
        return OcrResult(ok=False)

    scores: dict[str, float] = {}
    votes: dict[str, int] = {}
    worked = False
    variants: list = []
    try:
        for name, img in _variants(data):
            variants.append((name, img))
            for psm in (6, 11, 12):
                try:
                    d = pytesseract.image_to_data(
                        img, config=f"--oem 1 --psm {psm}", output_type=Output.DICT, timeout=25
                    )
                except pytesseract.TesseractNotFoundError:
                    return OcrResult(ok=False)
                except RuntimeError:  # timeout
                    continue
                worked = True
                for cand, sc in _scan(d).items():
                    scores[cand] = scores.get(cand, 0.0) + sc
                    votes[cand] = votes.get(cand, 0) + 1
            # yetarli ishonch hosil bo'lsa, qolgan variantlarni o'tkazib yuboramiz
            if scores:
                order = _ranked(votes, scores)
                top = order[0]
                runner = scores[order[1]] if len(order) > 1 else 0.0
                if len(top) == PREFERRED_LEN and votes[top] >= 4 and scores[top] > 2 * runner:
                    break

        # ID topilmadi yoki 7 xonali emas: rasmni gorizontal bo'laklarga bo'lib, har birini alohida o'qiymiz
        # (katta skrinshotda ID mayda bo'lsa, bo'lak ichida u nisbatan kattaroq va aniqroq bo'ladi)
        order = _ranked(votes, scores)
        if worked and variants and (not order or len(order[0]) != PREFERRED_LEN):
            gray = variants[0][1]
            w, h = gray.size
            band = max(h // 3, 500)
            step = max(band // 2, 250)
            y, n = 0, 0
            while y < h and n < 8:
                tile = gray.crop((0, y, w, min(y + band, h)))
                for psm in (6, 11):
                    try:
                        d = pytesseract.image_to_data(
                            tile, config=f"--oem 1 --psm {psm}", output_type=Output.DICT, timeout=20
                        )
                    except RuntimeError:
                        continue
                    for cand, sc in _scan(d).items():
                        scores[cand] = scores.get(cand, 0.0) + sc * 0.7
                        votes[cand] = votes.get(cand, 0) + 1
                if y + band >= h:
                    break
                y += step
                n += 1

        if not scores and worked:
            # zaxira: autocontrast'siz kulrang. Yozuv rasmning 1% idan kam bo'lsa, cutoff=1 uni "yuvib" yuboradi.
            from PIL import Image, ImageOps
            raw = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("L")
            k = min(3.0, max(1.0, 2400 / max(raw.size)))
            raw = raw.resize((int(raw.width * k), int(raw.height * k)), Image.LANCZOS)
            for img in (raw, ImageOps.invert(raw)):
                for psm in (6, 11):
                    try:
                        d = pytesseract.image_to_data(
                            img, config=f"--oem 1 --psm {psm}", output_type=Output.DICT, timeout=20
                        )
                    except RuntimeError:
                        continue
                    for cand, sc in _scan(d).items():
                        scores[cand] = scores.get(cand, 0.0) + sc
                        votes[cand] = votes.get(cand, 0) + 1

        if not scores and worked:
            # zaxira: faqat raqamlar rejimi
            for name, img in variants[:2]:
                try:
                    text = pytesseract.image_to_string(
                        img, config="--oem 1 --psm 11 -c tessedit_char_whitelist=0123456789", timeout=25
                    )
                except Exception:
                    continue
                for cand in _DIGITS.findall(text):
                    scores[cand] = scores.get(cand, 0.0) + 0.5
                    votes[cand] = votes.get(cand, 0) + 1
    except Exception:
        logging.exception("OCR xatosi")
        return _result(worked, votes, scores, data)

    return _result(worked, votes, scores, data)
