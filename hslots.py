"""HOST SLOT hisobi: berilgan/bekor qilingan slotlar tarixi (referal, giveaway, admin)."""
import activity
import db
import migrations
import notifier
import perms


def balance(uid: int) -> int:
    return db.conn.execute("SELECT COALESCE(SUM(amount),0) FROM host_slots WHERE user_id=? AND status='active'",
                           (uid,)).fetchone()[0]


def grant(uid: int, amount: int, admin_id: int, note: str = "", source: str = "admin", source_id=None) -> tuple[bool, str]:
    if amount < 1 or amount > 1000:
        return False, "Slot soni 1-1000 oralig'ida bo'lsin."
    db.conn.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
    db.conn.execute(
        "INSERT INTO host_slots(user_id, amount, source, source_id, note, granted_by) VALUES(?, ?, ?, ?, ?, ?)",
        (uid, amount, source, source_id, note[:200], admin_id))
    db.conn.commit()
    perms.audit(admin_id, "slot_grant", "user", uid, f"+{amount} {note}")
    activity.log(uid, "slot", f"+{amount} slot ({note or source})")
    notifier.enqueue(uid, f"🎮 Sizga <b>{amount} ta HOST SLOT</b> berildi.", "slot")
    return True, f"{amount} slot berildi."


def revoke(slot_id: int, admin_id: int, reason: str = "") -> tuple[bool, str]:
    with migrations.tx(db.conn):
        r = db.conn.execute("SELECT * FROM host_slots WHERE id=? AND status='active'", (slot_id,)).fetchone()
        if not r:
            return False, "Faol slot topilmadi."
        db.conn.execute("UPDATE host_slots SET status='revoked', revoked_by=?, revoked_at=CURRENT_TIMESTAMP, "
                        "note=? WHERE id=?", (admin_id, (r["note"] + " | bekor: " + reason)[:200], slot_id))
    perms.audit(admin_id, "slot_revoke", "user", r["user_id"], f"slot #{slot_id} {reason}")
    activity.log(r["user_id"], "slot_revoked", f"-{r['amount']} slot ({reason})")
    return True, "Slot bekor qilindi."


def history(uid: int, limit: int = 10):
    return db.conn.execute("SELECT * FROM host_slots WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()
