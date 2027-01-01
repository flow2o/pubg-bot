"""AVTO XABAR: ulangan akkaunt nomidan ketma-ket yuborish yoki kanal postini uzatish.

- Bitta akkauntdan bir vaqtda faqat bitta yuborish jarayoni ishlaydi (qulf).
- Har bir yuborishdan OLDIN bazaga 'sending' yozuvi ochiladi: bir siklda bir guruhga ikki marta
  yuborilmaydi (qayta ishga tushganda ham).
- FloodWait: ko'rsatilgan muddat kutiladi (uzun bo'lsa vazifa shu vaqtgacha to'xtab turadi).
- Yozish huquqi yo'qolgan / chiqarilgan guruhlar tarixga yoziladi, ketma-ket xatodan keyin o'chiriladi.
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta
from html import escape
from pathlib import Path


import auto_message as am
import auto_message_db as adb
import db
import userbot
from auto_message_db import DONE, PAUSED, RUNNING
from common import TZ

try:
    from telethon import errors, types as tl
except ImportError:  # pragma: no cover
    errors = tl = None

MEDIA_DIR = db.DATA_DIR / "auto_media"
_acc_locks: dict[int, asyncio.Lock] = {}
_groups_cache: dict[int, tuple[float, list]] = {}
GROUPS_TTL = 120


def acc_lock(uid: int) -> asyncio.Lock:
    return _acc_locks.setdefault(uid, asyncio.Lock())


def _errs(*names):
    return tuple(getattr(errors, n) for n in names if errors is not None and hasattr(errors, n))


AUTH_ERRORS = _errs("AuthKeyUnregisteredError", "SessionRevokedError", "UserDeactivatedError",
                    "UserDeactivatedBanError", "SessionExpiredError")
PERM_ERRORS = _errs("ChatWriteForbiddenError", "UserBannedInChannelError", "ChannelPrivateError",
                    "ChatAdminRequiredError", "ChatRestrictedError", "UserNotParticipantError",
                    "ChatSendMediaForbiddenError", "ChatSendPhotosForbiddenError",
                    "ChatSendVideosForbiddenError", "ChatSendPlainForbiddenError",
                    "PeerIdInvalidError", "ChannelInvalidError", "ChatIdInvalidError",
                    "InputUserDeactivatedError")
PERM_TEXT = {
    "ChatWriteForbiddenError": "bu guruhga yozishga ruxsat yo'q",
    "UserBannedInChannelError": "akkaunt bu guruhda cheklangan",
    "ChannelPrivateError": "guruhga kirish yo'q (chiqarilgan yoki yopilgan)",
    "ChatAdminRequiredError": "faqat adminlar yoza oladi",
    "ChatRestrictedError": "guruhda yozish cheklangan",
    "UserNotParticipantError": "akkaunt guruh a'zosi emas",
    "ChatSendMediaForbiddenError": "guruhda rasm/video yuborish taqiqlangan",
    "ChatSendPhotosForbiddenError": "guruhda rasm yuborish taqiqlangan",
    "ChatSendVideosForbiddenError": "guruhda video yuborish taqiqlangan",
    "ChatSendPlainForbiddenError": "guruhda matn yuborish taqiqlangan",
    "PeerIdInvalidError": "guruh topilmadi",
    "ChannelInvalidError": "guruh topilmadi",
    "ChatIdInvalidError": "guruh topilmadi",
}


class Halt(Exception):
    """Siklni to'xtatadi (vazifa holati bazada saqlangan)."""


# ---------------------------------------------------------------- guruhlar ro'yxati

def can_post(e) -> tuple[bool, str]:
    """Akkaunt shu guruh/kanalga yoza oladimi (Telethon entity maydonlaridan, qo'shimcha so'rovsiz)."""
    if getattr(e, "left", False):
        return False, "akkaunt guruhdan chiqqan"
    if getattr(e, "deactivated", False):
        return False, "guruh o'chirilgan yoki ko'chirilgan"
    if getattr(e, "creator", False):
        return True, ""
    ar = getattr(e, "admin_rights", None)
    if getattr(e, "broadcast", False):
        if ar is not None and getattr(ar, "post_messages", False):
            return True, ""
        return False, "kanalga faqat egasi/admin yoza oladi"
    if ar is not None:
        return True, ""
    for attr in ("banned_rights", "default_banned_rights"):
        br = getattr(e, attr, None)
        if br is not None and getattr(br, "send_messages", False):
            return False, "guruhda yozish cheklangan"
    return True, ""


async def get_groups(uid: int, refresh: bool = False) -> list[dict] | None:
    """Akkauntdagi guruh va kanallar. Akkaunt ulanmagan bo'lsa None."""
    cached = _groups_cache.get(uid)
    if cached and not refresh and time.monotonic() - cached[0] < GROUPS_TTL:
        return cached[1]
    c = await userbot.get_client(uid)
    if c is None:
        return None
    items = []
    async for d in c.iter_dialogs(limit=500):
        if d.is_user or not (d.is_group or d.is_channel):
            continue
        e = d.entity
        ok, why = can_post(e)
        items.append({
            "id": d.id, "title": d.name or str(d.id),
            "username": getattr(e, "username", None) or "",
            "kind": "kanal" if getattr(e, "broadcast", False) else "guruh",
            "can": ok, "why": why, "members": getattr(e, "participants_count", None),
        })
    items.sort(key=lambda x: (not x["can"], x["title"].lower()))
    _groups_cache[uid] = (time.monotonic(), items)
    return items


async def resolve_chat(uid: int, raw: str) -> dict | None:
    """@username yoki havola bo'yicha guruhni topadi."""
    c = await userbot.get_client(uid)
    if c is None:
        return None
    ref = raw.strip()
    for p in ("https://t.me/", "http://t.me/", "t.me/"):
        if ref.startswith(p):
            ref = ref[len(p):]
    ref = ref.split("?")[0].strip("/").lstrip("@")
    if not ref or "/" in ref or ref.startswith("+"):
        return None
    try:
        e = await c.get_entity(ref)
    except Exception:
        return None
    if getattr(e, "first_name", None) is not None:  # oddiy foydalanuvchi
        return None
    ok, why = can_post(e)
    from telethon import utils
    return {"id": utils.get_peer_id(e), "title": getattr(e, "title", ref),
            "username": getattr(e, "username", None) or "",
            "kind": "kanal" if getattr(e, "broadcast", False) else "guruh",
            "can": ok, "why": why, "members": getattr(e, "participants_count", None)}


# ---------------------------------------------------------------- media va yuborish

def media_file(media_type: str, uid: str) -> Path:
    ext = ".jpg" if media_type == "photo" else ".mp4"
    safe = "".join(ch for ch in uid if ch.isalnum() or ch in "-_") or "media"
    return MEDIA_DIR / f"{safe}{ext}"


async def ensure_media(bot, job) -> Path | None:
    """Rasm/video mahalliy keshda bo'lmasa (Render qayta ishga tushsa), bot orqali qayta yuklab oladi."""
    if job["media_type"] not in ("photo", "video"):
        return None
    path = media_file(job["media_type"], job["media_uid"] or job["media_file_id"][:40])
    if path.exists() and path.stat().st_size > 0:
        return path
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    await bot.download(job["media_file_id"], destination=path)
    return path


_TL_NAMES = {"bold": "Bold", "italic": "Italic", "underline": "Underline", "strikethrough": "Strike",
             "spoiler": "Spoiler", "code": "Code", "pre": "Pre", "text_link": "TextUrl",
             "custom_emoji": "CustomEmoji", "blockquote": "Blockquote", "expandable_blockquote": "Blockquote"}


def _tl_entities(raw: list[dict]) -> list:
    """Saqlangan formatlashni Telethon entitylariga o'tkazadi."""
    out = []
    for e in raw:
        kind = e.get("type")
        if kind not in _TL_NAMES:
            continue                       # havola, @mention, #hashtag ni Telegram o'zi taniydi
        kw = {"offset": e["offset"], "length": e["length"]}
        if kind == "text_link":
            kw["url"] = e.get("url") or ""
        elif kind == "pre":
            kw["language"] = e.get("language") or ""
        elif kind == "custom_emoji":
            kw["document_id"] = int(e.get("emoji") or 0)
        elif kind == "expandable_blockquote":
            kw["collapsed"] = True
        out.append(getattr(tl, "MessageEntity" + _TL_NAMES[kind])(**kw))
    return out


def _perm_text(e: Exception) -> str:
    return PERM_TEXT.get(type(e).__name__, type(e).__name__)


async def _deliver(client, target, job, path):
    if job["fwd_msg"]:                                   # kanal posti: "uzatilgan" bo'lib boradi
        src = job["fwd_from"]
        sent = await client.forward_messages(target, job["fwd_msg"], int(src) if src.lstrip("-").isdigit() else src)
        if not sent:
            raise LookupError("post topilmadi")
        return sent
    ents = _tl_entities(am.entities_from_json(job["entities"]))
    if path:
        return await client.send_file(target, str(path), caption=job["text"], formatting_entities=ents,
                                      supports_streaming=True)
    return await client.send_message(target, job["text"], formatting_entities=ents, link_preview=False)


async def _send_one(client, chat, job, path):
    try:
        sent = await _deliver(client, chat["chat_id"], job, path)
        return None, getattr(sent, "id", None), "ok"
    except Exception as e:
        name = type(e).__name__
        if name == "FloodWaitError":
            seconds = int(getattr(e, "seconds", 60))
            return f"Telegram cheklovi: {seconds} soniya kutish", seconds, "flood"
        if name == "ChatForwardsRestrictedError":
            return "kanalda uzatish taqiqlangan", None, "halt"
        if name in ("LookupError", "MessageIdInvalidError"):
            return "kanaldagi post topilmadi (o'chirilgan bo'lishi mumkin)", None, "halt"
        if AUTH_ERRORS and isinstance(e, AUTH_ERRORS):
            return "akkaunt sessiyasi bekor qilingan, akkauntni qayta ulang", None, "auth"
        if PERM_ERRORS and isinstance(e, PERM_ERRORS):
            return _perm_text(e), None, "perm"
        logging.exception("avto xabar: yuborishda xato")
        return f"{name}: {str(e)[:80]}", None, "other"


# ---------------------------------------------------------------- bildirishnoma

async def notify(bot, uid: int, text: str) -> None:
    try:
        await bot.send_message(uid, text)
    except Exception:
        logging.warning("avto xabar: %s ga xabar yuborilmadi", uid)


def _pause(job_id: int, reason: str, actor: int = 0) -> None:
    adb.update_job(job_id, status=PAUSED, pause_reason=reason)
    adb.audit(actor, "auto-pause", job_id, reason)


async def _auto_pause(bot, job, reason: str) -> None:
    _pause(job["id"], reason)
    await notify(bot, job["owner_id"],
                 f"⏸ <b>{escape(job['name'])}</b> to'xtatildi (pauza).\nSabab: {escape(reason)}\n"
                 "Muammoni tuzatib, AVTO XABAR > Boshqaruv orqali davom ettiring.")


async def _wait(job_id: int, seconds: float) -> bool:
    """Interruptible kutish. Vazifa 'ishlamoqda' bo'lib qolsa True, aks holda False."""
    end = time.monotonic() + seconds
    while True:
        j = adb.get_job(job_id)
        if not j or j["status"] != RUNNING:
            return False
        left = end - time.monotonic()
        if left <= 0:
            return True
        await asyncio.sleep(min(1.0, left))


# ---------------------------------------------------------------- sikl

def _midnight_ts() -> int:
    return int(datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


async def run_cycle(bot, job_id: int) -> None:
    job = adb.get_job(job_id)
    if not job or job["status"] != RUNNING:
        return
    async with acc_lock(job["owner_id"]):
        try:
            await _cycle(bot, job_id)
        except Halt:
            pass
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("avto xabar sikli")
            j = adb.get_job(job_id)
            if j and j["status"] == RUNNING:
                adb.update_job(job_id, next_run_ts=adb.now() + 120)  # 2 daqiqadan keyin qayta uriniladi
            db.log_error("auto_message", f"job {job_id}")


async def _cycle(bot, job_id: int) -> None:
    job = adb.get_job(job_id)
    if not job or job["status"] != RUNNING:
        return
    owner = job["owner_id"]

    if not adb.is_allowed(owner):
        await _auto_pause(bot, job, "adminning AVTO XABAR ruxsati bekor qilingan")
        return

    if not job["cycle_active"]:
        adb.update_job(job_id, cycle_no=job["cycle_no"] + 1, cycle_active=1)
        job = adb.get_job(job_id)
    cycle = job["cycle_no"]
    first = True
    while True:
        job = adb.get_job(job_id)
        if not job or job["status"] != RUNNING:
            return                                    # pauza / to'xtatish
        if job["end_ts"] and adb.now() >= job["end_ts"]:
            await _finish(bot, job, cycle, ended="tugash vaqti keldi")
            return
        if not adb.is_allowed(owner):
            await _auto_pause(bot, job, "adminning AVTO XABAR ruxsati bekor qilingan")
            return
        done = adb.done_in_cycle(job_id, cycle)
        pending = [r for r in adb.job_chats(job_id, only_enabled=True) if r["chat_id"] not in done]
        if not pending:
            await _finish(bot, job, cycle)
            return
        if not (job["text"].strip() or job["media_type"]):
            await _auto_pause(bot, job, "xabar mazmuni yo'q")
            return
        if not first:
            if not await _wait(job_id, job["gap_sec"]):
                return
            job = adb.get_job(job_id)
        first = False

        limit = adb.get_int("daily_limit")
        if limit and adb.sent_since(_midnight_ts(), owner) >= limit:
            nxt = int((datetime.now(TZ) + timedelta(days=1)).replace(
                hour=0, minute=1, second=0, microsecond=0).timestamp())
            adb.update_job(job_id, next_run_ts=nxt)
            await notify(bot, owner, f"⏳ <b>{escape(job['name'])}</b>: kunlik limit ({limit} xabar) tugadi. "
                                     f"Davomi {am.fmt_short(nxt)} da.")
            return
        client = await userbot.get_client(owner)
        if client is None:
            if not db.get_session(owner):
                await _auto_pause(bot, job, "akkaunt sessiyasi yo'q, Sozlamalardan akkauntni ulang")
            else:                                      # tarmoq xatosi: keyinroq qayta urinamiz
                adb.update_job(job_id, next_run_ts=adb.now() + 120)
            return
        try:
            path = None if job["fwd_msg"] else await ensure_media(bot, job)
        except Exception:
            logging.exception("avto xabar: media yuklanmadi")
            await _auto_pause(bot, job, "rasm/video faylni yuklab bo'lmadi, xabarni qayta yuboring")
            return

        # pending bo'sh emasligi tekshirilgan; qayta o'qilgan ro'yxatdan birinchisi
        done = adb.done_in_cycle(job_id, cycle)
        pending = [r for r in adb.job_chats(job_id, only_enabled=True) if r["chat_id"] not in done]
        if not pending:
            continue
        chat = pending[0]
        log_id = adb.reserve_send(job_id, cycle, chat["chat_id"], chat["title"])
        if log_id is None:
            continue
        err, extra, kind = await _send_one(client, chat, job, path)

        if kind in ("auth", "halt"):
            adb.drop_log(log_id)
            if kind == "auth":
                userbot.drop_session(owner)
            await _auto_pause(bot, job, err)
            return
        if kind == "flood":
            adb.drop_log(log_id)                       # bu urinish hisobga olinmaydi
            secs = extra + 1
            if secs <= 120:
                if not await _wait(job_id, secs):
                    return
            else:
                adb.update_job(job_id, next_run_ts=adb.now() + secs)
                await notify(bot, owner, f"⏳ <b>{escape(job['name'])}</b>: Telegram cheklovi, "
                                         f"{secs // 60} daqiqa kutiladi, so'ng davom etadi.")
                return
            continue

        if kind == "ok":
            adb.finish_send(log_id, True, msg_id=extra)
            adb.chat_result(job_id, chat["chat_id"], True)
        else:
            adb.finish_send(log_id, False, err)
            if kind == "perm":
                streak = adb.chat_result(job_id, chat["chat_id"], False, err)
                if streak >= adb.get_int("disable_after"):
                    adb.set_chat_enabled(job_id, chat["chat_id"], False)
                    await notify(bot, owner, f"⛔ <b>{escape(chat['title'])}</b> guruhi "
                                             f"<b>{escape(job['name'])}</b> dan o'chirildi: {streak} marta ketma-ket "
                                             f"xato ({escape(err)}).\nSababni tuzatib, qayta yoqishingiz mumkin.")
            else:
                adb.chat_result(job_id, chat["chat_id"], False, err)
                adb.conn.execute("UPDATE auto_message_chats SET fail_streak=0 WHERE job_id=? AND chat_id=?",
                                 (job_id, chat["chat_id"]))
                adb.conn.commit()


async def _finish(bot, job, cycle: int, ended: str = "") -> None:
    """Sikl tugadi: statistika, keyingi sikl vaqti yoki vazifani yakunlash."""
    job_id = job["id"]
    st = adb.cycle_stats(job_id, cycle)
    now = adb.now()
    final = ""
    nxt = 0
    if ended:
        final = ended
    elif not job["repeat"]:
        final = "bir martalik yuborish tugadi"
    elif job["max_cycles"] and cycle >= job["max_cycles"]:
        final = f"{job['max_cycles']} ta sikl bajarildi"
    else:
        nxt = now + job["interval_min"] * 60          # interval sikl TUGAGANIDAN keyin boshlanadi
        if job["end_ts"] and nxt > job["end_ts"]:
            final = "tugash vaqtigacha keyingi sikl sig'madi"
    if final:
        adb.update_job(job_id, status=DONE, cycle_active=0, last_run_ts=now, next_run_ts=0)
        adb.audit(0, "done", job_id, final)
    else:
        adb.update_job(job_id, cycle_active=0, last_run_ts=now, next_run_ts=nxt)
    if adb.get_setting("notify_done") == "1":
        txt = (f"📤 <b>{escape(job['name'])}</b> — {cycle}-sikl tugadi\n"
               f"✅ Yuborildi: <b>{st['ok']}</b> · ❌ Xato: <b>{st['err']}</b>\n")
        txt += f"🏁 Vazifa yakunlandi: {escape(final)}" if final else f"⏭ Keyingi sikl: <b>{am.fmt_short(nxt)}</b>"
        await notify(bot, job["owner_id"], txt)


# ---------------------------------------------------------------- sinov

async def send_test(bot, job_id: int, chat_id: int) -> tuple[bool, str]:
    """Akkaunt nomidan BITTA tanlangan guruhga sinov xabari yuboradi."""
    job = adb.get_job(job_id)
    chat = next((r for r in adb.job_chats(job_id) if r["chat_id"] == chat_id), None)
    if not job or not chat:
        return False, "guruh topilmadi"
    if not (job["text"].strip() or job["media_type"]):
        return False, "avval xabar yarating"
    client = await userbot.get_client(job["owner_id"])
    if client is None:
        return False, "akkaunt ulanmagan: Sozlamalardan ulang"
    try:
        path = None if job["fwd_msg"] else await ensure_media(bot, job)
    except Exception:
        logging.exception("avto xabar: media faylni yuklab bo'lmadi")
        return False, "rasm/video faylni yuklab bo'lmadi"
    err, extra, kind = await _send_one(client, chat, job, path)
    if kind == "ok":
        adb.log_test(job_id, chat_id, chat["title"], True, msg_id=extra)
        return True, ""
    adb.log_test(job_id, chat_id, chat["title"], False, err)
    return False, err
