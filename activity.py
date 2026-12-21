"""Foydalanuvchining muhim amallari tarixi (sahifalangan, tez ishlaydi)."""
import db

LABELS = {
    "register": "📱 Ro'yxatdan o'tdi",
    "host_post": "📮 Host post yaratdi",
    "tournament": "🏆 Turnir yaratdi",
    "pts": "📊 PTS hisobini bajardi",
    "rez": "📸 Natija (rez) yukladi",
    "giveaway_create": "🎁 Giveaway yaratdi",
    "giveaway_join": "🎟 Giveaway'da qatnashdi",
    "giveaway_win": "🏅 Konkursda g'olib bo'ldi",
    "referral_new": "👥 Referal orqali yangi odam olib keldi",
    "referral_cancel": "⚠️ Referali bekor qilindi",
    "referral_reward": "🎁 Referal mukofoti oldi",
    "slot": "🎮 Host slot berildi",
    "slot_revoked": "🚫 Host slot bekor qilindi",
    "host_role": "🎮 Host ruxsati o'zgardi",
    "left_channel": "📤 Majburiy kanalni tark etdi",
    "ban": "⛔ Bloklandi",
    "unban": "✅ Blokdan chiqarildi",
}


def log(uid: int, kind: str, text: str = "", ref: str = "") -> None:
    try:
        db.conn.execute(
            "INSERT INTO user_activity(user_id, kind, text, ref) VALUES(?, ?, ?, ?)",
            (uid, kind, text[:300], str(ref)),
        )
        db.conn.commit()
    except Exception:  # tarix yozilmasa ham asosiy amal buzilmasin
        import logging
        logging.exception("faollik tarixini yozib bo'lmadi")


def page(uid: int, before_id: int = 0, size: int = 8):
    """Keyset sahifalash: katta tarixda ham sekinlashmaydi. (qatorlar, keyingi sahifa bormi)"""
    if before_id:
        rows = db.conn.execute(
            "SELECT * FROM user_activity WHERE user_id=? AND id<? ORDER BY id DESC LIMIT ?",
            (uid, before_id, size + 1)).fetchall()
    else:
        rows = db.conn.execute(
            "SELECT * FROM user_activity WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, size + 1)).fetchall()
    return rows[:size], len(rows) > size


def count(uid: int, kind: str = "") -> int:
    if kind:
        return db.conn.execute("SELECT COUNT(*) FROM user_activity WHERE user_id=? AND kind=?", (uid, kind)).fetchone()[0]
    return db.conn.execute("SELECT COUNT(*) FROM user_activity WHERE user_id=?", (uid,)).fetchone()[0]


def label(kind: str) -> str:
    return LABELS.get(kind, kind)
