"""Yangi admin panel uchun umumiy yordamchilar: klaviatura, ruxsat tekshiruvi, bitta FSM holati orqali matn kiritish."""
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

import perms
from common import NOT_SPECIAL, AdminOnly, ibtn

router = Router()
router.message.filter(AdminOnly())
router.callback_query.filter(AdminOnly())

PAGE = 8


def K(rows) -> InlineKeyboardMarkup:
    """rows: [[(matn, callback, [rang]), ...], ...]"""
    out = []
    for row in rows:
        out.append([ibtn(b[0], b[2] if len(b) > 2 else None, callback_data=b[1]) for b in row])
    return InlineKeyboardMarkup(inline_keyboard=out)


async def edit(cb: CallbackQuery, text: str, kb=None) -> None:
    try:
        await cb.message.edit_text(text[:4000], reply_markup=kb)
    except Exception:
        pass


async def need(cb, perm: str) -> bool:
    """SERVER tomonida ruxsat tekshiruvi (tugmani yashirish yetarli emas). False bo'lsa foydalanuvchiga xabar beradi."""
    uid = cb.from_user.id
    if perms.has_perm(uid, perm):
        return True
    try:
        if isinstance(cb, CallbackQuery):
            await cb.answer("Bu amal uchun ruxsatingiz yo'q.", show_alert=True)
        else:
            await cb.answer("Bu amal uchun ruxsatingiz yo'q.")
    except Exception:
        pass
    return False


def who(u) -> str:
    if not u:
        return "?"
    return escape(("@" + u["username"]) if u["username"] else (u["name"] or str(u["id"])))


# ---------- bitta holat orqali matn kiritish ----------

class AIn(StatesGroup):
    value = State()


OPS: dict = {}


def op(name: str):
    def deco(fn):
        OPS[name] = fn
        return fn
    return deco


async def ask(target, state: FSMContext, opname: str, prompt: str, back: str = "nx:ap", **data) -> None:
    """target: CallbackQuery yoki Message. Keyingi xabar `opname` funksiyasiga uzatiladi."""
    await state.set_state(AIn.value)
    await state.update_data(op=opname, **data)
    msg = target.message if isinstance(target, CallbackQuery) else target
    await msg.answer(prompt, reply_markup=K([[("❌ Bekor qilish", back, "danger")]]))


@router.message(AIn.value, F.text | F.photo | F.video | F.animation | F.sticker | F.document)
async def dispatch(message: Message, state: FSMContext):
    if message.text and message.text.startswith("/"):
        return
    d = await state.get_data()
    fn = OPS.get(d.get("op"))
    if not fn:
        await state.clear()
        return
    if not perms.has_perm(message.from_user.id, "users") and not perms.has_perm(message.from_user.id, "editor") \
            and not perms.has_perm(message.from_user.id, "giveaway") and not perms.has_perm(message.from_user.id, "referral") \
            and not perms.has_perm(message.from_user.id, "scrims"):
        await state.clear()
        return
    await fn(message, state, d)
