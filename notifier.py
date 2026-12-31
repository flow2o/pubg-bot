"""Xabarnomalar navbati: mantiq qatlami xabarni navbatga qo'yadi, fon vazifasi uni yuboradi.

Shu tufayli referal bekor qilinishi, g'olib xabari kabi xabarlar yo'qolmaydi (yuborilmasa qayta uriniladi).
"""
import asyncio
import logging

import db

MAX_TRIES = 5


_lock = asyncio.Lock()


def enqueue(uid: int, text: str, kind: str = "", dedup: str | None = None) -> int:
    """dedup berilsa, shu kalitli xabar faqat bir marta navbatga tushadi (qaytadi: id yoki 0)."""
    cur = db.conn.execute(
        "INSERT OR IGNORE INTO notifications(user_id, kind, text, dedup_key) VALUES(?, ?, ?, ?)",
        (uid, kind, text, dedup))
    db.conn.commit()
    return cur.lastrowid if cur.rowcount else 0


def pending(limit: int = 30):
    return db.conn.execute(
        "SELECT * FROM notifications WHERE status='pending' "
        "AND (next_attempt IS NULL OR next_attempt<=datetime('now')) ORDER BY id LIMIT ?", (limit,)).fetchall()


async def flush(bot, limit: int = 30) -> int:
    """Navbatdagi xabarlarni yuboradi. Yuborilganlar sonini qaytaradi."""
    async with _lock:       # parallel chaqiruv bitta xabarni ikki marta yubormasin
        return await _flush(bot, limit)


async def _flush(bot, limit: int) -> int:
    from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
    sent = 0
    for n in pending(limit):
        try:
            await bot.send_message(n["user_id"], n["text"])
            db.conn.execute("UPDATE notifications SET status='sent', sent_at=CURRENT_TIMESTAMP WHERE id=?", (n["id"],))
            sent += 1
        except TelegramRetryAfter as e:
            db.conn.commit()
            await asyncio.sleep(e.retry_after + 1)
            break           # tartib saqlansin: keyingi siklda shu xabardan boshlanadi
        except TelegramForbiddenError:
            db.conn.execute("UPDATE notifications SET status='blocked' WHERE id=?", (n["id"],))
        except Exception:
            tries = n["tries"] + 1
            db.conn.execute(
                "UPDATE notifications SET tries=?, status=?, next_attempt=datetime('now', ?) WHERE id=?",
                (tries, "failed" if tries >= MAX_TRIES else "pending", f"+{30 * 2 ** (tries - 1)} seconds", n["id"]))
            logging.exception("xabarnomani yuborib bo'lmadi: %s", n["id"])
        db.conn.commit()
        await asyncio.sleep(0.05)
    return sent


async def loop(bot) -> None:
    while True:
        await asyncio.sleep(3)
        try:
            await flush(bot)
        except Exception:
            logging.exception("xabarnoma sikli xatosi")
