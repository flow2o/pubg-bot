"""Guruh boshqaruvi va himoya: Telegram handlerlari va shaxsiy chatdagi sozlama paneli (/guruh).

Ikki bo'lim:
  1) 👮 Guruh boshqaruvi — /ban /mute /warn va h.k. (reply bilan), ogohlantirish limiti, standart muddat.
  2) 🛡 Himoya va kirish — majburiy obuna, anti-spam, qo'shilish so'rovlari, CAPTCHA, xush kelibsiz.

Router tartibi muhim: bu routerlar bot.py da eng birinchi ulanadi (guruh buyruqlari boshqa handlerlarga
tushmasin). Ro'yxatdan o'tish va obuna middleware'lari guruh xabarlarini o'tkazib yuboradi, shuning uchun
guruh himoyasi GroupGuardMiddleware da alohida ishlaydi.
"""
import logging
import time
from html import escape
from types import SimpleNamespace

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, ChatJoinRequest, ChatMemberUpdated, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)

import common

ibtn = common.ibtn
import db
import guard
import guard_db as gdb
import sub

log = logging.getLogger("guard_ui")

group_router = Router(name="guard_group")
private_router = Router(name="guard_private")
GROUP_TYPES = ("group", "supergroup")
GROUP = F.chat.type.in_(GROUP_TYPES)
PRIVATE = F.chat.type == "private"

_notice_at: dict[tuple[int, int], float] = {}
_LIMITS = {"warn_lim": [2, 3, 5, 10], "mute_min": [15, 60, 360, 1440], "wc_del": [0, 30, 60, 300],
           "jr_limit": [0, 50, 100, 300], "cp_time": [60, 120, 300], "cp_fail": ["KICK", "BAN", "MUTE"],
           "warn_act": ["BAN", "MUTE"], "cp_type": ["button", "math"]}
_TEXT_KEYS = {
    "allow_links": "Ruxsat etilgan havolalar (domen yoki @username, vergul bilan)",
    "allow_words": "Ruxsat etilgan so'zlar (bor bo'lsa reklama/shubhali tekshiruvi o'tkazilmaydi)",
    "ads_words": "Reklama so'zlari (vergul bilan)",
    "bad_words": "Shubhali so'zlar (vergul bilan)",
    "cp_text": "CAPTCHA matni. {name} — yangi a'zo ismi",
    "wc_text": "Xush kelibsiz matni. {name} — ism, {group} — guruh nomi",
    "wc_buttons": "Tugmalar, har qatorda: Matn - https://havola  (o'chirish uchun «-» yuboring)",
    "wc_left_text": "Chiqib ketganlar uchun matn. {name} — ism",
}


# ---------- yordamchilar ----------

def _rows_title(cid: int) -> str:
    row = gdb.get_chat(cid)
    return row["title"] if row and row["title"] else str(cid)


async def _can_manage(bot: Bot, cid: int, uid: int) -> bool:
    return common.is_admin(uid) or await guard.is_group_admin(bot, cid, uid)


def _onoff(on: bool) -> str:
    return "✅ ON" if on else "⬜ OFF"


def _cycle_next(cur: str, options: list) -> str:
    opts = [str(o) for o in options]
    try:
        return opts[(opts.index(cur) + 1) % len(opts)]
    except ValueError:
        return opts[0]


def _mute_label(secs: int) -> str:
    return guard.fmt_duration(secs * 60) if secs else "abadiy"


async def _safe_edit(cb: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    try:
        await cb.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except TelegramAPIError:
        pass


async def _delete_quiet(message: Message) -> None:
    try:
        await message.delete()
    except Exception:   # xabar allaqachon o'chgan yoki huquq yo'q: asosiy amal davom etadi
        pass


async def _member_name(bot: Bot, cid: int, uid: int) -> str:
    """A'zoning Telegram ismi (profil havolasi uchun). Topilmasa «foydalanuvchi»."""
    try:
        m = await bot.get_chat_member(cid, uid)
        if m.user and m.user.full_name:
            return m.user.full_name
    except Exception:
        pass
    return "foydalanuvchi"


async def _delete_by_id(bot: Bot, cid: int, mid: int) -> None:
    if not mid:
        return
    try:
        await bot.delete_message(cid, mid)
    except Exception:   # xabar allaqachon o'chgan yoki huquq yo'q
        pass


def _kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ibtn(text=t, callback_data=d) for t, d in row] for row in rows
    ])


def _target(message: Message, args: str | None) -> tuple[tuple[int, str] | None, list[str]]:
    """Buyruq kimga: reply qilingan odam yoki argument (ID / @username)."""
    tokens = (args or "").split()
    rp = message.reply_to_message
    if rp and rp.from_user and not rp.from_user.is_bot:
        return (rp.from_user.id, rp.from_user.full_name), tokens
    if tokens:
        t = tokens[0]
        if t.isdigit():
            return (int(t), f"ID {t}"), tokens[1:]
        if t.startswith("@"):
            uid = db.find_by_username(t)
            if uid:
                return (uid, t), tokens[1:]
    return None, tokens


# ---------- bot guruhga qo'shilganda / admin qilinganda ----------

@group_router.my_chat_member()
async def on_my_status(ev: ChatMemberUpdated, bot: Bot):
    if ev.chat.type not in GROUP_TYPES:
        return UNHANDLED
    status = ev.new_chat_member.status
    title = ev.chat.title or str(ev.chat.id)
    if status in ("left", "kicked"):
        gdb.upsert_chat(ev.chat.id, title, 0, False)
        return UNHANDLED
    if status == "administrator":
        gdb.upsert_chat(ev.chat.id, title, ev.from_user.id if ev.from_user else 0, True)
        await guard.set_admin_commands(bot, ev.chat.id)
        rights = await guard.bot_rights(bot, ev.chat.id)
        text = guard.explanation_text(title) + guard.rights_warning(rights)
        try:   # avval o'sha admin shaxsiy chatga; bot unga yozolmasa — guruhga
            await bot.send_message(ev.from_user.id, text)
        except TelegramAPIError:
            try:
                await bot.send_message(ev.chat.id, text)
            except TelegramAPIError:
                log.warning("yo'riqnoma yuborilmadi: %s", ev.chat.id)
        gdb.log(ev.chat.id, "bot_admin", ev.from_user.id if ev.from_user else 0)
    elif status == "member":
        gdb.upsert_chat(ev.chat.id, title, ev.from_user.id if ev.from_user else 0, True)
        await guard.send_notice(bot, ev.chat.id,
                                "ℹ️ Men bu guruhda hali administrator emasman. Ishlashim uchun meni administrator qiling.",
                                ttl=120)
    return UNHANDLED


# ---------- qo'shilish so'rovlari (modul 5) ----------

@group_router.chat_join_request()
async def on_join_request(ev: ChatJoinRequest, bot: Bot):
    await guard.on_join_request(bot, ev.chat.id, ev.chat.title or "", ev.from_user.id,
                                ev.from_user.full_name, ev.user_chat_id)


# ---------- yangi a'zo / chiqqan a'zo (modul 8 va 9) ----------

def _verified_recently(cid: int, uid: int) -> bool:
    row = gdb.get_pending("j", cid, uid)
    return bool(row and row["status"] in ("approved", "passed") and time.time() - row["decided"] < 600)


@group_router.message(GROUP, F.new_chat_members)
async def on_new_members(message: Message, bot: Bot):
    chat = message.chat
    if gdb.get_chat(chat.id) is None:
        gdb.upsert_chat(chat.id, chat.title or "", 0, True)
    for u in message.new_chat_members:
        if u.is_bot:
            continue
        if _verified_recently(chat.id, u.id):   # qo'shilish so'rovi CAPTCHA'dan o'tgan — qayta so'ralmaydi
            await guard.send_welcome(bot, chat.id, u.id, u.full_name)
        elif guard.cfg_on(chat.id, "cp_on"):
            await guard.start_group_captcha(bot, chat.id, u, chat.title or "")
        else:
            await guard.send_welcome(bot, chat.id, u.id, u.full_name)


@group_router.message(GROUP, F.left_chat_member)
async def on_left_member(message: Message, bot: Bot):
    u = message.left_chat_member
    if u and not u.is_bot:
        # CAPTCHA kutayotgan odam chiqib ketdi: keyinroq "vaqt tugadi" jazosi qo'llanmasin
        row = gdb.get_pending("c", message.chat.id, u.id)
        if row and row["status"] == "pending":
            gdb.set_pending_status("c", message.chat.id, u.id, "left")
            if row["msg_id"]:
                await _delete(bot, message.chat.id, row["msg_id"])
        await guard.send_left(bot, message.chat.id, u.id, u.full_name)


# ---------- guruh buyruqlari (modul 7) ----------

_USAGE = ("Foydalanish: odamning xabariga <b>reply</b> qiling va buyruq yozing, masalan "
          "<code>/mute 2h</code>, <code>/ban</code>, <code>/warn spam</code>.\n"
          "Yoki: <code>/mute 123456789 2h</code> / <code>/ban @username</code>.")


@group_router.message(GROUP, Command("mute", "unmute", "ban", "unban", "kick", "warn", "unwarn",
                                     "trust", "untrust", "buyruqlar"))
async def on_admin_command(message: Message, command: CommandObject, bot: Bot):
    cmd = (command.command or "").lower()
    chat = message.chat
    actor = message.from_user
    if actor is None:
        return
    if cmd == "buyruqlar":
        lines = "\n".join(f"/{c} — {d}" for c, d in guard.ADMIN_COMMANDS)
        await message.answer(f"<b>Guruh buyruqlari (faqat adminlar):</b>\n{escape(lines)}\n\n{_USAGE}")
        return
    if not await _can_manage(bot, chat.id, actor.id):
        return   # oddiy a'zoga javob bermaymiz

    # /unmute faqat cheklangan a'zolar ro'yxati bilan (Telegram @ ro'yxati hamma a'zolarni ko'rsatadi)
    if cmd == "unmute" and not command.args and message.reply_to_message is None:
        muted = gdb.list_mutes(chat.id, time.time())
        if not muted:
            await message.answer("Hozir yozishi cheklangan a'zo yo'q.")
            return
        rows = [[(f"🔈 {m['name'] or m['user_id']}", f"gg:um:{chat.id}:{m['user_id']}")] for m in muted]
        await message.answer("Yozish ruxsatini qaytarish uchun a'zoni tanlang:", reply_markup=_kb(rows))
        return

    target, rest = _target(message, command.args)
    if target is None:
        await message.answer(_USAGE)
        return
    btn = None   # mute bo'lsa: bitta xabar + bitta "Ruxsat berish" tugmasi
    uid, name = target
    if uid == bot.id:
        return
    if common.is_admin(uid) or await guard.is_group_admin(bot, chat.id, uid):
        await message.answer("Adminni cheklab yoki chiqarib bo'lmaydi.")
        return
    actor_m = guard.mention(actor.id, actor.full_name)
    target_m = guard.mention(uid, name)

    try:
        if cmd in ("mute", "ban"):
            secs, rest = guard.parse_duration(rest)
            if secs is None and not rest and cmd == "mute":
                # vaqt yozilmagan: muddat tugmalari o'sha guruhda chiqadi (faqat admin bosa oladi).
                # reply bo'lsa, o'sha odamning xabari ham tanlashdan keyin o'chiriladi.
                reply_mid = message.reply_to_message.message_id if message.reply_to_message else 0
                rows = [[(lbl, f"gg:mt:{chat.id}:{uid}:{s}:{reply_mid}") for lbl, s in row] for row in [
                    [("30 daqiqa", 1800), ("1 soat", 3600)],
                    [("2 soat", 7200), ("12 soat", 43200)],
                    [("24 soat", 86400)],
                ]]
                await bot.send_message(chat.id, f"{target_m} uchun muddatni tanlang:", reply_markup=_kb(rows),
                                       disable_web_page_preview=True)
                await _delete_quiet(message)
                return
            if secs is None:
                if rest:
                    await message.answer("Vaqt noto'g'ri. Masalan: <code>30m</code>, <code>2h</code>, <code>1d</code>.")
                    return
                secs = guard.cfg_int(chat.id, "mute_min") * 60 if cmd == "mute" else 0
            if cmd == "mute":
                await guard.restrict(bot, chat.id, uid, secs, name=name)
                text = f"🔇 {target_m} yozish rejimiga tushdi\n• Muddat: {guard.fmt_duration(secs)}"
                btn = _kb([[("✅ Ruxsat berish", f"gg:um:{chat.id}:{uid}")]])
                if message.reply_to_message:
                    await _delete_quiet(message.reply_to_message)   # reply qilingan xabar o'chadi
            else:
                await guard.ban(bot, chat.id, uid, secs)
                text = f"🚫 {target_m} guruhdan chiqarildi ({guard.fmt_duration(secs)}).\nAdmin: {actor_m}"
        elif cmd == "unmute":
            await guard.unrestrict(bot, chat.id, uid)
            text = f"🔈 {target_m} ga yozish ruxsati qaytarildi.\nAdmin: {actor_m}"
        elif cmd == "unban":
            await guard.unban(bot, chat.id, uid)
            text = f"✅ {target_m} qaytarildi (ban olib tashlandi).\nAdmin: {actor_m}"
        elif cmd == "kick":
            await guard.kick(bot, chat.id, uid)
            text = f"👢 {target_m} guruhdan chiqarildi (qayta kirishi mumkin).\nAdmin: {actor_m}"
        elif cmd == "warn":
            reason = " ".join(rest)[:200]
            text = await guard.warn(bot, chat.id, uid, name, reason) + f"\nAdmin: {actor_m}"
        elif cmd == "unwarn":
            cur = gdb.get_warns(chat.id, uid)
            gdb.set_warns(chat.id, uid, cur - 1)
            text = f"♻️ {target_m} ogohlantirishi kamaytirildi: {max(0, cur - 1)}/{guard.cfg_int(chat.id, 'warn_lim')}."
        elif cmd == "trust":
            gdb.set_trusted(chat.id, uid, True)
            text = f"🤝 {target_m} ishonchli a'zo qilindi: spam tekshiruvidan ozod."
        else:  # untrust
            gdb.set_trusted(chat.id, uid, False)
            text = f"{target_m} ishonchlilikdan chiqarildi."
    except TelegramAPIError as e:
        log.warning("buyruq bajarilmadi (%s, %s): %s", cmd, chat.id, e)
        await message.answer("⚠️ Amal bajarilmadi. Botda «A'zolarni cheklash» huquqi borligini tekshiring.")
        return
    gdb.log(chat.id, f"cmd_{cmd}", uid, f"by {actor.id}")
    await _delete_quiet(message)                       # buyruq xabari darhol o'chadi
    await bot.send_message(chat.id, text, reply_markup=btn, disable_web_page_preview=True)


@group_router.message(GROUP, Command("obuna", "obunaolib"))
async def on_sub_command(message: Message, command: CommandObject, bot: Bot):
    """/obuna @kanal — majburiy obuna kanali qo'shadi (yoqadi). /obunaolib @kanal — olib tashlaydi."""
    actor = message.from_user
    if actor is None or not await _can_manage(bot, message.chat.id, actor.id):
        return
    cid = message.chat.id
    args = (command.args or "").strip()
    if command.command == "obunaolib":
        if not args:
            await message.answer("Foydalanish: <code>/obunaolib @kanal</code>")
            return
        token = args.split()[0]
        rows = gdb.list_required(cid)
        hit = [r for r in rows if (token.isdigit() and r["req_id"] == int(token))
               or (token.startswith("@") and r["url"].lower().endswith(token[1:].lower()))]
        if not hit:
            await message.answer("Bu kanal majburiy obunalar ro'yxatida yo'q.")
            return
        gdb.del_required(cid, hit[0]["req_id"])
        guard._sub_cache.clear()
        await message.answer(f"✅ «{escape(hit[0]['title'])}» majburiy obunadan olib tashlandi.")
        gdb.log(cid, "cmd_obunaolib", actor.id, hit[0]["title"])
        return

    # /obuna: @username, chat ID yoki reply qilingan kanal posti (forward)
    if args:
        ref, err = sub._resolve_ref(SimpleNamespace(text=args, forward_origin=None, forward_from_chat=None))
    elif message.reply_to_message:
        ref, err = sub._resolve_ref(message.reply_to_message)
    else:
        ref, err = None, "Foydalanish: <code>/obuna @kanal</code> yoki kanal postiga reply qilib /obuna yozing."
    if err:
        await message.answer(err)
        return
    info, err = await guard.resolve_channel(bot, ref)
    if err:
        await message.answer(err)
        return
    gdb.add_required(cid, info["req_id"], info["title"], info["url"])
    guard.set_cfg(cid, "sub_on", "1")
    guard._sub_cache.clear()
    gdb.log(cid, "cmd_obuna", actor.id, info["title"])
    await message.answer(f"✅ «{escape(info['title'])}» majburiy obunaga qo'shildi. Guruhda yozish uchun shu kanalga "
                         "a'zo bo'lish shart. (O'chirish: /obunaolib)")


@group_router.callback_query(F.data.startswith("gg:um:"))
async def on_unmute_pick(cb: CallbackQuery, bot: Bot):
    _, _, cid, uid = cb.data.split(":")
    cid, uid = int(cid), int(uid)
    if not await _can_manage(bot, cid, cb.from_user.id):
        await cb.answer("Bu tugma faqat adminlar uchun.", show_alert=True)
        return
    try:
        await guard.unrestrict(bot, cid, uid)
    except TelegramAPIError:
        await cb.answer("Amal bajarilmadi. Botda huquq yetarli emasmi?", show_alert=True)
        return
    await cb.answer("Bajarildi")
    name = await _member_name(bot, cid, uid)
    await _safe_edit(cb, f"🔈 {guard.mention(uid, name)} ga yozish ruxsati qaytarildi.")
    gdb.log(cid, "cmd_unmute", uid, f"by {cb.from_user.id}")


@group_router.callback_query(F.data.startswith("gg:mt:"))
async def on_mute_pick(cb: CallbackQuery, bot: Bot):
    parts = cb.data.split(":")
    cid, uid, secs = int(parts[2]), int(parts[3]), int(parts[4])
    reply_mid = int(parts[5]) if len(parts) > 5 else 0
    if not await _can_manage(bot, cid, cb.from_user.id):
        await cb.answer("Bu tugma faqat adminlar uchun.", show_alert=True)
        return
    await cb.answer()   # darhol javob: tugma tez ishlasin
    name = await _member_name(bot, cid, uid)
    try:
        await guard.restrict(bot, cid, uid, secs, name=name)
    except TelegramAPIError:
        await _safe_edit(cb, "⚠️ Amal bajarilmadi. Botda «A'zolarni cheklash» huquqi borligini tekshiring.")
        return
    await _delete_by_id(bot, cid, reply_mid)   # buyruq reply qilingan xabar
    # bitta xabar: tanlash oynasi shu yerda «yozish rejimiga tushdi» xabariga aylanadi
    await _safe_edit(cb, f"🔇 {guard.mention(uid, name)} yozish rejimiga tushdi\n• Muddat: {guard.fmt_duration(secs)}",
                     _kb([[("✅ Ruxsat berish", f"gg:um:{cid}:{uid}")]]))
    gdb.log(cid, "cmd_mute", uid, f"by {cb.from_user.id}")


# ---------- guruhda xabar himoyasi: obuna + anti-spam (modul 2 va 4) ----------

class GroupGuardMiddleware(BaseMiddleware):
    """Guruh xabarlari: 1) majburiy obuna, 2) anti-spam. Adminlar va ishonchlilar o'tkazib yuboriladi."""

    async def __call__(self, handler, event: Message, data):
        chat = getattr(event, "chat", None)
        user = getattr(event, "from_user", None)
        if chat is None or chat.type not in GROUP_TYPES or user is None or user.is_bot:
            return await handler(event, data)
        if event.new_chat_members or event.left_chat_member or event.pinned_message:
            return await handler(event, data)
        if gdb.get_chat(chat.id) is None:
            gdb.upsert_chat(chat.id, chat.title or "", 0, True)
        bot: Bot = data["bot"]
        if await guard.is_exempt(bot, chat.id, user.id):
            return await handler(event, data)

        if guard.cfg_on(chat.id, "sub_on"):
            try:
                missing = await guard.missing_subs(bot, chat.id, user.id)
            except TelegramAPIError:
                missing = []
            if missing:
                await _delete(bot, chat.id, event.message_id)
                await _sub_notice(bot, chat.id, user.id, user.full_name, missing)
                return None

        kind = guard.find_violation(chat.id, user.id, event)
        if kind:
            await _delete(bot, chat.id, event.message_id)
            gdb.log(chat.id, "violation", user.id, kind)
            action = guard.protection_action(chat.id, kind)
            if action != "DELETE":
                text = await guard.apply_action(bot, chat.id, user.id, user.full_name, action, _PROT_NAME.get(kind, kind))
                if text:
                    await guard.send_notice(bot, chat.id, text, ttl=60)
            return None
        return await handler(event, data)


_PROT_NAME = dict(guard.PROTECTIONS)


async def _delete(bot: Bot, chat_id: int, msg_id: int) -> None:
    try:
        await bot.delete_message(chat_id, msg_id)
    except TelegramAPIError:
        pass


async def _sub_notice(bot: Bot, chat_id: int, uid: int, name: str, missing) -> None:
    key = (chat_id, uid)
    now = time.monotonic()
    if _notice_at.get(key, 0) > now:
        return
    _notice_at[key] = now + 120
    rows = []
    for r in missing:
        if r["url"]:
            rows.append([ibtn(text=f"📢 {r['title']}", url=r["url"])])
    rows.append([ibtn(text="✅ Tekshirish", callback_data=f"gg:sb:{chat_id}:{uid}")])
    names = "\n".join(f"• {escape(r['title'])}" for r in missing)
    text = (f"{guard.mention(uid, name)}, guruhda yozish uchun quyidagi kanal(lar)ga a'zo bo'ling, "
            f"so'ng «✅ Tekshirish» ni bosing:\n{names}")
    try:
        msg = await bot.send_message(chat_id, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    except TelegramAPIError:
        return
    gdb.add_job(chat_id, msg.message_id, 120)


@group_router.callback_query(F.data.startswith("gg:sb:"))
async def on_sub_recheck(cb: CallbackQuery, bot: Bot):
    _, _, cid, uid = cb.data.split(":")
    cid, uid = int(cid), int(uid)
    if cb.from_user.id != uid:
        await cb.answer("Bu tugma siz uchun emas.", show_alert=True)
        return
    guard._sub_cache.pop((cid, uid), None)
    missing = await guard.missing_subs(bot, cid, uid)
    if missing:
        await cb.answer("Hali barcha kanallarga a'zo bo'lmagansiz.", show_alert=True)
        return
    await cb.answer("Rahmat! Endi yozishingiz mumkin.")
    try:
        await cb.message.delete()
    except TelegramAPIError:
        pass


# ---------- CAPTCHA tugmalari: guruhda (c) va shaxsiy chatda (j) ----------

@group_router.callback_query(F.data.startswith("gg:ok:"))
async def on_captcha_button(cb: CallbackQuery, bot: Bot):
    _, _, kind, cid, uid = cb.data.split(":")
    cid, uid = int(cid), int(uid)
    if cb.from_user.id != uid:
        await cb.answer("Bu tekshiruv siz uchun emas.", show_alert=True)
        return
    await cb.answer("✅ Tasdiqlandi")
    await guard.captcha_passed(bot, kind, cid, uid, cb.from_user.full_name)
    if kind == "j":
        await _safe_edit(cb, "✅ Tekshiruv o'tildi. So'rovingiz qabul qilinmoqda...")


@group_router.callback_query(F.data.startswith("gg:ch:"))
async def on_captcha_math(cb: CallbackQuery, bot: Bot):
    _, _, kind, cid, uid, val = cb.data.split(":")
    cid, uid = int(cid), int(uid)
    if cb.from_user.id != uid:
        await cb.answer("Bu tekshiruv siz uchun emas.", show_alert=True)
        return
    row = gdb.get_pending(kind, cid, uid)
    if row is None or row["status"] != "pending":
        await cb.answer("Tekshiruv muddati tugagan.", show_alert=True)
        return
    if val != row["answer"]:
        await cb.answer("Noto'g'ri javob, qayta urinib ko'ring.", show_alert=True)
        return
    await cb.answer("✅ To'g'ri")
    await guard.captcha_passed(bot, kind, cid, uid, cb.from_user.full_name)
    if kind == "j":
        await _safe_edit(cb, "✅ Tekshiruv o'tildi. So'rovingiz qabul qilinmoqda...")


# ---------- shaxsiy chat: /guruh sozlama paneli ----------

class GG(StatesGroup):
    text = State()
    channel = State()
    photo = State()


async def _groups_for(bot: Bot, uid: int) -> list:
    out = []
    for row in gdb.list_chats(active_only=True):
        if await _can_manage(bot, row["chat_id"], uid):
            out.append(row)
    return out


@private_router.message(PRIVATE, Command("guruh"))
async def cmd_guruh(message: Message, bot: Bot, state: FSMContext):
    if not common.is_admin(message.from_user.id):
        return
    await state.clear()
    rows = await _groups_for(bot, message.from_user.id)
    if not rows:
        await message.answer("Hali hech bir guruhda botni boshqarish uchun ulanmagan.\n"
                             "Botni guruhga administrator qiling — u sizga to'liq yo'riqnoma yuboradi.")
        return
    kb = _kb([[(f"👥 {r['title'] or r['chat_id']}", f"gg:ui:{r['chat_id']}:home")] for r in rows])
    await message.answer("Qaysi guruhni sozlaysiz?", reply_markup=kb)


async def _home(cid: int, bot: Bot) -> tuple[str, InlineKeyboardMarkup]:
    rights = await guard.bot_rights(bot, cid)
    text = (f"<b>👥 {escape(_rows_title(cid))}</b>\n\n"
            "Ikki bo'lim:\n"
            "1️⃣ <b>Guruh boshqaruvi</b> — ban, mute, warn va ogohlantirish limiti.\n"
            "2️⃣ <b>Himoya va kirish</b> — majburiy obuna, anti-spam, qo'shilish so'rovlari, CAPTCHA, xush kelibsiz."
            + guard.rights_warning(rights))
    return text, _kb([
        [("👮 1. Guruh boshqaruvi", f"gg:ui:{cid}:mod")],
        [("🛡 2. Himoya va kirish", f"gg:ui:{cid}:def")],
        [("⬅️ Guruhlar", "gg:ui:0:list")],
    ])


async def _mod_screen(cid: int) -> tuple[str, InlineKeyboardMarkup]:
    lim = guard.cfg_int(cid, "warn_lim")
    act = guard.cfg(cid, "warn_act")
    text = (f"<b>👮 Guruh boshqaruvi</b>\n\n"
            f"Ogohlantirish limiti: <b>{lim}</b> — limitga yetganda: <b>{'chiqarish' if act == 'BAN' else 'cheklash'}</b>\n"
            f"Standart mute muddati: <b>{_mute_label(guard.cfg_int(cid, 'mute_min'))}</b>\n"
            f"Ishonchli a'zolar: <b>{gdb.count_trusted(cid)}</b> (reply + <code>/trust</code> bilan qo'shiladi)\n\n"
            "Buyruqlar: /mute, /unmute, /ban, /unban, /kick, /warn, /unwarn, /trust, /untrust.\n"
            "Odamning xabariga reply qiling va yozing: <code>/mute 2h</code>.")
    return text, _kb([
        [(f"⚠️ Ogohlantirish limiti: {lim}", f"gg:ui:{cid}:cy:warn_lim")],
        [(f"Limitdan keyin: {'BAN' if act == 'BAN' else 'MUTE'}", f"gg:ui:{cid}:cy:warn_act")],
        [(f"🔇 Standart mute: {_mute_label(guard.cfg_int(cid, 'mute_min'))}", f"gg:ui:{cid}:cy:mute_min")],
        [("📋 Yo'riqnoma", f"gg:ui:{cid}:help")],
        [("⬅️ Orqaga", f"gg:ui:{cid}:home")],
    ])


async def _def_screen(cid: int) -> tuple[str, InlineKeyboardMarkup]:
    text = "<b>🛡 Himoya va kirish</b>\n\nKerakli bo'limni tanlang. Har bir funksiya alohida yoqiladi."
    return text, _kb([
        [(f"📢 Majburiy obuna: {_onoff(guard.cfg_on(cid, 'sub_on'))}", f"gg:ui:{cid}:sub")],
        [("🚫 Anti-spam", f"gg:ui:{cid}:ap")],
        [("📝 Qo'shilish so'rovlari", f"gg:ui:{cid}:jr")],
        [("🤖 CAPTCHA", f"gg:ui:{cid}:cp")],
        [("👋 Xush kelibsiz", f"gg:ui:{cid}:wc")],
        [("⬅️ Orqaga", f"gg:ui:{cid}:home")],
    ])


async def _sub_screen(cid: int) -> tuple[str, InlineKeyboardMarkup]:
    rows = gdb.list_required(cid)
    lst = "\n".join(f"• {escape(r['title'])}" for r in rows) or "Hali kanal qo'shilmagan."
    text = (f"<b>📢 Majburiy obuna</b> — {_onoff(guard.cfg_on(cid, 'sub_on'))}\n\n"
            "Guruhda yozish uchun shu kanallarga a'zo bo'lish shart. Obuna bo'lmagan xabarlar o'chiriladi.\n"
            "Bot kanalda administrator bo'lishi kerak.\n\n" + lst)
    kb = [[(_onoff(guard.cfg_on(cid, "sub_on")), f"gg:ui:{cid}:tg:sub_on")]]
    kb.append([("➕ Kanal qo'shish", f"gg:ui:{cid}:chan")])
    for r in rows:
        kb.append([(f"❌ {r['title'][:40]}", f"gg:ui:{cid}:subdel:{r['req_id']}")])
    kb.append([("⬅️ Orqaga", f"gg:ui:{cid}:def")])
    return text, _kb(kb)


async def _ap_screen(cid: int) -> tuple[str, InlineKeyboardMarkup]:
    text = ("<b>🚫 Anti-spam</b>\n\nHar tur: yoqish/o'chirish va jazo. Tugma: <b>o'chirish</b> — xabar o'chadi; "
            "<b>ogohlantirish</b>, <b>cheklash</b>, <b>chiqarish</b> ham qo'shiladi.\n"
            "Adminlar va ishonchlilar umuman tekshirilmaydi; ruxsat etilgan havolalar va so'zlar esa faqat "
            "o'sha tur bo'yicha o'tkaziladi.")
    kb = []
    for kind, name in guard.PROTECTIONS:
        on = guard.cfg_on(cid, f"ap_{kind}")
        act = guard.cfg(cid, f"apa_{kind}")
        kb.append([(f"{'✅' if on else '⬜'} {name}", f"gg:ui:{cid}:apt:{kind}"),
                   (f"→ {guard.ACTION_TITLE.get(act, act)}", f"gg:ui:{cid}:apa:{kind}")])
    kb.append([("🔗 Ruxsat etilgan havolalar", f"gg:ui:{cid}:txt:allow_links")])
    kb.append([("🔤 Ruxsat etilgan so'zlar", f"gg:ui:{cid}:txt:allow_words")])
    kb.append([("📣 Reklama so'zlari", f"gg:ui:{cid}:txt:ads_words")])
    kb.append([("⚠️ Shubhali so'zlar", f"gg:ui:{cid}:txt:bad_words")])
    kb.append([("⬅️ Orqaga", f"gg:ui:{cid}:def")])
    return text, _kb(kb)


async def _jr_screen(cid: int) -> tuple[str, InlineKeyboardMarkup]:
    since = guard._day_start()
    text = (f"<b>📝 Qo'shilish so'rovlari</b>\n\n"
            f"Kutilmoqda: <b>{len(gdb.list_pending_joins(cid))}</b>\n"
            f"Bugun qabul qilingan: <b>{gdb.approved_since(cid, since)}</b>\n"
            f"Jami qabul qilingan: <b>{gdb.count_joins(cid, 'approved')}</b>\n"
            f"Jami rad etilgan: <b>{gdb.count_joins(cid, 'declined') + gdb.count_joins(cid, 'expired')}</b>\n\n"
            "Bot ishlashi uchun «Foydalanuvchilarni taklif qilish» huquqi kerak.")
    lim = guard.cfg_int(cid, "jr_limit")
    return text, _kb([
        [(f"Avtomatik qabul: {_onoff(guard.cfg_on(cid, 'jr_on'))}", f"gg:ui:{cid}:tg:jr_on")],
        [(f"Kunlik limit: {lim or 'cheksiz'}", f"gg:ui:{cid}:cy:jr_limit")],
        [(f"CAPTCHA bilan: {_onoff(guard.cfg_on(cid, 'jr_captcha'))}", f"gg:ui:{cid}:tg:jr_captcha")],
        [("✅ Kutayotganlarni qabul qilish", f"gg:ui:{cid}:jrall")],
        [("⬅️ Orqaga", f"gg:ui:{cid}:def")],
    ])


async def _cp_screen(cid: int) -> tuple[str, InlineKeyboardMarkup]:
    text = ("<b>🤖 CAPTCHA</b>\n\nYangi a'zo guruhga kirganda cheklanadi va tekshiruvdan o'tishi kerak. "
            "Tekshiruv turi: <b>tugma</b> (✅ Men odamman) yoki <b>matematika</b> (to'g'ri javobni tanlash).")
    return text, _kb([
        [(f"CAPTCHA: {_onoff(guard.cfg_on(cid, 'cp_on'))}", f"gg:ui:{cid}:tg:cp_on")],
        [(f"Turi: {'tugma' if guard.cfg(cid, 'cp_type') == 'button' else 'matematika'}", f"gg:ui:{cid}:cy:cp_type")],
        [(f"Vaqt: {guard.cfg_int(cid, 'cp_time')} soniya", f"gg:ui:{cid}:cy:cp_time")],
        [(f"O'tmasa: {guard.cfg(cid, 'cp_fail')}", f"gg:ui:{cid}:cy:cp_fail")],
        [("✏️ Matn", f"gg:ui:{cid}:txt:cp_text")],
        [("⬅️ Orqaga", f"gg:ui:{cid}:def")],
    ])


async def _wc_screen(cid: int) -> tuple[str, InlineKeyboardMarkup]:
    text = ("<b>👋 Xush kelibsiz</b>\n\nYangi a'zoni kutib olish xabari. CAPTCHA yoqilgan bo'lsa, "
            "u o'tgandan keyin yuboriladi.")
    dl = guard.cfg_int(cid, "wc_del")
    dl_label = f"{dl} soniyadan keyin" if dl else "o'chirilmaydi"
    return text, _kb([
        [(f"Xush kelibsiz: {_onoff(guard.cfg_on(cid, 'wc_on'))}", f"gg:ui:{cid}:tg:wc_on")],
        [("✏️ Matn", f"gg:ui:{cid}:txt:wc_text")],
        [("🖼 Rasm", f"gg:ui:{cid}:photo")],
        [("🔘 Tugmalar", f"gg:ui:{cid}:txt:wc_buttons")],
        [(f"Xabar o'chishi: {dl_label}", f"gg:ui:{cid}:cy:wc_del")],
        [(f"Chiqib ketganlar: {_onoff(guard.cfg_on(cid, 'wc_left_on'))}", f"gg:ui:{cid}:tg:wc_left_on")],
        [("✏️ Chiqish matni", f"gg:ui:{cid}:txt:wc_left_text")],
        [("⬅️ Orqaga", f"gg:ui:{cid}:def")],
    ])


_SCREENS = {"home": None, "mod": _mod_screen, "def": _def_screen, "sub": _sub_screen, "ap": _ap_screen,
            "jr": _jr_screen, "cp": _cp_screen, "wc": _wc_screen}
_TOGGLE_KEYS = {"sub_on", "ap_links", "ap_usernames", "ap_forward", "ap_ads", "ap_words", "ap_repeat", "ap_flood",
                "jr_on", "jr_captcha", "cp_on", "wc_on", "wc_left_on"}
_SECTION_OF = {"sub_on": "sub", "jr_on": "jr", "jr_captcha": "jr", "cp_on": "cp", "wc_on": "wc", "wc_left_on": "wc"}


@private_router.callback_query(F.data.startswith("gg:ui:"))
async def on_ui(cb: CallbackQuery, bot: Bot, state: FSMContext):
    parts = cb.data.split(":")
    cid = int(parts[2])
    action = parts[3] if len(parts) > 3 else "home"
    args = parts[4:]
    if not common.is_admin(cb.from_user.id):
        await cb.answer("Faqat adminlar.", show_alert=True)
        return

    if action == "list":
        rows = await _groups_for(bot, cb.from_user.id)
        await cb.answer()
        await _safe_edit(cb, "Qaysi guruhni sozlaysiz?",
                         _kb([[(f"👥 {r['title'] or r['chat_id']}", f"gg:ui:{r['chat_id']}:home")] for r in rows]))
        return
    if not await _can_manage(bot, cid, cb.from_user.id):
        await cb.answer("Bu guruhda siz admin emassiz.", show_alert=True)
        return
    await cb.answer()

    if action == "help":
        await _safe_edit(cb, guard.explanation_text(_rows_title(cid)),
                         _kb([[("⬅️ Orqaga", f"gg:ui:{cid}:mod")]]))
        return
    if action in ("home", "mod", "def", "sub", "ap", "jr", "cp", "wc"):
        if action == "home":
            text, kb = await _home(cid, bot)
        else:
            text, kb = await _SCREENS[action](cid)
        await _safe_edit(cb, text, kb)
        return
    if action == "tg" and args and args[0] in _TOGGLE_KEYS:
        key = args[0]
        guard.set_cfg(cid, key, "0" if guard.cfg_on(cid, key) else "1")
        section = _SECTION_OF.get(key, "ap")
        text, kb = await _SCREENS[section](cid)
        await _safe_edit(cb, text, kb)
        return
    if action == "apt" and args:
        key = args[0]
        guard.set_cfg(cid, f"ap_{key}", "0" if guard.cfg_on(cid, f"ap_{key}") else "1")
        text, kb = await _ap_screen(cid)
        await _safe_edit(cb, text, kb)
        return
    if action == "apa" and args:
        key = args[0]
        guard.set_cfg(cid, f"apa_{key}", _cycle_next(guard.cfg(cid, f"apa_{key}"), guard.ACTIONS))
        text, kb = await _ap_screen(cid)
        await _safe_edit(cb, text, kb)
        return
    if action == "cy" and args and args[0] in _LIMITS:
        key = args[0]
        guard.set_cfg(cid, key, _cycle_next(guard.cfg(cid, key), _LIMITS[key]))
        section = "mod" if key in ("warn_lim", "warn_act", "mute_min") else ("jr" if key == "jr_limit" else
                                                                               ("wc" if key == "wc_del" else "cp"))
        text, kb = await _SCREENS[section](cid)
        await _safe_edit(cb, text, kb)
        return
    if action == "subdel" and args:
        gdb.del_required(cid, int(args[0]))
        guard._sub_cache.clear()
        text, kb = await _sub_screen(cid)
        await _safe_edit(cb, text, kb)
        return
    if action == "jrall":
        n = await guard.approve_waiting(bot, cid)
        await cb.message.answer(f"✅ {n} ta kutayotgan so'rov qabul qilindi.")
        text, kb = await _jr_screen(cid)
        await _safe_edit(cb, text, kb)
        return
    if action == "chan":
        await state.set_state(GG.channel)
        await state.update_data(cid=cid)
        await cb.message.answer("Majburiy obuna kanalini yuboring: @username, t.me havolasi yoki kanaldan post "
                                "forward qiling. Bekor qilish: /cancel")
        return
    if action == "photo":
        await state.set_state(GG.photo)
        await state.update_data(cid=cid)
        await cb.message.answer("Xush kelibsiz uchun rasm yuboring. O'chirish uchun «-» yozing. Bekor qilish: /cancel")
        return
    if action == "txt" and args and args[0] in _TEXT_KEYS:
        await state.set_state(GG.text)
        await state.update_data(cid=cid, key=args[0])
        await cb.message.answer(f"<b>{escape(_TEXT_KEYS[args[0]])}</b>\n\nYangi matnni yuboring. "
                                "Bekor qilish: /cancel")
        return


def _back_kb(cid: int, section: str) -> InlineKeyboardMarkup:
    return _kb([[("⬅️ Sozlamalarga qaytish", f"gg:ui:{cid}:{section}")]])


@private_router.message(GG.text, PRIVATE)
async def on_text_input(message: Message, state: FSMContext):
    data = await state.get_data()
    cid, key = data.get("cid"), data.get("key")
    raw = (message.text or "").strip()
    if raw == "/cancel":
        await state.clear()
        await message.answer("Bekor qilindi.")
        return
    if not raw:
        await message.answer("Matn yuboring yoki /cancel.")
        return
    if key == "wc_buttons" and raw == "-":
        raw = ""
    guard.set_cfg(cid, key, raw[:2000])
    await state.clear()
    section = "wc" if key.startswith("wc_") else ("cp" if key == "cp_text" else "ap")
    await message.answer("✅ Saqlandi.", reply_markup=_back_kb(cid, section))


@private_router.message(GG.photo, PRIVATE)
async def on_photo_input(message: Message, state: FSMContext):
    data = await state.get_data()
    cid = data.get("cid")
    if message.text and message.text.strip() == "/cancel":
        await state.clear()
        await message.answer("Bekor qilindi.")
        return
    if message.text and message.text.strip() == "-":
        guard.set_cfg(cid, "wc_photo", "")
    elif message.photo:
        guard.set_cfg(cid, "wc_photo", message.photo[-1].file_id)
    else:
        await message.answer("Rasm yuboring yoki «-» yozing.")
        return
    await state.clear()
    await message.answer("✅ Saqlandi.", reply_markup=_back_kb(cid, "wc"))


@private_router.message(GG.channel, PRIVATE)
async def on_channel_input(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    cid = data.get("cid")
    if message.text and message.text.strip() == "/cancel":
        await state.clear()
        await message.answer("Bekor qilindi.")
        return
    ref, err = sub._resolve_ref(message)
    if err:
        await message.answer(err)
        return
    info, err = await guard.resolve_channel(bot, ref)
    if err:
        await message.answer(err)
        return
    gdb.add_required(cid, info["req_id"], info["title"], info["url"])
    guard._sub_cache.clear()
    await state.clear()
    await message.answer(f"✅ Qo'shildi: {escape(info['title'])}", reply_markup=_back_kb(cid, "sub"))
