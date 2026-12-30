"""Video va musiqa yuklash handlerlari.

Foydalanuvchi YouTube / Instagram / TikTok linkini yuboradi:
  1) video (720p gacha) matni bilan yuboriladi;
  2) tagida «🎵 Musiqani yuklab olish» tugmasi chiqadi, bosilsa MP3 yuboriladi.

Hajm 50 MB dan katta bo'lsa: admin akkaunti (MTProto) faylni maxsus saqlash kanaliga yuklaydi,
bot esa xabarni foydalanuvchi chatiga nusxalaydi (copy_message), shuning uchun fayl qayta yuklanmaydi.

Muhit o'zgaruvchilari:
  DL_STORE_CHAT_ID  — saqlash kanali ID (admin akkaunti a'zo, bot admin/a'zo bo'lishi kerak)
  DL_USERBOT_UID    — qaysi admin akkaunti ishlatilsin (ixtiyoriy, standart: admin ro'yxatidagi birinchi ulangan)
"""
import asyncio
import logging
import os
from html import escape

from aiogram import Bot, F, Router
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

import common
import dl
import userbot

log = logging.getLogger("dl_ui")
router = Router()
# Bir vaqtda nechta yuklash ketishi mumkin (bepul serverda CPU va disk cheklangan)
_SEM = asyncio.Semaphore(2)
TICK = 3.0  # status xabari necha soniyada yangilanadi (Telegram cheklovi uchun)

STORE_CHAT_ID = int(os.getenv("DL_STORE_CHAT_ID", "0") or 0)
USERBOT_UID = int(os.getenv("DL_USERBOT_UID", "0") or 0)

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


def _mb(n: float) -> str:
    return f"{n / 1048576:.1f} MB"


def _status_text(p: dl.Progress, label: str) -> str:
    if p.stage == "download":
        speed = f" · {_mb(p.speed)}/s" if p.speed else ""
        return f"⬇️ {label}: {p.pct:.0f}%{speed}"
    if p.stage == "merge":
        return f"⚙️ {label}: video birlashtirilmoqda…"
    if p.stage == "upload":
        return f"⬆️ {label}: Telegramga yuklanmoqda {p.pct:.0f}%"
    return f"⏳ {label}…"


async def _ticker(status: Message, p: dl.Progress, label: str, stop: asyncio.Event) -> None:
    """Holat xabarini har TICK soniyada yangilaydi (foiz va tezlik bilan)."""
    last = ""
    while not stop.is_set():
        text = _status_text(p, label)
        if text != last:
            try:
                await status.edit_text(text)
                last = text
            except Exception:
                pass  # o'zgarishsiz yoki tarmoq xatosi: keyingi tikda qayta urinamiz
        try:
            await asyncio.wait_for(stop.wait(), timeout=TICK)
        except asyncio.TimeoutError:
            pass


async def _userbot_client():
    """Katta faylni yuboradigan admin akkauntini topadi."""
    uids = [USERBOT_UID] if USERBOT_UID else sorted(getattr(common, "ADMIN_IDS", set()) or [])
    for uid in uids:
        if not uid:
            continue
        client = await userbot.get_client(uid)
        if client is not None:
            return client
    return None


async def _send_big(bot: Bot, chat_id: int, reply_to: int | None, path: str, title: str,
                    url: str, p: dl.Progress) -> None:
    """Katta faylni admin akkaunti orqali saqlash kanaliga yuklab, foydalanuvchi chatiga nusxalaydi."""
    if not STORE_CHAT_ID:
        raise dl.DlError("Katta fayl uchun DL_STORE_CHAT_ID sozlanmagan.")
    client = await _userbot_client()
    if client is None:
        raise dl.DlError("Katta fayl uchun admin akkaunti ulangan bo'lishi kerak.")

    stored = await client.send_file(
        STORE_CHAT_ID,
        path,
        caption=_caption(title, url),
        supports_streaming=True,
        part_size_kb=512,  # katta bo'laklar: tezroq yuklash
        progress_callback=p.upload_cb,
    )
    try:
        await bot.copy_message(
            chat_id=chat_id,
            from_chat_id=STORE_CHAT_ID,
            message_id=stored.id,
            caption=_caption(title, url),
            parse_mode="HTML",
            reply_markup=_music_kb(url),
            reply_to_message_id=reply_to,
        )
    finally:
        try:
            await client.delete_messages(STORE_CHAT_ID, [stored.id])
        except Exception:
            log.warning("saqlash kanalidan xabarni o'chirib bo'lmadi: %s", stored.id)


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
    p = dl.Progress()
    stop = asyncio.Event()
    ticker = asyncio.create_task(_ticker(status, p, "Video", stop))
    tmp = None
    try:
        async with _SEM:
            # Avval katta chegara bilan yuklaymiz: hajmga qarab yuborish yo'lini tanlaymiz
            path, title, tmp = await asyncio.to_thread(dl.download_video, url, p, dl.BIG_MAX_BYTES)
        stop.set()
        await ticker
        size = os.path.getsize(path)
        if size <= dl.MAX_BYTES:
            p.stage = "upload"
            await bot.send_video(
                msg.chat.id,
                FSInputFile(path),
                caption=_caption(title, url),
                parse_mode="HTML",
                reply_markup=_music_kb(url),
                supports_streaming=True,
                reply_to_message_id=msg.message_id,
            )
        else:
            stop = asyncio.Event()
            ticker = asyncio.create_task(_ticker(status, p, "Video", stop))
            p.stage = "upload"
            await _send_big(bot, msg.chat.id, msg.message_id, path, title, url, p)
        stop.set()
        await ticker
        try:
            await status.delete()
        except Exception:
            pass
    except dl.DlError as e:
        stop.set()
        await ticker
        await _safe_edit(status, f"❌ {escape(str(e))}")
    except Exception as e:
        stop.set()
        await ticker
        log.exception("videoni yuborishda xato")
        await _safe_edit(status, f"❌ Videoni yuborib bo'lmadi: {escape(str(e))[:200]}")
    finally:
        stop.set()
        dl.cleanup(tmp)


@router.callback_query(F.data.startswith("dl:a:"))
async def on_audio(cq: CallbackQuery, bot: Bot):
    url = dl.recall(cq.data[len("dl:a:"):])
    if not url:
        await cq.answer("Link eskirgan. Linkni qayta yuboring.", show_alert=True)
        return
    await cq.answer("🎵 Musiqa yuklanmoqda…")
    chat_id = cq.message.chat.id

    status = await bot.send_message(chat_id, "🎵 Musiqa yuklanmoqda…")
    p = dl.Progress()
    stop = asyncio.Event()
    ticker = asyncio.create_task(_ticker(status, p, "Musiqa", stop))
    tmp = None
    try:
        async with _SEM:
            path, title, tmp = await asyncio.to_thread(dl.download_audio, url, p)
        stop.set()
        await ticker
        p.stage = "upload"
        await bot.send_audio(
            chat_id,
            FSInputFile(path),
            title=(title[:64] or None),
            caption=FOOTER,
            reply_to_message_id=cq.message.message_id,
        )
        try:
            await status.delete()
        except Exception:
            pass
    except dl.DlError as e:
        stop.set()
        await ticker
        await _safe_edit(status, f"❌ {escape(str(e))}")
    except Exception as e:
        stop.set()
        await ticker
        log.exception("musiqani yuborishda xato")
        await _safe_edit(status, f"❌ Musiqani yuborib bo'lmadi: {escape(str(e))[:200]}")
    finally:
        stop.set()
        dl.cleanup(tmp)


async def _safe_edit(msg: Message, text: str) -> None:
    try:
        await msg.edit_text(text)
    except Exception:
        pass
