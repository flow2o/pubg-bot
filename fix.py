"""Postni tuzatish: xato ID bilan yuborilgan postni to'g'rilash (botda va akkaunt yuborgan chatlarda)."""
import re
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, LinkPreviewOptions, Message

import db
import userbot
from common import BTN_FIX, NOT_SPECIAL, HostOnly, ibtn, post_kb, render_post

router = Router()
router.message.filter(HostOnly())
router.callback_query.filter(HostOnly())


class FixFlow(StatesGroup):
    waiting_id = State()


def _own(uid: int, post_id: str):
    if not post_id.isdigit():
        return None
    post = db.get_post(int(post_id))
    return post if post and post["user_id"] == uid else None


def list_view(uid: int):
    posts = db.recent_posts(uid, 5)
    if not posts:
        return "Hali tuzatish mumkin bo'lgan post yo'q.", None
    rows = [
        [ibtn(f"{p['card']}-karta · {p['lobby_id']} · {p['start'] or '-'}",
              "primary", callback_data=f"fx:pick:{p['id']}")]
        for p in posts
    ]
    return "Qaysi postni tuzatamiz? (oxirgi 5 ta)", InlineKeyboardMarkup(inline_keyboard=rows)


def pick_view(post):
    text = (
        f"<b>{post['card']}-karta ({escape(post['map'])})</b>\n"
        f"Hozirgi ID: <code>{escape(post['lobby_id'])}</code>\n"
        f"Start time: {escape(post['start'] or '-')}\n\n"
        "Yangi ID ni raqam qilib yozib yuboring. Post botda va (akkaunt orqali yuborilgan bo'lsa) "
        "chatlarda tahrirlanadi."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ibtn("🔁 Chatlarga qayta yuborish", "primary", callback_data=f"fx:resend:{post['id']}")],
        [ibtn("⬅️ Orqaga", callback_data="fx:list")],
    ])
    return text, kb


@router.message(F.text == BTN_FIX)
async def fix_open(message: Message, state: FSMContext):
    await state.clear()
    text, kb = list_view(message.from_user.id)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("fx:"))
async def fix_callback(cb: CallbackQuery, state: FSMContext, bot: Bot):
    uid = cb.from_user.id
    parts = cb.data.split(":")
    act = parts[1]
    arg = parts[2] if len(parts) > 2 else ""

    if act == "list":
        await state.clear()
        text, kb = list_view(uid)
        await _edit(cb, text, kb)
    elif act == "pick":
        post = _own(uid, arg)
        if not post:
            await cb.answer("Post topilmadi.", show_alert=True)
            return
        await state.set_state(FixFlow.waiting_id)
        await state.update_data(post_id=post["id"])
        await _edit(cb, *pick_view(post))
    elif act == "resend":
        post = _own(uid, arg)
        if not post:
            await cb.answer("Post topilmadi.", show_alert=True)
            return
        if not db.get_session(uid) or not db.list_targets(uid) or userbot.unavailable_reason():
            await cb.answer("Akkaunt yoki chatlar ulanmagan (Sozlamalar > Akkaunt va chatlar).",
                            show_alert=True)
            return
        userbot.schedule_send(bot, uid, post["html"], post["id"], force=True)
        await cb.answer("Yuborish boshlandi. Hisobot keladi.", show_alert=True)
        return
    await cb.answer()


async def _edit(cb: CallbackQuery, text: str, kb=None) -> None:
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass


@router.message(FixFlow.waiting_id, NOT_SPECIAL)
async def fix_got_id(message: Message, state: FSMContext, bot: Bot):
    uid = message.from_user.id
    m = re.search(r"\d{5,9}", message.text or "")
    if not m:
        await message.answer("ID topilmadi. 5-9 xonali raqamni yozib yuboring.")
        return
    post = _own(uid, str((await state.get_data()).get("post_id", "")))
    if not post:
        await state.clear()
        await message.answer("Post topilmadi.")
        return
    new_id = m.group(0)
    s = db.get_settings(uid)
    html = render_post(s, post["card"], post["map"], new_id, post["start"])  # start time o'zgarmaydi
    kb = post_kb(uid, new_id, html)
    preview = LinkPreviewOptions(is_disabled=True)

    lines = [f"✅ ID tuzatildi: <code>{escape(new_id)}</code>"]
    edited = False
    if post["chat_id"] and post["msg_id"]:
        try:
            await bot.edit_message_text(html, chat_id=post["chat_id"], message_id=post["msg_id"],
                                        reply_markup=kb, link_preview_options=preview)
            edited = True
        except TelegramBadRequest:
            pass
    if not edited:
        await message.answer(html, reply_markup=kb, link_preview_options=preview)
        lines.append("Botdagi eski postni tahrirlab bo'lmadi, yangisi yuborildi.")
    db.update_post(post["id"], new_id, html)

    ok, total, fails = await userbot.edit_sent(uid, post["id"], html)
    if total:
        lines.append(f"Chatlardagi xabarlar tahrirlandi: {ok}/{total}")
        lines += fails[:5]
    await state.clear()
    await message.answer("\n".join(lines))
