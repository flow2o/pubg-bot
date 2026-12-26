"""bot.db zaxirasi: Telegramga yuborish va zaxira fayldan tiklash.

Bulutda doimiy disk bo'lmasa (masalan, Render bepul tarifi), qayta ishga tushganda baza o'chadi.
Shuning uchun bot bazani adminlarga fayl qilib yuborib turadi. Tiklash: shu .db faylni botga yuboring.
"""
import asyncio
import logging
import os
import sqlite3
import time
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command, Filter
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardMarkup, InputMediaDocument, Message

import db
from common import ADMIN_IDS, TZ, AdminOnly, ibtn

router = Router()
router.message.filter(AdminOnly())
router.callback_query.filter(AdminOnly())

BACKUP_HOURS = float(os.getenv("BACKUP_HOURS") or 6)
_pending: dict[int, str] = {}  # admin_id -> tiklash uchun yuborilgan fayl file_id


class DbFile(Filter):
    async def __call__(self, message: Message) -> bool:
        d = message.document
        return bool(d and (d.file_name or "").lower().endswith(".db"))


def snapshot():
    """Bazaning izchil nusxasini yaratadi va yo'lini qaytaradi."""
    path = db.DATA_DIR / "backup-tmp.db"
    if path.exists():
        path.unlink()
    dst = sqlite3.connect(path)
    try:
        with db.conn.lock:   # boshqa oqimlar bilan parallel yozishni oldini oladi
            db.conn.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
    if ok != "ok" or path.stat().st_size < 4096:
        path.unlink(missing_ok=True)
        raise RuntimeError(f"zaxira nusxasi buzilgan yoki bo'sh ({ok}); yuborilmadi")
    return path


async def send_backup(bot: Bot, reason: str, only: int | None = None) -> int:
    path = await asyncio.to_thread(snapshot)
    name = f"bot-{datetime.now(TZ):%Y%m%d-%H%M}.db"
    caption = (
        f"Zaxira ({reason}). Saqlab qo'ying: bot qayta ishga tushib baza o'chsa, "
        "shu faylni botga yuborib tiklaysiz."
    )
    sent = 0
    for aid in ([only] if only else ADMIN_IDS):
        try:
            await bot.send_document(aid, FSInputFile(path, filename=name), caption=caption,
                                    disable_notification=True)
            sent += 1
        except Exception:
            logging.exception("zaxirani yuborib bo'lmadi: %s", aid)
    return sent


def is_fresh() -> bool:
    """Baza bo'sh (hostlar ham, postlar ham yo'q): bulutda qayta ishga tushgandan keyin bo'ladi."""
    c = db.conn
    hosts = c.execute("SELECT COUNT(*) FROM users WHERE role!='admin'").fetchone()[0]
    posts = c.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
    return hosts == 0 and posts == 0


SAVE_MIN_GAP = 300  # soniya: o'zgarish bo'lsa ham zaxirani shundan tez-tez yangilamaydi
_last_changes = -1
_last_real = -1
_last_save = 0.0


async def _pinned_doc(bot: Bot, aid: int):
    """Admin lichkasidagi qadalgan zaxira xabarini topadi (message, document) yoki None."""
    try:
        chat = await bot.get_chat(aid)
    except Exception:
        return None
    m = getattr(chat, "pinned_message", None)
    if m and m.document and (m.document.file_name or "").lower().endswith(".db"):
        return m
    return None


async def save_pinned(bot: Bot) -> bool:
    """Bazani birinchi ishlayotgan admin lichkasidagi BITTA qadalgan xabarga yozadi (tahrirlab).

    Shu xabar Telegram'da qoladi, shuning uchun Render'da qayta ishga tushsa ham baza tiklanadi.
    """
    global _last_changes, _last_save, _last_real
    import uptime
    uptime.flush()
    path = await asyncio.to_thread(snapshot)
    name = f"bot-{datetime.now(TZ):%Y%m%d-%H%M}.db"
    for aid in ADMIN_IDS:
        try:
            m = await _pinned_doc(bot, aid)
            if m:
                try:
                    await bot.edit_message_media(
                        chat_id=aid, message_id=m.message_id,
                        media=InputMediaDocument(media=FSInputFile(path, filename=name),
                                                 caption="Avtomatik zaxira (o'zgartirmang, o'chirmang)"),
                    )
                except Exception as e:
                    if "not modified" not in str(e).lower():
                        raise
            else:
                sent = await bot.send_document(
                    aid, FSInputFile(path, filename=name),
                    caption="Avtomatik zaxira (o'zgartirmang, o'chirmang)", disable_notification=True)
                await bot.pin_chat_message(aid, sent.message_id, disable_notification=True)
            _last_changes = db.conn.total_changes
            _last_real = _last_changes - uptime.NOISE
            _last_save = time.time()
            if not m and db.get_text("backup_notified", "") != "1":
                db.set_text("backup_notified", "1")
                try:
                    await bot.send_message(aid, "✅ <b>Doimiy baza yoqildi.</b>\nHostlar, adminlar va turnirlar shu "
                                                "lichkadagi qadalgan faylga avtomatik saqlanadi va bot qayta ishga "
                                                "tushsa o'zi tiklanadi. Hech narsa qilish shart emas. "
                                                "Qadalgan xabarni o'chirmang.")
                except Exception:
                    pass
            return True
        except Exception:
            logging.exception("qadalgan zaxirani yozib bo'lmadi: %s", aid)
    return False


async def auto_restore(bot: Bot) -> None:
    """Ishga tushganda baza bo'sh bo'lsa, qadalgan zaxiradan avtomatik tiklaydi."""
    if not is_fresh():
        return
    for aid in ADMIN_IDS:
        m = await _pinned_doc(bot, aid)
        if not m:
            continue
        tmp = db.DATA_DIR / "restore-tmp.db"
        try:
            buf = await bot.download(m.document.file_id)
            tmp.write_bytes(buf.read())
            ok, info = await asyncio.to_thread(restore_from, tmp)
            if ok:
                logging.info("baza avtomatik tiklandi: %s", info)
                import ptsdb
                ptsdb.init()
                for a2 in ADMIN_IDS:
                    try:
                        await bot.send_message(a2, f"♻️ Bot qayta ishga tushdi va baza avtomatik tiklandi: {info}.")
                    except Exception:
                        pass
                return
        except Exception:
            logging.exception("avtomatik tiklashda xato")
        finally:
            if tmp.exists():
                tmp.unlink()


async def loop(bot: Bot) -> None:
    """Fon vazifasi: baza o'zgarganda qadalgan zaxirani yangilaydi; kuniga bir marta alohida nusxa ham yuboradi."""
    global _last_changes, _last_real
    _last_changes = db.conn.total_changes
    _last_real = -1
    await asyncio.sleep(30)
    if is_fresh() and os.getenv("PORT"):
        for aid in ADMIN_IDS:
            try:
                await bot.send_message(
                    aid,
                    "ℹ️ Baza bo'sh (yangi ishga tushdi) va qadalgan zaxira topilmadi. "
                    "Oxirgi bot-....db faylni shu yerga yuborsangiz tiklayman.",
                )
            except Exception:
                pass
    last_daily = time.time()
    while True:
        await asyncio.sleep(60)
        try:
            if is_fresh():
                continue
            import uptime
            real = db.conn.total_changes - uptime.NOISE
            if (real != _last_real and time.time() - _last_save >= SAVE_MIN_GAP) or \
                    time.time() - _last_save >= 3 * 3600:
                await save_pinned(bot)
            if time.time() - last_daily >= BACKUP_HOURS * 3600:
                last_daily = time.time()
                await send_backup(bot, "avtomatik")
        except Exception:
            logging.exception("zaxira siklida xato")


@router.message(Command("backup"))
async def cmd_backup(message: Message, bot: Bot):
    n = await send_backup(bot, "qo'lda", only=message.from_user.id)
    if not n:
        await message.answer("Zaxirani yuborib bo'lmadi, loglarni tekshiring.")


@router.message(DbFile())
async def got_db(message: Message):
    _pending[message.from_user.id] = message.document.file_id
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ibtn("✅ Ha, tiklash", "danger", callback_data="bk:yes"),
        ibtn("Bekor qilish", callback_data="bk:no"),
    ]])
    await message.answer(
        "Bu fayl bilan hozirgi baza <b>butunlay almashtiriladi</b> (hostlar, sozlamalar, postlar). "
        "Tiklaymi?", reply_markup=kb,
    )


@router.callback_query(F.data.startswith("bk:"))
async def restore_cb(cb: CallbackQuery, bot: Bot):
    uid = cb.from_user.id
    file_id = _pending.pop(uid, None)
    if cb.data == "bk:no" or not file_id:
        await cb.message.edit_text("Bekor qilindi." if cb.data == "bk:no" else "Fayl topilmadi, qayta yuboring.")
        await cb.answer()
        return
    tmp = db.DATA_DIR / "restore-tmp.db"
    try:
        buf = await bot.download(file_id)
        tmp.write_bytes(buf.read())
        ok, info = await asyncio.to_thread(restore_from, tmp)
    except Exception:
        logging.exception("tiklashda xato")
        ok, info = False, "faylni o'qib bo'lmadi"
    finally:
        if tmp.exists():
            tmp.unlink()
    await cb.message.edit_text(
        f"✅ Tiklandi: {info}" if ok else f"❌ Tiklab bo'lmadi: {info}"
    )
    await cb.answer()


def restore_from(path) -> tuple[bool, str]:
    """Zaxira faylni joriy bazaga yozadi (jonli ulanish ichiga)."""
    src = sqlite3.connect(path)
    try:
        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "users" not in tables or "posts" not in tables:
            return False, "bu PUBG bot zaxirasi emas"
        # Jonli bazani ustiga yozishdan oldin manba izchilligini tekshiramiz (buzilgan fayl bazani o'chirmasin)
        check = src.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            return False, f"zaxira fayli buzilgan ({check}); baza o'zgartirilmadi"
        n_users = src.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        n_posts = src.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
        # Joriy bazaning vaqtinchalik nusxasi: yangi zaxira sxemaga mos kelmasa, eski holatga qaytariladi
        pre = db.DATA_DIR / "pre-restore-tmp.db"
        pre.unlink(missing_ok=True)
        keep = sqlite3.connect(pre)
        try:
            with db.conn.lock:
                db.conn.backup(keep)
        finally:
            keep.close()
        with db.conn.lock:
            src.backup(db.conn)
    except sqlite3.DatabaseError as e:
        return False, f"fayl buzilgan ({e})"
    finally:
        src.close()
    try:
        db.init()  # eski zaxira bo'lsa, yangi ustun va jadvallar qo'shiladi
        import auto_message_db
        auto_message_db.init()  # AVTO XABAR jadvallari eski zaxirada yo'q bo'lishi mumkin
        import ptsdb
        ptsdb.init()
        import guard_db
        guard_db.init()  # guruh boshqaruvi (gg_*) jadvallari eski zaxirada bo'lmasligi mumkin
        import chatcleaner
        chatcleaner.init()  # CHATCLEANER jadvallari (cc_chats, cc_daily)
    except Exception as e:
        logging.exception("tiklangan baza sxemasi mos kelmadi")
        back = sqlite3.connect(pre)
        try:
            with db.conn.lock:
                back.backup(db.conn)   # eski holatni qaytaramiz: bot yarim buzilgan bazada qolmasin
        finally:
            back.close()
            pre.unlink(missing_ok=True)
        return False, f"zaxira sxemasi mos kelmadi ({e}); eski baza tiklandi"
    pre.unlink(missing_ok=True)
    for aid in ADMIN_IDS:
        db.set_role(aid, "admin")
    return True, f"{n_users} foydalanuvchi, {n_posts} post"
