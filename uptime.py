"""Bot ishlagan soatlarni sanaydi (Render bepul tarifi: oyiga 750 soat).

Hisob bazada saqlanadi (doimiy zaxira bilan tiklanadi). Render ko'rsatgan qiymatni
admin qo'lda belgilab, hisobni aniqlashtirishi mumkin.
"""
import asyncio
import logging
import time
from datetime import datetime, timezone

import db

LIMIT_HOURS = 750.0
TICK = 60            # soniya
WRITE_EVERY = 10     # nechta tikdan keyin bazaga yoziladi (daqiqa)
NOISE = 0            # shu modul yozgan o'zgarishlar soni (zaxira "o'zgarish" deb hisoblamasligi uchun)

_pending = 0.0
_started = time.time()


def month_key(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def _get(key: str) -> float:
    try:
        return float(db.get_text(key, "0"))
    except ValueError:
        return 0.0


def _put(key: str, value: float) -> None:
    global NOISE
    db.set_text(key, repr(round(value, 1)))
    NOISE += 1


def used_seconds(now: datetime | None = None) -> float:
    mk = month_key(now)
    return _get(f"up_{mk}") + _get(f"upoff_{mk}") + _pending


def used_hours() -> float:
    return used_seconds() / 3600


def calibrate(hours: float) -> None:
    """Render ko'rsatgan qiymatga moslaydi (joriy oy uchun)."""
    global _pending
    mk = month_key()
    base = _get(f"up_{mk}") + _pending
    _put(f"upoff_{mk}", hours * 3600 - base)


def forecast_text() -> str:
    now = datetime.now(timezone.utc)
    nxt = datetime(now.year + (now.month == 12), now.month % 12 + 1, 1, tzinfo=timezone.utc)
    left_h = (nxt - now).total_seconds() / 3600
    remain = LIMIT_HOURS - used_hours()
    if remain <= 0:
        return "⛔ Limit tugagan: Render botni to'xtatadi."
    if left_h <= remain:
        return f"✅ Bu tezlikda (24/7) oy oxirigacha yetadi. Zaxira: {remain - left_h:.0f} soat."
    return f"⚠️ 24/7 ishlasa oy oxirigacha yetmaydi: taxminan {left_h - remain:.0f} soat kam."


def flush() -> None:
    global _pending
    if _pending <= 0:
        return
    mk = month_key()
    _put(f"up_{mk}", _get(f"up_{mk}") + _pending)
    _pending = 0.0


async def loop(bot=None) -> None:
    """Har daqiqada ishlagan vaqtni qo'shadi; 80% va 95% da adminlarga xabar beradi."""
    global _pending
    from common import ADMIN_IDS
    last = time.monotonic()
    n = 0
    while True:
        await asyncio.sleep(TICK)
        now = time.monotonic()
        _pending += min(now - last, 3 * TICK)
        last = now
        n += 1
        try:
            if n % WRITE_EVERY == 0:
                flush()
            used = used_hours()
            mk = month_key()
            for pct in (95, 80):
                if used >= LIMIT_HOURS * pct / 100 and db.get_text(f"upwarn_{mk}_{pct}", "") != "1":
                    db.set_text(f"upwarn_{mk}_{pct}", "1")
                    if bot:
                        for aid in ADMIN_IDS:
                            try:
                                await bot.send_message(
                                    aid, f"⚠️ Render bepul soati {pct}% ga yetdi: {used:.1f} / {LIMIT_HOURS:.0f} soat.\n"
                                         + forecast_text())
                            except Exception:
                                pass
                    break
        except Exception:
            logging.exception("uptime sikli xatosi")
