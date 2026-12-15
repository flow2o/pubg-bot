"""bot.db zaxirasi: Telegramga yuborish va zaxira fayldan tiklash.

Bulutda doimiy disk bo'lmasa (masalan, Render bepul tarifi), qayta ishga tushganda baza o'chadi.
Shuning uchun bot bazani adminlarga fayl qilib yuborib turadi. Tiklash: shu .db faylni botga yuboring.
"""
import asyncio
import logging
import os
import sqlite3
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command, Filter
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardMarkup, Message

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
        db.conn.backup(dst)
    finally:
        dst.close()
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


async def loop(bot: Bot) -> None:
    """Fon vazifasi: baza bo'sh bo'lsa ogohlantiradi, so'ng muntazam zaxira yuboradi."""
    await asyncio.sleep(20)
    if is_fresh() and os.getenv("PORT"):
        for aid in ADMIN_IDS:
            try:
                await bot.send_message(
                    aid,
                    "ℹ️ Baza bo'sh (yangi ishga tushdi). Avval zaxira bo'lsa, oxirgi bot-....db "
                    "faylni shu yerga yuboring, tiklayman.",
                )
            except Exception:
                pass
    while True:
        await asyncio.sleep(BACKUP_HOURS * 3600)
        if not is_fresh():
            await send_backup(bot, "avtomatik")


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
        n_users = src.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        n_posts = src.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
        src.backup(db.conn)
    except sqlite3.DatabaseError as e:
        return False, f"fayl buzilgan ({e})"
    finally:
        src.close()
    db.init()  # eski zaxira bo'lsa, yangi ustun va jadvallar qo'shiladi
    for aid in ADMIN_IDS:
        db.set_role(aid, "admin")
    return True, f"{n_users} foydalanuvchi, {n_posts} post"
