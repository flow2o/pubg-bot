"""Huquqlar (Telegram user_id bo'yicha) va audit log.

- Bosh admin (ADMIN_IDS) hamma huquqqa ega.
- Oddiy admin (role='admin'): standart bo'yicha eski panelning hamma imkoniyati saqlanadi,
  faqat telefon raqamini ko'rish va huquqlarni boshqarish bosh admin tomonidan alohida beriladi.
- Username hech qachon huquq berish uchun ishlatilmaydi.
"""
import db
from common import is_admin, is_super

PERMS = {
    "users": "Foydalanuvchilarni ko'rish va qidirish",
    "users_ban": "Bloklash / blokdan chiqarish",
    "phone_view": "Telefon raqamini ko'rish",
    "host": "Host ruxsatini berish / olish",
    "slots": "Host slot berish / bekor qilish",
    "giveaway": "Giveaway boshqaruvi",
    "referral": "Referal boshqaruvi",
    "editor": "Bot Editor",
    "broadcast": "Xabar yuborish",
    "channels": "Majburiy obuna va kanallar",
    "scrims": "Scrims kanallar & Free Agents",
    "audit": "Audit logni ko'rish",
    "db": "Database va zaxira",
}
DEFAULT_DENIED = {"phone_view"}   # adminlarga standart bo'yicha berilmaydi
SUPER_ONLY = {"manage_admins"}


def has_perm(uid: int, perm: str) -> bool:
    if is_super(uid):
        return True
    if perm in SUPER_ONLY or not is_admin(uid):
        return False
    row = db.conn.execute(
        "SELECT granted FROM user_permissions WHERE user_id=? AND perm=?", (uid, perm)
    ).fetchone()
    if row is not None:
        return bool(row["granted"])
    return perm not in DEFAULT_DENIED


def set_perm(actor: int, uid: int, perm: str, granted: bool) -> tuple[bool, str]:
    if not is_super(actor):
        return False, "Huquqlarni faqat bosh admin o'zgartiradi."
    if perm not in PERMS:
        return False, "Noma'lum huquq."
    db.conn.execute(
        "INSERT INTO user_permissions(user_id, perm, granted, set_by) VALUES(?, ?, ?, ?) "
        "ON CONFLICT(user_id, perm) DO UPDATE SET granted=excluded.granted, set_by=excluded.set_by, "
        "created=CURRENT_TIMESTAMP",
        (uid, perm, 1 if granted else 0, actor),
    )
    db.conn.commit()
    audit(actor, "perm_grant" if granted else "perm_revoke", "user", uid, perm)
    return True, "Saqlandi."


def perm_map(uid: int) -> dict[str, bool]:
    return {p: has_perm(uid, p) for p in PERMS}


def audit(admin_id: int, action: str, target_type: str = "", target_id="", detail: str = "") -> None:
    """Admin bajargan muhim amalni yozadi (o'chirib bo'lmaydi)."""
    db.conn.execute(
        "INSERT INTO admin_audit_logs(admin_id, action, target_type, target_id, detail) VALUES(?, ?, ?, ?, ?)",
        (admin_id, action, target_type, str(target_id), detail[:500]),
    )
    db.conn.commit()


def audit_page(before_id: int = 0, size: int = 10, target_type: str = "", target_id=""):
    sql, args = "SELECT * FROM admin_audit_logs WHERE 1=1", []
    if before_id:
        sql += " AND id<?"
        args.append(before_id)
    if target_type:
        sql += " AND target_type=? AND target_id=?"
        args += [target_type, str(target_id)]
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(size + 1)
    rows = db.conn.execute(sql, args).fetchall()
    return rows[:size], len(rows) > size
