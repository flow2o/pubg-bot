"""Guruh boshqaruvi va himoya mantig'i (modullar: 2 majburiy obuna, 4 anti-spam, 5 qo'shilish so'rovlari,
7 guruh boshqaruvi, 8 CAPTCHA, 9 xush kelibsiz).

Telegram bilan ishlaydigan funksiyalar `bot` argumenti orqali chaqiriladi. Handlerlar guard_ui.py da.
Har bir guruhning sozlamalari boshqasiga ta'sir qilmaydi (hammasi chat_id bo'yicha).
"""
import asyncio
import logging
import random
import re
import time
from collections import deque
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ChatPermissions

import common

ibtn = common.ibtn
import guard_db as gdb
import sub

log = logging.getLogger("guard")

# ---------- sozlamalar: standart qiymatlar ----------

DEFAULT_CP_TEXT = "{name}, guruhda yozish uchun pastdagi tekshiruvdan o'ting. Vaqt tugasa, belgilangan jazo qo'llanadi."
DEFAULT_WC_TEXT = "Xush kelibsiz, {name}! 🎉\n{group} guruhiga qo'shildingiz. Qoidalarga rioya qiling."
DEFAULT_WC_LEFT = "{name} guruhdan chiqib ketdi."

DEFAULTS = {
    # 2 — majburiy obuna (guruhga yozish uchun kanal a'zoligi)
    "sub_on": "0",
    # 4 — anti-spam: har turni yoqish (ap_) va jazo (apa_): DELETE | WARN | MUTE | BAN
    "ap_links": "1", "apa_links": "DELETE",
    "ap_usernames": "1", "apa_usernames": "DELETE",
    "ap_forward": "1", "apa_forward": "DELETE",
    "ap_ads": "0", "apa_ads": "WARN",
    "ap_words": "0", "apa_words": "WARN",
    "ap_repeat": "1", "apa_repeat": "DELETE",
    "ap_flood": "1", "apa_flood": "MUTE",
    "allow_links": "",    # ruxsat etilgan domen yoki @username (vergul / qator bilan)
    "allow_words": "",    # shu so'zlar bo'lsa reklama/shubhali tekshiruvi o'tkazilmaydi
    "ads_words": "reklama, arzon kurs, chegirma, kanalimizga obuna",
    "bad_words": "kredit, pul ishlash, krypto signal, stavka",
    # 5 — qo'shilish so'rovlari
    "jr_on": "0", "jr_limit": "0", "jr_captcha": "0",
    # 8 — CAPTCHA (guruhdagi yangi a'zolar)
    "cp_on": "0", "cp_type": "button", "cp_time": "120", "cp_fail": "KICK", "cp_text": DEFAULT_CP_TEXT,
    # 9 — xush kelibsiz
    "wc_on": "0", "wc_text": DEFAULT_WC_TEXT, "wc_del": "0", "wc_photo": "", "wc_buttons": "",
    "wc_left_on": "0", "wc_left_text": DEFAULT_WC_LEFT,
    # 7 — guruh boshqaruvi
    "warn_lim": "3", "warn_act": "BAN", "mute_min": "60",
}

PROTECTIONS = [  # (kalit, nomi)
    ("links", "Spam havolalar"),
    ("usernames", "Ruxsatsiz username va taklif havolalari"),
    ("forward", "Ruxsatsiz forward"),
    ("ads", "Ruxsatsiz reklama"),
    ("words", "Shubhali matnlar"),
    ("repeat", "Takroriy xabarlar"),
    ("flood", "Juda ko'p xabar"),
]
ACTIONS = ["DELETE", "WARN", "MUTE", "BAN"]
ACTION_TITLE = {"DELETE": "o'chirish", "WARN": "ogohlantirish", "MUTE": "cheklash", "BAN": "chiqarish"}

FLOOD_COUNT = 6      # shu sondan ko'p xabar ...
FLOOD_WINDOW = 10    # ... shu soniyada
REPEAT_COUNT = 3     # bir xil matn shuncha marta ...
REPEAT_WINDOW = 300  # ... shu soniya ichida
JOIN_TTL = 900       # qo'shilish so'rovi / DM captcha uchun muddat (soniya)
SUB_CACHE_TTL = 30
ADMIN_CACHE_TTL = 300

FULL = ChatPermissions(
    can_send_messages=True, can_send_audios=True, can_send_documents=True, can_send_photos=True,
    can_send_videos=True, can_send_video_notes=True, can_send_voice_notes=True, can_send_polls=True,
    can_send_other_messages=True, can_add_web_page_previews=True, can_invite_users=True,
)
MUTED = ChatPermissions(can_send_messages=False)

_UNITS = {"s": 1, "sek": 1, "m": 60, "min": 60, "daq": 60, "daqiqa": 60,
          "h": 3600, "soat": 3600, "sa": 3600, "d": 86400, "kun": 86400}
MAX_SECS = 366 * 86400

_admin_cache: dict[tuple[int, int], tuple[float, bool]] = {}
_sub_cache: dict[tuple[int, int], float] = {}
_sub_warned: dict[int, float] = {}
_flood: dict[tuple[int, int], deque] = {}
_repeat: dict[tuple[int, int], deque] = {}


# ---------- yordamchi funksiyalar ----------

def cfg(chat_id: int, key: str) -> str:
    return gdb.get_setting(chat_id, key, DEFAULTS[key])


def cfg_on(chat_id: int, key: str) -> bool:
    return cfg(chat_id, key) == "1"


def cfg_int(chat_id: int, key: str) -> int:
    try:
        return int(cfg(chat_id, key))
    except ValueError:
        return int(DEFAULTS[key])


def set_cfg(chat_id: int, key: str, value) -> None:
    gdb.set_setting(chat_id, key, str(value))


def mention(uid: int, name: str) -> str:
    return f'<a href="tg://user?id={uid}">{escape(name or "foydalanuvchi")}</a>'


def fmt_duration(secs: int) -> str:
    if secs <= 0:
        return "abadiy"
    if secs < 3600:
        return f"{secs // 60} daqiqa"
    if secs < 86400:
        return f"{secs // 3600} soat"
    return f"{secs // 86400} kun"


def parse_duration(tokens: list[str]) -> tuple[int | None, list[str]]:
    """Argumentlar boshidan muddatni ajratadi: ('2h', ...) -> (7200, rest). '2 soat' ham ishlaydi.
    Birlik yozilmasa daqiqa. 0 / abadiy -> 0 (abadiy). Muddat yo'q bo'lsa (None, tokens)."""
    if not tokens:
        return None, tokens
    first = tokens[0].lower()
    if first in {"abadiy", "doim", "forever", "0"}:
        return 0, tokens[1:]
    m = re.fullmatch(r"(\d+)([a-z']*)", first)
    if not m:
        return None, tokens
    n, unit = int(m.group(1)), m.group(2)
    rest = tokens[1:]
    if not unit and rest and rest[0].lower() in _UNITS:   # "2 soat"
        unit, rest = rest[0].lower(), rest[1:]
    if not unit:
        unit = "m"
    if unit not in _UNITS or n <= 0:
        return None, tokens
    secs = n * _UNITS[unit]
    if secs > MAX_SECS:
        return 0, rest
    return secs, rest


def until_ts(secs: int) -> int | None:
    """Telegram talabi: 30 soniyadan kam yoki 366 kundan ko'p bo'lsa abadiy (None)."""
    if secs <= 0:
        return None
    return int(time.time() + max(secs, 60))


# ---------- huquqlar ----------

async def is_group_admin(bot: Bot, chat_id: int, uid: int) -> bool:
    """Telegram guruh admini (yoki egasi). Natija 5 daqiqa keshlanadi."""
    key = (chat_id, uid)
    hit = _admin_cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    try:
        m = await bot.get_chat_member(chat_id, uid)
        ok = m.status in ("creator", "administrator")
    except TelegramAPIError:
        return False
    _admin_cache[key] = (time.monotonic() + ADMIN_CACHE_TTL, ok)
    return ok


async def is_exempt(bot: Bot, chat_id: int, uid: int) -> bool:
    """Anti-spam va majburiy obunadan ozod: bot adminlari, guruh adminlari, ishonchlilar."""
    if common.is_admin(uid) or gdb.is_trusted(chat_id, uid):
        return True
    return await is_group_admin(bot, chat_id, uid)


async def bot_rights(bot: Bot, chat_id: int) -> dict:
    """Botning shu guruhdagi huquqlari. admin=False bo'lsa qolganlari yo'q."""
    try:
        m = await bot.get_chat_member(chat_id, bot.id)
    except TelegramAPIError:
        return {"admin": False, "error": True}
    if m.status != "administrator":
        return {"admin": False}
    return {
        "admin": True,
        "delete": bool(getattr(m, "can_delete_messages", False)),
        "restrict": bool(getattr(m, "can_restrict_members", False)),
        "invite": bool(getattr(m, "can_invite_users", False)),
    }


RIGHTS_NEEDED = [
    ("delete", "Xabarlarni o'chirish"),
    ("restrict", "A'zolarni cheklash va chiqarish"),
    ("invite", "Foydalanuvchilarni taklif qilish (qo'shilish so'rovlari uchun)"),
]


def missing_rights(rights: dict) -> list[str]:
    return [title for key, title in RIGHTS_NEEDED if not rights.get(key)]


# ---------- jazo va moderatsiya amallari ----------

async def restrict(bot: Bot, chat_id: int, uid: int, secs: int = 0, name: str = "") -> None:
    await bot.restrict_chat_member(chat_id, uid, permissions=MUTED, until_date=until_ts(secs))
    gdb.add_mute(chat_id, uid, name, time.time() + secs if secs else 0)


async def unrestrict(bot: Bot, chat_id: int, uid: int) -> None:
    await bot.restrict_chat_member(chat_id, uid, permissions=FULL)
    gdb.del_mute(chat_id, uid)


async def ban(bot: Bot, chat_id: int, uid: int, secs: int = 0) -> None:
    await bot.ban_chat_member(chat_id, uid, until_date=until_ts(secs))


async def unban(bot: Bot, chat_id: int, uid: int) -> None:
    await bot.unban_chat_member(chat_id, uid, only_if_banned=True)


async def kick(bot: Bot, chat_id: int, uid: int) -> None:
    await ban(bot, chat_id, uid, 0)
    await unban(bot, chat_id, uid)


async def send_notice(bot: Bot, chat_id: int, text: str, ttl: int = 30):
    """Guruhga vaqtinchalik xabar: ttl soniyadan keyin o'chadi."""
    try:
        msg = await bot.send_message(chat_id, text, disable_web_page_preview=True)
    except TelegramAPIError:
        return None
    gdb.add_job(chat_id, msg.message_id, ttl)
    return msg


async def warn(bot: Bot, chat_id: int, uid: int, name: str, reason: str = "") -> str:
    """Ogohlantirish. Limitga yetsa, sozlangan jazo (BAN yoki MUTE) qo'llanadi va hisob nolga tushadi."""
    count = gdb.add_warn(chat_id, uid)
    limit = cfg_int(chat_id, "warn_lim")
    tail = f"\nSabab: {escape(reason)}" if reason else ""
    text = f"⚠️ {mention(uid, name)}, ogohlantirish: {count}/{limit}.{tail}"
    if count >= limit:
        gdb.set_warns(chat_id, uid, 0)
        if cfg(chat_id, "warn_act") == "MUTE":
            secs = cfg_int(chat_id, "mute_min") * 60
            await restrict(bot, chat_id, uid, secs)
            text += f"\n🔇 Ogohlantirish limiti: {fmt_duration(secs)} yozishdan cheklandi."
            gdb.log(chat_id, "auto_mute", uid, "warn_limit")
        else:
            await ban(bot, chat_id, uid, 0)
            text += "\n🚫 Ogohlantirish limiti: guruhdan chiqarildi."
            gdb.log(chat_id, "auto_ban", uid, "warn_limit")
    return text


async def apply_action(bot: Bot, chat_id: int, uid: int, name: str, action: str, reason: str = "") -> str | None:
    """Anti-spam yoki admin buyrug'i jazosini bajaradi. Guruhga yuboriladigan matnni qaytaradi (yoki None)."""
    if action == "WARN":
        return await warn(bot, chat_id, uid, name, reason)
    if action == "MUTE":
        secs = cfg_int(chat_id, "mute_min") * 60
        await restrict(bot, chat_id, uid, secs)
        gdb.log(chat_id, "auto_mute", uid, reason)
        return f"🔇 {mention(uid, name)} {fmt_duration(secs)} yozishdan cheklandi."
    if action == "BAN":
        await ban(bot, chat_id, uid, 0)
        gdb.log(chat_id, "auto_ban", uid, reason)
        return f"🚫 {mention(uid, name)} guruhdan chiqarildi."
    return None  # DELETE: faqat xabar o'chiriladi


# ---------- 4-modul: anti-spam ----------

_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"']+|(?:t\.me|telegram\.me|telegram\.dog)/[^\s<>\"']+", re.I)
_MENTION_RE = re.compile(r"@([A-Za-z][A-Za-z0-9_]{3,31})")
_TG_HOSTS = ("t.me/", "telegram.me/", "telegram.dog/")


def _split_list(raw: str) -> list[str]:
    return [x.strip().lower() for x in re.split(r"[,\n]", raw or "") if x.strip()]


def _host(url: str) -> str:
    u = re.sub(r"^(https?://)?(www\.)?", "", url.lower())
    return u.split("/")[0].split("?")[0]


def _domain_allowed(host: str, allow: set[str]) -> bool:
    return any(host == a or host.endswith("." + a) for a in allow)


def find_violation(chat_id: int, uid: int, msg, now: float | None = None) -> str | None:
    """Xabarda birinchi topilgan (yoqilgan) buzilish turini qaytaradi, yo'q bo'lsa None.
    Admin/ishonchli tekshiruvi chaqiruvchida. Flood va takror hisoblagichlari shu yerda yangilanadi."""
    now = now or time.monotonic()
    text = (getattr(msg, "text", None) or getattr(msg, "caption", None) or "")
    key = (chat_id, uid)

    fl = _flood.setdefault(key, deque())
    fl.append(now)
    while fl and fl[0] < now - FLOOD_WINDOW:
        fl.popleft()
    norm = re.sub(r"\s+", " ", text.lower()).strip()
    rp = _repeat.setdefault(key, deque())
    rp.append((now, norm))
    while rp and rp[0][0] < now - REPEAT_WINDOW:
        rp.popleft()
    repeats = sum(1 for _, t in rp if t == norm) if len(norm) >= 5 else 0

    checks: list[tuple[str, bool]] = []
    if cfg_on(chat_id, "ap_flood"):
        checks.append(("flood", len(fl) >= FLOOD_COUNT))
    if cfg_on(chat_id, "ap_repeat"):
        checks.append(("repeat", repeats >= REPEAT_COUNT))
    if cfg_on(chat_id, "ap_forward"):
        checks.append(("forward", bool(getattr(msg, "forward_origin", None) or getattr(msg, "forward_date", None))))

    allow = set(_split_list(cfg(chat_id, "allow_links")))
    links = [m.group(0) for m in _URL_RE.finditer(text)]
    for ent in (list(getattr(msg, "entities", None) or []) + list(getattr(msg, "caption_entities", None) or [])):
        if getattr(ent, "type", "") == "text_link" and getattr(ent, "url", None):
            links.append(ent.url)
    tg_links = [l for l in links if any(h in l.lower() for h in _TG_HOSTS)]
    web_links = [l for l in links if l not in tg_links]
    # Oddiy @mention (odamlar orasidagi murojaat) jazolanmaydi; faqat "...bot" bilan tugaydigan reklama botlari
    # va t.me havolalari (taklif / kanal) tekshiriladi.
    promo_users = [u.lower() for u in _MENTION_RE.findall(text) if u.lower().endswith("bot")]
    tg_targets = [l.lower().rstrip("/").split("/")[-1].lstrip("+") for l in tg_links]
    bad_user = any(u not in allow for u in promo_users) or any(t not in allow for t in tg_targets)
    if cfg_on(chat_id, "ap_links"):
        checks.append(("links", any(not _domain_allowed(_host(l), allow) for l in web_links)))
    if cfg_on(chat_id, "ap_usernames"):
        checks.append(("usernames", (bool(tg_links) or bool(promo_users)) and bad_user))

    low = text.lower()
    allowed_words = _split_list(cfg(chat_id, "allow_words"))
    exempt_text = any(w in low for w in allowed_words)
    if cfg_on(chat_id, "ap_ads") and not exempt_text:
        checks.append(("ads", any(w in low for w in _split_list(cfg(chat_id, "ads_words")))))
    if cfg_on(chat_id, "ap_words") and not exempt_text:
        checks.append(("words", any(w in low for w in _split_list(cfg(chat_id, "bad_words")))))

    for kind, hit in checks:
        if hit:
            return kind
    return None


def protection_action(chat_id: int, kind: str) -> str:
    return cfg(chat_id, f"apa_{kind}")


# ---------- 2-modul: majburiy obuna (guruhga xos) ----------

async def missing_subs(bot: Bot, chat_id: int, uid: int) -> list:
    """Foydalanuvchi obuna bo'lmagan kanallar. Tekshirib bo'lmasa, o'sha kanal o'tkazib yuboriladi (adminga xabar)."""
    rows = gdb.list_required(chat_id)
    if not rows or not cfg_on(chat_id, "sub_on"):
        return []
    key = (chat_id, uid)
    if _sub_cache.get(key, 0) > time.monotonic():
        return []
    missing = []
    for r in rows:
        res = await sub.is_member(bot, r["req_id"], uid)
        if res is None:
            await _warn_sub_admins(bot, chat_id, r["title"])
        elif res is False:
            missing.append(r)
    if not missing:
        _sub_cache[key] = time.monotonic() + SUB_CACHE_TTL
    return missing


async def _warn_sub_admins(bot: Bot, chat_id: int, title: str) -> None:
    now = time.monotonic()
    if _sub_warned.get(chat_id, 0) > now:
        return
    _sub_warned[chat_id] = now + 6 * 3600
    text = (f"⚠️ Guruhdagi majburiy obuna «{escape(title)}» kanalini tekshirib bo'lmadi. "
            "Bot o'sha kanalda administrator ekanini tekshiring. Shu vaqtgacha bu kanal bo'yicha "
            "foydalanuvchilar to'sib qo'yilmaydi.")
    for aid in common.ADMIN_IDS:
        try:
            await bot.send_message(aid, text)
        except TelegramAPIError:
            pass


# ---------- 8-modul: CAPTCHA ----------

def make_math() -> tuple[str, str, list[str]]:
    """(savol, to'g'ri javob, 4 ta variant) — aralashtirilgan."""
    a, b = random.randint(2, 19), random.randint(2, 19)
    answer = a + b
    options = {answer}
    while len(options) < 4:
        options.add(max(1, answer + random.choice([-4, -3, -2, -1, 1, 2, 3, 4, 5, 10])))
    shuffled = [str(x) for x in options]
    random.shuffle(shuffled)
    return f"{a} + {b} = ?", str(answer), shuffled


def captcha_text(uid: int, name: str, chat_id: int, question: str = "") -> str:
    text = cfg(chat_id, "cp_text").replace("{name}", mention(uid, name))
    if question:
        text += f"\n\n🧮 <b>{escape(question)}</b>"
    return text


def captcha_markup(kind: str, chat_id: int, uid: int, options: list[str] | None, cp_type: str):
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    if cp_type == "math" and options:
        row = [ibtn(text=o, callback_data=f"gg:ch:{kind}:{chat_id}:{uid}:{o}") for o in options]
        return InlineKeyboardMarkup(inline_keyboard=[row[:2], row[2:]])
    btn = ibtn(text="✅ Men odamman", callback_data=f"gg:ok:{kind}:{chat_id}:{uid}")
    return InlineKeyboardMarkup(inline_keyboard=[[btn]])


async def start_group_captcha(bot: Bot, chat_id: int, user, title: str) -> None:
    """Yangi a'zoni cheklaydi va tekshiruv tugmasini chiqaradi."""
    uid = user.id
    name = user.full_name
    try:
        await restrict(bot, chat_id, uid, 0)
    except TelegramAPIError as e:
        log.warning("captcha: cheklab bo'lmadi (%s): %s", chat_id, e)
        return
    cp_type = cfg(chat_id, "cp_type")
    question, answer, options = ("", "ok", None)
    if cp_type == "math":
        question, answer, options = make_math()
    secs = cfg_int(chat_id, "cp_time")
    text = captcha_text(uid, name, chat_id, question)
    try:
        msg = await bot.send_message(chat_id, text, reply_markup=captcha_markup("c", chat_id, uid, options, cp_type))
    except TelegramAPIError as e:
        log.warning("captcha xabari yuborilmadi: %s", e)
        return
    gdb.put_pending("c", chat_id, uid, answer=answer, msg_id=msg.message_id,
                    expires_at=time.time() + secs, status="pending")
    gdb.log(chat_id, "captcha_sent", uid)


async def captcha_passed(bot: Bot, kind: str, chat_id: int, uid: int, name: str) -> None:
    """Tekshiruvdan o'tdi: guruhda yozish ruxsati qaytadi (c) yoki qo'shilish tasdiqlanadi (j)."""
    row = gdb.get_pending(kind, chat_id, uid)
    if row is None or row["status"] != "pending":
        return
    gdb.set_pending_status(kind, chat_id, uid, "passed")
    if kind == "c":
        await unrestrict(bot, chat_id, uid)
        if row["msg_id"]:
            await _delete(bot, chat_id, row["msg_id"])
        gdb.log(chat_id, "captcha_passed", uid)
        await send_welcome(bot, chat_id, uid, name)
    else:
        await _approve_join(bot, chat_id, uid, row["dm_chat_id"])
        gdb.log(chat_id, "captcha_passed_join", uid)


async def captcha_failed(bot: Bot, kind: str, chat_id: int, uid: int, reason: str = "vaqt tugadi") -> None:
    row = gdb.get_pending(kind, chat_id, uid)
    if row is None or row["status"] != "pending":
        return
    gdb.set_pending_status(kind, chat_id, uid, "failed")
    if kind == "c":
        if row["msg_id"]:
            await _delete(bot, chat_id, row["msg_id"])
        fail = cfg(chat_id, "cp_fail")
        gdb.log(chat_id, "captcha_failed", uid, reason)
        if fail == "KICK":
            await kick(bot, chat_id, uid)
        elif fail == "BAN":
            await ban(bot, chat_id, uid, 0)
        # MUTE: cheklov saqlanadi (foydalanuvchi o'qiy oladi, yoza olmaydi)
        await send_notice(bot, chat_id, f"🚫 <a href=\"tg://user?id={uid}\">foydalanuvchi</a>: tekshiruv o'tilmadi "
                                       f"({reason}). Jazo: {fail}.", ttl=60)
    else:
        try:
            await bot.decline_chat_join_request(chat_id, uid)
        except TelegramAPIError:
            pass
        gdb.set_pending_status(kind, chat_id, uid, "declined")
        gdb.log(chat_id, "join_declined", uid, reason)


async def _delete(bot: Bot, chat_id: int, msg_id: int) -> None:
    try:
        await bot.delete_message(chat_id, msg_id)
    except TelegramAPIError:
        pass


# ---------- 5-modul: qo'shilish so'rovlari ----------

async def on_join_request(bot: Bot, chat_id: int, chat_title: str, uid: int, name: str, dm_chat_id: int) -> str:
    """Yangi so'rov: saqlanadi. Qoidaga ko'ra tasdiqlanadi, CAPTCHA yuboriladi yoki qo'lda kutadi.
    Qaytaradi: pending | limit | no_rights | captcha | blocked | approved."""
    now = time.time()
    gdb.upsert_chat(chat_id, chat_title, 0, True)
    # Qo'lda navbat: muddatsiz (expires_at=0). Faqat CAPTCHA yoki bloklangan so'rovlarga muddat beriladi.
    gdb.put_pending("j", chat_id, uid, status="pending", dm_chat_id=dm_chat_id, created=now, expires_at=0)
    if not cfg_on(chat_id, "jr_on"):
        return "pending"
    limit = cfg_int(chat_id, "jr_limit")
    if limit and gdb.approved_since(chat_id, _day_start()) >= limit:
        return "limit"
    rights = await bot_rights(bot, chat_id)
    if not rights.get("invite"):
        return "no_rights"
    if cfg_on(chat_id, "jr_captcha"):
        cp_type = cfg(chat_id, "cp_type")
        question, answer, options = ("", "ok", None)
        if cp_type == "math":
            question, answer, options = make_math()
        try:
            await bot.send_message(dm_chat_id, captcha_text(uid, name, chat_id, question),
                                   reply_markup=captcha_markup("j", chat_id, uid, options, cp_type))
        except TelegramAPIError:
            # Foydalanuvchi botga /start bermagan: CAPTCHA yetib bormaydi. Tasdiqlanmaydi, muddat tugasa rad etiladi.
            gdb.put_pending("j", chat_id, uid, status="pending", answer="blocked", dm_chat_id=dm_chat_id,
                            expires_at=now + JOIN_TTL, created=now)
            return "blocked"
        gdb.put_pending("j", chat_id, uid, status="pending", answer=answer, dm_chat_id=dm_chat_id,
                        expires_at=now + cfg_int(chat_id, "cp_time"), created=now)
        return "captcha"
    await _approve_join(bot, chat_id, uid, dm_chat_id)
    return "approved"


def _day_start() -> float:
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


async def _approve_join(bot: Bot, chat_id: int, uid: int, dm_chat_id: int) -> bool:
    try:
        await bot.approve_chat_join_request(chat_id, uid)
    except TelegramAPIError as e:
        log.warning("so'rov tasdiqlanmadi (%s/%s): %s", chat_id, uid, e)
        gdb.set_pending_status("j", chat_id, uid, "expired")
        return False
    gdb.set_pending_status("j", chat_id, uid, "approved")
    gdb.log(chat_id, "join_approved", uid)
    if dm_chat_id:
        try:
            await bot.send_message(dm_chat_id, "✅ Guruhga qo'shilish so'rovingiz qabul qilindi.")
        except TelegramAPIError:
            pass
    return True


async def approve_waiting(bot: Bot, chat_id: int, limit: int = 0) -> int:
    """Tekshiruvsiz kutayotgan so'rovlarni tasdiqlaydi (limit=0 — hammasi). CAPTCHA kutayotganlar o'tkazib yuboriladi."""
    done = 0
    for row in gdb.list_pending_joins(chat_id):
        if row["answer"]:       # CAPTCHA jarayonida
            continue
        if limit and done >= limit:
            break
        if await _approve_join(bot, chat_id, row["user_id"], row["dm_chat_id"]):
            done += 1
    return done


# ---------- 9-modul: xush kelibsiz ----------

def _buttons_from(raw: str):
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    rows = []
    for line in (raw or "").splitlines():
        if " - " not in line:
            continue
        label, url = (x.strip() for x in line.split(" - ", 1))
        if label and url.lower().startswith(("http://", "https://")):
            rows.append([ibtn(text=label[:64], url=url)])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


async def send_welcome(bot: Bot, chat_id: int, uid: int, name: str) -> None:
    if not cfg_on(chat_id, "wc_on"):
        return
    row = gdb.get_chat(chat_id)
    title = row["title"] if row else ""
    text = cfg(chat_id, "wc_text").replace("{name}", mention(uid, name)).replace("{group}", escape(title))
    markup = _buttons_from(cfg(chat_id, "wc_buttons"))
    photo = cfg(chat_id, "wc_photo")
    try:
        if photo:
            msg = await bot.send_photo(chat_id, photo, caption=text, reply_markup=markup)
        else:
            msg = await bot.send_message(chat_id, text, reply_markup=markup, disable_web_page_preview=True)
    except TelegramAPIError as e:
        log.warning("xush kelibsiz xabari yuborilmadi: %s", e)
        return
    secs = cfg_int(chat_id, "wc_del")
    if secs > 0:
        gdb.add_job(chat_id, msg.message_id, secs)


async def send_left(bot: Bot, chat_id: int, uid: int, name: str) -> None:
    if not cfg_on(chat_id, "wc_left_on"):
        return
    text = cfg(chat_id, "wc_left_text").replace("{name}", mention(uid, name))
    try:
        await bot.send_message(chat_id, text)
    except TelegramAPIError:
        pass


# ---------- fon vazifa: rejalashtirilgan o'chirish, muddati tugagan tekshiruvlar ----------

async def run_due(bot: Bot, now: float | None = None) -> None:
    now = now or time.time()
    for job in gdb.due_jobs(now):
        await _delete(bot, job["chat_id"], job["msg_id"])
        gdb.del_job(job["id"])
    for row in gdb.due_pending("c", now):
        await captcha_failed(bot, "c", row["chat_id"], row["user_id"], "vaqt tugadi")
    for row in gdb.due_pending("j", now):
        await captcha_failed(bot, "j", row["chat_id"], row["user_id"], "vaqt tugadi")


async def loop(bot: Bot) -> None:
    """Har 10 soniyada: o'chirish navbati va muddati tugagan tekshiruvlar."""
    # Bot yangilanganda (eski admin menyusi bo'lishi mumkin) barcha ma'lum guruhlarda admin buyruqlarini qayta o'rnatamiz
    for row in gdb.list_chats():
        await set_admin_commands(bot, row["chat_id"])
    while True:
        try:
            await run_due(bot)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("guard: fon vazifada xato")
        await asyncio.sleep(10)


# ---------- bot admin bo'lganda: to'liq yo'riqnoma ----------

ADMIN_COMMANDS = [
    ("obuna", "Majburiy obuna kanali qo'shish: /obuna @kanal (yoki kanal postini forward qilib reply)"),
    ("obunaolib", "Majburiy obuna kanalini olib tashlash: /obunaolib @kanal"),
    ("mute", "Javob berilgan odamni yozishdan cheklash: /mute 2h"),
    ("unmute", "Cheklovni olib tashlash"),
    ("ban", "Guruhdan chiqarish (abadiy yoki muddatli): /ban 1d"),
    ("unban", "Qaytarish (ban olib tashlash)"),
    ("kick", "Chiqarib yuborish (qayta kirishga ruxsat)"),
    ("warn", "Ogohlantirish berish"),
    ("unwarn", "Ogohlantirishni bekor qilish"),
    ("trust", "Ishonchli a'zo qilish (himoyadan ozod)"),
    ("untrust", "Ishonchlilikni olib tashlash"),
    ("buyruqlar", "Buyruqlar ro'yxati"),
    ("newphoto", "Guruhga yangi rasm qo'yish"),
]


def explanation_text(title: str) -> str:
    return (
        f"🤖 <b>PRO Yordamchi «{escape(title)}» guruhida ishga tushdi</b>\n\n"
        "<b>Qanday ishlaydi:</b>\n"
        "• Odamning xabariga <b>Reply</b> qiling, keyin buyruq yozing.\n"
        "• Masalan: <code>/mute 2h</code> — 2 soatga yozishni cheklaydi, "
        "o'sha odamga guruhda xabar boradi va u yoza olmaydi.\n"
        "• Vaqt yozilmasa (<code>/mute</code>), tugmalar chiqadi.\n"
        "• Vaqt birliklari: <code>30m</code> daqiqa, <code>2h</code> soat, <code>1d</code> kun. "
        "Birlik yozilmasa daqiqa hisoblanadi.\n"
        "• Buyruqlar ro'yxati: «/» tugmasini bosing (faqat adminlarga ko'rinadi).\n\n"
        "<b>Buyruqlar:</b>\n"
        "<code>/obuna @kanal</code> · <code>/obunaolib @kanal</code> — majburiy obuna kanali\n"
        "<code>/mute</code> · <code>/unmute</code> · <code>/ban</code> · <code>/unban</code> · "
        "<code>/kick</code> · <code>/warn</code> · <code>/unwarn</code> · <code>/trust</code> · <code>/untrust</code>\n\n"
        "<b>Himoya va sozlamalar:</b> botga <b>shaxsiy chatda</b> /guruh yozing. Majburiy obuna, anti-spam, "
        "qo'shilish so'rovlari, CAPTCHA va xush kelibsiz shu yerda sozlanadi.\n\n"
        "Botga kerakli huquqlar: Xabarlarni o'chirish, A'zolarni cheklash, Foydalanuvchilarni taklif qilish."
    )


def rights_warning(rights: dict) -> str:
    miss = missing_rights(rights)
    if not miss:
        return ""
    return "\n\n⚠️ Hali berilmagan huquqlar: " + ", ".join(miss) + ". Bularsiz ba'zi funksiyalar ishlamaydi."


async def set_admin_commands(bot: Bot, chat_id: int) -> None:
    from aiogram.types import BotCommand, BotCommandScopeChatAdministrators
    try:
        await bot.set_my_commands(
            [BotCommand(command=c, description=d[:250]) for c, d in ADMIN_COMMANDS],
            scope=BotCommandScopeChatAdministrators(chat_id=chat_id),
        )
    except TelegramAPIError as e:
        log.warning("guruh buyruqlari o'rnatilmadi (%s): %s", chat_id, e)


# ---------- sozlama ekrani uchun: kanal qo'shish ----------

async def resolve_channel(bot: Bot, ref) -> tuple[dict | None, str]:
    """ref: chat id (int) yoki '@username'. Qaytaradi: ({req_id, title, url}, '') yoki (None, xato matni)."""
    try:
        chat = await bot.get_chat(ref)
    except TelegramAPIError:
        return None, "Kanal topilmadi. Botni kanalga administrator qiling va qayta urinib ko'ring."
    try:
        me = await bot.get_chat_member(chat.id, bot.id)
    except TelegramAPIError:
        return None, "Bot bu kanalda emas. Avval botni administrator qiling."
    if me.status not in ("administrator", "creator"):
        return None, "Bot bu kanalda administrator emas. Avval botni administrator qiling."
    url = f"https://t.me/{chat.username}" if getattr(chat, "username", None) else ""
    if not url:
        try:
            url = await bot.export_chat_invite_link(chat.id)
        except TelegramAPIError:
            url = ""
    return {"req_id": chat.id, "title": chat.title or str(chat.id), "url": url}, ""
