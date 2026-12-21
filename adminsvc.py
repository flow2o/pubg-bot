"""Admin uchun foydalanuvchilarni boshqarish mantiqi (qidiruv, kartochka, bloklash, host ruxsati, dashboard)."""
from datetime import datetime, timedelta, timezone

import activity
import db
import perms
import reg
from common import is_admin, is_super

PAGE = 8


def _like(q: str) -> str:
    return "%" + q.replace("%", r"\%").replace("_", r"\_") + "%"


def search(query: str = "", offset: int = 0, size: int = PAGE):
    """Telegram ID (aniq), username yoki ism bo'yicha qidiradi. Bo'sh so'rov: eng yangi foydalanuvchilar."""
    q = (query or "").strip()
    base = "SELECT id, username, name, role, phone_verified, banned, active, joined FROM users"
    if not q:
        rows = db.conn.execute(base + " ORDER BY joined DESC, id DESC LIMIT ? OFFSET ?", (size + 1, offset)).fetchall()
    elif q.lstrip("-").isdigit():
        rows = db.conn.execute(base + " WHERE id=? OR CAST(id AS TEXT) LIKE ? ORDER BY id LIMIT ? OFFSET ?",
                               (int(q), q + "%", size + 1, offset)).fetchall()
    else:
        pat = _like(q.lstrip("@"))
        rows = db.conn.execute(
            base + " WHERE username LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' ORDER BY joined DESC LIMIT ? OFFSET ?",
            (pat, pat, size + 1, offset)).fetchall()
    return rows[:size], len(rows) > size


def count_users() -> int:
    return db.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def card(uid: int) -> dict | None:
    u = db.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        return None
    q = lambda sql, *a: db.conn.execute(sql, a).fetchone()[0]
    import referral
    import hslots
    import giveaway
    from referral import counts
    mc = None
    try:
        import sub
        mc = len(db.list_required())
    except Exception:
        pass
    return {
        "user": u,
        "role": u["role"],
        "registered": bool(u["phone_verified"]),
        "referrals": counts(uid),
        "invited_by": q("SELECT referrer_id FROM referrals WHERE referred_id=?", uid) if q(
            "SELECT COUNT(*) FROM referrals WHERE referred_id=?", uid) else None,
        "giveaways": giveaway.user_stats(uid),
        "slots": hslots.balance(uid),
        "posts": q("SELECT COUNT(*) FROM posts WHERE user_id=?", uid),
        "tournaments": q("SELECT COUNT(*) FROM t_tournaments WHERE user_id=?", uid),
        "matches": q("SELECT COUNT(*) FROM t_matches m JOIN t_tournaments t ON t.id=m.tid WHERE t.user_id=?", uid),
        "rez": q("SELECT COUNT(*) FROM activity WHERE user_id=? AND kind='pro'", uid),
        "history": activity.count(uid),
        "admin_actions": q("SELECT COUNT(*) FROM admin_audit_logs WHERE admin_id=?", uid),
        "required": mc,
    }


def set_ban(admin: int, uid: int, banned: bool, reason: str = "") -> tuple[bool, str]:
    if not perms.has_perm(admin, "users_ban"):
        return False, "Ruxsat yo'q."
    if is_admin(uid) or is_super(uid):
        return False, "Adminni bloklab bo'lmaydi."
    if not db.get_user(uid):
        return False, "Foydalanuvchi topilmadi."
    reg.set_banned(uid, banned, reason)
    perms.audit(admin, "ban" if banned else "unban", "user", uid, reason)
    return True, "Bloklandi." if banned else "Blokdan chiqarildi."


def set_host(admin: int, uid: int, on: bool) -> tuple[bool, str]:
    if not perms.has_perm(admin, "host"):
        return False, "Ruxsat yo'q."
    if is_admin(uid):
        return False, "Bu foydalanuvchi admin."
    if not db.get_user(uid):
        return False, "Foydalanuvchi topilmadi."
    if on:
        db.set_role(uid, "host")
    else:
        if db.get_role(uid) != "host":
            return False, "Bu foydalanuvchi host emas."
        db.set_role(uid, "user")
    perms.audit(admin, "host_grant" if on else "host_revoke", "user", uid)
    activity.log(uid, "host_role", "Host ruxsati berildi" if on else "Host ruxsati olindi")
    return True, "Host ruxsati berildi." if on else "Host ruxsati olindi."


def view_phone(admin: int, uid: int) -> tuple[bool, str]:
    """Telefon raqamini FAQAT 'phone_view' huquqi bor admin ko'radi; har bir ko'rish audit logga yoziladi."""
    if not perms.has_perm(admin, "phone_view"):
        return False, "Telefon raqamini ko'rish huquqingiz yo'q."
    phone = reg.get_phone(uid)
    perms.audit(admin, "phone_view", "user", uid)
    return (True, phone) if phone else (False, "Raqam yo'q.")


def dashboard() -> dict:
    q = lambda sql, *a: db.conn.execute(sql, a).fetchone()[0]
    now = datetime.now(timezone.utc)
    day = (now - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    week = (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    return {
        "users": q("SELECT COUNT(*) FROM users"),
        "registered": q("SELECT COUNT(*) FROM users WHERE phone_verified=1"),
        "legacy_unreg": q("SELECT COUNT(*) FROM users WHERE legacy=1 AND phone_verified=0"),
        "banned": q("SELECT COUNT(*) FROM users WHERE banned=1"),
        "new_day": q("SELECT COUNT(*) FROM users WHERE joined>=?", day),
        "new_week": q("SELECT COUNT(*) FROM users WHERE joined>=?", week),
        "hosts": q("SELECT COUNT(*) FROM users WHERE role='host'"),
        "admins": q("SELECT COUNT(*) FROM users WHERE role='admin'"),
        "gw_active": q("SELECT COUNT(*) FROM giveaways WHERE status='active'"),
        "gw_total": q("SELECT COUNT(*) FROM giveaways WHERE status!='failed'"),
        "gw_part_day": q("SELECT COUNT(*) FROM giveaway_participants WHERE joined_at>=?", day),
        "ref_valid": q("SELECT COUNT(*) FROM referrals WHERE status='valid'"),
        "ref_cancelled": q("SELECT COUNT(*) FROM referrals WHERE status='cancelled'"),
        "ref_pending": q("SELECT COUNT(*) FROM referrals WHERE status='pending'"),
        "rewards": q("SELECT COUNT(*) FROM referral_rewards"),
        "slots": q("SELECT COALESCE(SUM(amount),0) FROM host_slots WHERE status='active'"),
        "complaints": q("SELECT COUNT(*) FROM giveaway_complaints"),
        "posts_day": q("SELECT COUNT(*) FROM posts WHERE created>=?", day),
    }
