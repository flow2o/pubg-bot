"""Telegram xizmatlari: Premium sotuvi Telegram Stars (XTR) bilan. Mantiq; UI — tgsvc_ui.py.

Oqim (Telegram Payments qoidalari bo'yicha, raqamli xizmat faqat Stars bilan):
1. Mijoz muddat va qabul qiluvchini tanlaydi. Buyurtma 'pending' holatda yaratiladi.
2. Bot XTR invoice yuboradi. Narx admin belgilagan Stars narxi (Telegram asl narxidan past emas).
3. pre_checkout_query: buyurtma tekshiriladi, 10 soniya ichida javob beriladi.
4. successful_payment: to'lov bir marta qayd etiladi (charge_id UNIQUE), so'ng Premium yuboriladi.
5. Yetkazilmasa: refundStarPayment orqali to'lov qaytariladi.

Telegram asl narxi (giftPremiumSubscription uchun, Stars): 3 oy — 1000, 6 oy — 1500, 12 oy — 2500.
1 oylik Premium admin orqali beriladi (avtomatik emas).
"""
import logging
import re
import sqlite3
from datetime import datetime, timezone

import db
import fragment_api

log = logging.getLogger(__name__)

MONTHS = (1, 3, 6, 12)
AUTO_MONTHS = (3, 6, 12)
ADMIN_ONLY_MONTHS = (1,)
OFFICIAL_STARS = {3: 1000, 6: 1500, 12: 2500}      # Telegram belgilagan sovg'a narxi
STATUS_LABEL = {
    "pending": "🟡 To'lov kutilmoqda",
    "paid": "🔵 To'lov qabul qilindi",
    "delivering": "🎁 Yetkazilmoqda",
    "done": "🟢 Bajarildi",
    "refunded": "↩️ Stars qaytarildi",
    "failed": "🔴 Xatolik (admin ko'radi)",
    "cancelled": "⚪ Bekor qilindi",
    "manual": "📞 Admin orqali",
    "sent": "📨 Fragment'ga yuborildi",
    "check": "🟠 Tekshirilmoqda (admin)",
}
STARS_PACKAGES = (50, 100, 250, 500, 1000)   # do'stga sotiladigan Stars paketlari (admin narxi qo'lda)
USERNAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,31}")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ---------- sozlamalar ----------

def get_setting(key: str, default: str = "") -> str:
    row = db.conn.execute("SELECT value FROM tgsvc_settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with db.conn.lock:
        db.conn.execute("INSERT INTO tgsvc_settings(key, value) VALUES(?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        db.conn.commit()


def enabled() -> bool:
    return get_setting("enabled", "1") == "1"


def set_enabled(flag: bool) -> None:
    set_setting("enabled", "1" if flag else "0")


def price_of(months: int) -> int:
    """Sotuv narxi (Stars). Telegram asl narxidan past bo'lmaydi."""
    base = OFFICIAL_STARS.get(months, 0)
    try:
        val = int(get_setting(f"price_stars_{months}", str(base)))
    except ValueError:
        val = base
    return max(val, base)


def set_price(months: int, stars: int) -> tuple[bool, str]:
    if months not in AUTO_MONTHS:
        return False, "Bu muddat narxi admin orqali belgilanadi."
    if stars < OFFICIAL_STARS[months]:
        return False, f"Narx kamida {OFFICIAL_STARS[months]} ⭐ bo'lishi kerak (Telegram asl narxi)."
    if stars > 100000:
        return False, "Narx juda katta."
    set_setting(f"price_stars_{months}", str(stars))
    return True, f"{months} oy narxi: ⭐ {stars}"


# ---------- buyurtmalar ----------

def create_order(buyer: int, recipient: int, months: int) -> int:
    """Premium buyurtmasi ('pending'). Invoice yuborilishidan oldin yaratiladi."""
    now = _now()
    with db.conn.lock:
        cur = db.conn.execute(
            "INSERT INTO tgsvc_orders(buyer_id, recipient_id, kind, months, price_stars, cost_stars, status, "
            "created_at, updated_at) VALUES(?, ?, 'premium', ?, ?, ?, 'pending', ?, ?)",
            (buyer, recipient, months, price_of(months), OFFICIAL_STARS[months], now, now))
        db.conn.commit()
        return int(cur.lastrowid)


def get_order(oid: int):
    return db.conn.execute("SELECT * FROM tgsvc_orders WHERE id=?", (oid,)).fetchone()


def _parse_payload(payload: str) -> int | None:
    if not payload or not payload.startswith("tgs:"):
        return None
    try:
        return int(payload[4:])
    except ValueError:
        return None


def check_precheckout(payload: str, total: int, from_uid: int) -> tuple[bool, str]:
    """pre_checkout_query uchun tekshiruv."""
    if not enabled():
        return False, "Xizmat vaqtincha to'xtatilgan."
    oid = _parse_payload(payload)
    row = get_order(oid) if oid else None
    if row is None or row["kind"] not in ("premium", "stars"):
        return False, "Buyurtma topilmadi."
    if row["buyer_id"] != from_uid:
        return False, "Bu buyurtma sizga tegishli emas."
    if row["status"] != "pending":
        return False, "Bu buyurtma allaqachon ishlatilgan."
    if int(row["price_stars"]) != int(total):
        return False, "Narx o'zgargan. Qaytadan boshlang."
    return True, ""


def mark_paid(payload: str, charge_id: str, total: int, from_uid: int) -> int | None:
    """successful_payment ni bir marta qayd etadi. Muvaffaqiyatli bo'lsa buyurtma id, aks holda None."""
    oid = _parse_payload(payload)
    if not oid or not charge_id:
        return None
    with db.conn.lock:
        try:
            db.conn.commit()
            db.conn.execute("BEGIN IMMEDIATE")
            row = db.conn.execute("SELECT * FROM tgsvc_orders WHERE id=?", (oid,)).fetchone()
            if row is None or row["kind"] not in ("premium", "stars") or row["status"] != "pending" \
                    or row["buyer_id"] != from_uid or int(row["price_stars"]) != int(total):
                db.conn.rollback()
                return None
            db.conn.execute("UPDATE tgsvc_orders SET status='paid', charge_id=?, updated_at=? WHERE id=?",
                            (charge_id, _now(), oid))
            db.conn.commit()
            return oid
        except sqlite3.IntegrityError:          # bu charge_id allaqachon qayd etilgan
            db.conn.rollback()
            return None


def set_status(oid: int, status: str, note: str | None = None) -> None:
    with db.conn.lock:
        db.conn.execute("UPDATE tgsvc_orders SET status=?, note=COALESCE(?, note), updated_at=? WHERE id=?",
                        (status, note[:200] if note is not None else None, _now(), oid))
        db.conn.commit()


def user_orders(uid: int, limit: int = 10):
    return db.conn.execute("SELECT * FROM tgsvc_orders WHERE buyer_id=? AND kind='premium' "
                           "ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()


def recent_orders(limit: int = 15):
    return db.conn.execute("SELECT * FROM tgsvc_orders WHERE kind='premium' ORDER BY id DESC LIMIT ?",
                           (limit,)).fetchall()


def buyers(limit: int = 30):
    """Admin uchun: xaridorlar, ismi va buyurtmalar soni."""
    return db.conn.execute(
        "SELECT o.buyer_id, u.name, u.username, COUNT(*) AS n FROM tgsvc_orders o "
        "LEFT JOIN users u ON u.id = o.buyer_id WHERE o.kind='premium' "
        "GROUP BY o.buyer_id ORDER BY n DESC LIMIT ?", (limit,)).fetchall()


def stats() -> dict:
    rows = db.conn.execute("SELECT status, COUNT(*) AS n, COALESCE(SUM(price_stars), 0) AS s, "
                           "COALESCE(SUM(cost_stars), 0) AS c FROM tgsvc_orders WHERE kind='premium' "
                           "GROUP BY status").fetchall()
    out = {"done_n": 0, "sale": 0, "cost": 0, "status": {}}
    for r in rows:
        out["status"][r["status"]] = r["n"]
        if r["status"] == "done":
            out["done_n"] = r["n"]
            out["sale"] = r["s"]
            out["cost"] = r["c"]
    out["profit"] = out["sale"] - out["cost"]
    return out


# ---------- yetkazish ----------

async def resolve_recipient(bot, raw: str) -> int | None:
    """Telegram ID (raqam) yoki @username dan foydalanuvchi ID sini oladi. Topilmasa None."""
    raw = (raw or "").strip()
    if raw.isdigit():
        return int(raw)
    name = raw.lstrip("@")
    if not USERNAME_RE.fullmatch(name):
        return None
    try:
        chat = await bot.get_chat(f"@{name}")
    except Exception:
        return None
    if getattr(chat, "type", "") != "private" or getattr(chat, "is_bot", False):
        return None
    return int(chat.id)


async def deliver(bot, oid: int, notify_admins=None) -> str:
    """To'langan buyurtmani yetkazadi. Yetkazilmasa to'lov qaytariladi. Natija: done | refunded | failed."""
    row = get_order(oid)
    if row is None or row["status"] != "paid":
        return row["status"] if row else "failed"
    set_status(oid, "delivering")
    try:
        await bot.gift_premium_subscription(
            user_id=int(row["recipient_id"]),
            month_count=int(row["months"]),
            star_count=int(row["cost_stars"]),
            text="TOURNAMENT COMMUNITY sovg'asi",
        )
    except Exception as e:
        log.exception("tgsvc: premium yetkazilmadi (buyurtma %s)", oid)
        try:
            await bot.refund_star_payment(user_id=int(row["buyer_id"]),
                                          telegram_payment_charge_id=row["charge_id"])
            set_status(oid, "refunded", f"yetkazilmadi: {e}")
            result = "refunded"
        except Exception as e2:
            log.exception("tgsvc: qaytarish ham bo'lmadi (buyurtma %s)", oid)
            set_status(oid, "failed", f"yetkazilmadi: {e}; qaytarilmadi: {e2}")
            result = "failed"
        if notify_admins:
            await notify_admins(f"⚠️ Premium #{oid} yetkazilmadi ({result}). Qabul qiluvchi: {row['recipient_id']}")
        return result
    set_status(oid, "done")
    return "done"


# ---------- Stars (do'stga, Fragment API orqali) ----------

def stars_price(amount: int) -> int:
    """Paket sotuv narxi (Stars). Admin qo'lda belgilaydi; standart holatda paket miqdoriga teng."""
    try:
        return max(1, int(get_setting(f"stars_price_{amount}", str(amount))))
    except ValueError:
        return amount


def set_stars_price(amount: int, price: int) -> tuple[bool, str]:
    if amount not in STARS_PACKAGES:
        return False, "Bunday paket yo'q."
    if price < 1 or price > 1_000_000:
        return False, "Narx 1 dan 1 000 000 gacha bo'lishi kerak."
    set_setting(f"stars_price_{amount}", str(price))
    return True, f"{amount} ⭐ paketi narxi: ⭐ {price}"


def create_stars_order(buyer: int, username: str, amount: int) -> int:
    """Do'stga Stars buyurtmasi ('pending'). note maydonida @username saqlanadi."""
    now = _now()
    uname = username.lstrip("@")
    with db.conn.lock:
        cur = db.conn.execute(
            "INSERT INTO tgsvc_orders(buyer_id, recipient_id, kind, months, price_stars, cost_stars, status, "
            "note, created_at, updated_at) VALUES(?, 0, 'stars', 0, ?, ?, 'pending', ?, ?, ?)",
            (buyer, stars_price(amount), amount, f"@{uname}", now, now))
        db.conn.commit()
        return int(cur.lastrowid)


async def deliver_stars(bot, oid: int, notify_admins=None) -> str:
    """To'langan Stars buyurtmasini Fragment API orqali yuboradi.
    Natija: sent | refunded | check. 'check' holatida qayta yuborilmaydi — admin tekshiradi."""
    row = get_order(oid)
    if row is None or row["kind"] != "stars" or row["status"] != "paid":
        return row["status"] if row else "failed"
    uname = (row["note"] or "").split(" ")[0].lstrip("@")
    amount = int(row["cost_stars"])
    set_status(oid, "delivering")
    try:
        res = await fragment_api.stars_buy(uname, amount)
    except fragment_api.FragmentError as e:
        if e.ambiguous:
            log.warning("tgsvc: Stars #%s holati noaniq: %s", oid, e)
            set_status(oid, "check", f"@{uname} | tekshirish kerak: {e}")
            if notify_admins:
                await notify_admins(f"🟠 Stars #{oid} holati noaniq (@{uname}, {amount} ⭐). "
                                    f"Qayta yubormang, Fragment buyurtmasini tekshiring. {e}")
            return "check"
        log.warning("tgsvc: Stars #%s yuborilmadi: %s", oid, e)
        try:
            await bot.refund_star_payment(user_id=int(row["buyer_id"]),
                                          telegram_payment_charge_id=row["charge_id"])
            set_status(oid, "refunded", f"@{uname} | yuborilmadi: {e}")
            return "refunded"
        except Exception as e2:
            log.exception("tgsvc: Stars qaytarilmadi (#%s)", oid)
            set_status(oid, "failed", f"@{uname} | yuborilmadi: {e}; qaytarilmadi: {e2}")
            if notify_admins:
                await notify_admins(f"⚠️ Stars #{oid} yuborilmadi va qaytarilmadi. Xaridor: {row['buyer_id']}")
            return "failed"
    fid = res.get("order_id")
    set_status(oid, "sent", f"@{uname} | fragment #{fid}")
    return "sent"
