"""Mini App tugmasi: /maqsad buyrug'i va adminlarning menyu tugmasi (boshqalarga ko'rinmaydi)."""
import logging
import os

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, Message, WebAppInfo

import db
from common import ADMIN_IDS, is_admin

router = Router()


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


async def setup(bot: Bot) -> None:
    if not url():
        return
    admins = set(ADMIN_IDS) | {r[0] for r in db.conn.execute("SELECT id FROM users WHERE role='admin'")}
    for aid in admins:
        try:
            await bot.set_chat_menu_button(chat_id=aid, menu_button=MenuButtonWebApp(
                text="Maqsad", web_app=WebAppInfo(url=url())))
        except Exception:
            logging.warning("menyu tugmasi o'rnatilmadi: %s", aid)
