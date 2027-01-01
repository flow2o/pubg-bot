import asyncio
import logging
import os
import re
import sys
import time
import traceback
from datetime import datetime, timedelta
from html import escape

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.types import Chat, ErrorEvent
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

import activity
import adm_common
import admin
import admin_ui    # noqa: F401  (yangi admin panel: handlerlar adm_common.router ga ulanadi)
import admin_ui2   # noqa: F401
import adminx
import auto_message_db
import auto_message_inline
import auto_message_scheduler
import auto_message_ui
import botcfg
import botinfo
import giveaway_ui
import guide
import menu_ui
import mn_bot
import notifier
import referral_ui
import reg_ui
import i18n
import ai
import backup
import logsafe
import ratelimit
import cmds
import db
import fix
import keepalive
import ocr
import pro
import pts
import ptsdb
import esports
import esports_db
import uptime
import settings
import slots
import sub
import guard
import guard_db
import chatcleaner
import chatcleaner_ui
import groupmgr_ui
import tgsvc_ui
import guard_ui     # guruh boshqaruvi va himoya (moduller 2,4,5,7,8,9) — /guruh paneli
import dl_ui        # link orqali video (720p) va musiqa (MP3) yuklash
import userbot
from storage import SqliteStorage
from common import (
    ADMIN_IDS,
    BTN_CANCEL,
    BTN_CHANNELS,
    BTN_CONTACT,
    BTN_CREATE,
    BTN_GUIDE,
    BTN_PICK,
    BTN_REDO,
    DEFAULT_TEXTS,
    NOT_SPECIAL,
    is_admin,
    SHIFT_TEXTS,
    TZ,
    flow_kb,
    ibtn,
    is_host,
    main_kb,
    parse_shift_text,
    post_kb,
    render_post,
)

router = Router()


class FallbackMessage(Message):
    """Tugma bosilganda Telegram `message` o'rniga faqat `inline_message_id` bersa ishlatiladi.

    Tahrirlash inline_message_id orqali, yangi xabar esa foydalanuvchi chatiga yuboriladi.
    """

    def _inline_id(self):
        return getattr(self, "inline_message_id", None)

    async def edit_text(self, text, **kwargs):
        kwargs.pop("inline_message_id", None)
        iid = self._inline_id()
        if iid:
            try:
                return await self.bot.edit_message_text(text=text, inline_message_id=iid, **kwargs)
            except TelegramBadRequest as e:
                if "not modified" in str(e).lower():
                    return None
        return await self.answer(text, **kwargs)

    async def edit_reply_markup(self, reply_markup=None, **kwargs):
        iid = self._inline_id()
        if iid:
            try:
                return await self.bot.edit_message_reply_markup(
                    inline_message_id=iid, reply_markup=reply_markup)
            except TelegramBadRequest:
                return None
        return None

    async def delete(self, **kwargs):
        return None


class PauseMiddleware(BaseMiddleware):
    """Admin botni to'xtatganda: adminlardan boshqalarga "ta'mirda" xabari."""

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        chat = getattr(event, "chat", None)
        if chat is not None and chat.type != "private":     # guruhlarda "ta'mirda" xabari yuborilmaydi
            return await handler(event, data)
        if getattr(event, "invoice_payload", None) is not None or getattr(event, "successful_payment", None) is not None:
            return await handler(event, data)                # to'lov oqimi: to'xtatilmaydi
        if user and db.get_text("paused", "0") == "1" and not is_admin(user.id):
            text = ("🛠 Bot vaqtincha ta'mirda. Muammo bo'lsa @sayfullayev2o ga yozing.")
            try:
                if hasattr(event, "data"):
                    await event.answer(text, show_alert=True)
                else:
                    await event.answer(text)
            except Exception:
                pass
            return None
        return await handler(event, data)


class StaleCallbackMiddleware(BaseMiddleware):
    """cb.message bo'sh (None) yoki mavjud bo'lmasa, xato o'rniga o'rinbosar xabar beradi."""

    async def __call__(self, handler, event, data):
        msg = getattr(event, "message", None)
        if msg is not None and type(msg).__name__ != "InaccessibleMessage":
            return await handler(event, data)

        bot = data["bot"]
        user = event.from_user
        logging.info("Eskirgan tugma (xabar yo'q): data=%s", getattr(event, "data", None))
        fake = FallbackMessage(
            message_id=0,
            date=datetime.now(TZ),
            chat=Chat(id=user.id, type="private"),
            from_user=user,
            inline_message_id=getattr(event, "inline_message_id", None),
        ).as_(bot)
        event = event.model_copy(update={"message": fake}).as_(bot)
        return await handler(event, data)


class PostFlow(StatesGroup):
    waiting_id = State()   # karta ID sini kutyapmiz
    confirming = State()   # skrinshotdan o'qilgan ID tasdiqlanishini kutyapmiz


FLOW_STATES = (PostFlow.waiting_id, PostFlow.confirming)


# ---------- yordamchilar ----------

MAX_IMAGE_BYTES = 15 * 1024 * 1024


def start_time(sent_ts: float, shift: int) -> str:
    """Start time = ID yuborilgan vaqt + shift daqiqa (Toshkent vaqti bilan)."""
    sent = datetime.fromtimestamp(sent_ts, TZ)
    return (sent + timedelta(minutes=shift)).strftime("%H:%M")


async def read_image(message: Message, bot: Bot):
    """Rasm (yoki rasm fayl) dan OCR qiladi. (OcrResult yoki None, xato matni yoki None)"""
    if message.photo:
        file = message.photo[-1]
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        file = message.document
        if (file.file_size or 0) > MAX_IMAGE_BYTES:
            return None, "Fayl juda katta. Skrinshotni rasm qilib yuboring."
    else:
        return None, "ID ni matn yoki skrinshot (rasm) qilib yuboring."
    buf = await bot.download(file)
    result = await asyncio.to_thread(ocr.read_id, buf.read())
    if not result.ok:
        return None, "Skrinshotni o'qiy olmadim. ID ni matn qilib yuboring."
    if not result.candidates:
        return None, (
            "Skrinshotdan ID topilmadi. ID turgan joy aniq ko'ringan skrinshot "
            "(yaxshisi \"fayl\" sifatida) yoki ID ni matn qilib yuboring."
        )
    return result, None


def ask_text(idx: int, count: int, maps: list[str]) -> str:
    return (
        f"{idx + 1}-karta ({maps[idx]}), jami {count} ta.\n"
        "ID ni matn yoki skrinshot qilib yuboring."
    )


# ---------- OCR natijasini tasdiqlash ----------

def confirm_text(uid: int, data: dict, editing: bool = False) -> str:
    idx, maps = data["idx"], data["maps"]
    lobby_id = data["cands"][data["sel"]]
    head = f"{idx + 1}-karta ({maps[idx]})"
    if editing:
        return (
            f"✏️ {head}\n\nAniqlangan ID: <code>{escape(lobby_id)}</code>\n"
            "To'g'ri ID ni raqam qilib yozib yuboring."
        )
    shift = db.get_settings(uid)["shift"]
    start = start_time(data["pend_ts"], shift)
    warn = "⚠️ Ishonch past: raqamlarni rasm bilan solishtiring.\n" if data.get("ocr_low") else ""
    if any(p["lobby_id"] == lobby_id for p in db.recent_posts(uid, 5)):
        warn += "⚠️ Bu ID yaqinda post qilingan (eski skrinshot emasmi?).\n"
    return (
        f"{warn}🔎 {head}: ID aniqlandi\n\n"
        f"<code>{escape(lobby_id)}</code>\n"
        f"Start time: <b>{start}</b> (+{shift})\n\n"
        "To'g'rimi?"
    )


def confirm_kb(data: dict, editing: bool = False) -> InlineKeyboardMarkup:
    if editing:
        return InlineKeyboardMarkup(
            inline_keyboard=[[ibtn(text="⬅️ Orqaga", callback_data="pf:view")]]
        )
    rows = [[ibtn("✅ To'g'ri", "success", callback_data="pf:ok")]]
    alts = [
        ibtn(text=c, callback_data=f"pf:alt:{i}")
        for i, c in enumerate(data["cands"])
        if i != data["sel"]
    ]
    if alts:
        rows.append(alts)
    rows.append(
        [
            ibtn("✏️ Tahrirlash", "primary", callback_data="pf:edit"),
            ibtn("⬅️ Orqaga", "danger", callback_data="pf:back"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def safe_edit(bot: Bot, chat_id: int, message_id: int, text: str, kb=None) -> None:
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=kb)
    except TelegramBadRequest:
        pass  # "message is not modified", xabar o'chirilgan va h.k.


async def close_preview(bot: Bot, chat_id: int, state: FSMContext) -> None:
    """Tasdiqlash xabarining tugmalarini olib tashlaydi va kutilayotgan ID ni tozalaydi."""
    data = await state.get_data()
    msg_id = data.get("pend_msg")
    if msg_id:
        try:
            await bot.edit_message_reply_markup(chat_id=chat_id, message_id=msg_id, reply_markup=None)
        except TelegramBadRequest:
            pass
    await state.update_data(pend_msg=None, pend_ts=None, cands=None, sel=0, editing=False)


async def finalize(target: Message, bot: Bot, state: FSMContext, uid: int,
                   lobby_id: str, sent_ts: float) -> None:
    """Postni yaratadi, saqlaydi, avto yuboradi va keyingi kartaga o'tadi."""
    data = await state.get_data()
    idx, count, maps = data["idx"], data["count"], data["maps"]
    s = db.get_settings(uid)

    # Start time = ID yuborilgan vaqt + host tanlagan daqiqa (+4 ... +11)
    start = start_time(sent_ts, s["shift"])
    html_text = render_post(s, idx + 1, maps[idx], lobby_id, start)
    sent = await target.answer(
        html_text,
        reply_markup=post_kb(uid, lobby_id, html_text),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )
    post_id = db.add_post(
        uid, maps[idx], lobby_id, card=idx + 1, html=html_text, start=start,
        sent_ts=sent_ts, chat_id=sent.chat.id, msg_id=sent.message_id,
    )
    activity.log(uid, "host_post", f"{maps[idx]} · {idx + 1}-karta", str(post_id))
    # akkaunt ulangan va avto yuborish yoqilgan bo'lsa (xabar raqamlari tuzatish uchun saqlanadi)
    userbot.schedule_send(bot, uid, html_text, post_id)

    idx += 1
    if idx >= count:
        await state.clear()
        await target.answer("Hammasi tayyor.", reply_markup=main_kb(uid))
    else:
        await state.set_state(PostFlow.waiting_id)
        await state.update_data(idx=idx)
        await target.answer(ask_text(idx, count, maps))


# ---------- /start va oddiy menyu ----------

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, command: CommandObject, bot: Bot):
    """/start: til tanlash, telefon raqami orqali ro'yxatdan o'tish, referal (ref_) va giveaway (gw_) havolalari."""
    await reg_ui.handle_start(message, state, bot, command.args)


@router.message(F.text == BTN_CHANNELS)
async def btn_channels(message: Message, state: FSMContext):
    await state.clear()
    chans = db.list_channels()
    default = DEFAULT_TEXTS["channels"] if chans else "Hozircha turnir kanallari qo'shilmagan."
    markup = None
    if chans:
        markup = InlineKeyboardMarkup(
            inline_keyboard=[[ibtn(text=c["title"], url=c["url"])] for c in chans]
        )
    await message.answer(db.get_text("channels", default), reply_markup=markup)


@router.message(F.text == BTN_GUIDE)
async def btn_guide(message: Message, state: FSMContext):
    await state.clear()
    if is_host(message.from_user.id):
        text, kb = guide.menu(message.from_user.id)
        await message.answer(text, reply_markup=kb)
        return
    await message.answer(db.get_text("guide", DEFAULT_TEXTS["guide"]))


@router.message(F.text == BTN_CONTACT)
async def btn_contact(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(db.get_text("contact", DEFAULT_TEXTS["contact"]))


# ---------- post yaratish oqimi ----------

@router.message(F.text == BTN_CREATE)
async def create_start(message: Message, state: FSMContext):
    u = message.from_user
    if not is_host(u.id):
        return
    db.upsert_user(u.id, u.username, u.full_name)
    await state.clear()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [ibtn("3 ta karta", "danger", callback_data="cnt:3")],
            [ibtn("4 ta karta", "primary", callback_data="cnt:4")],
            [ibtn("5 ta karta (final)", "success", callback_data="cnt:5")],
        ]
    )
    await message.answer("Nechta karta o'ynaladi?", reply_markup=kb)


def pick_kb(count: int, maps: list[str], cur: int | None = None) -> InlineKeyboardMarkup:
    """Kartani tanlash tugmalari: 1-karta ... N-karta (joriysi yashil)."""
    rows = [
        [ibtn(f"{i}-karta · {maps[i - 1]}", "success" if i == cur else "primary",
              callback_data=f"pk:{i}")]
        for i in range(1, count + 1)
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


PICK_TEXT = "Qaysi kartaga ID yuborasiz? Kartani tanlang:"


@router.callback_query(F.data.startswith("cnt:"))
async def choose_count(cb: CallbackQuery, state: FSMContext):
    if not is_host(cb.from_user.id):
        await cb.answer()
        return
    count = int(cb.data.split(":")[1])
    if count not in (3, 4, 5):
        await cb.answer()
        return
    maps = db.get_settings(cb.from_user.id)["maps"]
    await state.set_state(PostFlow.waiting_id)
    await state.update_data(count=count, idx=0, maps=maps, pend_msg=None, pend_ts=None,
                            cands=None, sel=0, editing=False)
    await cb.message.edit_text(f"Karta soni: {count}")
    await cb.message.answer(ask_text(0, count, maps), reply_markup=flow_kb(cb.from_user.id))
    # 1-kartadan avto boshlanadi, xohlasa boshqa kartani tanlaydi
    await cb.message.answer("Boshqa kartadan boshlash uchun tanlang:", reply_markup=pick_kb(count, maps, 1))
    await cb.answer()


# ---------- pastdagi vaqt tugmalari: +4 ... +11 ----------

@router.message(F.text.func(lambda t: parse_shift_text(t) is not None))
async def shift_button(message: Message, state: FSMContext, bot: Bot):
    u = message.from_user
    if not is_host(u.id):
        return
    n = parse_shift_text(message.text)
    if n is None:
        return
    db.upsert_user(u.id, u.username, u.full_name)
    db.set_setting(u.id, "shift", n)

    current = await state.get_state()
    in_flow = current in {st.state for st in FLOW_STATES}
    kb = flow_kb(u.id) if in_flow else main_kb(u.id)
    now = datetime.now(TZ)
    await message.answer(
        f"⏱ Vaqt: +{n} daqiqa.\n"
        f"Masalan, ID {now:%H:%M} da yuborilsa, Start time {(now + timedelta(minutes=n)):%H:%M} bo'ladi.",
        reply_markup=kb,
    )

    # tasdiqlash kutilayotgan bo'lsa, undagi Start time ham yangilanadi
    if current == PostFlow.confirming.state:
        data = await state.get_data()
        if data.get("pend_msg") and not data.get("editing"):
            await safe_edit(bot, message.chat.id, data["pend_msg"],
                            confirm_text(u.id, data), confirm_kb(data))


# ---------- ID qabul qilish ----------

@router.message(StateFilter(*FLOW_STATES), F.text == BTN_CANCEL)
async def flow_cancel(message: Message, state: FSMContext, bot: Bot):
    await close_preview(bot, message.chat.id, state)
    await state.clear()
    await message.answer("Bekor qilindi.", reply_markup=main_kb(message.from_user.id))


@router.message(StateFilter(*FLOW_STATES), F.text == BTN_PICK)
async def flow_pick_open(message: Message, state: FSMContext):
    data = await state.get_data()
    await message.answer(PICK_TEXT, reply_markup=pick_kb(data["count"], data["maps"], data["idx"] + 1))


@router.callback_query(StateFilter(*FLOW_STATES), F.data.startswith("pk:"))
async def flow_pick(cb: CallbackQuery, state: FSMContext, bot: Bot):
    if not is_host(cb.from_user.id):
        await cb.answer()
        return
    data = await state.get_data()
    n = cb.data.split(":")[1]
    if not n.isdigit() or not 1 <= int(n) <= data["count"]:
        await cb.answer()
        return
    idx = int(n) - 1
    await close_preview(bot, cb.message.chat.id, state)
    await state.set_state(PostFlow.waiting_id)
    await state.update_data(idx=idx, ocr_ev=None)
    await cb.message.edit_text(f"Tanlandi: {n}-karta ({data['maps'][idx]})")
    await cb.message.answer(ask_text(idx, data["count"], data["maps"]))
    await cb.answer()


@router.callback_query(F.data.startswith("pk:"))
async def pick_stale(cb: CallbackQuery):
    await cb.answer("Bu tugma eskirgan. Post yaratishni qayta boshlang.")


@router.message(StateFilter(*FLOW_STATES), F.text == BTN_REDO)
async def flow_redo(message: Message, state: FSMContext, bot: Bot):
    await close_preview(bot, message.chat.id, state)
    await state.set_state(PostFlow.waiting_id)
    data = await state.get_data()
    idx, count, maps = data["idx"], data["count"], data["maps"]
    if idx == 0:
        await message.answer("Hozir 1-kartadasiz.\n" + ask_text(0, count, maps))
        return
    idx -= 1
    await state.update_data(idx=idx)
    await message.answer(ask_text(idx, count, maps))


@router.message(StateFilter(*FLOW_STATES), F.photo | F.document | NOT_SPECIAL)
async def flow_got_id(message: Message, state: FSMContext, bot: Bot):
    u = message.from_user
    sent_ts = message.date.timestamp()

    # 1) Matn bilan yozilgan ID: to'g'ridan-to'g'ri post yaratiladi
    if message.text:
        m = re.search(r"\d{5,9}", message.text)
        if not m:
            await message.answer("ID topilmadi. Raqamni yozib yuboring yoki skrinshot tashlang.")
            return
        data = await state.get_data()
        if data.get("ocr_ev") and data.get("cands"):  # OCR natijasi qo'lda tuzatildi
            db.set_ocr(data["ocr_ev"], "edited", m.group(0))
        await close_preview(bot, message.chat.id, state)
        await state.update_data(ocr_ev=None)
        await state.set_state(PostFlow.waiting_id)
        await finalize(message, bot, state, u.id, m.group(0), sent_ts)
        return

    # 2) Skrinshot: OCR, keyin host tasdiqlaydi yoki tahrirlaydi
    wait = await message.answer("⏳ Skrinshot o'qilmoqda...")
    file_id = (
        "p:" + message.photo[-1].file_id if message.photo
        else "d:" + message.document.file_id if message.document else ""
    )
    result, error = await read_image(message, bot)
    if error:
        db.log_ocr(u.id, "none", file_id)  # o'qilmadi: keyin admin ko'rib sozlashi uchun
        await safe_edit(bot, message.chat.id, wait.message_id, error)
        return

    await close_preview(bot, message.chat.id, state)
    ev = db.log_ocr(u.id, "found", file_id, guess=result.best or "")
    await state.set_state(PostFlow.confirming)
    await state.update_data(cands=result.candidates, sel=0, pend_ts=sent_ts, ocr_low=result.uncertain,
                            pend_msg=wait.message_id, editing=False, ocr_ev=ev)
    data = await state.get_data()
    await safe_edit(bot, message.chat.id, wait.message_id,
                    confirm_text(u.id, data), confirm_kb(data))


@router.callback_query(StateFilter(PostFlow.confirming), F.data.startswith("pf:"))
async def confirm_callback(cb: CallbackQuery, state: FSMContext, bot: Bot):
    uid = cb.from_user.id
    if not is_host(uid):
        await cb.answer()
        return
    data = await state.get_data()
    real_id = cb.message.message_id or data.get("pend_msg")   # 0 = Telegram xabarni bermagan
    if not data.get("cands") or data.get("pend_msg") != real_id:
        await cb.answer("Bu tugma eskirgan.", show_alert=False)
        return

    parts = cb.data.split(":")
    act = parts[1]
    chat_id, msg_id = cb.message.chat.id, real_id

    if act == "ok":
        lobby_id = data["cands"][data["sel"]]
        sent_ts = data["pend_ts"]
        if data.get("ocr_ev"):
            db.set_ocr(data["ocr_ev"], "ok" if data["sel"] == 0 else "alt", lobby_id)
        await state.update_data(pend_msg=None, pend_ts=None, cands=None, ocr_ev=None)  # ikki marta bosilmasin
        await state.set_state(PostFlow.waiting_id)
        await safe_edit(bot, chat_id, msg_id, f"✅ ID tasdiqlandi: <code>{escape(lobby_id)}</code>")
        await cb.answer()
        await finalize(cb.message, bot, state, uid, lobby_id, sent_ts)
        return

    if act == "alt" and len(parts) == 3 and parts[2].isdigit() and int(parts[2]) < len(data["cands"]):
        await state.update_data(sel=int(parts[2]), editing=False)
        data = await state.get_data()
        await safe_edit(bot, chat_id, msg_id, confirm_text(uid, data), confirm_kb(data))

    elif act == "edit":
        await state.update_data(editing=True)
        data = await state.get_data()
        await safe_edit(bot, chat_id, msg_id, confirm_text(uid, data, True), confirm_kb(data, True))

    elif act == "view":
        await state.update_data(editing=False)
        data = await state.get_data()
        await safe_edit(bot, chat_id, msg_id, confirm_text(uid, data), confirm_kb(data))

    elif act == "back":
        if data.get("ocr_ev"):
            db.set_ocr(data["ocr_ev"], "back")
        await close_preview(bot, chat_id, state)
        await state.set_state(PostFlow.waiting_id)
        idx, count, maps = data["idx"], data["count"], data["maps"]
        await safe_edit(bot, chat_id, msg_id, "⬅️ Bekor qilindi, ID tasdiqlanmadi.")
        await cb.message.answer(ask_text(idx, count, maps))

    await cb.answer()


@router.callback_query(F.data.startswith("pf:"))
async def confirm_stale(cb: CallbackQuery):
    await cb.answer("Bu tugma eskirgan.")


@router.message(Command("version"))
async def cmd_version(message: Message):
    if message.from_user.id not in ADMIN_IDS and not is_host(message.from_user.id):
        return
    import aiogram
    has_mw = "StaleCallbackMiddleware" in globals()
    await message.answer(
        f"aiogram {aiogram.__version__}\nPython {sys.version.split()[0]}\n"
        f"Build: community-9 (Telegram xizmatlari, chatcleaner, slot teg, guruh moderatsiyasi, giveaway qisqa post+deep-link, avto xabar akkaunt kartasi, SQLite lock, AI gate, stale-guard: {'bor' if has_mw else 'yo`q'})"
    )


# ---------- ishga tushirish ----------

_last_error_notice: dict[str, float] = {}


async def on_error(event: ErrorEvent, bot: Bot) -> bool:
    """Kutilmagan xatolarni jurnalga yozadi va adminlarga yuboradi (bir xil xato 10 daqiqada bir marta)."""
    exc = event.exception
    if type(exc).__name__ in ("TelegramNetworkError", "ClientOSError", "ClientConnectorError", "TelegramRetryAfter") \
            or "Connection reset" in str(exc):
        logging.warning("Vaqtinchalik tarmoq xatosi (e'tiborsiz): %s", exc)    # aiogram o'zi qayta urinadi
        return True
    logging.error("Kutilmagan xato", exc_info=exc)
    kind = type(exc).__name__
    text = logsafe.redact(f"{kind}: {exc}")
    try:
        fr = traceback.extract_tb(exc.__traceback__)[-1]
        text += f" [{os.path.basename(fr.filename)}:{fr.lineno} {fr.name}]"
    except Exception:
        pass
    update_kind = event.update.event_type if event.update else "?"
    db.log_error(update_kind, text)
    now = time.monotonic()
    key = f"{kind}:{str(exc)[:80]}"
    if now - _last_error_notice.get(key, -1e9) < 600:
        return True
    _last_error_notice[key] = now
    msg = f"⚠️ Bot xatosi ({escape(update_kind)})\n<code>{escape(text[:600])}</code>"
    for aid in ADMIN_IDS:
        try:
            await bot.send_message(aid, msg)
        except Exception:
            pass
    return True


async def main():
    logging.basicConfig(level=logging.INFO)
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("BOT_TOKEN topilmadi. .env faylga yozing.")
    db.init()          # eski jadvallar + versiyalangan migratsiyalar (avval zaxira nusxa olinadi)
    ptsdb.init()
    esports_db.init()
    auto_message_db.init()   # AVTO XABAR jadvallari (mavjud baza o'chirilmaydi)
    for aid in ADMIN_IDS:
        db.set_role(aid, "admin")
    botcfg.init()      # Bot Editor sozlamalari (matn, tugma nomlari, menyu joylashuvi)
    guard_db.init()    # guruh boshqaruvi jadvallari (gg_*), mavjud jadvallarga tegmaydi
    chatcleaner.init()  # CHATCLEANER jadvallari (cc_chats, cc_daily)

    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await botinfo.load(bot)   # havolalar uchun bot username
    if not os.getenv("SESSION_KEY"):
        # Telefon raqamlari shu kalit bilan shifrlanadi. Diskssiz hostingda fayl kalit qayta ishga tushganda yo'qoladi.
        logging.warning("SESSION_KEY muhit o'zgaruvchisi berilmagan: telefon raqamlarini shifrlash kaliti vaqtinchalik fayl")
        for aid in ADMIN_IDS:
            try:
                await bot.send_message(aid, "⚠️ <b>SESSION_KEY</b> muhit o'zgaruvchisi berilmagan. Hostingda uni o'rnating, aks holda "
                                            "qayta ishga tushganda telefon raqamlari o'qilmay qolishi mumkin (README, «Muhim sozlama»).")
            except Exception:
                pass
    bot.session.middleware(i18n.TranslateRequests())  # chiquvchi xabarlarni foydalanuvchi tiliga tarjima qiladi
    await backup.auto_restore(bot)  # Render'da baza o'chgan bo'lsa, qadalgan zaxiradan tiklaydi
    dp = Dispatcher(storage=SqliteStorage())  # holat bazada: qayta ishga tushsa ham saqlanadi
    dp.errors.register(on_error)
    # Majburiy obuna: adminlardan tashqari hamma uchun, har qanday handler'dan oldin
    dp.callback_query.outer_middleware(StaleCallbackMiddleware())
    # CHATCLEANER: kirdi/chiqdi xabarini hamma tekshiruvdan OLDIN, kechiktirmay o'chiradi
    dp.message.outer_middleware(chatcleaner.FastClean())
    dp.message.outer_middleware(i18n.InboundLang())
    dp.callback_query.outer_middleware(i18n.InboundLang())
    dp.message.outer_middleware(PauseMiddleware())
    dp.callback_query.outer_middleware(PauseMiddleware())
    limiter = ratelimit.RateLimitMiddleware()
    dp.message.outer_middleware(limiter)
    dp.callback_query.outer_middleware(limiter)
    # Telefon raqami bilan ro'yxatdan o'tish va bloklanganlarni to'sish (server tomonida, obunadan oldin)
    dp.message.outer_middleware(reg_ui.RegistrationMiddleware())
    dp.callback_query.outer_middleware(reg_ui.RegistrationMiddleware())
    dp.message.outer_middleware(sub.SubscriptionMiddleware())
    dp.callback_query.outer_middleware(sub.SubscriptionMiddleware())
    dp.message.outer_middleware(guard_ui.GroupGuardMiddleware())   # guruhda: majburiy obuna + anti-spam
    # Tartib muhim: avval obuna tekshiruvi, menyu va post oqimi, keyin sozlamalar va admin panel
    dp.include_router(guard_ui.group_router)    # guruh buyruqlari, my_chat_member, join request: birinchi
    dp.include_router(guard_ui.private_router)  # /guruh sozlama paneli (faqat adminlar)
    dp.include_router(chatcleaner.router)       # /newphoto, bot admin bo'lganda rasm
    dp.include_router(chatcleaner_ui.router)    # admin: CHATCLEANER statistikasi
    dp.include_router(groupmgr_ui.router)       # GROUP MANAGE: hamma uchun tushuntirish + «Admin qilish»
    dp.include_router(mn_bot.router)     # /maqsad: Mini App (faqat adminlar)
    dp.include_router(sub.router)
    dp.include_router(reg_ui.router)       # telefon raqami (Contact)
    dp.include_router(auto_message_inline.router)   # inline post ("via @bot")
    dp.include_router(auto_message_ui.router)       # AVTO XABAR (faqat ruxsatli adminlar)
    dp.include_router(auto_message_ui.deny_router)
    dp.include_router(tgsvc_ui.router)     # Telegram xizmatlari (Premium sotuvi, Stars to'lovi)
    dp.include_router(menu_ui.router)      # yangi asosiy menyu: FOR HOST, Profil, PRO, Yordam, Scrims
    dp.include_router(pro.router)  # rasm qabul qilish (PRO holatida) OCR dan oldin
    dp.include_router(cmds.router)  # /profil /cancel /turnirlar ... (rol bo'yicha)
    dp.include_router(router)
    dp.include_router(referral_ui.router)
    dp.include_router(giveaway_ui.router)
    dp.include_router(ai.router)
    dp.include_router(pts.router)
    dp.include_router(esports.router)
    dp.include_router(slots.router)
    dp.include_router(fix.router)
    dp.include_router(settings.router)
    dp.include_router(userbot.router)
    dp.include_router(admin.router)
    dp.include_router(sub.admin_router)
    dp.include_router(backup.router)
    dp.include_router(adminx.router)
    dp.include_router(adm_common.router)   # yangi admin panel (admin_ui, admin_ui2 handlerlari shu routerda)
    dp.include_router(guide.router)
    dp.include_router(dl_ui.router)       # link yuborilsa video/musiqa; oxirgi — boshqa handlerlarni buzmaydi
    web_runner = await keepalive.start()          # Render uxlamasligi uchun (faqat PORT bo'lsa)
    await mn_bot.setup(bot)                      # adminlarga Mini App menyu tugmasi
    backup_task = asyncio.create_task(backup.loop(bot))
    uptime_task = asyncio.create_task(uptime.loop(bot))
    auto_task = asyncio.create_task(auto_message_scheduler.loop(bot))   # AVTO XABAR jadvali
    bg_tasks = [
        asyncio.create_task(notifier.loop(bot)),            # tizim xabarlari navbati
        asyncio.create_task(giveaway_ui.loop(bot)),         # konkurslarni avtomatik yakunlash
        asyncio.create_task(referral_ui.recheck_loop(bot)), # referal obunasini davriy qayta tekshirish
        asyncio.create_task(cmds.menu_loop(bot)),           # «/» menyusi: ommaviy / host / admin
        asyncio.create_task(guard.loop(bot)),               # guruh: o'chirish navbati, captcha/so'rov muddatlari
    ]
    try:
        import secure
        for w in secure.health():
            logging.warning("DIQQAT: %s", w)
            for aid in ADMIN_IDS[:1]:
                try:
                    await bot.send_message(aid, "⚠️ <b>Server ogohlantirishi</b>\n" + w)
                except Exception:
                    pass
        # chat_member hodisalari (kanaldan chiqish) faqat allowed_updates da so'ralsa keladi
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        all_tasks = bg_tasks + [backup_task, uptime_task, auto_task]
        for t in all_tasks:
            t.cancel()
        await asyncio.gather(*all_tasks, return_exceptions=True)   # fon vazifalar to'liq to'xtaguncha kutamiz
        await auto_message_scheduler.shutdown(release=True)
        uptime.flush()
        try:
            if not backup.is_fresh():
                await backup.save_pinned(bot)  # o'chirishdan oldin oxirgi zaxira
        except Exception:
            pass
        if web_runner:
            await web_runner.cleanup()
        await userbot.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
