"""Bot Editor asosi: matnlar, tugma nomlari, menyu joylashuvi va media KONFIGURATSIYA sifatida saqlanadi.

Funksional kod (tugma nimani ochadi) kodda qoladi. Admin faqat ruxsat etilgan ACTIONS ro'yxatidan tanlaydi,
hech qanday matn kod sifatida bajarilmaydi. Tugma nomini o'zgartirish uning ishlash logikasini buzmaydi:
handlerlar nomga emas, tugma KALITIga (masalan "profile") bog'langan.

Saqlash: `bot_settings` (joriy qiymat) va `bot_editor_versions` (har bir o'zgarishning tarixi, orqaga qaytarish).
Kalitlar:  text:<kalit>[.<til>]   btn:<kalit>   media:<kalit>   menu_layout   custom_buttons   cfg:<nomi>
"""
import json
import re
from datetime import datetime, timezone

from aiogram.filters import Filter

import db

# ---------- ruxsat etilgan funksiyalar (tugma nimani ochadi) ----------
ACTIONS = {
    "host": "FOR HOST bo'limi",
    "scrims": "Scrims kanallar & Free Agents",
    "profile": "Profil",
    "referral": "Referal",
    "giveaway": "Giveaway",
    "groupmgr": "Guruh boshqaruvi (GROUP MANAGE)",
    "tgsvc": "Telegram xizmatlari",
    "pro": "PRO bo'limi",
    "help": "Yordam",
    "automsg": "AVTO XABAR (admin)",
}

# kalit -> (standart nom, funksiya)
BUTTONS = {
    "host": ("FOR HOST", "host"),
    "scrims": ("SCRIMS & FREE AGENTS", "scrims"),
    "profile": ("PROFIL", "profile"),
    "referral": ("REFERAL", "referral"),
    "giveaway": ("GIVEAWAY", "giveaway"),
    "groupmgr": ("GROUP MANAGE", "groupmgr"),
    "tgsvc": ("📱 Telegram xizmatlari", "tgsvc"),
    "pro": ("PRO", "pro"),
    "help": ("YORDAM", "help"),
    "automsg": ("AVTO XABAR", "automsg"),
}
# Eski (emojili) nomlar: telefonlarda eski pastki menyu qotib qolgan bo'lsa ham tugma ishlashda davom etadi
LEGACY_LABELS = {
    "host": ["🎮 FOR HOST"], "scrims": ["🌐 SCRIMS KANALLAR & FREE AGENTS"], "profile": ["👤 PROFIL"],
    "referral": ["👥 REFERAL"], "giveaway": ["🎁 GIVEAWAY"], "pro": ["💎 PRO"], "help": ["📞 YORDAM"],
    "automsg": ["📢 AVTO XABAR"],
}
DEFAULT_LAYOUT = [["automsg"], ["host"], ["profile", "groupmgr", "giveaway"], ["referral", "help"], ["tgsvc"]]
BTN_HOME_DEFAULT = "🏠 Asosiy menyu"

# kalit -> (admin uchun nomi, standart matn). {name} kabi o'rinbosarlar faqat ko'rsatilgan joyda ishlaydi.
TEXTS = {
    "welcome": ("Start xabari", "Assalomu alaykum, <b>{name}</b>! 🏆\n\n<b>TOURNAMENT COMMUNITY</b> — O'zbekistondagi "
                "PUBG MOBILE turnir hamjamiyati.\nPastdagi tugmalardan birini tanlang."),
    "phone_ask": ("Telefon raqamini so'rash", "👋 <b>TOURNAMENT COMMUNITY</b> ga xush kelibsiz!\n\n"
                  "Botdan foydalanish uchun <b>telefon raqamingizni</b> tasdiqlashingiz kerak.\n\n"
                  "<b>Nima uchun?</b>\n• Bitta odam bitta akkaunt bilan qatnashishi (adolatli giveaway va referal);\n"
                  "• soxta va takroriy akkauntlarning oldini olish.\n\n"
                  "🔒 Raqamingiz shifrlangan holda saqlanadi, profilda, konkurs postlarida yoki boshqa "
                  "foydalanuvchilarga <b>hech qachon ko'rsatilmaydi</b>.\n\n"
                  "Pastdagi tugmani bosing: Telegram sizdan ruxsat so'raydi."),
    "phone_ok": ("Ro'yxatdan o'tdi", "✅ Rahmat, <b>{name}</b>! Ro'yxatdan muvaffaqiyatli o'tdingiz."),
    "phone_not_own": ("Boshqa odam raqami", "⚠️ Faqat <b>o'zingizning</b> raqamingizni yuborishingiz mumkin. "
                      "Pastdagi «📱 TELEFON RAQAMIMNI ULASHISH» tugmasini bosing (raqamni matn qilib yozish ishlamaydi)."),
    "phone_dup": ("Raqam band", "⚠️ Bu raqam boshqa akkauntga bog'langan. Agar bu sizning yangi akkauntingiz bo'lsa, "
                  "adminga murojaat qiling."),
    "phone_required": ("Raqam talab qilinadi", "🔒 Botdan foydalanish uchun avval telefon raqamingizni ulashing. "
                       "Pastdagi tugmani bosing."),
    "banned": ("Bloklangan foydalanuvchi", "⛔ Siz botdan foydalanishdan cheklangansiz. Savollar uchun adminga yozing."),
    "host_intro": ("FOR HOST izohi", "<b>FOR HOST</b>: turnir o'tkazish uchun hamma vosita.\n\n"
                   "📮 <b>Post yaratish</b>: lobby ID va parollar bilan post\n📊 <b>Natija hisoblash</b>: PTS, rez (screenshot), "
                   "Overall, Top 5 Fraggers\n🎰 <b>Slot nomlari</b> · ✏️ <b>Postni tuzatish</b> · ⚙️ <b>Sozlamalar</b>\n"
                   "⏱ <b>+4…+11</b>: post vaqti\n\nQaytish: «🏠 Asosiy menyu»."),
    "host_denied": ("FOR HOST yopiq bo'lganda", "<b>FOR HOST</b>\nBu bo'lim hozircha faqat tasdiqlangan hostlar uchun. "
                    "Host bo'lish uchun admin bilan bog'laning yoki <b>REFERAL</b> orqali HOST SLOT yutib oling."),
    "scrims_intro": ("Scrims bo'limi", "<b>SCRIMS & FREE AGENTS</b>\nBo'limni tanlang:"),
    "referral_intro": ("Referal izohi", "<b>REFERAL</b>\nDo'stlaringizni taklif qiling: har bir <b>haqiqiy</b> "
                       "referal (ro'yxatdan o'tgan va majburiy kanallarda qolgan) hisobga olinadi."),
    "giveaway_intro": ("Giveaway izohi", "<b>GIVEAWAY</b>\nO'z konkursingizni yarating yoki qatnashing."),
    "giveaway_rules": ("Giveaway qoidalari", "<b>Tashkilotchi qoidalari</b>\n• Sovrinni g'oliblarga berish uchun "
                       "<b>faqat tashkilotchi javobgar</b>. Bot sovrinni bermaydi va kafolatlamaydi.\n"
                       "• Sovrin va shartlar postda ochiq ko'rsatiladi.\n• Spam, aldov va soxta konkurs taqiqlanadi; "
                       "admin shubhali konkursni to'xtatishi mumkin.\n• G'oliblar tasodifiy tanlanadi va natija "
                       "saqlanadi."),
    "pro_soon": ("PRO bo'limi (yo'naltiruvchi matn)", "<b>PRO</b>\n\nScreenshot orqali rez va fraggers hozir hamma hostlar uchun ochiq: "
                 "<b>FOR HOST</b> bo'limida «Screenshot orqali rez va fraggers» tugmasini bosing."),
    "help": ("Yordam matni", "<b>YORDAM</b>\nSavol yoki muammo bo'lsa adminga yozing. Bot ishlamasa /start bosing."),
    "error": ("Umumiy xatolik", "⚠️ Xatolik yuz berdi. Qayta urinib ko'ring yoki /start bosing."),
}
LANGS = ("uz", "ru", "en")

# Eski admin panel "Matnlar" bo'limi bilan moslik: shu kalitlar eski `texts` jadvalidan ham o'qiladi
LEGACY_TEXT_KEYS = {"welcome": "welcome", "help": "contact"}

_cache: dict[str, str | None] = {}
_loaded = False
_custom_cache: dict | None = None


# ---------- past darajali saqlash ----------

def _load() -> None:
    global _loaded
    _cache.clear()
    for r in db.conn.execute("SELECT key, value FROM bot_settings"):
        _cache[r["key"]] = r["value"]
    _loaded = True


def invalidate() -> None:
    global _loaded, _custom_cache
    _loaded = False
    _custom_cache = None


def get(key: str, default: str | None = None) -> str | None:
    if not _loaded:
        _load()
    return _cache.get(key, default)


def set_raw(key: str, value: str | None, editor: int | None = None, record: bool = True) -> None:
    """Qiymatni saqlaydi (None = standartga qaytarish). Har bir o'zgarish versiyalar tarixiga yoziladi."""
    old = get(key)
    if old == value:
        return
    if value is None:
        db.conn.execute("DELETE FROM bot_settings WHERE key=?", (key,))
    else:
        db.conn.execute(
            "INSERT INTO bot_settings(key, value, updated_by, updated) VALUES(?, ?, ?, CURRENT_TIMESTAMP) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, "
            "updated=CURRENT_TIMESTAMP",
            (key, value, editor),
        )
    if record:
        db.conn.execute(
            "INSERT INTO bot_editor_versions(key, old_value, new_value, editor_id) VALUES(?, ?, ?, ?)",
            (key, old, value, editor),
        )
    db.conn.commit()
    invalidate()
    _sync_menu_texts()


def history(key: str = "", limit: int = 10):
    if key:
        return db.conn.execute(
            "SELECT * FROM bot_editor_versions WHERE key=? ORDER BY id DESC LIMIT ?", (key, limit)).fetchall()
    return db.conn.execute("SELECT * FROM bot_editor_versions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def revert(version_id: int, editor: int | None = None) -> tuple[bool, str]:
    """Tanlangan o'zgarishdan OLDINGI qiymatga qaytaradi (qaytarishning o'zi ham tarixga yoziladi)."""
    v = db.conn.execute("SELECT * FROM bot_editor_versions WHERE id=?", (version_id,)).fetchone()
    if not v:
        return False, "Versiya topilmadi."
    set_raw(v["key"], v["old_value"], editor)
    return True, "Avvalgi versiyaga qaytarildi."


# ---------- oddiy sozlamalar (raqamlar, bayroqlar) ----------

def cfg(name: str, default: str = "") -> str:
    return get("cfg:" + name, default) or default


def cfg_int(name: str, default: int) -> int:
    try:
        return int(cfg(name, str(default)))
    except ValueError:
        return default


def set_cfg(name: str, value, editor: int | None = None) -> None:
    set_raw("cfg:" + name, None if value is None else str(value), editor)


# ---------- matnlar ----------

def text_key(key: str, lang: str = "uz") -> str:
    return "text:" + key + ("" if lang == "uz" else "." + lang)


def default_text(key: str) -> str:
    return TEXTS[key][1]


def tt(key: str, lang: str = "uz", **fmt) -> str:
    """Matn: avval shu til uchun admin matni, so'ng o'zbekcha admin matni, so'ng eski matn, so'ng standart."""
    val = get(text_key(key, lang)) if lang != "uz" else None
    if val is None:
        val = get(text_key(key))
    if val is None and key in LEGACY_TEXT_KEYS:
        legacy = db.get_text(LEGACY_TEXT_KEYS[key], "")
        if legacy and (key != "welcome" or legacy != "Assalomu alaykum! Pastdagi tugmalardan birini tanlang."):
            val = legacy
    if val is None:
        val = TEXTS[key][1] if key in TEXTS else key
    for k, v in fmt.items():
        val = val.replace("{" + k + "}", str(v))
    return val


def media_of(key: str):
    raw = get("media:" + key)
    if raw and ":" in raw:
        kind, fid = raw.split(":", 1)
        return kind, fid
    return None


async def send(target, key: str, reply_markup=None, lang: str = "uz", **fmt):
    """Matnni (va bo'lsa mediasini) yuboradi. target: Message yoki CallbackQuery.message."""
    text = tt(key, lang, **fmt)
    m = media_of(key)
    if m:
        kind, fid = m
        try:
            if kind == "sticker":
                await target.answer_sticker(fid)
            elif kind in ("photo", "video", "animation") and len(text) <= 1000:
                fn = {"photo": target.answer_photo, "video": target.answer_video,
                      "animation": target.answer_animation}[kind]
                return await fn(fid, caption=text, reply_markup=reply_markup)
            elif kind in ("photo", "video", "animation"):
                fn = {"photo": target.answer_photo, "video": target.answer_video,
                      "animation": target.answer_animation}[kind]
                await fn(fid)
        except Exception:  # file_id eskirgan bo'lsa ham matn yetkaziladi
            pass
    return await target.answer(text, reply_markup=reply_markup)


# ---------- tugmalar ----------

def label(key: str) -> str:
    if key.startswith("c:"):
        c = customs().get(key[2:])
        return c["label"] if c else key
    return get("btn:" + key) or BUTTONS[key][0]


def home_label() -> str:
    return get("btn:home") or BTN_HOME_DEFAULT


def customs() -> dict:
    global _custom_cache
    if _custom_cache is None:
        try:
            _custom_cache = json.loads(get("custom_buttons") or "{}")
        except ValueError:
            _custom_cache = {}
    return _custom_cache


def layout() -> list[list[str]]:
    """Tekshirilgan joylashuv: faqat ma'lum kalitlar, takrorsiz."""
    try:
        raw = json.loads(get("menu_layout") or "null")
    except ValueError:
        raw = None
    if raw is None:
        return [list(r) for r in DEFAULT_LAYOUT]
    if not get("cfg:automsg_added") and not any("automsg" in r for r in raw):
        raw = [["automsg"]] + [list(r) for r in raw]   # yangi bo'lim eski (saqlangan) menyuning BOSHIGA qo'shiladi
        set_raw("menu_layout", json.dumps(raw), None, record=False)
        set_raw("cfg:automsg_added", "1", None, record=False)
    if not get("cfg:groupmgr_added"):
        # GROUP MANAGE: eski saqlangan menyuda GIVEAWAY oldiga qo'shiladi (yo'q bo'lsa yangi qator)
        if not any("groupmgr" in r for r in raw):
            for r in raw:
                if "giveaway" in r:
                    r.insert(r.index("giveaway"), "groupmgr")
                    break
            else:
                raw.append(["groupmgr"])
        set_raw("menu_layout", json.dumps(raw), None, record=False)
        set_raw("cfg:groupmgr_added", "1", None, record=False)
    if not get("cfg:tgsvc_added"):
        # Telegram xizmatlari: asosiy menyuga yangi qator sifatida qo'shiladi
        if not any("tgsvc" in r for r in raw):
            raw.append(["tgsvc"])
        set_raw("menu_layout", json.dumps(raw), None, record=False)
        set_raw("cfg:tgsvc_added", "1", None, record=False)
    if not get("cfg:pro_unlisted_v1"):
        # PRO tugmasi «tez orada» deb turardi, haqiqiy funksiya (screenshot rez) esa FOR HOST ichida: asosiy menyudan olinadi
        raw = [[k for k in r if k != "pro"] for r in raw]
        raw = [r for r in raw if r]
        set_raw("menu_layout", json.dumps(raw), None, record=False)
        set_raw("cfg:pro_unlisted_v1", "1", None, record=False)
    if not get("cfg:hide_scrims_freeagents_v1"):
        # Scrims/Free Agents va esports bo'limlari asosiy menyudan olib tashlandi;
        # ma'lumotlar va ichki admin boshqaruvi o'chirilmaydi.
        raw = [[k for k in r if k != "scrims"] for r in raw]
        raw = [r for r in raw if r]
        set_raw("menu_layout", json.dumps(raw), None, record=False)
        set_raw("cfg:hide_scrims_freeagents_v1", "1", None, record=False)
    # Yashirin bo'limlar eski saqlangan layoutdan ham qayta chiqib qolmasin.
    raw = [[k for k in r if k != "scrims"] for r in raw]
    raw = [r for r in raw if r]
    seen, rows = set(), []
    known = set(BUTTONS) | {"c:" + i for i in customs()}
    for row in raw:
        r = [k for k in row if k in known and k not in seen and not seen.add(k)]
        if r:
            rows.append(r[:3])
    return rows


def hidden_keys() -> list[str]:
    shown = {k for row in layout() for k in row}
    return [k for k in list(BUTTONS) + ["c:" + i for i in customs()] if k not in shown]


def set_layout(rows: list[list[str]], editor: int | None = None) -> None:
    set_raw("menu_layout", json.dumps(rows), editor)


def move(rows: list[list[str]], key: str, direction: int) -> list[list[str]]:
    """Tugmani bir qator yuqoriga (-1) yoki pastga (+1) siljitadi."""
    rows = [list(r) for r in rows]
    for i, r in enumerate(rows):
        if key in r:
            j = i + direction
            if 0 <= j < len(rows):
                rows[i], rows[j] = rows[j], rows[i]
            return rows
    return rows


def toggle_side(rows: list[list[str]], key: str) -> list[list[str]]:
    """Tugmani oldingi qator bilan yonma-yon qiladi, agar allaqachon yonma-yon bo'lsa alohida qatorga ajratadi."""
    rows = [list(r) for r in rows]
    for i, r in enumerate(rows):
        if key not in r:
            continue
        if len(r) > 1:  # ajratish
            r.remove(key)
            rows.insert(i + 1, [key])
        elif i > 0 and len(rows[i - 1]) < 2:  # oldingi qatorga qo'shish
            rows[i - 1].append(key)
            rows.pop(i)
        return rows
    return rows


def hide(rows, key):
    return [r for r in ([k for k in row if k != key] for row in rows) if r]


def show(rows, key):
    return [list(r) for r in rows] + [[key]]


def validate_label(text: str, key: str = "") -> str | None:
    t = (text or "").strip()
    if not t or len(t) > 40:
        return "Tugma nomi 1-40 belgi bo'lsin."
    if t.startswith("/"):
        return "Tugma nomi / bilan boshlanmasin."
    if t in _LEGACY_FIXED:
        return "Bu nom eski tugmalarda ishlatilgan. Boshqa nom tanlang."
    taken = {label(k) for k in list(BUTTONS) + ["c:" + i for i in customs()] if k != key}
    if key != "home":
        taken.add(home_label())
    if t in taken:
        return "Bu nom boshqa tugmada ishlatilgan. Boshqa nom tanlang."
    return None


def add_custom(kind: str, label_text: str, value: str, editor: int | None = None) -> tuple[bool, str]:
    """Maxsus tugma: faqat 'text' (matn ko'rsatadi) yoki 'link' (havola ochadi). Kod bajarilmaydi."""
    if kind not in ("text", "link"):
        return False, "Noto'g'ri tur."
    err = validate_label(label_text)
    if err:
        return False, err
    if kind == "link" and not re.match(r"^https?://\S+$", value.strip()):
        return False, "Havola https:// bilan boshlansin."
    if not value.strip() or len(value) > 3500:
        return False, "Qiymat bo'sh yoki juda uzun."
    data = dict(customs())
    cid = str(max([int(i) for i in data] + [0]) + 1)
    data[cid] = {"label": label_text.strip(), "kind": kind, "value": value.strip()}
    set_raw("custom_buttons", json.dumps(data, ensure_ascii=False), editor)
    set_layout(show(layout(), "c:" + cid), editor)
    return True, cid


def del_custom(cid: str, editor: int | None = None) -> None:
    data = dict(customs())
    if cid in data:
        data.pop(cid)
        set_layout(hide(layout(), "c:" + cid), editor)
        set_raw("custom_buttons", json.dumps(data, ensure_ascii=False), editor)


def _sync_menu_texts() -> None:
    """Admin nomini o'zgartirgan tugmalar FSM ichida qiymat sifatida qabul qilinmasligi uchun."""
    try:
        from common import MENU_TEXTS
    except Exception:
        return
    for k in list(BUTTONS) + ["c:" + i for i in customs()]:
        for t in [label(k)] + LEGACY_LABELS.get(k, []):
            if t not in MENU_TEXTS:
                MENU_TEXTS.append(t)
    h = home_label()
    if h not in MENU_TEXTS:
        MENU_TEXTS.append(h)


_LEGACY_FIXED: set[str] = set()


def init() -> None:
    """Bot ishga tushganda chaqiriladi: eski qat'iy tugma nomlarini eslab, menyu nomlarini FSM filtriga qo'shadi."""
    global _LEGACY_FIXED
    from common import MENU_TEXTS
    if not _LEGACY_FIXED:
        _LEGACY_FIXED = set(MENU_TEXTS)
    _load()
    _sync_menu_texts()


# ---------- filtrlar ----------

class Btn(Filter):
    """Xabar matni ayni vaqtdagi tugma nomiga teng bo'lsa o'tadi (nom o'zgarsa ham logika buzilmaydi)."""

    def __init__(self, key: str):
        self.key = key

    async def __call__(self, message) -> bool:
        t = getattr(message, "text", None)
        return bool(t) and (t == label(self.key) or t in LEGACY_LABELS.get(self.key, ()))


class HomeBtn(Filter):
    async def __call__(self, message) -> bool:
        t = getattr(message, "text", None)
        return bool(t) and t == home_label()


class CustomBtn(Filter):
    async def __call__(self, message):
        t = getattr(message, "text", None)
        if not t:
            return False
        for cid, c in customs().items():
            if c["label"] == t:
                return {"custom": c}
        return False


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
