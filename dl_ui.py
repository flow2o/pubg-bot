"""Video va musiqa yuklash handlerlari.

Foydalanuvchi YouTube / Instagram / TikTok linkini yuboradi:
  1) video (720p gacha) matni bilan yuboriladi;
  2) tagida «🎵 Musiqani yuklab olish» tugmasi chiqadi, bosilsa MP3 yuboriladi.
"""
import asyncio
import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

import dl

log = logging.getLogger("dl_ui")
router = Router()
# Bir vaqtda nechta yuklash ketishi mumkin (bepul serverda CPU va disk cheklangan)
_SEM = asyncio.Semaphore(2)

FOOTER = "⚠️ Faqat shaxsiy foydalanish uchun. Mualliflik huquqiga rioya qiling."


def _caption(title: str, url: str) -> str:
    parts = []
    if title:
        parts.append(f"🎬 <b>{escape(title[:200])}</b>")
    parts.append(f"📺 {dl.platform_name(url)}")
    parts.append("")
    parts.append(FOOTER)
    return "\n".join(parts)[:1024]


def _music_kb(url: str) -> InlineKeyboardMarkup:
    key = dl.remember(url)
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🎵 Musiqani yuklab olish", callback_data=f"dl:a:{key}")]]
    )


@router.message(F.text)
async def on_link(msg: Message, bot: Bot):
    if not dl.ENABLED:
        return
    text = msg.text or ""
    if text.startswith("/"):
        return
    url = dl.detect_url(text)
    if not url:
        return

    status = await msg.reply("⏳ Video yuklanmoqda…")
    tmp = None
    try:
        async with _SEM:
            path, title, tmp = await asyncio.to_thread(dl.download_video, url)
    except dl.DlError as e:
        await _safe_edit(status, f"❌ {escape(str(e))}")
        return

    try:
        await bot.send_video(
            msg.chat.id,
            FSInputFile(path),
            caption=_caption(title, url),
            parse_mode="HTML",
            reply_markup=_music_kb(url),
            supports_streaming=True,
            reply_to_message_id=msg.message_id,
        )
        try:
            await status.delete()
        except Exception:
            pass
    except Exception as e:
        log.exception("videoni yuborishda xato")
        await _safe_edit(status, f"❌ Videoni yuborib bo'lmadi: {escape(str(e))[:200]}")
    finally:
        dl.cleanup(tmp)


@router.callback_query(F.data.startswith("dl:a:"))
async def on_audio(cq: CallbackQuery, bot: Bot):
    url = dl.recall(cq.data[len("dl:a:"):])
    if not url:
        await cq.answer("Link eskirgan. Linkni qayta yuboring.", show_alert=True)
        return
    await cq.answer("🎵 Musiqa yuklanmoqda…")
    chat_id = cq.message.chat.id

    tmp = None
    try:
        async with _SEM:
            path, title, tmp = await asyncio.to_thread(dl.download_audio, url)
    except dl.DlError as e:
        await bot.send_message(chat_id, f"❌ {escape(str(e))}")
        return

    try:
        await bot.send_audio(
            chat_id,
            FSInputFile(path),
            title=(title[:64] or None),
            caption=FOOTER,
            reply_to_message_id=cq.message.message_id,
        )
    except Exception as e:
        log.exception("musiqani yuborishda xato")
        await bot.send_message(chat_id, f"❌ Musiqani yuborib bo'lmadi: {escape(str(e))[:200]}")
    finally:
        dl.cleanup(tmp)


async def _safe_edit(msg: Message, text: str) -> None:
    try:
        await msg.edit_text(text)
    except Exception:
        pass
