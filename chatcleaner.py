"""CHATCLEANER: guruhlarni toza ushlaydi va rasmsiz chatlarga avtomatik avatar qo'yadi.

Qanday ishlaydi (oddiy qilib):
1. Botni guruhga qo'shib ADMIN qiling («Xabarlarni o'chirish» va «Guruh ma'lumotlarini o'zgartirish» huquqlari bilan).
2. Shundan keyin kimdir guruhga KIRSA yoki CHIQSA, Telegramning «... qo'shildi / ... chiqib ketdi» xizmat xabari
   darhol o'chiriladi (hech qanday kutish yo'q: bu xabar boshqa tekshiruvlardan OLDIN, birinchi bo'lib qayta ishlanadi).
3. Bot admin bo'lgan paytda guruhda rasm yo'q bo'lsa, guruh NOMI yozilgan chiroyli rasm avtomatik qo'yiladi.
   Rasm bor bo'lsa tegilmaydi.
4. Guruh adminlari /newphoto yozsa, yangi rasm (boshqa fon, bir xil yozuv uslubi) qo'yiladi.
5. Bot adminlari statistikani admin paneldagi «🧹 CHATCLEANER» bo'limida (yoki /chatcleaner) ko'radi.

Hamma narsa bazaning alohida jadvallarida (cc_chats, cc_daily): boshqa jadvallarga tegmaydi.
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from aiogram import BaseMiddleware, Bot, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.filters import Command
from aiogram.types import BotCommand, BotCommandScopeAllChatAdministrators, BufferedInputFile, ChatMemberUpdated, Message

import chatphoto
import db
from common import is_admin

router = Router()

GROUPS = ("group", "supergroup")
ANON_ADMIN_ID = 1087968824          # «anonim admin» sifatida yozilgan xabarlarning from_user.id si
_TZ = timezone(timedelta(hours=5))   # Toshkent

# tezkor holat (xabar o'chirishda bazaga umuman murojaat qilinmaydi)
_STATE = {"on": True}
_OFF: set[int] = set()       # admin o'chirib qo'ygan chatlar
_NODEL: set[int] = set()     # bot xabar o'chirishga huquqi yo'qligini bilgan chatlar
_LAST_NP: dict[int, float] = {}


# ---------------------------------------------------------------------------------------------
# baza
# ---------------------------------------------------------------------------------------------

def init() -> None:
    db.conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS cc_chats(
            chat_id INTEGER PRIMARY KEY, title TEXT DEFAULT '', ctype TEXT DEFAULT '', username TEXT DEFAULT '',
            enabled INTEGER DEFAULT 1, status TEXT DEFAULT '', can_delete INTEGER DEFAULT 0, can_photo INTEGER DEFAULT 0,
            photo TEXT DEFAULT '', added_ts INTEGER DEFAULT 0, removed_ts INTEGER DEFAULT 0,
            joins INTEGER DEFAULT 0, leaves INTEGER DEFAULT 0, photos INTEGER DEFAULT 0, fails INTEGER DEFAULT 0,
            last_ts INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS cc_daily(
            day TEXT NOT NULL, chat_id INTEGER NOT NULL, kind TEXT NOT NULL, n INTEGER DEFAULT 0,
            PRIMARY KEY(day, chat_id, kind));
        """
    )
    db.conn.commit()
    load_flags()


def load_flags() -> None:
    _STATE["on"] = db.get_text("cc_on", "1") == "1"
    _OFF.clear()
    _NODEL.clear()
    for r in db.conn.execute("SELECT chat_id, enabled, status, can_delete FROM cc_chats"):
        if not r["enabled"]:
            _OFF.add(r["chat_id"])
        if r["status"] == "administrator" and not r["can_delete"]:
            _NODEL.add(r["chat_id"])


def today() -> str:
    return datetime.now(_TZ).strftime("%Y-%m-%d")


def bump(chat_id: int, kind: str, n: int = 1) -> None:
    col = {"join": "joins", "leave": "leaves", "photo_auto": "photos", "photo_cmd": "photos", "fail": "fails"}.get(kind)
    try:
        db.conn.execute(
            "INSERT INTO cc_daily(day,chat_id,kind,n) VALUES(?,?,?,?) "
            "ON CONFLICT(day,chat_id,kind) DO UPDATE SET n=n+excluded.n", (today(), chat_id, kind, n))
        if col:
            db.conn.execute(f"UPDATE cc_chats SET {col}={col}+?, last_ts=? WHERE chat_id=?", (n, int(time.time()), chat_id))
        db.conn.commit()
    except Exception:
        logging.exception("chatcleaner: statistika yozilmadi")


def upsert_chat(chat, status: str, can_delete: bool, can_photo: bool) -> None:
    now = int(time.time())
    db.conn.execute(
        "INSERT INTO cc_chats(chat_id,title,ctype,username,status,can_delete,can_photo,added_ts,last_ts) VALUES(?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title, ctype=excluded.ctype, username=excluded.username, "
        "status=excluded.status, can_delete=excluded.can_delete, can_photo=excluded.can_photo, "
        "removed_ts=CASE WHEN excluded.status IN ('left','kicked') THEN ? ELSE 0 END, last_ts=excluded.last_ts",
        (chat.id, chat.title or "", chat.type, chat.username or "", status, int(can_delete), int(can_photo), now, now, now))
    db.conn.commit()
    if status == "administrator" and not can_delete:
        _NODEL.add(chat.id)
    else:
        _NODEL.discard(chat.id)


def set_photo_state(chat_id: int, state: str) -> None:
    db.conn.execute("UPDATE cc_chats SET photo=? WHERE chat_id=?", (state, chat_id))
    db.conn.commit()


def set_enabled(chat_id: int, on: bool) -> None:
    db.conn.execute("UPDATE cc_chats SET enabled=? WHERE chat_id=?", (int(on), chat_id))
    db.conn.commit()
    (_OFF.discard if on else _OFF.add)(chat_id)


def set_global(on: bool) -> None:
    db.set_text("cc_on", "1" if on else "0")
    _STATE["on"] = on


def is_on() -> bool:
    return _STATE["on"]


# ---------------------------------------------------------------------------------------------
# eng tez yo'l: kirdi/chiqdi xabarini o'chirish (boshqa middleware'lardan oldin)
# ---------------------------------------------------------------------------------------------

def _is_service(m) -> bool:
    return bool(getattr(m, "new_chat_members", None) or getattr(m, "left_chat_member", None)
                or getattr(m, "new_chat_photo", None) or getattr(m, "delete_chat_photo", None))


async def clean_service(m: Message, bot_id: int | None = None) -> bool:
    """Kirdi/chiqdi xizmat xabarini o'chiradi. Qaytaradi: xabar shu yerda hal qilindimi."""
    chat = m.chat
    if chat.type not in GROUPS or not _is_service(m):
        return False
    if not _STATE["on"] or chat.id in _OFF or chat.id in _NODEL:
        return True                 # o'chirmaymiz, lekin boshqa handlerlarga ham kerak emas
    left = getattr(m, "left_chat_member", None)
    if left is not None and bot_id is not None and left.id == bot_id:
        return True                 # botning o'zi chiqarilgan: o'chirib bo'lmaydi
    try:
        await m.delete()
    except Exception as e:
        text = str(e).lower()
        if "rights" in text or "can't be deleted" in text or "admin" in text or "forbidden" in text:
            _NODEL.add(chat.id)
            db.conn.execute("UPDATE cc_chats SET can_delete=0 WHERE chat_id=?", (chat.id,))
            db.conn.commit()
            bump(chat.id, "fail")
        return True
    if getattr(m, "new_chat_members", None):
        bump(chat.id, "join", len(m.new_chat_members))
    elif getattr(m, "left_chat_member", None) is not None:
        bump(chat.id, "leave")
    return True


class FastClean(BaseMiddleware):
    """Dispatcher'ning BIRINCHI outer middleware'i: obuna/til/pauza tekshiruvlaridan oldin ishlaydi."""

    async def __call__(self, handler, event, data):
        if isinstance(event, Message) and event.chat.type in GROUPS and _is_service(event):
            bot = data.get("bot")
            await clean_service(event, getattr(bot, "id", None))
            return None
        return await handler(event, data)


# ---------------------------------------------------------------------------------------------
# bot admin bo'lganda: ro'yxatga olish va rasm qo'yish
# ---------------------------------------------------------------------------------------------

def _rights(member) -> tuple[bool, bool]:
    if member.status == "creator":
        return True, True
    if member.status != "administrator":
        return False, False
    return bool(getattr(member, "can_delete_messages", False)), bool(getattr(member, "can_change_info", False))


async def _set_photo(bot: Bot, chat_id: int, title: str) -> None:
    data = await asyncio.to_thread(chatphoto.render, title)
    await bot.set_chat_photo(chat_id, BufferedInputFile(data, "photo.jpg"))


async def ensure_photo(bot: Bot, chat, can_photo: bool) -> str:
    """Rasm yo'q bo'lsagina avtomatik qo'yadi. Natija holati: had / auto / need_right / fail."""
    try:
        full = await bot.get_chat(chat.id)
    except Exception:
        logging.exception("chatcleaner: get_chat")
        return "fail"
    if getattr(full, "photo", None):
        set_photo_state(chat.id, "had")
        return "had"
    if not can_photo:
        set_photo_state(chat.id, "need_right")
        return "need_right"
    try:
        await _set_photo(bot, chat.id, chat.title or "")
    except Exception as e:
        logging.warning("chatcleaner: rasm qo'yilmadi %s: %s", chat.id, e)
        set_photo_state(chat.id, "fail")
        bump(chat.id, "fail")
        return "fail"
    set_photo_state(chat.id, "auto")
    bump(chat.id, "photo_auto")
    return "auto"


@router.my_chat_member()
async def on_my_status(ev: ChatMemberUpdated, bot: Bot):
    chat = ev.chat
    if chat.type not in (*GROUPS, "channel"):
        raise SkipHandler
    new = ev.new_chat_member
    can_delete, can_photo = _rights(new)
    upsert_chat(chat, new.status, can_delete, can_photo)
    if new.status not in ("administrator", "creator"):
        raise SkipHandler
    state = await ensure_photo(bot, chat, can_photo)
    if chat.type in GROUPS and not can_delete and getattr(ev.old_chat_member, "status", "") != "administrator":
        try:
            msg = await bot.send_message(chat.id, "🧹 Kirdi/chiqdi xabarlarini o'chirish uchun botga «Xabarlarni o'chirish» huquqini bering.")
            asyncio.get_running_loop().call_later(60, lambda: asyncio.ensure_future(_quiet_delete(msg)))
        except Exception:
            pass
    logging.info("chatcleaner: %s (%s) admin, rasm: %s", chat.id, chat.title, state)
    raise SkipHandler            # referal modulining «majburiy kanal» nazorati ham ishlashda davom etadi


async def _quiet_delete(msg) -> None:
    try:
        await msg.delete()
    except Exception:
        pass


# ---------------------------------------------------------------------------------------------
# /newphoto
# ---------------------------------------------------------------------------------------------

async def _may_change(bot: Bot, m: Message) -> bool:
    if m.chat.type == "channel":
        return True                  # kanalga faqat adminlar post yoza oladi
    u = m.from_user
    if m.sender_chat and m.sender_chat.id == m.chat.id:
        return True                  # anonim admin
    if u is None:
        return False
    if u.id == ANON_ADMIN_ID or is_admin(u.id):
        return True
    try:
        return (await bot.get_chat_member(m.chat.id, u.id)).status in ("administrator", "creator")
    except Exception:
        return False


async def new_photo(bot: Bot, m: Message) -> str:
    """/newphoto: qaytaradi foydalanuvchiga ko'rsatiladigan javob matni (None: javob yozilmaydi)."""
    if not await _may_change(bot, m):
        return "Faqat guruh adminlari /newphoto ishlata oladi."
    now = time.time()
    if now - _LAST_NP.get(m.chat.id, 0) < 10:
        return None                  # juda tez: javob yozmaymiz, buyruq xabari jim o'chiriladi
    _LAST_NP[m.chat.id] = now
    try:
        me = await bot.get_chat_member(m.chat.id, bot.id)
    except Exception:
        return "Botning huquqlarini tekshirib bo'lmadi."
    _, can_photo = _rights(me)
    if me.status not in ("administrator", "creator"):
        return "Avval botni admin qiling."
    if not can_photo:
        return "Botga «Guruh ma'lumotlarini o'zgartirish» huquqini bering."
    try:
        await _set_photo(bot, m.chat.id, m.chat.title or "")
    except Exception as e:
        bump(m.chat.id, "fail")
        logging.warning("chatcleaner: /newphoto %s: %s", m.chat.id, e)
        return "Rasm qo'yib bo'lmadi. Bot huquqlarini tekshiring."
    try:
        db.conn.execute("INSERT OR IGNORE INTO cc_chats(chat_id,title,ctype,added_ts) VALUES(?,?,?,?)",
                        (m.chat.id, m.chat.title or "", m.chat.type, int(now)))
        db.conn.commit()
        set_photo_state(m.chat.id, "cmd")
    except Exception:
        logging.exception("chatcleaner: holat")
    bump(m.chat.id, "photo_cmd")
    return "✅ Yangi rasm qo'yildi."


async def _answer_and_tidy(bot: Bot, m: Message, text: str | None) -> None:
    if text is None:
        await _quiet_delete(m)
        return
    try:
        reply = await bot.send_message(m.chat.id, text)
    except Exception:
        return
    await _quiet_delete(m)           # buyruq xabarini ham tozalaymiz (huquq bo'lsa)
    asyncio.get_running_loop().call_later(15, lambda: asyncio.ensure_future(_quiet_delete(reply)))


@router.message(Command("newphoto"))
async def cmd_newphoto(m: Message, bot: Bot):
    if m.chat.type not in GROUPS:
        await m.answer("Bu buyruq guruhda ishlaydi: botni guruhga admin qilib qo'shing va u yerda /newphoto yozing.")
        return
    await _answer_and_tidy(bot, m, await new_photo(bot, m))


@router.channel_post(Command("newphoto"))
async def cmd_newphoto_channel(m: Message, bot: Bot):
    await _answer_and_tidy(bot, m, await new_photo(bot, m))


async def set_group_menu(bot: Bot) -> None:
    """Guruh adminlari uchun «/» menyusida /newphoto ko'rinadi."""
    try:
        await bot.set_my_commands([BotCommand(command="newphoto", description="Guruhga yangi rasm qo'yish")],
                                  scope=BotCommandScopeAllChatAdministrators())
    except Exception:
        logging.exception("chatcleaner: guruh menyusi")


# ---------------------------------------------------------------------------------------------
# statistika (admin panel uchun)
# ---------------------------------------------------------------------------------------------

def _sum(kind_like: str, since: str | None = None, chat_id: int | None = None) -> int:
    q = "SELECT COALESCE(SUM(n),0) FROM cc_daily WHERE kind LIKE ?"
    a: list = [kind_like]
    if since:
        q += " AND day>=?"
        a.append(since)
    if chat_id is not None:
        q += " AND chat_id=?"
        a.append(chat_id)
    return int(db.conn.execute(q, a).fetchone()[0])


def period_counts(chat_id: int | None = None) -> dict:
    d0 = today()
    d7 = (datetime.now(_TZ) - timedelta(days=6)).strftime("%Y-%m-%d")
    out = {}
    for label, since in (("today", d0), ("week", d7), ("all", None)):
        out[label] = {"join": _sum("join", since, chat_id), "leave": _sum("leave", since, chat_id),
                      "photo": _sum("photo%", since, chat_id), "fail": _sum("fail", since, chat_id)}
    return out


def overview() -> dict:
    rows = [dict(r) for r in db.conn.execute("SELECT * FROM cc_chats")]
    adm = [r for r in rows if r["status"] in ("administrator", "creator")]
    return {
        "chats": len(rows),
        "active": sum(1 for r in adm if r["can_delete"] and r["enabled"]),
        "norights": sum(1 for r in adm if not r["can_delete"]),
        "notadmin": sum(1 for r in rows if r["status"] == "member"),
        "removed": sum(1 for r in rows if r["status"] in ("left", "kicked")),
        "off": sum(1 for r in rows if not r["enabled"]),
        "nophoto": sum(1 for r in adm if r["photo"] in ("need_right", "fail")),
        "photo_auto": _sum("photo_auto"), "photo_cmd": _sum("photo_cmd"),
        "periods": period_counts(),
        "top": [dict(r) for r in db.conn.execute(
            "SELECT chat_id,title,joins,leaves FROM cc_chats ORDER BY joins+leaves DESC LIMIT 5") if r["joins"] + r["leaves"] > 0],
    }


def list_chats(page: int, per: int = 8):
    total = db.conn.execute("SELECT COUNT(*) FROM cc_chats").fetchone()[0]
    rows = db.conn.execute("SELECT * FROM cc_chats ORDER BY (status IN ('left','kicked')), last_ts DESC LIMIT ? OFFSET ?",
                           (per, page * per)).fetchall()
    return [dict(r) for r in rows], total


def get_chat_row(chat_id: int):
    r = db.conn.execute("SELECT * FROM cc_chats WHERE chat_id=?", (chat_id,)).fetchone()
    return dict(r) if r else None


async def recheck(bot: Bot, chat_id: int) -> str:
    """Bot huquqlarini qayta o'qiydi (admin paneldagi «Tekshirish»)."""
    try:
        chat = await bot.get_chat(chat_id)
        me = await bot.get_chat_member(chat_id, bot.id)
    except Exception as e:
        return f"Tekshirib bo'lmadi: {e}"[:180]
    cd, cp = _rights(me)
    upsert_chat(chat, me.status, cd, cp)
    return "Huquqlar yangilandi."
