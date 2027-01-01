"""AVTO XABAR: xabarni ulangan akkaunt nomidan, botning inline rejimi orqali yuborish ("via @bot").

Akkaunt botga bir martalik maxfiy so'rov yuboradi, bot tayyor postni qaytaradi, akkaunt uni guruhga tashlaydi.
BotFather'da /setinline yoqilgan bo'lishi shart.
"""
import logging
import secrets

from aiogram import F, Router
from aiogram.types import (InlineQuery, InlineQueryResultArticle, InlineQueryResultCachedPhoto,
                           InlineQueryResultCachedVideo, InputTextMessageContent, LinkPreviewOptions,
                           MessageEntity)

import auto_message as am
import botinfo

router = Router()
PREFIX = "am:"
_pending: dict[str, object] = {}


def _entities(job):
    out = []
    for e in am.entities_from_json(job["entities"]):
        try:
            out.append(MessageEntity(type=e["type"], offset=e["offset"], length=e["length"], url=e.get("url"),
                                     language=e.get("language"), custom_emoji_id=e.get("emoji")))
        except Exception:
            logging.warning("AVTO XABAR: entity o'tkazib yuborildi: %r", e)
    return out or None


def build(job):
    text, ents = job["text"], _entities(job)
    if job["media_type"] == "photo":
        return InlineQueryResultCachedPhoto(id="1", photo_file_id=job["media_file_id"], caption=text or None,
                                            caption_entities=ents, parse_mode=None)
    if job["media_type"] == "video":
        return InlineQueryResultCachedVideo(id="1", video_file_id=job["media_file_id"], title="Post",
                                            caption=text or None, caption_entities=ents, parse_mode=None)
    return InlineQueryResultArticle(id="1", title="Post", input_message_content=InputTextMessageContent(
        message_text=text, entities=ents, parse_mode=None,
        link_preview_options=LinkPreviewOptions(is_disabled=True)))


@router.inline_query(F.query.startswith(PREFIX))
async def inline_post(query: InlineQuery):
    job = _pending.get(query.query)      # kalit tasodifiy: begona odam postni ola olmaydi
    await query.answer([build(job)] if job else [], cache_time=0, is_personal=True)


async def send(client, chat_id: int, job):
    token = PREFIX + secrets.token_urlsafe(16)
    _pending[token] = job
    try:
        results = await client.inline_query(botinfo.username, token)
        if not results:
            raise RuntimeError("bot inline javob qaytarmadi")
        return await results[0].click(chat_id)
    finally:
        _pending.pop(token, None)
