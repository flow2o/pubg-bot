"""Referal tizimi mantiqi (Telegram'siz, to'liq testlanadigan).

Qoida: referal "haqiqiy" (status='valid') bo'lishi uchun taklif qilingan odam
  1) birinchi marta botga shu havola orqali kirgan,
  2) telefon raqami orqali ro'yxatdan o'tgan,
  3) hamma FAOL majburiy kanallarga obuna bo'lgan va TEKSHIRILGAN bo'lishi kerak.
Obunani tekshirib bo'lmasa (bot admin emas va h.k.) referal tasdiqlangan deb hisoblanmaydi (status 'pending').
Majburiy kanaldan chiqsa: mukofotga ishlatilmagan referal bekor qilinadi (yozuvi saqlanadi), egasiga xabar boradi.
Mukofot berilgan referal keyin kanaldan chiqsa avtomatik bekor qilinmaydi, faqat belgi qo'yiladi (admin ko'radi).
"""
import migrations
import activity
import botcfg
import db
import notifier
import perms
import v13_schema

HOURLY_LIMIT = 30
LEFT_MSG = ("Siz taklif qilgan foydalanuvchilardan biri majburiy kanalni tark etdi. "
            "Shu sababli referalingiz bekor qilindi.")


def _event(rid: int, event: str, detail: str = "", actor: int | None = None) -> None:
    db.conn.execute("INSERT INTO referral_events(referral_id, event, detail, actor_id) VALUES(?, ?, ?, ?)",
                    (rid, event, detail[:300], actor))


def link(bot_username: str, uid: int) -> str:
    return f"https://t.me/{bot_username}?start=ref_{uid}"


def parse_payload(payload: str) -> int | None:
    if payload and payload.startswith("ref_") and payload[4:].isdigit():
        return int(payload[4:])
    return None


def register_invite(referrer_id: int, referred_id: int, username: str | None, is_new_user: bool) -> bool:
    """Havola orqali kelgan YANGI foydalanuvchini yozadi. Eski foydalanuvchi yoki o'zini taklif qilish hisobga olinmaydi."""
    if not is_new_user or referrer_id == referred_id:
        return False
    v13_schema.ensure()
    ref = db.conn.execute("SELECT id, banned FROM users WHERE id=?", (referrer_id,)).fetchone()
    if not ref or ref["banned"]:
        return False
    # o'zaro taklif (A<->B) hisobga olinmaydi
    if db.conn.execute("SELECT 1 FROM referrals WHERE referrer_id=? AND referred_id=?",
                       (referred_id, referrer_id)).fetchone():
        return False
    cur = db.conn.execute(
        "INSERT OR IGNORE INTO referrals(referrer_id, referred_id, username) VALUES(?, ?, ?)",
        (referrer_id, referred_id, username))
    if cur.rowcount:
        _event(cur.lastrowid, "invited")
        recent = db.conn.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=? "
                                 "AND invited_at>=datetime('now','-1 hour')", (referrer_id,)).fetchone()[0]
        if recent > botcfg.cfg_int("referral_hourly_limit", HOURLY_LIMIT):
            db.conn.execute("INSERT OR IGNORE INTO v13_referral_flags(referral_id,reason) VALUES(?,?)",
                            (cur.lastrowid, "soatlik limitdan ko'p taklif"))
            _event(cur.lastrowid, "flagged", "velocity")
    db.conn.commit()
    return bool(cur.rowcount)


def get_by_referred(uid: int):
    return db.conn.execute("SELECT * FROM referrals WHERE referred_id=?", (uid,)).fetchone()


def _phone_reused(uid: int) -> bool:
    """Shu akkaunt raqami ilgari boshqa akkauntda ishlatilganmi (ajratib qayta ulash hiylasi)."""
    return bool(db.conn.execute(
        "SELECT 1 FROM v13_phone_history a JOIN v13_phone_history b ON a.phone_hash=b.phone_hash AND a.user_id!=b.user_id "
        "WHERE a.user_id=?", (uid,)).fetchone())


def flag_of(rid: int) -> str:
    v13_schema.ensure()
    row = db.conn.execute("SELECT reason FROM v13_referral_flags WHERE referral_id=?", (rid,)).fetchone()
    return row["reason"] if row else ""


def ledger(uid: int, limit: int = 15):
    v13_schema.ensure()
    return db.conn.execute("SELECT * FROM v13_bonus_ledger WHERE user_id=? ORDER BY id DESC LIMIT ?",
                           (uid, limit)).fetchall()


def ledger_balance(uid: int) -> int:
    v13_schema.ensure()
    return db.conn.execute("SELECT COALESCE(SUM(delta),0) FROM v13_bonus_ledger WHERE user_id=?", (uid,)).fetchone()[0]


def request_reward(uid: int, tier_id: int) -> bool:
    """Bir mukofot uchun so'rov kuniga bir marta adminlarga boradi."""
    v13_schema.ensure()
    n = db.conn.execute("INSERT OR IGNORE INTO v13_reward_requests(user_id,tier_id,day) VALUES(?,?,date('now'))",
                        (uid, tier_id)).rowcount
    db.conn.commit()
    return bool(n)


def _make_valid(r, detail: str = "") -> None:
    db.conn.execute("UPDATE referrals SET status='valid', cancel_kind='', cancel_reason='', "
                    "cancelled_at=NULL WHERE id=?", (r["id"],))
    _event(r["id"], "valid", detail)


def on_registered(uid: int) -> None:
    """Taklif qilingan odam telefon raqami orqali ro'yxatdan o'tdi."""
    v13_schema.ensure()
    r = get_by_referred(uid)
    if not r:
        return
    db.conn.execute("UPDATE referrals SET reg_status='registered' WHERE id=?", (r["id"],))
    _event(r["id"], "registered")
    db.conn.commit()
    r = get_by_referred(uid)
    if r["sub_status"] == "ok" and r["status"] == "pending":
        _validate(r)


def _validate(r) -> None:
    v13_schema.ensure()
    if _phone_reused(r["referred_id"]):
        db.conn.execute("UPDATE referrals SET status='cancelled', cancel_kind='fraud', cancel_reason=?, "
                        "cancelled_at=CURRENT_TIMESTAMP WHERE id=?", ("takroriy telefon raqami", r["id"]))
        _event(r["id"], "fraud", "phone_reused")
        db.conn.commit()
        return
    if flag_of(r["id"]):
        _event(r["id"], "held", "admin tekshiruvi kutilmoqda")
        db.conn.commit()
        return
    _make_valid(r, "ro'yxatdan o'tgan va obuna tasdiqlangan")
    db.conn.commit()
    activity.log(r["referrer_id"], "referral_new", f"Taklif qilingan: {r['username'] or r['referred_id']}",
                 str(r["referred_id"]))
    avail = counts(r["referrer_id"])["available"]
    for t in tiers():
        if t["need"] == avail:   # mukofot shartiga aynan yetdi: foydalanuvchiga xabar
            notifier.enqueue(r["referrer_id"], f"🎉 Siz <b>{avail} ta haqiqiy referal</b> to'pladingiz! "
                             f"Mukofot: <b>{t['title']}</b>. Referal bo'limida «Mukofotni so'rash» tugmasini bosing, "
                             "admin tekshirib beradi.", "referral_ready")


def on_sub_result(uid: int, missing_titles: list[str]) -> None:
    """Har bir tekshiruv natijasi (middleware): obuna to'liq bo'lsa tasdiqlaydi/tiklaydi, kanal yo'q bo'lsa bekor qiladi."""
    r = get_by_referred(uid)
    if not r:
        return
    if missing_titles:
        if r["status"] == "valid" and r["reward_id"] is None:
            set_left(uid, "Majburiy kanalni tark etdi: " + ", ".join(missing_titles)[:150])
    elif r["status"] != "valid" or r["sub_status"] != "ok":
        set_sub_ok(uid)


def set_sub_ok(uid: int) -> None:
    """Majburiy obuna TEKSHIRILDI va to'liq. Kutilayotgan referalni tasdiqlaydi, 'left' sababli bekor qilinganini tiklaydi."""
    v13_schema.ensure()
    r = get_by_referred(uid)
    if not r:
        return
    db.conn.execute("UPDATE referrals SET sub_status='ok', recheck_due=0, last_checked=CURRENT_TIMESTAMP WHERE id=?",
                    (r["id"],))
    db.conn.commit()
    r = get_by_referred(uid)
    if r["status"] == "pending" and r["reg_status"] == "registered":
        _validate(r)
    elif (r["status"] == "cancelled" and r["cancel_kind"] == "left" and r["reward_id"] is None
          and botcfg.cfg("referral_restore", "1") == "1" and r["reg_status"] == "registered"):
        _make_valid(r, "qayta obuna bo'ldi: tiklandi")
        db.conn.execute("UPDATE referrals SET restored_at=CURRENT_TIMESTAMP WHERE id=?", (r["id"],))
        db.conn.commit()
        notifier.enqueue(r["referrer_id"], "✅ Siz taklif qilgan foydalanuvchi kanalga qayta obuna bo'ldi: "
                         "referalingiz tiklandi.", "referral_restored")


def set_left(uid: int, reason: str) -> bool:
    """Taklif qilingan odam majburiy kanaldan chiqdi yoki obuna yo'q. True: referal bekor qilindi."""
    v13_schema.ensure()
    r = get_by_referred(uid)
    if not r:
        return False
    db.conn.execute("UPDATE referrals SET sub_status='left', recheck_due=0, last_checked=CURRENT_TIMESTAMP "
                    "WHERE id=?", (r["id"],))
    cancelled = False
    if r["status"] == "valid":
        if r["reward_id"] is not None:
            _event(r["id"], "left_after_reward", reason)   # mukofot berilgan: avtomatik bekor qilinmaydi
        else:
            db.conn.execute(
                "UPDATE referrals SET status='cancelled', cancel_kind='left', cancel_reason=?, "
                "cancelled_at=CURRENT_TIMESTAMP WHERE id=? AND status='valid'", (reason[:200], r["id"]))
            _event(r["id"], "cancelled", reason)
            cancelled = True
    db.conn.commit()
    if cancelled:
        notifier.enqueue(r["referrer_id"], "⚠️ " + LEFT_MSG, "referral_cancelled")
        activity.log(r["referrer_id"], "referral_cancel", reason, str(uid))
        activity.log(uid, "left_channel", reason)
    return cancelled


def admin_cancel(rid: int, admin_id: int, reason: str) -> tuple[bool, str]:
    v13_schema.ensure()
    if not perms.has_perm(admin_id, "referral"):
        return False, "Ruxsat yo'q."
    r = db.conn.execute("SELECT * FROM referrals WHERE id=?", (rid,)).fetchone()
    if not r:
        return False, "Topilmadi."
    if r["reward_id"] is not None:
        return False, "Bu referal mukofotga ishlatilgan, bekor qilib bo'lmaydi."
    db.conn.execute("UPDATE referrals SET status='cancelled', cancel_kind='admin', cancel_reason=?, "
                    "cancelled_at=CURRENT_TIMESTAMP WHERE id=?", (reason[:200] or "admin qarori", rid))
    _event(rid, "admin_cancel", reason, admin_id)
    db.conn.commit()
    perms.audit(admin_id, "referral_cancel", "referral", rid, reason)
    notifier.enqueue(r["referrer_id"], "⚠️ Referalingizlardan biri admin tomonidan bekor qilindi.", "referral_cancelled")
    return True, "Bekor qilindi."


def admin_confirm(rid: int, admin_id: int) -> tuple[bool, str]:
    v13_schema.ensure()
    if not perms.has_perm(admin_id, "referral"):
        return False, "Ruxsat yo'q."
    r = db.conn.execute("SELECT * FROM referrals WHERE id=?", (rid,)).fetchone()
    if not r:
        return False, "Topilmadi."
    if r["status"] == "valid":
        return False, "Allaqachon tasdiqlangan."
    db.conn.execute("DELETE FROM v13_referral_flags WHERE referral_id=?", (rid,))
    _make_valid(r, "admin tasdiqladi")
    db.conn.execute("UPDATE referrals SET reg_status='registered', sub_status=CASE WHEN sub_status='left' "
                    "THEN 'ok' ELSE sub_status END WHERE id=?", (rid,))
    _event(rid, "admin_confirm", "", admin_id)
    db.conn.commit()
    perms.audit(admin_id, "referral_confirm", "referral", rid)
    return True, "Tasdiqlandi."


# ---------- hisob ----------

def counts(uid: int) -> dict:
    q = lambda sql, *a: db.conn.execute(sql, a).fetchone()[0]
    return {
        "valid": q("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND status='valid'", uid),
        "available": q("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND status='valid' AND reward_id IS NULL", uid),
        "pending": q("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND status='pending'", uid),
        "cancelled": q("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND status='cancelled'", uid),
        "rewarded": q("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND reward_id IS NOT NULL", uid),
        "total": q("SELECT COUNT(*) FROM referrals WHERE referrer_id=?", uid),
        "rewards": q("SELECT COUNT(*) FROM referral_rewards WHERE user_id=?", uid),
    }


def tiers(only_enabled: bool = True):
    sql = "SELECT * FROM referral_tiers" + (" WHERE enabled=1" if only_enabled else "") + " ORDER BY need"
    return db.conn.execute(sql).fetchall()


def ready_tiers(uid: int):
    avail = counts(uid)["available"]
    return [t for t in tiers() if t["need"] <= avail]


def next_goal(uid: int):
    """(tier, yetishmayotgan soni) eng yaqin mukofot uchun."""
    avail = counts(uid)["available"]
    for t in tiers():
        if t["need"] > avail:
            return t, t["need"] - avail
    return None, 0


def list_for(uid: int, before_id: int = 0, size: int = 8):
    sql = "SELECT * FROM referrals WHERE referrer_id=?" + (" AND id<?" if before_id else "") + " ORDER BY id DESC LIMIT ?"
    args = [uid] + ([before_id] if before_id else []) + [size + 1]
    rows = db.conn.execute(sql, args).fetchall()
    return rows[:size], len(rows) > size


def grant(uid: int, tier_id: int, admin_id: int) -> tuple[bool, str, int | None]:
    """Mukofot berish: ATOMIK. Bir referal ikki marta mukofotga ishlatilmaydi (reward_id IS NULL sharti)."""
    v13_schema.ensure()
    if not perms.has_perm(admin_id, "referral"):
        return False, "Ruxsat yo'q.", None
    with migrations.tx(db.conn):
        t = db.conn.execute("SELECT * FROM referral_tiers WHERE id=? AND enabled=1", (tier_id,)).fetchone()
        if not t:
            return False, "Mukofot topilmadi yoki o'chirilgan.", None
        ids = [r[0] for r in db.conn.execute(
            "SELECT id FROM referrals WHERE referrer_id=? AND status='valid' AND reward_id IS NULL "
            "ORDER BY id LIMIT ?", (uid, t["need"]))]
        if len(ids) < t["need"]:
            return False, f"Yetarli haqiqiy referal yo'q ({len(ids)}/{t['need']}).", None
        rid = db.conn.execute(
            "INSERT INTO referral_rewards(user_id, tier_id, title, slots, referral_count, granted_by) "
            "VALUES(?, ?, ?, ?, ?, ?)", (uid, t["id"], t["title"], t["slots"], t["need"], admin_id)).lastrowid
        marks = ",".join("?" * len(ids))
        n = db.conn.execute(
            f"UPDATE referrals SET reward_id=? WHERE id IN ({marks}) AND reward_id IS NULL AND status='valid'",
            [rid] + ids).rowcount
        if n != len(ids):
            raise RuntimeError("referal holati o'zgardi")   # tranzaksiya orqaga qaytadi
        if t["slots"] > 0:
            db.conn.execute(
                "INSERT INTO host_slots(user_id, amount, source, source_id, note, granted_by) VALUES(?, ?, 'referral', ?, ?, ?)",
                (uid, t["slots"], rid, t["title"], admin_id))
        for i in ids:
            _event(i, "rewarded", t["title"], admin_id)
    perms.audit(admin_id, "referral_reward", "user", uid, f"{t['title']} (referal #{rid})")
    activity.log(uid, "referral_reward", t["title"], str(rid))
    if t["slots"] > 0:
        activity.log(uid, "slot", f"+{t['slots']} (referal mukofoti)", str(rid))
    notifier.enqueue(uid, f"🎁 Tabriklaymiz! Referal mukofoti berildi: <b>{t['title']}</b>.", "referral_reward")
    return True, "Mukofot berildi.", rid


def events_of(rid: int):
    return db.conn.execute("SELECT * FROM referral_events WHERE referral_id=? ORDER BY id", (rid,)).fetchall()


# ---------- majburiy kanallar o'zgarsa ----------

def on_required_changed() -> int:
    """Majburiy obuna kanallari o'zgardi: avvalgi yozuvlar O'CHIRILMAYDI. Ular qayta tekshiruvga belgilanadi,
    tekshiruv fonda asta-sekin o'tadi (referal faqat haqiqiy tekshiruv natijasida bekor/tiklanadi)."""
    n = db.conn.execute(
        "UPDATE referrals SET recheck_due=1 WHERE status IN ('valid','pending') "
        "OR (status='cancelled' AND cancel_kind='left')").rowcount
    db.conn.commit()
    return n


def due_for_recheck(limit: int = 40, stale_hours: int = 6):
    return db.conn.execute(
        "SELECT * FROM referrals WHERE reg_status='registered' AND (status IN ('valid','pending') "
        "OR (status='cancelled' AND cancel_kind='left')) AND (recheck_due=1 OR last_checked IS NULL "
        "OR last_checked < datetime('now', ?)) ORDER BY recheck_due DESC, COALESCE(last_checked,'') LIMIT ?",
        (f"-{int(stale_hours)} hours", limit)).fetchall()


def mark_checked(rid: int) -> None:
    db.conn.execute("UPDATE referrals SET last_checked=CURRENT_TIMESTAMP, recheck_due=0 WHERE id=?", (rid,))
    db.conn.commit()


def slot_balance(uid: int) -> int:
    return db.conn.execute("SELECT COALESCE(SUM(amount),0) FROM host_slots WHERE user_id=? AND status='active'",
                           (uid,)).fetchone()[0]
