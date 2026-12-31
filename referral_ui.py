"""Referal: foydalanuvchi ekrani, kanaldan chiqishni real vaqtda aniqlash, davriy qayta tekshiruv."""
import asyncio
import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, ChatMemberUpdated, CopyTextButton, InlineKeyboardMarkup, Message

import activity
import botcfg
import botinfo
import db
import giveaway
import hslots
import i18n
import referral
from common import ADMIN_IDS, home_row, ibtn

router = Router()
STATUS_ICON = {"valid": "✅", "pending": "⏳", "cancelled": "❌"}


# ---------- obunani tekshirish (haqiqiy tekshiruv; tekshirib bo'lmasa tasdiqlangan deb hisoblanmaydi) ----------

async def verify_user(bot: Bot, uid: int) -> str:
    """'ok' | 'left' | 'unknown'. Natija referal holatiga qo'llanadi."""
    import sub
    rows = db.list_required()
    unknown = False
    for r in rows:
        res = await sub.is_member(bot, r["chat_id"], uid)
        if res is None:
            unknown = True
        elif res is False:
            referral.set_left(uid, "Majburiy kanalni tark etdi: " + r["title"])
            return "left"
    rec = referral.get_by_referred(uid)
    if unknown:
        if rec:
            referral.mark_checked(rec["id"])
        return "unknown"
    referral.set_sub_ok(uid)
    return "ok"


async def recheck_loop(bot: Bot) -> None:
    """Rejalashtirilgan davriy tekshiruv: Telegram chiqish hodisasini yubormagan holatlar uchun zaxira."""
    await asyncio.sleep(60)
    while True:
        try:
            for r in referral.due_for_recheck(30, stale_hours=botcfg.cfg_int("referral_recheck_hours", 6)):
                await verify_user(bot, r["referred_id"])
                await asyncio.sleep(0.15)
        except Exception:
            logging.exception("referal qayta tekshiruvi xatosi")
        await asyncio.sleep(600)


# ---------- real vaqtdagi hodisalar ----------

@router.chat_member()
async def on_chat_member(ev: ChatMemberUpdated, bot: Bot):
    required = {r["chat_id"]: r for r in db.list_required()}
    r = required.get(ev.chat.id)
    if not r or ev.new_chat_member.user.is_bot:
        return
    uid = ev.new_chat_member.user.id
    status = ev.new_chat_member.status
    if status in ("left", "kicked"):
        referral.set_left(uid, "Majburiy kanalni tark etdi: " + r["title"])
    elif status in ("member", "administrator", "creator"):
        if referral.get_by_referred(uid):
            await verify_user(bot, uid)


@router.my_chat_member()
async def on_bot_status(ev: ChatMemberUpdated, bot: Bot):
    """Bot majburiy kanalda admin huquqini yo'qotsa adminlarga ogohlantirish."""
    required = {r["chat_id"]: r for r in db.list_required(False)}
    r = required.get(ev.chat.id)
    if r and ev.new_chat_member.status not in ("administrator", "creator"):
        for aid in ADMIN_IDS:
            try:
                await bot.send_message(aid, f"⚠️ Bot «{escape(r['title'])}» da administratorlikni yo'qotdi. "
                                            "Obuna va referal nazorati bu kanal uchun ishlamaydi.")
            except Exception:
                pass


# ---------- foydalanuvchi ekrani ----------

def view(uid: int):
    c = referral.counts(uid)
    link = referral.link(botinfo.username or "bot", uid)
    goal, need = referral.next_goal(uid)
    ready = referral.ready_tiers(uid)
    lines = [botcfg.tt("referral_intro", i18n.lang_of(uid)), "",
             f"🔗 <b>Sizning havolangiz:</b>\n<code>{escape(link)}</code>", "",
             f"✅ Haqiqiy referal: <b>{c['valid']}</b> (mukofotga ishlatilmagan: {c['available']})",
             f"⏳ Tekshiruvda: {c['pending']} · ❌ Bekor qilingan: {c['cancelled']}",
             f"🎮 HOST SLOT: <b>{hslots.balance(uid)}</b>"]
    tiers = referral.tiers()
    if tiers:
        lines += ["", "<b>Mukofotlar:</b>"] + [
            f"• {t['need']} ta referal = {escape(t['title'])}" + (f"\n  <i>{escape(t['conditions'])}</i>" if t["conditions"] else "")
            for t in tiers]
    if ready:
        lines += ["", "🎁 <b>Mukofot olishga tayyorsiz!</b>"]
    elif goal:
        lines += ["", f"Keyingi mukofotgacha yana <b>{need}</b> ta haqiqiy referal kerak."]
    rows = [[ibtn("📋 Havolani nusxalash", "primary", copy_text=CopyTextButton(text=link))]]
    reward_buttons = [ibtn(f"🎁 {t['title']}", "success", callback_data=f"nx:ref:claim:{t['id']}") for t in ready]
    for i in range(0, len(reward_buttons), 2):
        rows.append(reward_buttons[i:i + 2])
    rows.append([ibtn("👥 Taklif qilganlarim", callback_data="nx:ref:list:0"),
                 ibtn("📒 Bonus tarixi", callback_data="nx:ref:ledger")])
    rows.append(home_row())
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(botcfg.Btn("referral"))
async def open_referral(message: Message, state: FSMContext):
    await state.clear()
    text, kb = view(message.from_user.id)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("nx:ref:"))
async def ref_cb(cb: CallbackQuery, bot: Bot):
    uid = cb.from_user.id          # faqat o'z referallari
    parts = cb.data.split(":")
    act = parts[2]
    if act in ("list", "claim") and len(parts) < 4:
        await cb.answer("Bu tugma eskirgan.", show_alert=True)
        return
    if act == "ledger":
        label = {"referral_valid": "Referal tasdiqlandi", "referral_cancel": "Referal bekor qilindi",
                 "reward": "Mukofotga sarflandi"}
        lines = [f"{x['created_at'][:10]} · <b>{x['delta']:+d}</b> · {label.get(x['kind'], x['kind'])}"
                 for x in referral.ledger(uid)]
        try:
            await cb.message.edit_text(
                f"<b>📒 Bonus tarixi</b>\nBalans: <b>{referral.ledger_balance(uid)}</b>\n\n" + ("\n".join(lines) or "Hali yozuv yo'q."),
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[ibtn("⬅️ Orqaga", callback_data="nx:ref:menu")]]))
        except Exception:
            pass
    elif act == "list":
        before = int(parts[3]) if parts[3].isdigit() else 0
        rows, more = referral.list_for(uid, before)
        lines = []
        for r in rows:
            who = ("@" + r["username"]) if r["username"] else str(r["referred_id"])
            extra = f" — {escape(r['cancel_reason'])}" if r["status"] == "cancelled" and r["cancel_reason"] else ""
            lines.append(f"{STATUS_ICON.get(r['status'], '•')} {escape(who)} · {giveaway.fmt_local(r['invited_at'])}{extra}")
        kb = []
        if more:
            kb.append([ibtn("➡️ Keyingi", callback_data=f"nx:ref:list:{rows[-1]['id']}")])
        kb.append([ibtn("⬅️ Orqaga", callback_data="nx:ref:menu")])
        try:
            await cb.message.edit_text("<b>👥 Taklif qilinganlar</b>\n\n" + ("\n".join(lines) or "Hali hech kim yo'q."),
                                       reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
        except Exception:
            pass
    elif act == "menu":
        text, kb = view(uid)
        try:
            await cb.message.edit_text(text, reply_markup=kb)
        except Exception:
            pass
    elif act == "claim" and parts[3].isdigit():
        # mukofot oldidan referallarning obunasi QAYTA TEKSHIRILADI
        for r in [x for x in referral.list_for(uid, 0, 500)[0] if x["status"] == "valid" and x["reward_id"] is None]:
            await verify_user(bot, r["referred_id"])
            await asyncio.sleep(0.05)
        tier = next((t for t in referral.ready_tiers(uid) if t["id"] == int(parts[3])), None)
        if not tier:
            await cb.answer("Tekshiruvdan keyin referal soni yetarli emas.", show_alert=True)
            return
        u = cb.from_user
        if not referral.request_reward(uid, tier["id"]):
            await cb.answer("So'rovingiz bugun allaqachon yuborilgan.", show_alert=True)
            return
        for aid in ADMIN_IDS:
            try:
                await bot.send_message(aid, f"🎁 <b>Referal mukofoti so'rovi</b>\nFoydalanuvchi: {escape(u.full_name)} "
                                            f"(<code>{uid}</code>)\nMukofot: {escape(tier['title'])}",
                                       reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                                           ibtn("✅ Tekshirish va berish", "success", callback_data=f"nx:ar:u:{uid}")]]))
            except Exception:
                pass
        await cb.answer("So'rov adminga yuborildi. Admin tekshirib, mukofotni beradi.", show_alert=True)
        return
    await cb.answer()
