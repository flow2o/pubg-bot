"""Postni tuzatish: ID va Start time'ni to'g'rilash, post tarixi, oldingi postni qayta ishlatish."""
import re
import time
from datetime import datetime, timedelta
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, LinkPreviewOptions, Message

import activity
import db
import userbot
from common import BTN_FIX, NOT_SPECIAL, TZ, HostOnly, ibtn, post_kb, render_post

PAGE = 8

router = Router()
router.message.filter(HostOnly())
router.callback_query.filter(HostOnly())


class FixFlow(StatesGroup):
    waiting_id = State()
    reuse_id = State()
    waiting_time = State()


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
    rows.append([ibtn("📜 Post tarixi", callback_data="fx:hist:0")])
    return "Qaysi postni tuzatamiz? (oxirgi 5 ta)", InlineKeyboardMarkup(inline_keyboard=rows)


def history_view(uid: int, page: int):
    total = db.conn.execute("SELECT COUNT(*) FROM posts WHERE user_id=? AND html!=''", (uid,)).fetchone()[0]
    page = max(0, min(page, max(0, (total - 1) // PAGE)))
    posts = db.conn.execute("SELECT * FROM posts WHERE user_id=? AND html!='' ORDER BY id DESC LIMIT ? OFFSET ?",
                            (uid, PAGE, page * PAGE)).fetchall()
    rows = [[ibtn(f"{p['created'][5:10]} · {p['card']}-karta · {p['lobby_id']} · {p['start'] or '-'}",
                  callback_data=f"fx:pick:{p['id']}")] for p in posts]
    nav = []
    if page > 0:
        nav.append(ibtn("⬅️ Yangiroq", "primary", callback_data=f"fx:hist:{page - 1}"))
    if (page + 1) * PAGE < total:
        nav.append(ibtn("Eskiroq ➡️", "primary", callback_data=f"fx:hist:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([ibtn("⬅️ Orqaga", callback_data="fx:list")])
    return f"📜 Post tarixi: jami {total} ta", InlineKeyboardMarkup(inline_keyboard=rows)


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
        [ibtn("♻️ Yangi ID bilan qayta ishlatish", "success", callback_data=f"fx:reuse:{post['id']}")],
        [ibtn("⏱ Start time'ni o'zgartirish", "primary", callback_data=f"fx:time:{post['id']}")],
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
    elif act == "hist":
        await state.clear()
        await _edit(cb, *history_view(uid, int(arg) if arg.isdigit() else 0))
    elif act in ("reuse", "time"):
        post = _own(uid, arg)
        if not post:
            await cb.answer("Post topilmadi.", show_alert=True)
            return
        await state.set_state(FixFlow.reuse_id if act == "reuse" else FixFlow.waiting_time)
        await state.update_data(post_id=post["id"])
        prompt = (f"♻️ {post['card']}-karta ({escape(post['map'])}) uchun <b>yangi ID</b> ni yuboring."
                  if act == "reuse" else
                  f"⏱ Hozirgi Start time: {escape(post['start'] or '-')}. Yangisini yuboring, masalan <code>21:30</code>.")
        await _edit(cb, prompt, InlineKeyboardMarkup(
            inline_keyboard=[[ibtn("⬅️ Orqaga", callback_data=f"fx:pick:{post['id']}")]]))
    elif act == "resend":
        post = _own(uid, arg)
        if not post:
            await cb.answer("Post topilmadi.", show_alert=True)
            return
        if not db.list_targets(uid):
            await cb.answer("Yuborish uchun avval chatlarni tanlang (Sozlamalar > Akkaunt va chatlar).",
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

    ok, total, fails = await userbot.edit_sent(bot, uid, post["id"], html)
    if total:
        lines.append(f"Chatlardagi xabarlar tahrirlandi: {ok}/{total}")
        lines += fails[:5]
    await state.clear()
    await message.answer("\n".join(lines))


@router.message(FixFlow.reuse_id, NOT_SPECIAL)
async def fix_reuse(message: Message, state: FSMContext, bot: Bot):
    uid = message.from_user.id
    m = re.search(r"\d{5,9}", message.text or "")
    if not m:
        await message.answer("ID topilmadi. 5-9 xonali raqamni yozib yuboring.")
        return
    old = _own(uid, str((await state.get_data()).get("post_id", "")))
    await state.clear()
    if not old:
        await message.answer("Post topilmadi.")
        return
    s = db.get_settings(uid)
    sent_ts = time.time()
    start = (datetime.fromtimestamp(sent_ts, TZ) + timedelta(minutes=s["shift"])).strftime("%H:%M")
    html = render_post(s, old["card"], old["map"], m.group(0), start)
    sent = await message.answer(html, reply_markup=post_kb(uid, m.group(0), html),
                                link_preview_options=LinkPreviewOptions(is_disabled=True))
    post_id = db.add_post(uid, old["map"], m.group(0), card=old["card"], html=html, start=start,
                          sent_ts=sent_ts, chat_id=sent.chat.id, msg_id=sent.message_id)
    activity.log(uid, "host_post", f"{old['map']} · {old['card']}-karta (qayta)", str(post_id))
    userbot.schedule_send(bot, uid, html, post_id)


@router.message(FixFlow.waiting_time, NOT_SPECIAL)
async def fix_got_time(message: Message, state: FSMContext, bot: Bot):
    uid = message.from_user.id
    m = re.fullmatch(r"\s*([01]?\d|2[0-3])[:. ]([0-5]\d)\s*", message.text or "")
    if not m:
        await message.answer("Vaqtni <code>21:30</code> ko'rinishida yozing.")
        return
    post = _own(uid, str((await state.get_data()).get("post_id", "")))
    await state.clear()
    if not post:
        await message.answer("Post topilmadi.")
        return
    start = f"{int(m.group(1)):02d}:{m.group(2)}"
    html = render_post(db.get_settings(uid), post["card"], post["map"], post["lobby_id"], start)
    db.conn.execute("UPDATE posts SET start=?, html=? WHERE id=?", (start, html, post["id"]))
    db.conn.commit()
    lines = [f"✅ Start time: <b>{start}</b>"]
    edited = False
    if post["chat_id"] and post["msg_id"]:
        try:
            await bot.edit_message_text(html, chat_id=post["chat_id"], message_id=post["msg_id"],
                                        reply_markup=post_kb(uid, post["lobby_id"], html),
                                        link_preview_options=LinkPreviewOptions(is_disabled=True))
            edited = True
        except TelegramBadRequest:
            pass
    if not edited:
        await message.answer(html, reply_markup=post_kb(uid, post["lobby_id"], html))
    ok, total, fails = await userbot.edit_sent(bot, uid, post["id"], html)
    if total:
        lines.append(f"Chatlardagi xabarlar tahrirlandi: {ok}/{total}")
        lines += fails[:5]
    await message.answer("\n".join(lines))
