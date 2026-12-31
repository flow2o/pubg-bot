"""Telegram qatlami: /start, telefon raqami orqali ro'yxatdan o'tish, kirish cheklovi (middleware)."""
import logging
from html import escape

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup

import botcfg
import db
import i18n
import perms
import reg
import referral
from common import ADMIN_IDS, is_admin, main_kb

router = Router()
router.message.filter(F.chat.type == "private")

BTN_SHARE = "📱 TELEFON RAQAMIMNI ULASHISH"
BTN_LATER = "⏭ Keyinroq"


def contact_kb(grace: bool = False) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text=BTN_SHARE, request_contact=True)]]
    if grace:
        rows.append([KeyboardButton(text=BTN_LATER)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, one_time_keyboard=False)


def _name(user) -> str:
    return escape(user.first_name or user.full_name or "do'st")


class RegistrationMiddleware(BaseMiddleware):
    """Server tomonida tekshiruv: bloklanganlar va raqam ulamaganlar faqat /start, /lang va raqam yuborishdan foydalana oladi."""

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        chat = getattr(event, "chat", None) or getattr(getattr(event, "message", None), "chat", None)
        if user is None or user.is_bot or (chat is not None and chat.type != "private") or is_admin(user.id):
            return await handler(event, data)
        if getattr(event, "successful_payment", None) is not None or getattr(event, "invoice_payload", None) is not None:   # to'lov: to'xtatilmaydi
            return await handler(event, data)
        _remember_referral(event, user)
        lang = i18n.lang_of(user.id)
        row = reg.user_row(user.id)
        if row and row["banned"]:
            await _deny(event, botcfg.tt("banned", lang))
            return None
        if reg.allowed(user.id):
            return await handler(event, data)
        # raqam ulamagan foydalanuvchi
        if isinstance(event, Message):
            text = event.text or ""
            if event.contact or text.startswith(("/start", "/lang", "/language", "/til")):
                return await handler(event, data)
            await event.answer(botcfg.tt("phone_required", lang), reply_markup=contact_kb())
        elif isinstance(event, CallbackQuery):
            if (event.data or "").startswith("lg:"):
                return await handler(event, data)
            await event.answer(botcfg.tt("phone_required", lang)[:190], show_alert=True)
        return None


def _remember_referral(event, user) -> None:
    """`/start ref_<id>` ni obuna tekshiruvidan OLDIN yozadi: aks holda obuna middleware yangi foydalanuvchini
    bazaga qo'shib /start ni to'xtatadi va referal yo'qoladi."""
    parts = (getattr(event, "text", None) or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[0].startswith("/start"):
        return
    rid = referral.parse_payload(parts[1].strip())
    if not rid or db.get_user(user.id) is not None:
        return
    try:
        db.upsert_user(user.id, user.username, user.full_name)
        referral.register_invite(rid, user.id, user.username, is_new_user=True)
    except Exception:
        logging.exception("referal havolasini yozib bo'lmadi")


async def _deny(event, text: str) -> None:
    try:
        if isinstance(event, CallbackQuery):
            await event.answer(text[:190], show_alert=True)
        else:
            await event.answer(text)
    except Exception:
        pass


async def send_start(message: Message, user, bot: Bot) -> None:
    """Foydalanuvchi holatiga qarab: raqam so'rash yoki asosiy menyu."""
    lang = i18n.lang_of(user.id)
    if reg.is_banned(user.id) and not is_admin(user.id):
        await message.answer(botcfg.tt("banned", lang))
        return
    if reg.needs_phone(user.id):
        grace = reg.in_grace(user.id)
        extra = ("\n\n<i>Eski foydalanuvchi sifatida hozircha botdan foydalana olasiz, lekin raqamni tez orada "
                 "ulashingiz kerak. Ma'lumotlaringiz saqlanadi.</i>") if grace else ""
        await message.answer(botcfg.tt("phone_ask", lang, name=_name(user)) + extra, reply_markup=contact_kb(grace))
        return
    await botcfg.send(message, "welcome", reply_markup=main_kb(user.id), lang=lang, name=_name(user))


async def handle_start(message: Message, state: FSMContext, bot: Bot, args: str | None) -> None:
    """/start [ref_<id> | gw_<id>] — bot.py dagi eski /start shu funksiyaga yo'naltiriladi."""
    await state.clear()
    u = message.from_user
    existed = db.get_user(u.id) is not None
    db.upsert_user(u.id, u.username, u.full_name)
    payload = (args or "").strip()
    rid = referral.parse_payload(payload)
    if rid:
        referral.register_invite(rid, u.id, u.username, is_new_user=not existed)
        payload = ""
    if not i18n.has_lang(u.id):
        if payload:
            reg.stash_payload(u.id, payload)
        from guide import lang_kb
        await message.answer(i18n.PICK_TEXT, reply_markup=lang_kb())
        return
    if _gw_id(payload) or _team_code(payload):
        if reg.allowed(u.id):
            await open_payload(message, bot, payload)
            return
        reg.stash_payload(u.id, payload)
    await send_start(message, u, bot)


def _gw_id(payload: str):
    import giveaway
    return giveaway.parse_payload(payload)


def _team_code(payload: str) -> str:
    """`tm_<code>`: jamoaga taklif havolasi."""
    code = payload[3:] if payload.startswith("tm_") else ""
    return code if code and len(code) <= 32 else ""


async def open_payload(message: Message, bot: Bot, payload: str) -> None:
    if _team_code(payload):
        import esports
        await esports.open_invite(message, _team_code(payload), message.chat.id)
        return
    gid = _gw_id(payload)
    if gid:
        import giveaway_ui
        await giveaway_ui.open_giveaway(message, bot, gid, message.chat.id)


@router.message(F.contact)
async def got_contact(message: Message, bot: Bot):
    u = message.from_user
    c = message.contact
    lang = i18n.lang_of(u.id)
    fwd = getattr(message, "forward_origin", None) or getattr(message, "forward_from", None)
    # faqat o'z raqami: Contact.user_id yuboruvchining o'zi bo'lishi shart; forward va tayyor vizitkalar qabul qilinmaydi
    if c.user_id != u.id or fwd or getattr(c, "vcard", None):
        await message.answer(botcfg.tt("phone_not_own", lang), reply_markup=contact_kb(reg.in_grace(u.id)))
        return
    db.upsert_user(u.id, u.username, u.full_name)
    status, _phone = reg.register_phone(u.id, c.phone_number)
    if status == "dup":
        await message.answer(botcfg.tt("phone_dup", lang), reply_markup=contact_kb(reg.in_grace(u.id)))
        for aid in ADMIN_IDS:
            try:
                await bot.send_message(aid, f"⚠️ Takroriy raqam urinishi: foydalanuvchi <code>{u.id}</code>.")
            except Exception:
                pass
        return
    if status != "ok":
        await message.answer(botcfg.tt("phone_not_own", lang), reply_markup=contact_kb())
        return
    referral.on_registered(u.id)
    try:
        import sub
        if not await sub.missing_chats(bot, u.id, use_cache=False):
            referral.set_sub_ok(u.id)
    except Exception:
        logging.exception("ro'yxatdan o'tgach obunani tekshirib bo'lmadi")
    await message.answer(botcfg.tt("phone_ok", lang, name=_name(u)), reply_markup=main_kb(u.id))
    payload = reg.pop_payload(u.id)
    if _gw_id(payload) or _team_code(payload):
        await open_payload(message, bot, payload)
    else:
        await botcfg.send(message, "welcome", reply_markup=main_kb(u.id), lang=lang, name=_name(u))


@router.message(F.text == BTN_LATER)
async def later(message: Message):
    u = message.from_user
    if reg.in_grace(u.id):
        await message.answer("Yaxshi. Raqamni keyinroq ulashingiz mumkin: /start", reply_markup=main_kb(u.id))
