"""Majburiy obuna: foydalanuvchi kanal/guruhlarga obuna bo'lmaguncha botdan foydalana olmaydi.

Admin panel > Majburiy obuna orqali ochiq va yopiq kanal/guruhlar ulanadi.
Bot ulangan kanal/guruhda ADMIN bo'lishi shart, aks holda obunani tekshira olmaydi.
"""
import logging
import time
from html import escape

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

import db
from common import ADMIN_IDS, MENU_TEXTS, NOT_SPECIAL, AdminOnly, DEFAULT_TEXTS, ibtn, is_admin, main_kb

router = Router()          # hamma uchun: "Tekshirish" tugmasi, guruhda /id
admin_router = Router()    # faqat adminlar uchun: ulash va boshqarish
admin_router.message.filter(AdminOnly())
admin_router.callback_query.filter(AdminOnly())

SUB_TEXT = (
    "Botdan foydalanish uchun quyidagi kanal/guruhlarga obuna bo'ling, "
    "so'ng «✅ Tekshirish» tugmasini bosing."
)
OK_STATUSES = {"creator", "administrator", "member"}
CACHE_TTL = 30  # soniya: obunasi to'liq bo'lganlar qayta-qayta tekshirilmaydi

_ok_cache: dict[int, float] = {}
_warned: set[int] = set()


class ReqAdd(StatesGroup):
    chat = State()
    link = State()


HELP = (
    "<b>Majburiy obuna: kanal yoki guruh ulash</b>\n\n"
    "<b>1-qadam.</b> Botni kanal (guruh) ga <b>administrator</b> qiling:\n"
    "Kanal > Administratorlar > Administrator qo'shish > botni toping.\n"
    "Yopiq kanalda botga «Foydalanuvchilarni havola orqali taklif qilish» huquqi ham bering, "
    "shunda bot taklif havolasini o'zi yaratadi.\n\n"
    "<b>2-qadam.</b> Shu yerga quyidagilardan birini yuboring:\n"
    "• <b>Ochiq kanal/guruh:</b> @username yoki t.me/username\n"
    "• <b>Yopiq kanal:</b> kanaldan istalgan postni shu botga <b>forward</b> qiling\n"
    "• <b>Yopiq guruh:</b> chat ID si (-100 bilan boshlanadi). Uni bilish uchun botni "
    "guruhga admin qiling va guruhda /id deb yozing, bot ID ni yuboradi.\n\n"
    "<b>3-qadam.</b> Bot o'zi tekshiradi: admin ekanligini, havolani. Muvaffaqiyatli bo'lsa "
    "ro'yxatga qo'shiladi va foydalanuvchilar uchun majburiy bo'ladi.\n\n"
    "Eslatma: bot admin bo'lmasa yoki kanal o'chirilsa, obuna tekshiruvi vaqtincha o'chadi "
    "(foydalanuvchilar to'sib qo'yilmaydi) va adminga ogohlantirish keladi."
)


# ---------- obunani tekshirish ----------

async def is_member(bot: Bot, chat_id: int, uid: int):
    """True / False, tekshirib bo'lmasa None."""
    try:
        m = await bot.get_chat_member(chat_id, uid)
    except TelegramRetryAfter:
        return None
    except (TelegramBadRequest, TelegramForbiddenError):
        return None
    if m.status in OK_STATUSES:
        return True
    if m.status == "restricted":
        return bool(getattr(m, "is_member", False))
    return False


async def warn_admins(bot: Bot, row, reason: str) -> None:
    if row["chat_id"] in _warned:
        return
    _warned.add(row["chat_id"])
    text = (
        f"⚠️ «{escape(row['title'])}» uchun obunani tekshirib bo'lmadi ({escape(reason)}).\n"
        "Bot shu kanal/guruhda administrator ekanini tekshiring. "
        "Shu vaqtgacha bu kanal bo'yicha foydalanuvchilar to'sib qo'yilmaydi."
    )
    for aid in ADMIN_IDS:
        try:
            await bot.send_message(aid, text)
        except Exception:
            pass


async def missing_chats(bot: Bot, uid: int, use_cache: bool = True):
    """Foydalanuvchi obuna bo'lmagan majburiy chatlar ro'yxati."""
    rows = db.list_required()
    if not rows:
        return []
    if use_cache and _ok_cache.get(uid, 0) > time.monotonic():
        return []
    missing = []
    for r in rows:
        res = await is_member(bot, r["chat_id"], uid)
        if res is None:
            await warn_admins(bot, r, "bot admin emas yoki chat topilmadi")
        elif res:
            _warned.discard(r["chat_id"])
        elif res is False:
            missing.append(r)
    if not missing:
        _ok_cache[uid] = time.monotonic() + CACHE_TTL
    else:
        _ok_cache.pop(uid, None)
    return missing


def prompt_kb(missing) -> InlineKeyboardMarkup:
    rows = [[ibtn(f"📢 {r['title']}", "primary", url=r["url"])] for r in missing]  # ko'k
    rows.append([ibtn("✅ Tekshirish", "success", callback_data="sub:check")])      # yashil
    return InlineKeyboardMarkup(inline_keyboard=rows)


def prompt_text() -> str:
    return db.get_text("sub_text", SUB_TEXT)


class SubscriptionMiddleware(BaseMiddleware):
    """Adminlardan tashqari hamma uchun: obuna bo'lmagan bo'lsa, so'rov chiqadi."""

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        chat = getattr(event, "chat", None) or getattr(getattr(event, "message", None), "chat", None)
        if user is None or user.is_bot or (chat is not None and chat.type != "private"):
            return await handler(event, data)
        if getattr(event, "successful_payment", None) is not None or getattr(event, "invoice_payload", None) is not None:   # to'lov: to'xtatilmaydi
            return await handler(event, data)
        if is_admin(user.id) or not db.list_required():
            return await handler(event, data)
        if isinstance(event, CallbackQuery) and event.data == "sub:check":
            return await handler(event, data)

        bot: Bot = data["bot"]
        db.upsert_user(user.id, user.username, user.full_name)
        try:
            missing = await missing_chats(bot, user.id)
        except Exception:
            logging.exception("obunani tekshirishda xato")
            return await handler(event, data)  # xato bo'lsa, foydalanuvchini to'smaymiz
        try:   # referal nazorati: kanaldan chiqqan bo'lsa bekor, to'liq obunada tasdiq/tiklash
            import referral
            referral.on_sub_result(user.id, [r["title"] for r in missing])
        except Exception:
            logging.exception("referal holatini yangilab bo'lmadi")
        if not missing:
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            await event.answer("Avval kanallarga obuna bo'ling.", show_alert=True)
            await event.message.answer(prompt_text(), reply_markup=prompt_kb(missing))
        else:
            await event.answer(prompt_text(), reply_markup=prompt_kb(missing))
        return None


# ---------- hamma uchun ----------

@router.callback_query(F.data == "sub:check")
async def sub_check(cb: CallbackQuery, bot: Bot):
    uid = cb.from_user.id
    missing = await missing_chats(bot, uid, use_cache=False)
    if missing:
        await cb.answer("Hali hamma kanalga obuna bo'lmadingiz.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=prompt_kb(missing))
        except TelegramBadRequest:
            pass
        return
    await cb.answer("✅ Rahmat!")
    try:
        await cb.message.delete()
    except TelegramBadRequest:
        pass
    db.upsert_user(uid, cb.from_user.username, cb.from_user.full_name)
    try:
        import referral
        referral.on_sub_result(uid, [])
    except Exception:
        logging.exception("referal holatini yangilab bo'lmadi")
    import botcfg
    await botcfg.send(cb.message, "welcome", reply_markup=main_kb(uid), name=cb.from_user.first_name or "do'st")


@router.message(Command("id"))
async def cmd_chat_id(message: Message):
    """Guruhda adminlar uchun: chat ID sini ko'rsatadi (yopiq guruhni ulash uchun)."""
    if message.chat.type == "private" or not message.from_user or not is_admin(message.from_user.id):
        return
    await message.answer(f"Chat ID: <code>{message.chat.id}</code>")


# ---------- admin: boshqarish ----------

def _ago_ok(flag) -> str:
    return "✅" if flag else "⚠️"


async def bot_is_admin(bot: Bot, chat_id: int):
    try:
        me = await bot.get_me()
        m = await bot.get_chat_member(chat_id, me.id)
    except (TelegramBadRequest, TelegramForbiddenError) as e:
        return False, str(e)
    return m.status in ("administrator", "creator"), m.status


async def req_view(bot: Bot | None = None, check: bool = False):
    rows = db.list_required(only_active=False)
    lines = []
    for r in rows:
        mark = "" if r["active"] else "⏸ "
        if check and bot is not None:
            ok, _ = await bot_is_admin(bot, r["chat_id"])
            mark += _ago_ok(ok) + " "
        lines.append(f"{mark}{escape(r['title'])} <code>{r['chat_id']}</code>")
    text = (
        f"<b>Majburiy obuna</b> ({len(rows)})\n\n"
        + ("\n".join(lines) if lines else "Hozircha ulangan kanal/guruh yo'q.")
        + "\n\n⏸ — vaqtincha faolsizlantirilgan (tekshirilmaydi). 🗑 o'chirish, ⏯ faol/nofaol."
    )
    kb = [[ibtn(f"🗑 {r['title']}", callback_data=f"rq:del:{r['id']}"),
           ibtn("⏯ Yoqish" if not r["active"] else "⏯ O'chirib turish", callback_data=f"rq:tog:{r['id']}")] for r in rows[:30]]
    kb.append([ibtn("➕ Kanal/guruh ulash", "success", callback_data="rq:add")])
    kb.append([
        ibtn("🔄 Holatni tekshirish", "primary", callback_data="rq:test"),
        ibtn("📖 Qanday ulanadi?", callback_data="rq:help"),
    ])
    kb.append([ibtn("Orqaga", callback_data="adm:menu")])
    return text, InlineKeyboardMarkup(inline_keyboard=kb)


async def _edit(cb: CallbackQuery, text: str, kb=None) -> None:
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass


@admin_router.callback_query(F.data.startswith("rq:"))
async def rq_callback(cb: CallbackQuery, state: FSMContext, bot: Bot):
    parts = cb.data.split(":")
    act = parts[1]
    arg = parts[2] if len(parts) > 2 else ""
    await state.clear()
    toast = None

    if act == "menu":
        view = await req_view()
    elif act == "test":
        view = await req_view(bot, check=True)
        toast = "Tekshirildi: ✅ bot admin, ⚠️ admin emas"
    elif act == "help":
        view = (HELP, InlineKeyboardMarkup(inline_keyboard=[
            [ibtn("➕ Kanal/guruh ulash", "success", callback_data="rq:add")],
            [ibtn("Orqaga", callback_data="rq:menu")],
        ]))
    elif act == "add":
        await state.set_state(ReqAdd.chat)
        view = (HELP, InlineKeyboardMarkup(inline_keyboard=[[ibtn("Orqaga", callback_data="rq:menu")]]))
    elif act == "del" and arg.isdigit():
        r = db.get_required(int(arg))
        name = escape(r["title"]) if r else arg
        view = (f"«{name}» majburiy obunadan olib tashlansinmi?", InlineKeyboardMarkup(inline_keyboard=[[
            ibtn("Ha", "danger", callback_data=f"rq:delok:{arg}"),
            ibtn("Yo'q", callback_data="rq:menu"),
        ]]))
    elif act == "tog" and arg.isdigit():
        r = db.get_required(int(arg))
        if r:
            db.set_required_active(int(arg), not r["active"])
            _ok_cache.clear()
            _on_required_changed(cb.from_user.id, "toggle", r["title"])
        toast = "Holat o'zgardi"
        view = await req_view()
    elif act == "delok" and arg.isdigit():
        r = db.get_required(int(arg))
        db.del_required(int(arg))
        _ok_cache.clear()
        _on_required_changed(cb.from_user.id, "delete", r["title"] if r else arg)
        toast = "O'chirildi"
        view = await req_view()
    else:
        view = await req_view()

    await _edit(cb, *view)
    await cb.answer(toast)


def _resolve_ref(message: Message):
    """Xabardan chat ko'rsatkichini oladi: (ref, xato matni)."""
    fo = getattr(message, "forward_origin", None)
    chat = getattr(fo, "chat", None) or getattr(fo, "sender_chat", None)
    chat = chat or getattr(message, "forward_from_chat", None)
    if chat is not None:
        return chat.id, None
    t = (message.text or "").strip()
    if not t:
        return None, "Kanaldan post forward qiling yoki @username / chat ID yuboring."
    if t.lstrip("-").isdigit():
        return int(t), None
    low = t.lower()
    if "t.me/+" in low or "t.me/joinchat" in low or "t.me/c/" in low:
        return None, (
            "Taklif havolasidan chatni aniqlab bo'lmaydi.\n"
            "Yopiq kanaldan istalgan postni botga <b>forward</b> qiling, "
            "yoki chat ID sini (-100...) yuboring."
        )
    for prefix in ("https://t.me/", "http://t.me/", "t.me/", "@"):
        if low.startswith(prefix):
            name = t[len(prefix):].split("/")[0].split("?")[0]
            if name and name.replace("_", "").isalnum():
                return "@" + name, None
    return None, "Tushunmadim. @username, t.me/username, chat ID yoki kanaldan forward yuboring."


@admin_router.message(ReqAdd.chat)
async def rq_got_chat(message: Message, state: FSMContext, bot: Bot):
    if message.text and (message.text.startswith("/") or message.text in MENU_TEXTS):
        return
    ref, err = _resolve_ref(message)
    if err:
        await message.answer(err)
        return
    try:
        chat = await bot.get_chat(ref)
    except (TelegramBadRequest, TelegramForbiddenError):
        await message.answer(
            "Chat topilmadi yoki bot unga kira olmaydi.\n"
            "Botni kanal/guruhga admin qilganingizni va ID/username to'g'riligini tekshiring."
        )
        return
    if chat.type == "private":
        await message.answer("Bu shaxsiy chat. Kanal yoki guruh yuboring.")
        return

    is_adm, status = await bot_is_admin(bot, chat.id)
    if not is_adm:
        await message.answer(
            f"Bot «{escape(chat.title or str(chat.id))}» da administrator emas (holati: {escape(str(status))}).\n"
            "Avval botni administrator qiling, keyin qayta yuboring."
        )
        return

    kind = "channel" if chat.type == "channel" else "group"
    if chat.username:
        await _save(message, state, chat.id, chat.title, f"https://t.me/{chat.username}", kind)
        return

    # yopiq: taklif havolasini bot o'zi yaratadi
    try:
        link = await bot.create_chat_invite_link(chat.id, name="Majburiy obuna")
        await _save(message, state, chat.id, chat.title, link.invite_link, kind)
    except (TelegramBadRequest, TelegramForbiddenError):
        await state.set_state(ReqAdd.link)
        await state.update_data(chat_id=chat.id, title=chat.title or str(chat.id), kind=kind)
        await message.answer(
            "Bot taklif havolasi yarata olmadi (unga «Foydalanuvchilarni taklif qilish» huquqini bering) "
            "yoki havolani o'zingiz yuboring.\n\nYopiq kanal/guruhning taklif havolasini yuboring "
            "(https://t.me/+...)."
        )


@admin_router.message(ReqAdd.link, NOT_SPECIAL)
async def rq_got_link(message: Message, state: FSMContext):
    link = (message.text or "").strip()
    if link.startswith("t.me/"):
        link = "https://" + link
    if not link.startswith(("https://t.me/", "http://t.me/")) or len(link) < 16:
        await message.answer("Havola https://t.me/+... ko'rinishida bo'lsin. Qayta yuboring.")
        return
    d = await state.get_data()
    await _save(message, state, d["chat_id"], d["title"], link, d["kind"])


def _on_required_changed(actor: int, what: str, title: str) -> None:
    """Majburiy kanallar o'zgardi: referal yozuvlari o'chirilmaydi, qayta tekshiruvga belgilanadi; audit logga yoziladi."""
    try:
        import perms
        import referral
        n = referral.on_required_changed()
        perms.audit(actor, "required_" + what, "channel", title, f"{n} referal qayta tekshiruvga")
    except Exception:
        logging.exception("majburiy kanal o'zgarishini qayd etib bo'lmadi")


async def _save(message: Message, state: FSMContext, chat_id: int, title, url: str, kind: str) -> None:
    title = title or str(chat_id)
    db.add_required(chat_id, title, url, kind)
    _on_required_changed(message.from_user.id, "add", title)
    _ok_cache.clear()
    _warned.discard(chat_id)
    await state.clear()
    await message.answer(
        f"✅ Ulandi: <b>{escape(title)}</b>\nHavola: {escape(url)}\n"
        "Endi foydalanuvchilar bu chatga obuna bo'lmaguncha botdan foydalana olmaydi (adminlardan tashqari)."
    )
    bot = message.bot
    text, kb = await req_view(bot, check=True)
    await message.answer(text, reply_markup=kb)
