"""Slot nomlari bo'limi: slot ro'yxati matnidan faqat jamoa nomlarini ajratib beradi."""
from html import escape

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from common import BTN_BACK, BTN_SLOTS, MENU_TEXTS, HostOnly, main_kb, slots_kb
from slotparse import find_duplicates, slot_report

router = Router()
router.message.filter(HostOnly())

MAX_CHUNK = 3500  # Telegram xabar chegarasi 4096 belgi


class SlotFlow(StatesGroup):
    waiting_text = State()


INTRO = (
    "Slotlar yozilgan matnni yuboring. Men faqat jamoa nomlarini qatorma-qator qilib beraman.\n"
    "Bir nechta matnni ketma-ket yuborishingiz mumkin. Chiqish uchun \"" + BTN_BACK + "\" ni bosing."
)


def _chunks(names: list[str]):
    chunk: list[str] = []
    size = 0
    for name in names:
        if chunk and size + len(name) + 1 > MAX_CHUNK:
            yield chunk
            chunk, size = [], 0
        chunk.append(name)
        size += len(name) + 1
    if chunk:
        yield chunk


@router.message(F.text == BTN_SLOTS)
async def slots_open(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(SlotFlow.waiting_text)
    await message.answer(INTRO, reply_markup=slots_kb())


@router.message(StateFilter(SlotFlow.waiting_text), F.text == BTN_BACK)
async def slots_back(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Asosiy menyu.", reply_markup=main_kb(message.from_user.id))


@router.message(
    StateFilter(SlotFlow.waiting_text),
    (F.text & ~F.text.in_(MENU_TEXTS) & ~F.text.startswith("/")) | F.caption,
)
async def slots_got_text(message: Message):
    names, total_slots, empty_slots = slot_report(message.text or message.caption or "")
    if not names:
        await message.answer(
            "Slot nomlari topilmadi. Har bir jamoa qatori raqam bilan boshlanishi kerak, masalan: "
            "\"3 Jamoa nomi\", \"[3] Jamoa\" yoki \"3 - Jamoa\"."
        )
        return
    # <pre> ichida: bir bosishda nusxalanadi, nusxada ortiqcha belgi bo'lmaydi
    # Bitta nusxalanadigan blok; katta ro'yxatlarda Telegram limitidan oshmasligi uchun bo'linadi.
    for chunk in _chunks(names):
        await message.answer("<pre>" + escape("\n".join(chunk)) + "</pre>")
    note = f"✅ Ajratilgan slotlar: <b>{len(names)} ta</b>"
    dups = find_duplicates(enumerate(names, 1))
    if dups:
        note += "\n⚠️ Takror nomlar: " + ", ".join(escape(g[0][1]) for g in dups[:10])
    await message.answer(note)
