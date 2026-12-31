"""Uch tillilik (o'zbek / rus / ingliz).

Asos: kod o'zbekcha yozilgan. Chiquvchi so'rovlar (xabar matni, tugmalar) foydalanuvchi tiliga
`i18n_data.T` jadvali bo'yicha tarjima qilinadi, kiruvchi tugma matnlari esa o'zbekchaga qaytariladi,
shuning uchun mavjud filtrlar o'zgarmaydi. Jadvalda yo'q matn o'zbekcha qoladi.
"""
import logging
from contextvars import ContextVar

from aiogram import BaseMiddleware
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.types import (CallbackQuery, InlineKeyboardMarkup, KeyboardButton, Message,
                           ReplyKeyboardMarkup)

import db
from i18n_data import T

LANGS = {"uz": "🇺🇿 O'zbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}
PICK_TEXT = "🌐 Tilni tanlang / Выберите язык / Choose your language"
_IDX = {"ru": 1, "en": 2}
_cur: ContextVar[int | None] = ContextVar("cur_uid", default=None)
_cache: dict[int, str] = {}
PROTECT = "<b>Post namunasi:</b>"  # shundan keyingi qism (post namunasi) tarjima qilinmaydi

_FWD = {lang: sorted(((row[0], row[i]) for row in T), key=lambda p: -len(p[0])) for lang, i in _IDX.items()}
_REV: dict[str, str] = {}
for _row in T:
    for _lang, _i in _IDX.items():
        if _row[_i] != _row[0]:
            _REV.setdefault(_row[_i], _row[0])


def reset_cache() -> None:
    """Baza tiklangandan keyin eski til tanlovi xotirada qolmasin."""
    _cache.clear()


def lang_of(uid: int | None) -> str:
    if not uid:
        return "uz"
    if uid in _cache:
        return _cache[uid]
    v = db.get_text(f"lang_{uid}", "")
    lang = v if v in LANGS else "uz"
    _cache[uid] = lang
    return lang


def has_lang(uid: int) -> bool:
    return db.get_text(f"lang_{uid}", "") in LANGS


def set_lang(uid: int, lang: str) -> None:
    db.set_text(f"lang_{uid}", lang)
    _cache[uid] = lang


def tr(text: str | None, lang: str) -> str | None:
    if not text or lang == "uz" or lang not in _FWD or text.startswith("\u2063"):
        return text
    head, sep, tail = text.partition(PROTECT)
    for uz, other in _FWD[lang]:
        if uz in head:
            head = head.replace(uz, other)
    return head + (tr_marker(lang) if sep else "") + tail


def tr_marker(lang: str) -> str:
    for row in T:
        if row[0] == PROTECT:
            return row[_IDX[lang]]
    return PROTECT


def _tr_markup(markup, lang: str):
    if isinstance(markup, InlineKeyboardMarkup):
        rows = [[b.model_copy(update={"text": tr(b.text, lang)}) for b in row] for row in markup.inline_keyboard]
        return markup.model_copy(update={"inline_keyboard": rows})
    if isinstance(markup, ReplyKeyboardMarkup):
        rows = []
        for row in markup.keyboard:
            rows.append([b.model_copy(update={"text": tr(b.text, lang)}) if isinstance(b, KeyboardButton) else b
                         for b in row])
        return markup.model_copy(update={"keyboard": rows})
    return markup


def _target_lang(method) -> str:
    cur = _cur.get()
    chat = getattr(method, "chat_id", None)
    uid = cur
    if chat is not None:
        try:
            cid = int(chat)
        except (TypeError, ValueError):
            return "uz"
        if cid != cur:
            if cid < 0:
                return "uz"  # kanal/guruh: matn o'zgarmaydi (postlar tarjima qilinmaydi)
            uid = cid
    return lang_of(uid)


class TranslateRequests(BaseRequestMiddleware):
    async def __call__(self, make_request, bot, method):
        try:
            lang = _target_lang(method)
            if lang != "uz":
                for attr in ("text", "caption"):
                    v = getattr(method, attr, None)
                    if isinstance(v, str):
                        setattr(method, attr, tr(v, lang))
                mk = getattr(method, "reply_markup", None)
                if mk is not None:
                    setattr(method, "reply_markup", _tr_markup(mk, lang))
        except Exception:
            logging.exception("tarjima xatosi")
        return await make_request(bot, method)


class InboundLang(BaseMiddleware):
    """Joriy foydalanuvchini eslab qoladi va tarjima qilingan tugma matnini o'zbekchaga qaytaradi."""

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if user:
            _cur.set(user.id)
            if isinstance(event, Message) and event.text and lang_of(user.id) != "uz":
                canon = _REV.get(event.text)
                if canon:
                    try:
                        event = event.model_copy(update={"text": canon})
                    except Exception:
                        logging.exception("tugma matnini qaytarib bo'lmadi")
        return await handler(event, data)
