"""GROUP MANAGE bo'limi: hamma foydalanuvchi uchun tushuntirish va «Admin qilish» tugmasi.

«Admin qilish» tugmasi Telegram'ning startgroup havolasini ochadi: guruh tanlanadi va bot kerakli
huquqlar bilan oldindan belgilangan holda admin qilib qo'shiladi.
"""
import logging

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

import botcfg
from common import home_row, ibtn

router = Router(name="groupmgr")

# Bot guruhda ishlashi uchun kerakli huquqlar (Telegram admin parametri)
ADMIN_RIGHTS = "change_info+delete_messages+restrict_members+invite_users+pin_messages+manage_chat"

TEXT = (
    "<b>👥 GROUP MANAGE</b>\n\n"
    "Bu bo'lim orqali guruhingizni botga topshirasiz: bot spam va begona havolalarni o'chiradi, "
    "yangi a'zolarni tekshiradi, kirdi/chiqdi xabarlarini tozalaydi.\n\n"
    "<b>Funksiyalar:</b>\n"
    "🔗 <b>Spam havolalar</b> — ruxsat etilmagan havola va reklamalarni o'chirish (ruxsat etilgan domenlar sozlanadi).\n"
    "🔒 <b>Majburiy obuna</b> — a'zolarni kanalga obuna bo'lmaguncha yozishdan cheklash (/obuna @kanal).\n"
    "📥 <b>Qo'shilish so'rovlari</b> — so'rovlarni tekshirib qabul qilish.\n"
    "👋 <b>Xush kelibsiz</b> — yangi a'zoga avtomatik salom.\n"
    "🧹 <b>Tozalash</b> — kirdi/chiqdi va guruh rasmi o'zgarishi xabarlarini o'chirish.\n"
    "🖼 <b>Rasm</b> — guruh adminlari /newphoto yozsa, guruhga yangi rasm qo'yiladi.\n\n"
    "<b>Admin buyruqlari:</b> /mute, /unmute, /ban, /unban, /kick, /warn, /unwarn, /trust, /untrust.\n\n"
    "<b>Qanday ulanadi:</b> pastdagi «🛡 Admin qilish» tugmasini bosing, guruhni tanlang. "
    "Bot kerakli huquqlar bilan admin bo'ladi. Keyin guruhda /guruh yozib sozlamalarni oching.\n\n"
    "<i>Sozlamalarni faqat guruh adminlari o'zgartiradi.</i>"
)


async def _admin_url(bot: Bot) -> str | None:
    try:
        me = await bot.get_me()
    except Exception:
        logging.exception("groupmgr: get_me")
        return None
    if not me.username:
        return None
    return f"https://t.me/{me.username}?startgroup=true&admin={ADMIN_RIGHTS}"


@router.message(botcfg.Btn("groupmgr"))
async def open_group_manage(message: Message, bot: Bot):
    url = await _admin_url(bot)
    rows = []
    if url:
        rows.append([ibtn("🛡 Admin qilish", "success", url=url)])
    else:
        rows.append([ibtn("🛡 Admin qilish", "success", callback_data="gm:nourl")])
    rows.append([ibtn("📋 Buyruqlar ro'yxati", "primary", callback_data="gm:cmds")])
    rows.append(home_row())
    await message.answer(TEXT, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data == "gm:nourl")
async def nourl(cb: CallbackQuery):
    await cb.answer("Hozir havola yaratib bo'lmadi. Bir ozdan keyin qayta urinib ko'ring.", show_alert=True)


@router.callback_query(F.data == "gm:cmds")
async def show_commands(cb: CallbackQuery):
    import guard
    from html import escape
    lines = "\n".join(f"/{c} — {escape(d)}" for c, d in guard.ADMIN_COMMANDS)
    await cb.answer()
    await cb.message.answer(
        "<b>📋 Guruh buyruqlari (faqat guruh adminlari)</b>\n\n" + lines +
        "\n\nBuyruqni odamning xabariga reply qilib yozing, masalan /mute 2h.",
        parse_mode="HTML")
