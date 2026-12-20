"""AI chat: foydalanuvchilar botning ichida AI bilan suhbatlashadi.

Admin Admin panel > AI chat orqali API kalit kiritadi, shundan keyin hamma uchun
menyuda «🤖 AI chat» tugmasi chiqadi. Kalit bo'lmasa yoki o'chirilgan bo'lsa tugma ko'rinmaydi.

Provayder kalit boshlanishidan aniqlanadi (qo'lda sozlash shart emas):
  sk-ant-...  Anthropic (Claude)        AIza...  Google Gemini
  gsk_...     Groq                      sk-or-... OpenRouter
  boshqasi    OpenAI (yoki Base URL bilan istalgan OpenAI-mos xizmat: DeepSeek, Together va h.k.)
Qo'shimcha kutubxona kerak emas (aiohttp aiogram bilan birga o'rnatiladi).
"""
import asyncio
import json
import logging
import time
from collections import deque
from html import escape

import aiohttp
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

import db
import userbot
from common import (
    BTN_AI,
    BTN_AI_NEW,
    BTN_AI_STOP,
    NOT_SPECIAL,
    AdminOnly,
    ai_available,
    ai_kb,
    ibtn,
    is_admin,
    main_kb,
)

router = Router()
admin_router = Router()
admin_router.message.filter(AdminOnly())
admin_router.callback_query.filter(AdminOnly())
router.include_router(admin_router)


class AIChat(StatesGroup):
    chatting = State()


class AIAdmin(StatesGroup):
    value = State()


# ---------- sozlamalar ----------

DEFAULT_SYSTEM = (
    "Sen PUBG Mobile turnirlari va hostlar uchun yordamchi AI botsan. "
    "Foydalanuvchi qaysi tilda yozsa, shu tilda (asosan o'zbek tilida) qisqa va aniq javob ber. "
    "Markdown belgilarini (**, #, `) ishlatma, oddiy matn yoz."
)
MAX_OUT_TOKENS = 1000
MAX_INPUT_CHARS = 3000
HISTORY_LIMIT = 12            # oxirgi 12 ta xabar (6 juft) eslab qolinadi
USER_LIMIT_PER_HOUR = 40      # oddiy foydalanuvchi uchun (adminlar uchun cheklov yo'q)
HTTP_TIMEOUT = 60

PROVIDERS = [
    # (kalit boshlanishi, nomi, tur, base url, standart model)
    ("sk-ant-", "Anthropic", "anthropic", "https://api.anthropic.com/v1", "claude-haiku-5-5"),
    ("AIza", "Google Gemini", "openai",
     "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"),
    ("gsk_", "Groq", "openai", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    ("sk-or-", "OpenRouter", "openai", "https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
]
OPENAI = ("OpenAI", "openai", "https://api.openai.com/v1", "gpt-4o-mini")


class AIError(Exception):
    def __init__(self, user_msg: str, detail: str = ""):
        super().__init__(user_msg)
        self.user_msg = user_msg
        self.detail = detail or user_msg


def _save_key(key: str) -> None:
    try:
        value = "enc:" + userbot.encrypt(key)
    except Exception:  # cryptography yo'q bo'lsa
        value = "raw:" + key
    db.set_text("ai_key", value)


def _load_key() -> str:
    value = db.get_text("ai_key", "")
    if value.startswith("enc:"):
        return userbot.decrypt(value[4:]) or ""
    if value.startswith("raw:"):
        return value[4:]
    return ""


def _mask(key: str) -> str:
    if not key:
        return "o'qib bo'lmadi (qayta kiriting)"
    return key[:5] + "…" + key[-4:] if len(key) > 12 else "…"


def config() -> dict:
    key = _load_key()
    name, kind, base, model = OPENAI
    for prefix, n, k, b, m in PROVIDERS:
        if key.startswith(prefix):
            name, kind, base, model = n, k, b, m
            break
    custom_base = db.get_text("ai_base", "").strip().rstrip("/")
    if custom_base:
        base = custom_base
        kind = "anthropic" if "anthropic.com" in base else "openai"
        name = "Maxsus (" + base.split("//", 1)[-1].split("/", 1)[0] + ")"
    model = db.get_text("ai_model", "").strip() or model
    system = db.get_text("ai_system", "").strip() or DEFAULT_SYSTEM
    return {"key": key, "name": name, "kind": kind, "base": base, "model": model, "system": system}


# ---------- AI so'rovi ----------

async def _post(session: aiohttp.ClientSession, url: str, headers: dict, payload: dict):
    async with session.post(url, headers=headers, json=payload) as r:
        return r.status, await r.text()


def _error_detail(status: int, body: str, key: str) -> str:
    msg = body
    try:
        data = json.loads(body)
        err = data.get("error", data)
        if isinstance(err, dict):
            msg = err.get("message") or json.dumps(err, ensure_ascii=False)
        elif isinstance(err, str):
            msg = err
    except ValueError:
        pass
    msg = str(msg)[:300]
    if key:
        msg = msg.replace(key, "***")
    return f"HTTP {status}: {msg}"


async def ask_ai(history: list[dict], system: str | None = None, max_tokens: int | None = None) -> str:
    """history: [{"role": "user"|"assistant", "content": "..."}], oxirgisi foydalanuvchiniki."""
    cfg = config()
    if system:
        cfg["system"] = system
    out_tokens = max_tokens or MAX_OUT_TOKENS
    if not cfg["key"]:
        raise AIError("AI hozircha sozlanmagan.", "API kalitni o'qib bo'lmadi: qayta kiriting.")
    timeout = aiohttp.ClientTimeout(total=HTTP_TIMEOUT)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            if cfg["kind"] == "anthropic":
                url = cfg["base"] + "/messages"
                headers = {
                    "x-api-key": cfg["key"],
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                }
                payload = {
                    "model": cfg["model"],
                    "max_tokens": out_tokens,
                    "system": cfg["system"],
                    "messages": history,
                }
                status, body = await _post(session, url, headers, payload)
            else:
                url = cfg["base"] + "/chat/completions"
                headers = {"Authorization": "Bearer " + cfg["key"], "Content-Type": "application/json"}
                payload = {
                    "model": cfg["model"],
                    "messages": [{"role": "system", "content": cfg["system"]}] + history,
                    "max_tokens": out_tokens,
                }
                status, body = await _post(session, url, headers, payload)
                if status == 400 and "max_completion_tokens" in body:  # yangi OpenAI modellari
                    payload.pop("max_tokens")
                    payload["max_completion_tokens"] = out_tokens
                    status, body = await _post(session, url, headers, payload)
    except asyncio.TimeoutError:
        raise AIError("AI javob berishga ulgurmadi. Qayta urinib ko'ring.", "Timeout")
    except aiohttp.ClientError as e:
        raise AIError("AI xizmatiga ulanib bo'lmadi.", f"Ulanish xatosi: {type(e).__name__}")

    if status != 200:
        detail = _error_detail(status, body, cfg["key"])
        if status in (401, 403):
            raise AIError("AI hozircha ishlamayapti (admin kalitni tekshirishi kerak).", detail)
        if status == 429:
            raise AIError("AI band yoki limit tugagan. Birozdan so'ng qayta urinib ko'ring.", detail)
        raise AIError("AI javob bera olmadi. Birozdan so'ng qayta urinib ko'ring.", detail)

    try:
        data = json.loads(body)
        if cfg["kind"] == "anthropic":
            text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        else:
            text = data["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise AIError("AI dan noto'g'ri javob keldi.", "Javobni o'qib bo'lmadi: " + body[:200])
    text = text.strip()
    if not text:
        raise AIError("AI bo'sh javob qaytardi. Savolni boshqacha yozib ko'ring.", "Bo'sh javob")
    return text


async def ask_vision(images: list[bytes], prompt: str, system: str, max_tokens: int = 3500) -> str:
    """Rasm(lar) + so'rov. images: JPEG/PNG baytlar. Provayderga mos formatda yuboradi."""
    import base64
    cfg = config()
    blocks: list[dict] = []
    for raw in images:
        mt = "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg"
        b64 = base64.b64encode(raw).decode()
        if cfg["kind"] == "anthropic":
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}})
        else:
            blocks.append({"type": "image_url", "image_url": {"url": f"data:{mt};base64,{b64}"}})
    blocks.append({"type": "text", "text": prompt})
    return await ask_ai([{"role": "user", "content": blocks}], system=system, max_tokens=max_tokens)


# ---------- foydalanuvchi: suhbat ----------

_history: dict[int, list[dict]] = {}
_stamps: dict[int, deque] = {}
_locks: dict[int, asyncio.Lock] = {}
_last_admin_notice = 0.0


def _rate_ok(uid: int) -> bool:
    if is_admin(uid):
        return True
    q = _stamps.setdefault(uid, deque())
    now = time.monotonic()
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= USER_LIMIT_PER_HOUR:
        return False
    q.append(now)
    return True


def _chunks(text: str, size: int = 4000):
    while text:
        yield text[:size]
        text = text[size:]


async def _keep_typing(bot: Bot, chat_id: int, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await bot.send_chat_action(chat_id, "typing")
        except Exception:
            return
        try:
            await asyncio.wait_for(stop.wait(), timeout=4)
        except asyncio.TimeoutError:
            pass


@router.message(F.text == BTN_AI)
async def ai_open(message: Message, state: FSMContext):
    await state.clear()
    if not ai_available():
        await message.answer("AI chat hozircha o'chirilgan.", reply_markup=main_kb(message.from_user.id))
        return
    _history.pop(message.from_user.id, None)
    await state.set_state(AIChat.chatting)
    await message.answer(
        "🤖 AI chat yoqildi. Savolingizni yozing.\n"
        "Yangi mavzu uchun «Yangi suhbat», chiqish uchun «Chatni tugatish» ni bosing.",
        reply_markup=ai_kb(),
    )


@router.message(StateFilter(AIChat.chatting), F.text == BTN_AI_STOP)
async def ai_stop(message: Message, state: FSMContext):
    await state.clear()
    _history.pop(message.from_user.id, None)
    await message.answer("AI chat tugatildi.", reply_markup=main_kb(message.from_user.id))


@router.message(StateFilter(AIChat.chatting), F.text == BTN_AI_NEW)
async def ai_new(message: Message):
    _history.pop(message.from_user.id, None)
    await message.answer("Yangi suhbat boshlandi. Savolingizni yozing.")


@router.message(StateFilter(AIChat.chatting), NOT_SPECIAL)
async def ai_message(message: Message, state: FSMContext, bot: Bot):
    global _last_admin_notice
    uid = message.from_user.id
    if not ai_available():
        await state.clear()
        await message.answer("AI chat o'chirilgan.", reply_markup=main_kb(uid))
        return
    lock = _locks.setdefault(uid, asyncio.Lock())
    if lock.locked():
        await message.answer("Oldingi savolingizga javob tayyorlanyapti, biroz kuting.")
        return
    if not _rate_ok(uid):
        await message.answer("Bir soatlik limit tugadi. Keyinroq qayta urinib ko'ring.")
        return

    text = (message.text or "").strip()[:MAX_INPUT_CHARS]
    async with lock:
        hist = _history.setdefault(uid, [])
        hist.append({"role": "user", "content": text})
        del hist[:-HISTORY_LIMIT]
        while hist and hist[0]["role"] != "user":   # Anthropic: birinchisi user bo'lishi shart
            hist.pop(0)

        stop = asyncio.Event()
        typing = asyncio.create_task(_keep_typing(bot, message.chat.id, stop))
        try:
            reply = await ask_ai(hist)
        except AIError as e:
            hist.pop()  # javobsiz qolgan savolni tarixdan olib tashlaymiz
            logging.warning("AI xatosi: %s", e.detail)
            db.log_error("ai", e.detail)
            await message.answer("⚠️ " + e.user_msg)
            now = time.monotonic()
            if now - _last_admin_notice > 600 and e.detail.startswith("HTTP 4") and "429" not in e.detail:
                _last_admin_notice = now
                for r in db.list_users("admin"):
                    try:
                        await bot.send_message(r["id"], "⚠️ AI xatosi:\n<code>" + escape(e.detail) + "</code>")
                    except Exception:
                        pass
            return
        finally:
            stop.set()
            await typing

        hist.append({"role": "assistant", "content": reply})
        del hist[:-HISTORY_LIMIT]
        for chunk in _chunks(reply):
            await message.answer(chunk, parse_mode=None)


@router.message(StateFilter(AIChat.chatting), ~F.text)
async def ai_other(message: Message):
    await message.answer("AI chatga hozircha faqat matn yuboring.")


# ---------- admin: sozlash ----------

def menu_view():
    cfg = config()
    has_key = bool(db.get_text("ai_key", ""))
    on = db.get_flag("ai_enabled")
    if has_key:
        status = "✅ ishlayapti (foydalanuvchilarga ko'rinadi)" if on else "⏸ o'chirilgan (kalit bor)"
    else:
        status = "❌ kalit kiritilmagan"
    text = (
        "<b>AI chat</b>\n\n"
        f"Holat: {status}\n"
        f"Kalit: <code>{escape(_mask(cfg['key'])) if has_key else '-'}</code>\n"
        f"Provayder: {escape(cfg['name'])}\n"
        f"Model: <code>{escape(cfg['model'])}</code>\n\n"
        "API kalitni yuborsangiz, provayder o'zi aniqlanadi: OpenAI, Anthropic (Claude), "
        "Google Gemini, Groq, OpenRouter. Boshqa OpenAI-mos xizmat uchun «Base URL» ni kiriting."
    )
    rows = [
        [ibtn("🔑 API kalit kiritish", "success", callback_data="ai:set:key")],
        [
            ibtn("🧠 Model", callback_data="ai:set:model"),
            ibtn("🌐 Base URL", callback_data="ai:set:base"),
        ],
        [ibtn("📝 Ko'rsatma (prompt)", callback_data="ai:set:system")],
    ]
    if has_key:
        rows.append([
            ibtn("🧪 Sinab ko'rish", "primary", callback_data="ai:test"),
            ibtn("O'chirish" if on else "Yoqish", "danger" if on else "success", callback_data="ai:tog"),
        ])
        rows.append([ibtn("🗑 Kalitni o'chirish", "danger", callback_data="ai:delkey")])
    rows.append([ibtn("Orqaga", callback_data="adm:menu")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


PROMPTS = {
    "key": "API kalitni yuboring. Xabaringiz xavfsizlik uchun o'chiriladi.",
    "model": "Model nomini yuboring. Masalan: gpt-4o-mini, claude-haiku-5-5, gemini-2.5-flash.\n"
             "Standartga qaytarish uchun - yuboring.",
    "base": "Base URL ni yuboring (https:// bilan). Masalan: https://api.deepseek.com/v1\n"
            "Kalit boshlanishidan aniqlanadigan standartga qaytarish uchun - yuboring.",
    "system": "AI uchun ko'rsatma (system prompt) yuboring: u qanday javob berishi, qaysi mavzuda bo'lishi.\n"
              "Standartga qaytarish uchun - yuboring.",
}
KEYS = {"key": "ai_key", "model": "ai_model", "base": "ai_base", "system": "ai_system"}


async def _show(cb: CallbackQuery, text: str, kb=None) -> None:
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass


@admin_router.callback_query(F.data.startswith("ai:"))
async def ai_callback(cb: CallbackQuery, state: FSMContext):
    parts = cb.data.split(":")
    act = parts[1]
    arg = parts[2] if len(parts) > 2 else ""
    await state.clear()
    toast = None

    if act == "set" and arg in PROMPTS:
        await state.set_state(AIAdmin.value)
        await state.update_data(field=arg)
        await _show(cb, PROMPTS[arg], InlineKeyboardMarkup(
            inline_keyboard=[[ibtn("Bekor qilish", callback_data="ai:menu")]]))
        await cb.answer()
        return

    if act == "tog":
        db.set_flag("ai_enabled", not db.get_flag("ai_enabled"))
    elif act == "delkey":
        db.delete_text("ai_key")
        toast = "Kalit o'chirildi"
    elif act == "test":
        await cb.answer("Tekshirilyapti...")
        try:
            reply = await ask_ai([{"role": "user", "content": "Salom! Bir jumlada o'zingni tanishtir."}])
            result = "✅ Ishladi:\n\n" + escape(reply[:600])
        except AIError as e:
            result = "❌ Xato:\n<code>" + escape(e.detail) + "</code>"
        text, kb = menu_view()
        await _show(cb, text + "\n\n" + result, kb)
        return

    text, kb = menu_view()
    await _show(cb, text, kb)
    await cb.answer(toast)


@admin_router.message(StateFilter(AIAdmin.value), NOT_SPECIAL)
async def ai_value(message: Message, state: FSMContext):
    field = (await state.get_data()).get("field")
    raw = (message.text or "").strip()
    if field not in KEYS:
        await state.clear()
        return

    err = None
    if raw == "-" and field != "key":
        db.delete_text(KEYS[field])
    elif field == "key":
        if 10 <= len(raw) <= 300 and not any(c.isspace() for c in raw):
            _save_key(raw)
            db.set_flag("ai_enabled", True)
        else:
            err = "Kalit 10-300 belgi, bo'shliqsiz bo'lsin."
        try:
            await message.delete()  # kalit chatda qolmasin
        except Exception:
            pass
    elif field == "model":
        if 2 <= len(raw) <= 100 and " " not in raw:
            db.set_text("ai_model", raw)
        else:
            err = "Model nomi bo'shliqsiz, 2-100 belgi bo'lsin."
    elif field == "base":
        if raw.startswith("https://") and len(raw) <= 200 and " " not in raw:
            db.set_text("ai_base", raw)
        else:
            err = "Base URL https:// bilan boshlansin. Masalan: https://api.deepseek.com/v1"
    elif field == "system":
        if 5 <= len(raw) <= 1500:
            db.set_text("ai_system", raw)
        else:
            err = "Ko'rsatma 5-1500 belgi bo'lsin."

    if err:
        await message.answer(err + "\n\nQayta yuboring yoki Bekor qilishni bosing.")
        return
    await state.clear()
    text, kb = menu_view()
    await message.answer("Saqlandi.\n\n" + text, reply_markup=kb)
    # pastdagi menyuda «AI chat» tugmasi paydo bo'lishi uchun
    await message.answer("Menyu yangilandi.", reply_markup=main_kb(message.from_user.id))
