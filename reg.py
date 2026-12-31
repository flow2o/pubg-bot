"""Ro'yxatdan o'tish (telefon raqami) mantiqi. Telegram qatlami: reg_ui.py.

Siyosat:
- Yangi foydalanuvchi: telefon raqamini Telegram "Contact" tugmasi orqali ulashmaguncha botdan foydalana olmaydi.
- Eski foydalanuvchi (migratsiyadan oldin botda bo'lganlar, `legacy=1`): hamma ma'lumoti (PTS, host, postlar)
  saqlanadi. Ularga `reg_grace_until` gacha (standart 7 kun) raqamni keyinroq ulashga ruxsat beriladi,
  keyin ham ma'lumotlari yo'qolmaydi, faqat raqam ulaguncha cheklanadi.
- Adminlar (bosh va oddiy) cheklanmaydi.
- Bitta raqam faqat bitta akkauntga bog'lanadi (takroriy akkauntlarga qarshi).
"""
import sqlite3
from datetime import datetime, timezone

import activity
import botcfg
import db
import migrations
import secure
import v13_schema
from common import is_admin


def _now() -> datetime:
    return datetime.now(timezone.utc)


def user_row(uid: int):
    return db.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def is_registered(uid: int) -> bool:
    r = user_row(uid)
    return bool(r and r["phone_verified"])


def is_banned(uid: int) -> bool:
    r = user_row(uid)
    return bool(r and r["banned"])


def grace_until() -> datetime | None:
    raw = botcfg.get("reg_grace_until")
    if not raw:
        return None
    try:
        return datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def in_grace(uid: int, now: datetime | None = None) -> bool:
    r = user_row(uid)
    if not r or not r["legacy"] or r["phone_verified"]:
        return False
    g = grace_until()
    return bool(g and (now or _now()) < g)


def allowed(uid: int, now: datetime | None = None) -> bool:
    """Botdan to'liq foydalana oladimi (adminlar, ro'yxatdan o'tganlar, grace davridagi eski foydalanuvchilar)."""
    return is_admin(uid) or is_registered(uid) or in_grace(uid, now)


def needs_phone(uid: int) -> bool:
    return not is_admin(uid) and not is_registered(uid)


def register_phone(uid: int, raw_phone: str) -> tuple[str, str]:
    """Raqamni saqlaydi. Natija: ('ok', raqam) | ('invalid', '') | ('dup', '')."""
    phone = secure.normalize_phone(raw_phone)
    if not phone:
        return "invalid", ""
    h = secure.phone_hash(phone)
    enc = secure.encrypt(phone)
    first = False
    v13_schema.ensure()
    with migrations.tx(db.conn):
        row = db.conn.execute("SELECT user_id FROM phone_verifications WHERE phone_hash=?", (h,)).fetchone()
        if row and row["user_id"] != uid:
            result = "dup"
        else:
            db.conn.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
            db.conn.execute(
                "INSERT INTO phone_verifications(user_id, phone_enc, phone_hash) VALUES(?, ?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET phone_enc=excluded.phone_enc, phone_hash=excluded.phone_hash, "
                "verified_at=CURRENT_TIMESTAMP",
                (uid, enc, h),
            )
            was = db.conn.execute("SELECT phone_verified FROM users WHERE id=?", (uid,)).fetchone()[0]
            db.conn.execute(
                "UPDATE users SET phone_verified=1, registered_at=COALESCE(registered_at, CURRENT_TIMESTAMP) WHERE id=?",
                (uid,))
            db.conn.execute("INSERT OR IGNORE INTO profiles(user_id) VALUES(?)", (uid,))
            db.conn.execute("INSERT OR IGNORE INTO v13_phone_history(phone_hash,user_id) VALUES(?,?)", (h, uid))
            first = not was
            result = "ok"
    if result == "ok":
        if first:
            activity.log(uid, "register", "Telefon raqami tasdiqlandi")
        return "ok", phone
    return "dup", ""


def get_phone(uid: int) -> str | None:
    """Ochiq raqam. FAQAT huquqi tekshirilgan admin ko'rinishi uchun chaqiring (perms.has_perm('phone_view'))."""
    r = db.conn.execute("SELECT phone_enc FROM phone_verifications WHERE user_id=?", (uid,)).fetchone()
    if not r:
        return None
    try:
        return secure.decrypt(r["phone_enc"])
    except Exception:
        return None


def unlink_phone(uid: int) -> bool:
    """Admin: raqamni akkauntdan ajratadi (foydalanuvchi qayta ulashi kerak bo'ladi)."""
    with migrations.tx(db.conn):
        n = db.conn.execute("DELETE FROM phone_verifications WHERE user_id=?", (uid,)).rowcount
        db.conn.execute("UPDATE users SET phone_verified=0 WHERE id=?", (uid,))
    return bool(n)


# ---------- start parametri (referal / giveaway havolasi) ro'yxatdan o'tguncha eslab qolinadi ----------

def stash_payload(uid: int, payload: str) -> None:
    db.set_text(f"pstart_{uid}", payload)


def pop_payload(uid: int) -> str:
    v = db.get_text(f"pstart_{uid}", "")
    if v:
        db.delete_text(f"pstart_{uid}")
    return v


# ---------- ban ----------

def set_banned(uid: int, banned: bool, reason: str = "") -> None:
    db.conn.execute("UPDATE users SET banned=?, ban_reason=? WHERE id=?", (1 if banned else 0, reason[:200], uid))
    db.conn.commit()
    activity.log(uid, "ban" if banned else "unban", reason)
