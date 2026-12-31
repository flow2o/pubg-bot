"""Hamma modullar uchun umumiy narsalar: sozlamalar, tugma matnlari, yordamchilar."""
import logging
import os
import re
from html import escape, unescape
from zoneinfo import ZoneInfo

from aiogram import F
from aiogram.filters import Filter
from aiogram.types import (
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

import db
import logsafe

logsafe.install()


def load_env(path: str = ".env") -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

def _load_tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:
        logging.error("TZ_NAME noto'g'ri, Asia/Tashkent ishlatiladi")
        return ZoneInfo("Asia/Tashkent")


def parse_ids(raw: str) -> list[int]:
    """Noto'g'ri yozuv butun botni yiqitmaydi: o'tkazib yuboriladi va logga yoziladi."""
    ids = []
    for part in raw.replace(" ", "").split(","):
        if part.isascii() and part.isdigit():
            ids.append(int(part))
        elif part:
            logging.error("ADMIN_IDS ichida noto'g'ri qiymat o'tkazib yuborildi")
    return list(dict.fromkeys(ids))


TZ = _load_tz(os.getenv("TZ_NAME") or "Asia/Tashkent")
ADMIN_IDS = parse_ids(os.getenv("ADMIN_IDS", ""))

# ---------- tugma matnlari ----------
BTN_CHANNELS = "Turnir kanallar"
BTN_GUIDE = "Hostlar uchun qo'llanma"
BTN_CONTACT = "Admin / host bilan bog'lanish"
BTN_CREATE = "Post yaratish"
BTN_SETTINGS = "Sozlamalar"
BTN_ADMIN = "Admin panel"
BTN_REDO = "Oldingisini qayta"
BTN_PICK = "Kartani tanlash"
BTN_PTS = "📊 Natija hisoblash"
BTN_PTS_CALC = "📊 PTS CALCULATOR / REZ HISOBLASH"
BTN_PTS_DL = "📥 REZNI YUKLAB OLISH"
BTN_PTS_TOP = "🏆 TOP FRAGGERS"
BTN_PTS_DESIGN = "🎨 DIZAYNLAR"
BTN_PTS_REG = "📜 REGLAMENT"
REGLAMENT_URL = "https://t.me/tournament_reglament"
BTN_CANCEL = "Bekor qilish"
BTN_SLOTS = "Slot nomlari"
BTN_BACK = "Orqaga"
BTN_FIX = "Postni tuzatish"
BTN_AI = "🤖 AI chat"
BTN_AI_STOP = "Chatni tugatish"
BTN_AI_NEW = "Yangi suhbat"

# Pastdagi vaqt tugmalari: +4 ... +11 (ID yuborilgan vaqtga qo'shiladigan daqiqa)
SHIFT_MIN, SHIFT_MAX = 4, 10
SHIFT_FREQUENT = (4, 5, 6, 10)  # eng ko'p ishlatiladiganlar: alohida rang
SHIFT_LIMIT = 600  # "Boshqa" orqali kiritiladigan eng katta qiymat (daqiqa)
BTN_SHIFT_OTHER = "➕ Boshqa vaqt"
SHIFT_VALUES = tuple(range(SHIFT_MIN, SHIFT_MAX + 1))
SHIFT_MARK = "✅ "


def shift_text(n: int, active: bool = False) -> str:
    return (SHIFT_MARK if active else "") + f"+{n}"


def parse_shift_text(text: str | None) -> int | None:
    """"+5" yoki "✅ +5" bo'lsa 5 ni qaytaradi, aks holda None."""
    t = (text or "").strip()
    if t.startswith(SHIFT_MARK.strip()):
        t = t[len(SHIFT_MARK.strip()):].strip()
    if t.startswith("+") and t[1:].isdigit() and 0 <= int(t[1:]) <= SHIFT_LIMIT:
        return int(t[1:])
    return None


SHIFT_TEXTS = [shift_text(n, a) for n in SHIFT_VALUES for a in (False, True)] + [BTN_SHIFT_OTHER]

MENU_TEXTS = [
    BTN_CHANNELS, BTN_GUIDE, BTN_CONTACT, BTN_CREATE,
    BTN_SETTINGS, BTN_ADMIN, BTN_REDO, BTN_PICK, BTN_CANCEL,
    BTN_SLOTS, BTN_BACK, BTN_FIX, BTN_PTS, BTN_PTS_CALC, BTN_PTS_DL, BTN_PTS_TOP, BTN_PTS_DESIGN, BTN_PTS_REG, BTN_AI, BTN_AI_STOP, BTN_AI_NEW,
] + SHIFT_TEXTS

# Holat (FSM) ichida menyu tugmalari va buyruqlar qiymat sifatida qabul qilinmasin
NOT_SPECIAL = F.text & ~F.text.in_(MENU_TEXTS) & ~F.text.startswith("/")

DEFAULT_TEXTS = {
    "welcome": "Assalomu alaykum! Pastdagi tugmalardan birini tanlang.",
    "channels": "Turnir kanallari:",
    "guide": "Host bo'lish uchun admin bilan bog'laning.",
    "contact": "Admin bilan bog'lanish uchun hozircha ma'lumot kiritilmagan.",
}

# Admin yoqib/o'chira oladigan oddiy foydalanuvchi tugmalari
PUBLIC_BUTTONS = [
    ("btn_channels", BTN_CHANNELS),
    ("btn_guide", BTN_GUIDE),
    ("btn_contact", BTN_CONTACT),
]


# ---------- rollar ----------

def is_super(uid: int) -> bool:
    return uid in ADMIN_IDS


def is_admin(uid: int) -> bool:
    return is_super(uid) or db.get_role(uid) == "admin"


def host_open() -> bool:
    """FOR HOST hamma ro'yxatdan o'tgan foydalanuvchiga ochiqmi (admin paneldan o'chiriladi). Standart: ha."""
    import botcfg
    return botcfg.cfg("host_open", "1") == "1"


def is_host(uid: int) -> bool:
    """Host vositalaridan foydalana oladimi: admin, host roli bor yoki (FOR HOST ochiq bo'lsa) ro'yxatdan o'tgan foydalanuvchi."""
    if is_admin(uid) or db.get_role(uid) == "host":
        return True
    if not host_open():
        return False
    import reg
    return reg.allowed(uid) and not reg.is_banned(uid)


class HostOnly(Filter):
    async def __call__(self, event) -> bool:
        return bool(event.from_user) and is_host(event.from_user.id)


class AnyUser(Filter):
    """Hamma foydalanuvchi (botdan bloklanmagan, bot emas). AVTO XABAR va akkaunt ulash uchun."""
    async def __call__(self, event) -> bool:
        u = getattr(event, "from_user", None)
        if not u or u.is_bot:
            return False
        import reg
        return not reg.is_banned(u.id)


class AdminOnly(Filter):
    async def __call__(self, event) -> bool:
        return bool(event.from_user) and is_admin(event.from_user.id)


# ---------- klaviaturalar ----------

# ---------- tugma tahriri (bosh admin: matn / rang / premium emoji) ----------
import json as _json
import time as _time

_OV = {"t": 0.0, "raw": None, "data": {}}
SEEN_BUTTONS: dict[str, bool] = {}      # asl matn -> inline (True) / pastki menyu (False)


def btn_overrides() -> dict:
    now = _time.time()
    if now - _OV["t"] > 5:
        _OV["t"] = now
        try:
            raw = db.get_text("btn_over", "")
        except Exception:
            raw = ""
        if raw != _OV["raw"]:
            _OV["raw"] = raw
            try:
                _OV["data"] = _json.loads(raw) if raw else {}
            except ValueError:
                _OV["data"] = {}
    return _OV["data"]


def btn_override_reset_cache() -> None:
    _OV["t"] = 0.0


_CTA = __import__("re").compile(r"tasdiq|bekor|pauza|e.lon qilish|g.olib|o.chir|yakunla|to.xtat|ha,|shubha", __import__("re").I)


_DANGER = __import__("re").compile(r"o.chir|bekor|ban|chiqar|cheklash|mute|pauza|to.xtat|yakunla|tozala|rad etish|delete|\u274c|\U0001f5d1|\U0001f6ab|\U0001f507|\u26d4", __import__("re").I)
_SUCCESS = __import__("re").compile(r"tasdiq|saqla|\bha\b|qo.sh|yarat|yubor|ruxsat|tekshir|e.lon|g.olib|boshla|yoq|yangi|\u2705|\u2795|\U0001f4be|\U0001f680|\U0001f389", __import__("re").I)


def _calm(text: str, style):
    """Har bir tugmada rang bo'ladi: berilgan rang bo'lsa o'sha; bo'lmasa matnga qarab
    xavfli amal qizil, tasdiqlash yashil, qolganlari ko'k."""
    if style:
        return style
    if _DANGER.search(text):
        return "danger"
    if _SUCCESS.search(text):
        return "success"
    return "primary"


def _ov(text: str, style, inline: bool):
    SEEN_BUTTONS.setdefault(text, inline)
    style = _calm(text, style)
    o = btn_overrides().get(text)
    emoji = None
    if o:
        if inline and o.get("t"):
            text = o["t"]                 # pastki menyu matni o'zgarmaydi: handlerlar shu matn bo'yicha ishlaydi
        if o.get("s"):
            style = None if o["s"] == "default" else o["s"]
        emoji = o.get("e") or None
    return text, style, emoji


def _make(cls, text, style, emoji, **kwargs):
    for kw in ({"style": style, "icon_custom_emoji_id": emoji}, {"style": style}, {"icon_custom_emoji_id": emoji}, {}):
        kw = {k: v for k, v in kw.items() if v}
        try:
            return cls(text=text, **kw, **kwargs)
        except Exception:
            continue
    return cls(text=text, **kwargs)


def rbtn(text: str, style: str | None = None) -> KeyboardButton:
    text, style, emoji = _ov(text, style, False)
    return _make(KeyboardButton, text, style, emoji)


def ibtn(text: str, style: str | None = None, **kwargs) -> InlineKeyboardButton:
    """Xabar ostidagi tugma (url yoki callback_data), ixtiyoriy rang / premium emoji bilan."""
    text, style, emoji = _ov(text, style, True)
    return _make(InlineKeyboardButton, text, style, emoji, **kwargs)


def shift_rows(uid: int) -> list[list[KeyboardButton]]:
    """Pastdagi vaqt tugmalari (+4 ... +11), tanlangani ✅ bilan."""
    current = db.get_settings(uid)["shift"]
    vals = list(SHIFT_VALUES)
    if current not in vals:  # "Boshqa" orqali kiritilgan qiymat ham tugma bo'lib turadi
        vals.append(current)
    buttons = [
        rbtn(shift_text(n, n == current),
             "danger" if n == current else ("success" if n in SHIFT_FREQUENT else "primary"))
        for n in vals
    ]
    rows = [buttons[i:i + 4] for i in range(0, len(buttons), 4)]
    rows.append([rbtn(BTN_SHIFT_OTHER, "primary")])
    return rows


def host_kb(uid: int):
    """FOR HOST bo'limi (sodda): asosiy 5 ta amal + vaqt tugmalari + qo'llanma. Admin/AI/aloqa asosiy menyuda."""
    rows = []
    if is_host(uid):
        rows.append([rbtn(BTN_CREATE, "success"), rbtn(BTN_PTS, "success")])
        rows.append([rbtn(BTN_SLOTS, "primary"), rbtn(BTN_FIX, "primary"), rbtn(BTN_SETTINGS, "primary")])
        rows.extend(shift_rows(uid))
    rows.append([KeyboardButton(text=BTN_GUIDE), KeyboardButton(text=_home_label())])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def _home_label() -> str:
    import botcfg
    return botcfg.home_label()


def automsg_allowed(uid: int) -> bool:
    """AVTO XABAR hammaga ochiq: har kim o'z akkauntini ulab yuborishi mumkin."""
    return True


def home_row():
    """Har bir ichki ekran tagiga qo'yiladigan «asosiy menyu» tugmasi (inline)."""
    return [ibtn("🏠 Asosiy menyu", callback_data="nx:home")]


def community_kb(uid: int):
    """Yangi asosiy menyu. Tugma nomi, tartibi va ko'rinishi Bot Editor orqali o'zgaradi (botcfg)."""
    import botcfg
    rows = []
    for row in botcfg.layout():
        row = [k for k in row if k != "automsg" or automsg_allowed(uid)]   # AVTO XABAR faqat ruxsatli adminga ko'rinadi
        if row:
            rows.append([rbtn(botcfg.label(k), "success" if k in ("host", "scrims", "automsg") else "primary") for k in row])
    if ai_available():
        rows.append([rbtn(BTN_AI, "primary")])
    if is_admin(uid):
        rows.append([KeyboardButton(text=BTN_ADMIN)])   # adminga doim ko'rinadi (qulflanib qolmaslik uchun)
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def main_kb(uid: int):
    """Foydalanuvchining joriy bo'limi klaviaturasi: FOR HOST ichida bo'lsa host menyusi, aks holda asosiy menyu.

    Eski kod main_kb(uid) ni oqim tugagach chaqiradi: host o'zi turgan bo'limda qoladi.
    """
    row = db.conn.execute("SELECT menu_section FROM users WHERE id=?", (uid,)).fetchone()
    if row and row["menu_section"] == "host" and is_host(uid):
        return host_kb(uid)
    return community_kb(uid)


def set_section(uid: int, section: str) -> None:
    db.conn.execute("UPDATE users SET menu_section=? WHERE id=?", (section, uid))
    db.conn.commit()


def ai_available() -> bool:
    """AI chat tugmasi: admin kalit kiritgan va funksiyani yoqib qo'ygan bo'lsa."""
    return bool(db.get_text("ai_key", "")) and db.get_flag("ai_enabled")


def ai_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[rbtn(BTN_AI_NEW, "primary"), rbtn(BTN_AI_STOP, "danger")]],
        resize_keyboard=True,
    )


def flow_kb(uid: int) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [rbtn(BTN_PICK, "success"), rbtn(BTN_REDO, "primary")],
            [rbtn(BTN_CANCEL, "danger")],
            *shift_rows(uid),
        ],
        resize_keyboard=True,
    )


def slots_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_BACK)]],
        resize_keyboard=True,
    )


def post_kb(uid: int, lobby_id: str, html_text: str = "") -> InlineKeyboardMarkup:
    """Post tagidagi 2 ta rangli tugma: Lobby ID nusxalash (yashil), Host bilan bog'lanish (ko'k)."""
    username = db.get_username(uid)
    contact_url = f"https://t.me/{username}" if username else f"tg://user?id={uid}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [ibtn("Lobby ID ni nusxalash", "success", copy_text=CopyTextButton(text=lobby_id))],
            [ibtn("📞 Host bilan bog'lanish", "primary", url=contact_url)],
        ]
    )


# ---------- post qolipi ----------

TEMPLATE_VARS = ("n", "map", "id", "pw", "time", "contact", "note")
SAMPLE = {
    "n": 1, "map": "Erangel", "id": "1234567", "pw": "g1",
    "time": "19:24", "contact": "@host", "note": "Ogohlantirish matni",
}


def vars_help() -> str:
    return ", ".join("{" + v + "}" for v in TEMPLATE_VARS)


def validate_template(t: str):
    """Xato bo'lsa matn, bo'lmasa None qaytaradi."""
    if "{id}" not in t:
        return "Qolipda {id} bo'lishi shart."
    if len(t) > 1000:
        return "Qolip juda uzun (1000 belgigacha)."
    try:
        t.format(**SAMPLE)
    except KeyError as e:
        return "Noma'lum o'zgaruvchi: {" + str(e.args[0]) + "}. Mumkin: " + vars_help()
    except (IndexError, ValueError):
        return "Qolipdagi { } qavslar noto'g'ri. Mumkin: " + vars_help()
    return None


def _id_html(template: str, lobby_id: str) -> str:
    """ID ni avtomatik mono (<code>) qiladi: bosganda nusxalanadi.

    Agar qolipda {id} allaqachon <code> yoki <pre> ichida bo'lsa, qayta o'ramaydi.
    """
    safe = escape(lobby_id)
    if re.search(r"<(code|pre)\b[^>]*>[^<]*\{id\}", template):
        return safe
    return f"<code>{safe}</code>"


def render_post(s: dict, n: int, map_: str, lobby_id: str, start: str) -> str:
    try:
        return s["template"].format(
            n=n,
            map=escape(map_),
            id=_id_html(s["template"], lobby_id),
            pw=escape(s["pwfixed"] if s.get("pwmode") == "fixed" and s.get("pwfixed") else f"{s['prefix']}{n}"),
            time=start,
            contact=escape(s["contact"]),
            note=escape(s["note"]),
        )
    except (KeyError, IndexError, ValueError):
        # qolipda xato bo'lsa, standart qolipga qaytamiz
        return render_post({**s, "template": db.DEFAULT_TEMPLATE}, n, map_, lobby_id, start)


def plain(html_text: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", html_text))


def rich(message: Message) -> str:
    """Xabarni HTML ko'rinishida oladi.

    Telegram'da qalin/quote kabi formatlash qilingan bo'lsa shuni, oddiy matn
    bo'lsa (ichida <b> kabi teglar yozilgan bo'lishi mumkin) o'zini qaytaradi.
    """
    if message.entities:
        return message.html_text
    return message.text or ""
