"""Mini App tugmasi: /maqsad buyrug'i va adminlarning menyu tugmasi (boshqalarga ko'rinmaydi)."""
import asyncio
import logging
import os
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, Message, WebAppInfo

import db
import mn_core
from common import ADMIN_IDS, TZ, is_admin

router = Router()
REMIND_AT = (21, 30)
_task = None


def url() -> str:
    base = (os.getenv("WEBAPP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").rstrip("/")
    return base + "/app" if base.startswith("https://") else ""


@router.message(Command("maqsad"), F.chat.type == "private")
async def cmd_maqsad(message: Message):
    if not is_admin(message.from_user.id):
        return
    if not url():
        await message.answer("WEBAPP_URL sozlanmagan (https manzil kerak).")
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🎯 Maqsad Nazoratchisi", web_app=WebAppInfo(url=url()))]])
    await message.answer("Maqsadlaringiz shu yerda.", reply_markup=kb)


def _admins() -> set[int]:
    return set(ADMIN_IDS) | {r[0] for r in db.conn.execute("SELECT id FROM users WHERE role='admin'")}


async def remind(bot: Bot, now: datetime) -> None:
    if (now.hour, now.minute) < REMIND_AT:
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🌙 Kun tahlili", web_app=WebAppInfo(url=url() + "?tab=review"))]])
    for aid in _admins():
        if not mn_core.due_reminder(db.conn, aid, now.date()):
            continue
        try:
            await bot.send_message(aid, "🌙 Kun qanday o'tdi? 3 ta savolga javob bering.", reply_markup=kb)
            mn_core.mark_reminded(db.conn, aid, now.date())
        except Exception:
            logging.warning("eslatma yuborilmadi: %s", aid)


async def _loop(bot: Bot) -> None:
    while True:
        try:
            await remind(bot, datetime.now(TZ))
        except Exception:
            logging.exception("kun tahlili eslatmasi")
        await asyncio.sleep(60)


async def setup(bot: Bot) -> None:
    global _task
    if not url():
        return
    _task = asyncio.create_task(_loop(bot))
    for aid in _admins():
        try:
            await bot.set_chat_menu_button(chat_id=aid, menu_button=MenuButtonWebApp(
                text="Maqsad", web_app=WebAppInfo(url=url())))
        except Exception:
            logging.warning("menyu tugmasi o'rnatilmadi: %s", aid)
