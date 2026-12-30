"""Link orqali yuklash handlerlari va Telegramga yetkazish.

50 MB gacha: bot o'zi yuboradi. Kattaroq: admin akkaunti (Telethon) saqlash kanaliga yuklaydi,
bot copy_message bilan foydalanuvchiga beradi va vaqtinchalik xabarni o'chiradi.
"""
import asyncio
import logging
import os
import re
import secrets
from html import escape
from urllib.parse import quote_plus

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

import common
import dl
import dl_meta
import userbot
from dl_queue import JobQueue, KeyLocks, QueueFull, TTLCache, UserRate

log = logging.getLogger("dl_ui")
router = Router()

STORE_CHAT_ID = dl._int("DL_STORE_CHAT_ID", 0)
USERBOT_UID = dl._int("DL_USERBOT_UID", 0)
USERBOT_ENABLED = os.getenv("DL_USERBOT_ENABLED", "1") != "0"
TICK = max(2, dl._int("DL_PROGRESS_INTERVAL", 3))
UPLOAD_TIMEOUT = dl._int("DL_UPLOAD_TIMEOUT", 900)
HEAVY_BYTES = 200 * 1024 * 1024

queue = JobQueue(dl._int("DL_MAX_CONCURRENT", 2), dl._int("DL_MAX_PER_USER", 1),
                 min_ram_mb=dl._int("DL_MIN_RAM_MB", 150))
rate = UserRate(dl._int("DL_USER_RATE", 6))
locks = KeyLocks()
sent_cache = TTLCache(24 * 3600, 500)   # (video, sifat) -> Telegram file_id: qayta yuklamaslik uchun
_jobs: dict[str, tuple[int, dl.Progress, asyncio.Task]] = {}

if dl.ENABLED:
    dl.sweep_tmp()
    for _w in dl.health():
        log.warning("downloader: %s", _w)


async def _shutdown() -> None:
    tasks = []
    for _, p, task in list(_jobs.values()):
        p.cancel()
        tasks.append(task)
    if tasks:
        await asyncio.wait(tasks, timeout=15)


if hasattr(router, "shutdown"):
    router.shutdown.register(_shutdown)


class CountingFile(FSInputFile):
    """Bot API yuklash foizi: aiohttp o'qib olgan baytlar sanaladi."""

    def __init__(self, path: str, progress: dl.Progress, **kw) -> None:
        super().__init__(path, **kw)
        self._p, self._total = progress, os.path.getsize(path)

    async def read(self, bot):
        sent = 0
        async for chunk in super().read(bot):
            sent += len(chunk)
            self._p.upload_cb(sent, self._total)
            yield chunk


def _btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def _kb(url: str, qualities: list, current: int, cap: int, full_text: bool) -> InlineKeyboardMarkup:
    key = dl.remember(url)
    rows: list = []
    real = [q for q in qualities if q.res]
    buttons = []
    for q in real[:6]:
        mark = "✅ " if q.res == current else ("🔒 " if q.size and q.size > cap else "")
        buttons.append(_btn(mark + q.label, f"dl:q:{key}:{q.res}"))
    rows += [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    audio = [_btn("🎧 Video audiosi (MP3)", f"dl:x:{key}")]
    if dl.platform_name(url) != "YouTube":
        audio.insert(0, _btn("🎵 Original musiqa", f"dl:a:{key}"))
    rows.append(audio)
    if full_text:
        rows.append([_btn("📝 To'liq matn", f"dl:t:{key}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _bar(pct: float) -> str:
    n = int(max(0, min(pct, 100)) // 10)
    return "█" * n + "░" * (10 - n)


def _status_text(p: dl.Progress, label: str) -> str:
    head = {"download": f"⬇️ {label} yuklanmoqda", "upload": "⬆️ Telegramga yuborilmoqda"}.get(p.stage)
    if p.stage == "merge":
        return "⚙️ Audio va video birlashtirilmoqda…"
    if not head:
        return f"⏳ {label} tayyorlanmoqda…"
    lines = [head, f"{_bar(p.pct)} {p.pct:.0f}%"]
    if p.speed:
        lines.append(f"Tezlik: {p.speed / 1048576:.1f} MB/s")
    if p.total:
        lines.append(f"Hajm: {p.done / 1048576:.1f} / {p.total / 1048576:.1f} MB")
    return "\n".join(lines)


def _retry_after(e: Exception) -> float:
    return float(getattr(e, "retry_after", 0) or getattr(e, "seconds", 0) or 0)


async def _safe_edit(msg: Message, text: str, markup=None) -> None:
    try:
        await msg.edit_text(text, reply_markup=markup)
    except Exception as e:
        log.debug("status yangilanmadi: %s", e)


async def _ticker(status: Message, p: dl.Progress, label: str, markup) -> None:
    last = ""
    while True:
        await asyncio.sleep(TICK)
        text = _status_text(p, label)
        if text != last:
            try:
                await status.edit_text(text, reply_markup=markup)
                last = text
            except Exception as e:           # flood limit: Telegram aytgan vaqtcha kutamiz
                await asyncio.sleep(min(_retry_after(e), 60))


async def _to_thread(p: dl.Progress, fn, *args):
    """Task bekor qilinsa ham oqim tugaguncha kutamiz (aks holda tmp papka qolib ketadi)."""
    fut = asyncio.ensure_future(asyncio.to_thread(fn, *args))
    try:
        return await asyncio.shield(fut)
    except asyncio.CancelledError:
        p.cancel()
        try:
            result = await fut
            if isinstance(result, tuple):
                dl.cleanup(result[-1])
        except Exception:
            pass
        raise


async def _userbot_client():
    """Katta faylni yuboradigan admin akkaunti (mavjud userbot sessiyasi)."""
    if not (USERBOT_ENABLED and STORE_CHAT_ID):
        return None
    uids = [USERBOT_UID] if USERBOT_UID else sorted(getattr(common, "ADMIN_IDS", []) or [])
    for uid in uids:
        client = await userbot.get_client(uid) if uid else None
        if client is not None:
            return client
    return None


def _video_attrs(meta: dict):
    if not meta:
        return None
    try:
        from telethon.tl.types import DocumentAttributeVideo
    except ImportError:
        return None
    return [DocumentAttributeVideo(duration=meta["duration"], w=meta["width"], h=meta["height"],
                                   supports_streaming=True)]


async def _send_big(bot: Bot, chat_id: int, reply_to: int | None, path: str, caption: str,
                    markup, p: dl.Progress, meta: dict) -> None:
    client = await _userbot_client()
    if client is None:
        raise dl.DlError("Katta fayl uchun admin akkaunti yoki saqlash kanali tayyor emas.", "telethon")
    try:
        stored = await asyncio.wait_for(client.send_file(
            STORE_CHAT_ID, path, caption=caption, parse_mode="html", supports_streaming=True,
            attributes=_video_attrs(meta), part_size_kb=512, progress_callback=p.upload_cb), UPLOAD_TIMEOUT)
    except dl.DlError:
        raise
    except asyncio.TimeoutError:
        raise dl.DlError("Telegramga yuklash vaqti tugadi.", "timeout") from None
    except Exception as e:
        log.warning("Telethon yuklash xatosi: %s", type(e).__name__)
        if _retry_after(e):
            raise dl.DlError(f"Telegram cheklovi: {int(_retry_after(e))} soniyadan keyin urining.", "rate") from e
        if type(e).__name__.startswith(("Channel", "Chat", "PeerId")) or isinstance(e, ValueError):
            raise dl.DlError("Saqlash kanali ochilmadi. Administrator sozlamani tekshirsin.", "store") from e
        raise dl.DlError("Admin akkaunti orqali yuklab bo'lmadi.", "telethon") from e
    try:
        for attempt in (1, 2):
            try:
                await bot.copy_message(chat_id=chat_id, from_chat_id=STORE_CHAT_ID, message_id=stored.id,
                                       caption=caption, parse_mode="HTML", reply_markup=markup,
                                       reply_to_message_id=reply_to, allow_sending_without_reply=True)
                break
            except Exception as e:
                if attempt == 2:
                    log.warning("copy_message xatosi: %s", e)
                    raise dl.DlError("Faylni saqlash kanalidan yuborib bo'lmadi. Bot kanalga "
                                     "qo'shilganini tekshiring.", "store") from e
                await asyncio.sleep(min(_retry_after(e) or 2, 30))
    finally:
        try:
            await client.delete_messages(STORE_CHAT_ID, [stored.id])
        except Exception:
            log.warning("saqlash kanalidan xabarni o'chirib bo'lmadi: %s", stored.id)


async def _deliver(bot: Bot, chat_id: int, reply_to: int | None, url: str, want: int | None,
                   status: Message, p: dl.Progress, cancel_kb) -> str:
    """Videoni yuklab yuboradi. Qaytaradi: foydalanuvchiga qo'shimcha izoh ('' bo'lishi mumkin)."""
    info = await _to_thread(p, dl.probe, url)
    qualities = dl.parse_qualities(info)
    cap = dl.BIG_MAX_BYTES if await _userbot_client() is not None else dl.MAX_BYTES
    note = ""
    if want is None:
        q, skipped = dl.pick_auto(qualities, cap)
        if q is None:
            raise dl.TooBig(f"Videoning hamma sifati {cap // 1048576} MB dan katta.")
        if skipped:
            note = f"ℹ️ {skipped.label} chegaradan ({cap // 1048576} MB) katta, {q.label} yuborildi."
    else:
        q = next((x for x in qualities if x.res == want), None)
        if q is None:
            raise dl.DlError("Bu sifat endi mavjud emas. Linkni qayta yuboring.", "format")
        if q.size and q.size > cap:
            raise dl.TooBig(f"{q.label} ≈ {q.size // 1048576} MB, hozirgi chegara {cap // 1048576} MB. "
                            "Boshqa sifatni tanlang.")
    caption, cut = dl_meta.build_caption(*dl_meta.title_and_text(info, url))
    markup = _kb(url, qualities, q.res, cap, cut)
    key = (dl.normalize_url(url), q.res)
    async with locks(key):
        p.check()
        file_id = sent_cache.get(key)
        if file_id:
            try:
                await bot.send_video(chat_id, file_id, caption=caption, parse_mode="HTML", reply_markup=markup,
                                     reply_to_message_id=reply_to, allow_sending_without_reply=True)
                return note
            except Exception as e:
                log.info("cache file_id ishlamadi: %s", e)
                sent_cache.pop(key)
        heavy = bool(q.size and q.size > HEAVY_BYTES)
        if heavy:
            await queue.heavy.acquire()
        tmp = None
        try:
            p.check()
            path, _, tmp = await _to_thread(p, dl.fetch_video, url, q, p, cap)
            meta = await asyncio.to_thread(dl.media_info, path)
            p.stage, p.pct, p.speed, p.done, p.total = "upload", 0.0, 0.0, 0, os.path.getsize(path)
            await _safe_edit(status, _status_text(p, "Video"), cancel_kb)
            if os.path.getsize(path) <= dl.MAX_BYTES:
                ext = os.path.splitext(path)[1]
                sender = bot.send_video if ext == ".mp4" else bot.send_document
                extra = dict(meta, supports_streaming=True) if ext == ".mp4" else {}
                try:
                    msg = await sender(chat_id, CountingFile(path, p), caption=caption, parse_mode="HTML",
                                       reply_markup=markup, reply_to_message_id=reply_to,
                                       allow_sending_without_reply=True, request_timeout=UPLOAD_TIMEOUT, **extra)
                except dl.DlError:
                    raise
                except Exception as e:
                    if p.cancelled:
                        raise dl.Cancelled() from e
                    log.warning("Bot API yuklash xatosi: %s", dl.redact(str(e)))
                    raise dl.DlError("Telegramga yuborib bo'lmadi. Qayta urinib ko'ring.", "upload") from e
                video = getattr(msg, "video", None)
                if video is not None:
                    sent_cache.put(key, video.file_id)
            else:
                await _send_big(bot, chat_id, reply_to, path, caption, markup, p, meta)
        finally:
            dl.cleanup(tmp)
            if heavy:
                queue.heavy.release()
    return note


async def _send_audio(bot: Bot, chat_id: int, reply_to: int | None, url: str, p: dl.Progress) -> str:
    key = (dl.normalize_url(url), "mp3")
    async with locks(key):
        file_id = sent_cache.get(key)
        if file_id:
            await bot.send_audio(chat_id, file_id, reply_to_message_id=reply_to, allow_sending_without_reply=True)
            return ""
        tmp = None
        try:
            path, title, tmp = await _to_thread(p, dl.download_audio, url, p)
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title).strip(" .")[:60] or "audio"
            p.stage = "upload"
            msg = await bot.send_audio(
                chat_id, CountingFile(path, p, filename=name + ".mp3"), title=title[:64] or None,
                reply_to_message_id=reply_to, allow_sending_without_reply=True, request_timeout=UPLOAD_TIMEOUT)
            audio = getattr(msg, "audio", None)
            if audio is not None:
                sent_cache.put(key, audio.file_id)
        finally:
            dl.cleanup(tmp)
    return ""


async def _run_job(uid: int, chat_id: int, reply_to: int | None, bot: Bot, label: str, work) -> None:
    """Navbat, holat xabari, bekor qilish va xatolar: video va audio uchun umumiy."""
    if not rate.allow(uid):
        await bot.send_message(chat_id, "⏳ So'rovlar juda tez. Bir daqiqadan keyin urining.")
        return
    job = secrets.token_urlsafe(6)
    p = dl.Progress()
    cancel_kb = InlineKeyboardMarkup(inline_keyboard=[[_btn("❌ Bekor qilish", f"dl:c:{job}")]])
    status = await bot.send_message(chat_id, f"⏳ {label} tayyorlanmoqda…", reply_markup=cancel_kb,
                                    reply_to_message_id=reply_to, allow_sending_without_reply=True)
    _jobs[job] = (uid, p, asyncio.current_task())
    ticker = None
    acquired = False

    async def on_position(pos: int) -> None:
        p.check()
        await _safe_edit(status, f"🕒 Navbatdasiz: {pos}-o'rin", cancel_kb)

    try:
        await queue.acquire(job, uid, on_position, p.check)
        acquired = True
        p.check()
        ticker = asyncio.create_task(_ticker(status, p, label, cancel_kb))
        note = await work(status, p, cancel_kb)
        ticker.cancel()
        if note:
            await _safe_edit(status, note)
        else:
            try:
                await status.delete()
            except Exception as e:
                log.debug("status o'chmadi: %s", e)
    except (dl.DlError, QueueFull) as e:
        if ticker:
            ticker.cancel()
        await _safe_edit(status, f"❌ {escape(str(e))}")
    except Exception:
        if ticker:
            ticker.cancel()
        log.exception("yuklashda kutilmagan xato")
        await _safe_edit(status, "❌ Kutilmagan xato. Administrator jurnalida qayd etildi.")
    finally:
        if ticker:
            ticker.cancel()
        _jobs.pop(job, None)
        if acquired:
            await queue.release(job, uid)


async def _start_video(bot: Bot, uid: int, chat_id: int, reply_to: int | None, url: str, want: int | None) -> None:
    async def work(status, p, cancel_kb):
        return await _deliver(bot, chat_id, reply_to, url, want, status, p, cancel_kb)

    await _run_job(uid, chat_id, reply_to, bot, "Video", work)


@router.message(F.text)
async def on_link(msg: Message, bot: Bot):
    if not dl.ENABLED:
        return
    text = msg.text or ""
    url = None if text.startswith("/") else dl.detect_url(text)
    if not url:
        return
    uid = msg.from_user.id if msg.from_user else msg.chat.id
    await _start_video(bot, uid, msg.chat.id, msg.message_id, url, None)


async def _url_or_alert(cq: CallbackQuery, key: str) -> str | None:
    url = dl.recall(key) if dl.ENABLED else None
    if not url:
        await cq.answer("Tugma eskirgan yoki yuklash o'chirilgan. Linkni qayta yuboring.", show_alert=True)
    return url


@router.callback_query(F.data.startswith("dl:"))
async def on_button(cq: CallbackQuery, bot: Bot):
    parts = (cq.data or "").split(":")
    if len(parts) < 3 or parts[1] not in ("q", "x", "a", "t", "c"):
        await cq.answer("Noto'g'ri tugma.")
        return
    action, key = parts[1], parts[2]
    uid = cq.from_user.id
    if action == "c":
        job = _jobs.get(key)
        if not job:
            await cq.answer("Bu yuklash allaqachon tugagan.")
        elif job[0] != uid:
            await cq.answer("Faqat so'rov egasi bekor qila oladi.", show_alert=True)
        else:
            job[1].cancel()
            await cq.answer("Bekor qilinmoqda…")
        return
    url = await _url_or_alert(cq, key)
    if not url:
        return
    chat_id, reply_to = cq.message.chat.id, cq.message.message_id or None
    if action == "q":
        if len(parts) != 4 or not parts[3].isdigit():
            await cq.answer("Noto'g'ri tugma.")
            return
        await cq.answer("Yuklanmoqda…")
        await _start_video(bot, uid, chat_id, reply_to, url, int(parts[3]))
    elif action == "x":
        await cq.answer("Audio trek ajratilmoqda…")

        async def work(status, p, cancel_kb):
            return await _send_audio(bot, chat_id, reply_to, url, p)

        await _run_job(uid, chat_id, reply_to, bot, "Audio", work)
    else:
        await cq.answer()
        if not rate.allow(uid):
            return
        try:
            info = await asyncio.to_thread(dl.probe, url)
        except dl.DlError as e:
            await bot.send_message(chat_id, f"❌ {escape(str(e))}")
            return
        if action == "t":
            title, text = dl_meta.title_and_text(info, url)
            for part in dl_meta.split_text("\n\n".join(x for x in (title, text) if x))[:4]:
                await bot.send_message(chat_id, dl_meta.MARK + escape(part, quote=False))
            return
        music = dl.original_music(info)
        kb = InlineKeyboardMarkup(inline_keyboard=[[_btn("🎧 Video audiosini MP3 qilish", f"dl:x:{key}")]])
        if music:
            track, artist = music
            link = "https://www.youtube.com/results?search_query=" + quote_plus(f"{artist} {track}".strip())
            body = (f"🎵 Original musiqa: <b>{escape(track)}</b>" + (f"\n👤 {escape(artist)}" if artist else "")
                    + f"\n\nPlatforma bu musiqaning alohida faylini bermaydi. <a href=\"{link}\">YouTube'dan qidirish</a>")
        else:
            body = "Bu video uchun platforma original musiqa ma'lumotini bermadi."
        await bot.send_message(chat_id, body + "\nVideodagi ovozni (ustidan gapirilgan bo'lsa, u bilan) "
                                        "ajratib olish mumkin.", reply_markup=kb)
