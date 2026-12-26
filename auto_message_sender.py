"""AVTO XABAR: Telegram akkaunti (Telethon) orqali ketma-ket yuborish.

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
_net_fail: dict[int, int] = {}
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
    if not job["media_type"]:
        return None
    path = media_file(job["media_type"], job["media_uid"] or job["media_file_id"][:40])
    if path.exists() and path.stat().st_size > 0:
        return path
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    await bot.download(job["media_file_id"], destination=path)
    return path


def _tl_entities(raw: list[dict]):
    out = []
    for e in raw:
        t, o, n = e["type"], e["offset"], e["length"]
        if t == "bold":
            out.append(tl.MessageEntityBold(o, n))
        elif t == "italic":
            out.append(tl.MessageEntityItalic(o, n))
        elif t == "underline":
            out.append(tl.MessageEntityUnderline(o, n))
        elif t == "strikethrough":
            out.append(tl.MessageEntityStrike(o, n))
        elif t == "spoiler":
            out.append(tl.MessageEntitySpoiler(o, n))
        elif t == "code":
            out.append(tl.MessageEntityCode(o, n))
        elif t == "pre":
            out.append(tl.MessageEntityPre(o, n, e.get("language") or ""))
        elif t == "text_link" and e.get("url"):
            out.append(tl.MessageEntityTextUrl(o, n, e["url"]))
        elif t == "url":
            out.append(tl.MessageEntityUrl(o, n))
        elif t == "blockquote":
            out.append(tl.MessageEntityBlockquote(o, n))
        elif t == "expandable_blockquote":
            out.append(tl.MessageEntityBlockquote(o, n, collapsed=True))
        elif t == "custom_emoji" and e.get("emoji"):
            out.append(tl.MessageEntityCustomEmoji(o, n, int(e["emoji"])))
        elif t == "mention":
            out.append(tl.MessageEntityMention(o, n))
        elif t == "hashtag":
            out.append(tl.MessageEntityHashtag(o, n))
        elif t == "cashtag":
            out.append(tl.MessageEntityCashtag(o, n))
        elif t == "bot_command":
            out.append(tl.MessageEntityBotCommand(o, n))
        elif t == "email":
            out.append(tl.MessageEntityEmail(o, n))
        elif t == "phone_number":
            out.append(tl.MessageEntityPhone(o, n))
    return out


async def _deliver(c, target, job, path):
    ents = _tl_entities(am.entities_from_json(job["entities"]))
    if job["media_type"]:
        return await c.send_file(target, str(path), caption=job["text"], formatting_entities=ents,
                                 supports_streaming=job["media_type"] == "video")
    return await c.send_message(target, job["text"], formatting_entities=ents, link_preview=False)


def _perm_text(e: Exception) -> str:
    return PERM_TEXT.get(type(e).__name__, type(e).__name__)


async def _send_one(c, chat, job, path):
    """(xato matni yoki None, xabar_id, tur) — tur: ok | flood | slow | perm | other."""
    target = chat["chat_id"]
    try:
        try:
            sent = await _deliver(c, target, job, path)
        except ValueError:  # entity keshda yo'q: username orqali urinib ko'ramiz
            if not chat["username"]:
                return "guruh topilmadi (akkaunt chiqib ketgan bo'lishi mumkin)", None, "perm"
            sent = await _deliver(c, await c.get_input_entity(chat["username"]), job, path)
        return None, getattr(sent, "id", None), "ok"
    except errors.FloodWaitError as e:
        return f"Telegram cheklovi: {e.seconds} soniya kutish", e.seconds, "flood"
    except errors.SlowModeWaitError as e:
        return f"sekin rejim: {e.seconds} soniyadan keyin", None, "slow"
    except AUTH_ERRORS:
        raise
    except PERM_ERRORS as e:
        return _perm_text(e), None, "perm"
    except Exception as e:
        logging.exception("avto xabar: yuborishda xato")
        return f"{type(e).__name__}: {str(e)[:80]}", None, "other"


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
    reason = userbot.unavailable_reason()
    if reason:
        await _auto_pause(bot, job, reason)
        return
    if not db.get_session(owner):
        await _auto_pause(bot, job, "akkaunt ulanmagan yoki sessiya tugagan")
        return
    c = await userbot.get_client(owner)
    if c is None:
        if not db.get_session(owner):
            await _auto_pause(bot, job, "akkaunt sessiyasi tugagan, qayta ulang")
            return
        _net_fail[job_id] = _net_fail.get(job_id, 0) + 1   # tarmoq xatosi bo'lishi mumkin
        if _net_fail[job_id] >= 5:
            _net_fail.pop(job_id, None)
            await _auto_pause(bot, job, "akkauntga ulanib bo'lmayapti (5 urinish)")
        else:
            adb.update_job(job_id, next_run_ts=adb.now() + 120)
        return
    _net_fail.pop(job_id, None)

    if not job["cycle_active"]:
        adb.update_job(job_id, cycle_no=job["cycle_no"] + 1, cycle_active=1)
        job = adb.get_job(job_id)
    cycle = job["cycle_no"]
    try:
        await c.get_dialogs(limit=300)    # chatlarni tanib olish uchun
    except Exception:
        logging.warning("avto xabar: dialoglarni yangilab bo'lmadi")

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
        try:
            path = await ensure_media(bot, job)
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
        try:
            err, extra, kind = await _send_one(c, chat, job, path)
        except AUTH_ERRORS:
            adb.drop_log(log_id)
            userbot.drop_session(owner)
            adb.account_mark(owner, state="expired")
            await _auto_pause(bot, adb.get_job(job_id), "akkaunt sessiyasi bekor qilingan, qayta ulang")
            return

        if kind == "flood":
            adb.drop_log(log_id)                       # bu urinish hisobga olinmaydi
            secs = extra + 1
            adb.account_mark(owner, flood_until=adb.now() + secs)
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
            adb.account_mark(owner, ok=True)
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
    """Xabarni BITTA tanlangan guruhga sinab yuboradi (jadvalga ta'sir qilmaydi)."""
    job = adb.get_job(job_id)
    chat = next((r for r in adb.job_chats(job_id) if r["chat_id"] == chat_id), None)
    if not job or not chat:
        return False, "guruh topilmadi"
    if not (job["text"].strip() or job["media_type"]):
        return False, "avval xabar yarating"
    if userbot.unavailable_reason():
        return False, userbot.unavailable_reason()
    async with acc_lock(job["owner_id"]):
        c = await userbot.get_client(job["owner_id"])
        if c is None:
            return False, "akkaunt ulanmagan yoki sessiya tugagan"
        try:
            await c.get_dialogs(limit=300)
        except Exception:
            pass
        try:
            path = await ensure_media(bot, job)
        except Exception:
            return False, "rasm/video faylni yuklab bo'lmadi"
        try:
            err, extra, kind = await _send_one(c, chat, job, path)
        except AUTH_ERRORS:
            userbot.drop_session(job["owner_id"])
            adb.account_mark(job["owner_id"], state="expired")
            return False, "akkaunt sessiyasi bekor qilingan"
    if kind == "ok":
        adb.log_test(job_id, chat_id, chat["title"], True, msg_id=extra)
        return True, ""
    adb.log_test(job_id, chat_id, chat["title"], False, err)
    return False, err
