"""Xabarnomalar navbati: mantiq qatlami xabarni navbatga qo'yadi, fon vazifasi uni yuboradi.

Shu tufayli referal bekor qilinishi, g'olib xabari kabi xabarlar yo'qolmaydi (yuborilmasa qayta uriniladi).
"""
import asyncio
import logging

import db

MAX_TRIES = 5


def enqueue(uid: int, text: str, kind: str = "") -> int:
    cur = db.conn.execute("INSERT INTO notifications(user_id, kind, text) VALUES(?, ?, ?)", (uid, kind, text))
    db.conn.commit()
    return cur.lastrowid


def pending(limit: int = 30):
    return db.conn.execute(
        "SELECT * FROM notifications WHERE status='pending' ORDER BY id LIMIT ?", (limit,)).fetchall()


async def flush(bot, limit: int = 30) -> int:
    """Navbatdagi xabarlarni yuboradi. Yuborilganlar sonini qaytaradi."""
    from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
    sent = 0
    for n in pending(limit):
        try:
            await bot.send_message(n["user_id"], n["text"])
            db.conn.execute("UPDATE notifications SET status='sent', sent_at=CURRENT_TIMESTAMP WHERE id=?", (n["id"],))
            sent += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
            continue
        except TelegramForbiddenError:
            db.conn.execute("UPDATE notifications SET status='blocked' WHERE id=?", (n["id"],))
        except Exception:
            tries = n["tries"] + 1
            db.conn.execute("UPDATE notifications SET tries=?, status=? WHERE id=?",
                            (tries, "failed" if tries >= MAX_TRIES else "pending", n["id"]))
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
