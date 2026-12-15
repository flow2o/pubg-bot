"""Slot ro'yxati matnidan faqat jamoa nomlarini ajratib oladi."""
import re
import unicodedata

# "⭐️3 - Magnus Esports", "10. INFERA", "5) VOID", "3️⃣ Team" ko'rinishidagi qatorlar.
# Raqamdan oldingi emoji/belgilar e'tiborga olinmaydi, raqamdan keyingi nom o'zgarishsiz qoladi.
_SLOT_LINE = re.compile(
    r"""^[^\w\n]*             # boshidagi emoji / belgilar
        (\d{1,2})             # slot raqami
        (?:[️⃣]*\s*[-–—.:)|]+|[️]?⃣)   # ajratuvchi: - . : ) yoki 3️⃣
        \s*(.*)$""",
    re.VERBOSE,
)

_TIME_LINE = re.compile(r"^[^\w\n]*\d{1,2}:\d{2}")

# "🚫1 - вход🩵" kabi band / bo'sh qatorlar jamoa emas
_RESERVED = re.compile(r"^[^\w]*(вход|вxод|vhod|vxod|kirish)[^\w]*$", re.IGNORECASE)


_DROP_CATS = {"So", "Sk", "Cf", "Cs", "Co", "Cn", "Me"}  # emoji, belgilar, ko'rinmas kodlar
_DROP_CHARS = "\uFE0F\u200D\u20E3"
_EDGE = " -–—|:•·~*_"


def clean_name(name: str) -> str:
    """Jamoa nomidan emoji va bezak belgilarni olib tashlaydi."""
    out = "".join(
        ch for ch in name
        if ch not in _DROP_CHARS and unicodedata.category(ch) not in _DROP_CATS
    )
    return re.sub(r"\s+", " ", out).strip(_EDGE + " ")


def parse_slots(text: str) -> list[str]:
    """Slot matnidan jamoa nomlarini tartib bilan qaytaradi.

    - raqam va chiziqchadan keyingi matn olinadi, emoji va bezak belgilar olib tashlanadi;
    - bo'sh slotlar ("19 - ") va "вход" slotlari tashlab yuboriladi;
    - sarlavha qatorlari (ETAP, TIME, MAPS, PRIZE POOL va h.k.) e'tiborga olinmaydi.
    """
    names: list[str] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if _TIME_LINE.match(line):  # "20:00 ..." vaqt qatori slot emas
            continue
        m = _SLOT_LINE.match(line)
        if not m:
            continue
        name = m.group(2).strip()
        if not name or not re.search(r"\w", name):
            continue
        if _RESERVED.match(name):
            continue
        name = clean_name(name)
        if not name or _RESERVED.match(name):
            continue
        names.append(name)
    return names
