"""Slot ro'yxati matnidan faqat jamoa nomlarini ajratib oladi."""
import re
import unicodedata

# Har xil format: "3 - Team", "10. Team", "5) Team", "[3] Team", "[3]Team", "3️⃣ Team".
# Raqam va nom orasida faqat bo'sh joy bo'lsa, qator slot deb olinmaydi: "1 2 - slot".
# Raqamdan oldingi emoji/qavs/belgilar e'tiborga olinmaydi. Sarlavha qatorlari (raqam bilan
# boshlanmaydigan) slot hisoblanmaydi.
_SLOT_LINE = re.compile(
    r"""^[^\w\n]*                          # boshidagi emoji / belgilar / "["
        (\d{1,3})                          # slot raqami
        (?:[\uFE0F\u20E3]*\s*[\]\)\}\-–—.:|•·▪●]+   # ajratuvchi: ] ) - . : | yoki 3️⃣
          |[\uFE0F\u20E3]+                 # faqat 3️⃣
        )
        \s*(.*)$""",
    re.VERBOSE,
)

# @username, t.me havolalari jamoa nomi emas
_TAGS = re.compile(r"(?:https?://)?t\.me/\S+|@\w+", re.IGNORECASE)

_TIME_LINE = re.compile(r"^[^\w\n]*\d{1,2}:\d{2}")

# Faqat raqamdan iborat jamoa nomi ("12- 701") ruxsat; sana ("26.12", "26/12/2026") esa emas.
_DIGITS_NAME = re.compile(r"\d{1,6}")
_DATE_LIKE = re.compile(r"^\d{1,2}\s*[./]\s*\d{1,2}(?:\s*[./]\s*\d{2,4})?$")

# "🚫1 - вход🩵" kabi band / bo'sh qatorlar jamoa emas
_RESERVED = re.compile(
    r"^[^\w]*(вход|вxод|vhod|vxod|kirish|input|empty|free|vacant|bo'?sh)[^\w]*$", re.IGNORECASE
)


_DROP_CATS = {"So", "Sk", "Cf", "Cs", "Co", "Cn", "Me"}  # emoji, belgilar, ko'rinmas kodlar
_DROP_CHARS = "\uFE0F\u200D\u20E3"
_EDGE = " -–—|:•·~*_"


def strip_tag(raw: str) -> str:
    """Jamoa nomidan teg qismini olib tashlaydi: "pro esports / pr" -> "pro esports".

    "|" yoki "/" dan keyingi hamma narsa teg (qisqa nom) hisoblanadi, @username va havolalar ham.
    """
    name = _TAGS.sub(" ", raw or "")
    name = re.split(r"[|/\\]", name, maxsplit=1)[0]
    return name


def clean_name(name: str) -> str:
    """Jamoa nomidan emoji va bezak belgilarni olib tashlaydi."""
    out = "".join(
        ch for ch in name
        if ch not in _DROP_CHARS and unicodedata.category(ch) not in _DROP_CATS
    )
    return re.sub(r"\s+", " ", out).strip(_EDGE + " ")


def _iter_slots(text: str):
    """(slot raqami, jamoa nomi) juftliklarini tartib bilan beradi."""
    for line in (text or "").splitlines():
        line = line.strip()
        if _TIME_LINE.match(line):  # "20:00 ..." vaqt qatori slot emas
            continue
        m = _SLOT_LINE.match(line)
        if not m:
            continue
        name = m.group(2).strip()
        name = strip_tag(name)               # "CITY K | ck @uzs", "pro esports / pr" -> nom
        has_letter = bool(re.search(r"[^\W\d_]", name))
        if not name.strip():
            continue
        if not has_letter and (_DATE_LIKE.match(line) or not _DIGITS_NAME.fullmatch(clean_name(name))):
            continue                         # harfsiz nom faqat toza raqam bo'lsa ("701")
        if _RESERVED.match(name):
            continue
        name = clean_name(name)
        if not name or _RESERVED.match(name):
            continue
        slot_number = int(m.group(1))
        if slot_number < 3:
            continue  # 1- va 2-slotlar ajratilmaydi
        yield slot_number, name


def parse_slots(text: str) -> list[str]:
    """Slot matnidan jamoa nomlarini tartib bilan qaytaradi.

    - raqamdan keyingi matn olinadi (har qanday format), "|" dan keyingi qism, @teglar, emoji
      va bezak belgilar olib tashlanadi;
    - bo'sh slotlar ("19 - ") va "вход" slotlari tashlab yuboriladi;
    - sarlavha qatorlari (ETAP, TIME, MAPS, PRIZE POOL va h.k.) e'tiborga olinmaydi.
    """
    return [name for _, name in _iter_slots(text)]


def clean_team_name(raw: str, limit: int = 40) -> str:
    """Bitta jamoa nomini tozalaydi: "|" dan keyingi qism, @teglar, emoji va bezaklar olib tashlanadi."""
    name = clean_name(strip_tag(raw))
    if not name or not re.search(r"\w", name) or _RESERVED.match(name):
        return ""
    return name[:limit].strip()


def parse_team_list(text: str, start: int = 3):
    """Jamoa ro'yxatini [(slot, nom)] ga aylantiradi.

    Qatorlarda raqam bo'lsa, o'sha slotlar olinadi. Raqam bo'lmasa, har bir qator bitta jamoa
    deb olinadi va `start` slotdan tartib bilan raqamlanadi.
    Qaytaradi: (juftliklar, raqamli_mi)
    """
    pairs = list(_iter_slots(text))
    if pairs:
        return pairs, True
    names = []
    for line in (text or "").splitlines():
        name = clean_team_name(line)
        if name:
            names.append(name)
    return [(start + i, n) for i, n in enumerate(names)], False


def slot_report(text: str) -> tuple[list[str], int, int]:
    """(jamoa nomlari, raqamlangan slotlar jami, bo'sh slotlar) hisobotini qaytaradi."""
    names = parse_slots(text)
    total = 0
    named = 0
    for line in (text or "").splitlines():
        line = line.strip()
        if _TIME_LINE.match(line):
            continue
        m = _SLOT_LINE.match(line)
        if not m or int(m.group(1)) < 3:
            continue
        raw_name = strip_tag(m.group(2).strip())
        cleaned = clean_name(raw_name)
        if _RESERVED.match(cleaned):
            continue
        total += 1
        if cleaned:
            named += 1
    return names, total, max(0, total - named)
