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
_DROP_CHARS = "\uFE0F\u200D\u20E3꧁꧂『』「」【】《》"
# Eng kichik slot raqami. V11 da 3 edi (1-2-slot jimgina tashlanardi). Eski xatti-harakat kerak bo'lsa 3 qiling.
MIN_SLOT = 1
_KEYCAPS = re.compile(r"(?:\d\uFE0F?\u20E3)+")
_SLOT_WORD = re.compile(r"^([^\w\n]*)(?:slot|слот)\s*(?=\d)", re.IGNORECASE)
# "24/7" kabi ikki raqam orasidagi "/" teg ajratgichi emas
_SPLIT = re.compile(r"[|\\]|(?<!\d)/|/(?!\d)")
# nom chetidagi bezak ierogliflari (faqat lotin/kirill harfli nom atrofida olib tashlanadi)
_EDGE_DECOR = "亗乂彡"
_HOMOGLYPHS = str.maketrans("аеорсухктмвнё", "aeopcyxktmbhe")
_EDGE = " -–—|:•·~*_"


def strip_tag(raw: str) -> str:
    """Jamoa nomidan teg qismini olib tashlaydi: "pro esports / pr" -> "pro esports".

    "|" yoki "/" dan keyingi hamma narsa teg (qisqa nom) hisoblanadi, @username va havolalar ham.
    """
    name = _TAGS.sub(" ", raw or "")
    name = name.lstrip(" |/\\")                  # "| Alfa" -> "Alfa" (V11 da nom yo'qolardi)
    return _SPLIT.split(name, maxsplit=1)[0]


def _plain_letters(text: str) -> str:
    """Bezak shriftlar (𝐀𝐥𝐟𝐚, Ａｌｆａ) oddiy harfga keltiriladi; boshqa belgilar o'zgarmaydi."""
    return "".join(
        unicodedata.normalize("NFKC", ch) if "\U0001D400" <= ch <= "\U0001D7FF" or "\uFF00" <= ch <= "\uFFEF" else ch
        for ch in text
    )


def clean_name(name: str) -> str:
    """Jamoa nomidan emoji va bezak belgilarni olib tashlaydi."""
    out = "".join(
        ch for ch in _plain_letters(name)
        if ch not in _DROP_CHARS and unicodedata.category(ch) not in _DROP_CATS
    )
    out = re.sub(r"\s+", " ", out).strip(_EDGE + " ")
    if re.search(r"[A-Za-zА-Яа-яЁё]", out):
        out = out.strip(_EDGE_DECOR + _EDGE + " ")
    return out


def clean_manual_name(raw: str, limit: int = 40) -> str:
    """Host qo'lda tuzatayotgan nom: "|" va "/" SAQLANADI, faqat emoji, @teg va ortiqcha bo'shliq olinadi."""
    name = clean_name(_TAGS.sub(" ", raw or ""))
    return name[:limit].strip() if re.search(r"\w", name) else ""


def team_key(name: str) -> str:
    """Takrorni aniqlash kaliti: registr, bo'shliq, tinish belgisi va kirill-lotin o'xshash harflar farqsiz."""
    base = unicodedata.normalize("NFKC", name or "").casefold()
    key = "".join(ch for ch in base.translate(_HOMOGLYPHS) if ch.isalnum())
    return key or base.strip()


def find_duplicates(pairs) -> list[list[tuple[int, str]]]:
    """[(slot, nom)] ichidan bir xil jamoa bo'lib ko'ringan guruhlarni qaytaradi."""
    groups: dict[str, list[tuple[int, str]]] = {}
    for slot, name in pairs:
        groups.setdefault(team_key(name), []).append((slot, name))
    return [g for g in groups.values() if len(g) > 1]


def _prepare_line(line: str) -> str:
    """"3️⃣"/"1️⃣0️⃣"/"🔟" va "Slot 3" yozuvlarini oddiy "3)" ko'rinishiga keltiradi."""
    line = line.strip().replace("\U0001F51F", "10)")
    line = _KEYCAPS.sub(lambda m: "".join(c for c in m.group(0) if c.isdigit()) + ")", line)
    return _SLOT_WORD.sub(r"\1", line)


def _iter_slots(text: str):
    """(slot raqami, jamoa nomi) juftliklarini tartib bilan beradi."""
    for line in (text or "").splitlines():
        line = _prepare_line(line)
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
        if slot_number < MIN_SLOT:
            continue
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
        line = _prepare_line(line)
        if _TIME_LINE.match(line):
            continue
        m = _SLOT_LINE.match(line)
        if not m or int(m.group(1)) < MIN_SLOT:
            continue
        raw_name = strip_tag(m.group(2).strip())
        cleaned = clean_name(raw_name)
        if _RESERVED.match(cleaned):
            continue
        total += 1
        if cleaned:
            named += 1
    return names, total, max(0, total - named)
