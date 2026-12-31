"""Giveaway (konkurs) mantiqi: limitlar, qatnashish, g'olib tanlash, tarix. Telegram qatlami: giveaway_ui.py.

Muhim kafolatlar:
- Har bir user_id bitta konkursda faqat bir marta (UNIQUE + INSERT OR IGNORE).
- Haftalik limit (Asia/Tashkent, dushanba 00:00 dan) tranzaksiya ichida tekshiriladi: bir vaqtdagi so'rovlar uni aylanib o'ta olmaydi.
- Yakunlash faqat bir marta: status active -> finishing o'tishi atomik (UPDATE ... WHERE status='active').
- G'oliblar kriptografik tasodifiy (SystemRandom) tanlanadi; hamma tanlov giveaway_events va giveaway_winners da qoladi.
- Natijani qayta o'zgartirish faqat admin tomonidan (replace_winner) va audit logga yoziladi.
"""
import random
from datetime import datetime, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

import activity
import botcfg
import db
import migrations
import notifier
import perms
import v13_schema

TZ = ZoneInfo("Asia/Tashkent")
DEFAULT_WEEKLY = 7
DEFAULT_MAX_ACTIVE = 10
_rng = random.SystemRandom()

COMPLAINT_ALERT = 3
LIVE = ("active", "finishing")


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def parse_utc(s: str) -> datetime:
    return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def fmt_local(utc_str: str) -> str:
    return parse_utc(utc_str).astimezone(TZ).strftime("%d.%m.%Y %H:%M")


def event(gid: int, event_: str, detail: str = "", actor: int | None = None) -> None:
    db.conn.execute("INSERT INTO giveaway_events(giveaway_id, actor_id, event, detail) VALUES(?, ?, ?, ?)",
                    (gid, actor, event_, detail[:300]))


# ---------- haftalik limit ----------

def week_start(now: datetime | None = None) -> datetime:
    """Joriy haftaning boshlanishi: dushanba 00:00 (Asia/Tashkent)."""
    local = (now or datetime.now(timezone.utc)).astimezone(TZ)
    start = (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return start


def next_week_start(now: datetime | None = None) -> datetime:
    return week_start(now) + timedelta(days=7)


def weekly_limit(uid: int) -> int:
    own = botcfg.get(f"cfg:gwlim:{uid}")
    if own is not None and own.lstrip("-").isdigit():
        return int(own)
    return botcfg.cfg_int("gw_weekly_limit", DEFAULT_WEEKLY)


def set_user_limit(uid: int, limit: int | None, admin_id: int) -> None:
    botcfg.set_raw(f"cfg:gwlim:{uid}", None if limit is None else str(limit), admin_id)
    perms.audit(admin_id, "gw_user_limit", "user", uid, str(limit))


def weekly_used(uid: int, now: datetime | None = None) -> int:
    return db.conn.execute(
        "SELECT COUNT(*) FROM giveaways WHERE owner_id=? AND created>=? AND status!='failed'",
        (uid, _utc(week_start(now)))).fetchone()[0]


def limit_text(uid: int, now: datetime | None = None) -> str:
    return f"{weekly_used(uid, now)}/{weekly_limit(uid)}"


def limit_block_text(now: datetime | None = None) -> str:
    nxt = next_week_start(now).astimezone(TZ).strftime("%d.%m.%Y %H:%M")
    return f"Haftalik bepul limitga yetdingiz. Limit {nxt} (Toshkent vaqti) da qayta tiklanadi."


def active_count(uid: int) -> int:
    return db.conn.execute("SELECT COUNT(*) FROM giveaways WHERE owner_id=? AND status IN ('active','finishing')",
                           (uid,)).fetchone()[0]


# ---------- yaratish ----------

def validate_new(d: dict, now: datetime | None = None) -> str | None:
    if not (d.get("title") or "").strip() or len(d["title"]) > 100:
        return "Konkurs nomi 1-100 belgi bo'lsin."
    if len(d.get("prize") or "") > 200:
        return "Sovrin matni 200 belgidan oshmasin."
    if not 1 <= int(d.get("winners_count", 0)) <= 100:
        return "G'oliblar soni 1-100 oralig'ida bo'lsin."
    ends = d.get("ends_at")
    if not ends:
        return "Tugash vaqti ko'rsatilmagan."
    now = now or datetime.now(timezone.utc)
    end = parse_utc(ends)
    if end <= now + timedelta(minutes=5):
        return "Tugash vaqti kamida 5 daqiqadan keyin bo'lsin."
    if end > now + timedelta(days=60):
        return "Konkurs 60 kundan uzoq bo'lmasin."
    if not 1 <= len(d.get("button_text", "🎁 Qatnashish")) <= 40:
        return "Tugma matni 1-40 belgi bo'lsin."
    return None


def create(owner_id: int, d: dict, now: datetime | None = None, admin_bypass: bool = False) -> tuple[bool, str, int | None]:
    """Konkursni yaratadi (status='pending': kanalga joylangach 'active' bo'ladi).

    Limit tekshiruvi va yozish BITTA tranzaksiyada. admin_bypass: adminlar uchun limit qo'llanmaydi.
    """
    err = validate_new(d, now)
    if err:
        return False, err, None
    v13_schema.ensure()
    with migrations.tx(db.conn):
        if not admin_bypass:
            if weekly_used(owner_id, now) >= weekly_limit(owner_id):
                return False, limit_block_text(now), None
            if active_count(owner_id) >= botcfg.cfg_int("gw_max_active", DEFAULT_MAX_ACTIVE):
                return False, "Faol konkurslar soni limitga yetdi. Avval biri tugashini kuting.", None
        cur = db.conn.execute(
            "INSERT INTO giveaways(owner_id, title, description, prize, media_type, media_file_id, publish_chat_id, "
            "publish_chat_title, post_text, button_text, winners_count, ends_at, status, created) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
            (owner_id, d["title"].strip(), d.get("description", ""), d["prize"].strip(), d.get("media_type", ""),
             d.get("media_file_id", ""), d.get("publish_chat_id"), d.get("publish_chat_title", ""),
             d.get("post_text", ""), d.get("button_text", "🎁 Qatnashish"), int(d["winners_count"]), d["ends_at"],
             _utc(now or datetime.now(timezone.utc))))
        gid = cur.lastrowid
        need = max(0, min(int(d.get("min_referrals", 0)), 100))
        if need:
            db.conn.execute("INSERT INTO v13_giveaway_rules(giveaway_id,min_referrals) VALUES(?,?)", (gid, need))
        for ch in d.get("channels", []):
            db.conn.execute("INSERT OR IGNORE INTO giveaway_channels(giveaway_id, chat_id, title, url) VALUES(?, ?, ?, ?)",
                            (gid, ch["chat_id"], ch["title"], ch["url"]))
        event(gid, "created", f"owner={owner_id}", owner_id)
    return True, "ok", gid


def mark_published(gid: int, chat_id: int, message_id: int) -> None:
    db.conn.execute("UPDATE giveaways SET status='active', post_chat_id=?, post_message_id=? WHERE id=? "
                    "AND status='pending'", (chat_id, message_id, gid))
    row = get(gid)
    event(gid, "published", f"chat={chat_id} msg={message_id}", row["owner_id"] if row else None)
    db.conn.commit()
    if row:
        activity.log(row["owner_id"], "giveaway_create", row["title"], str(gid))


def mark_failed(gid: int, reason: str) -> None:
    """Joylab bo'lmadi: haftalik limitga hisoblanmaydi."""
    db.conn.execute("UPDATE giveaways SET status='failed', stop_reason=? WHERE id=? AND status='pending'",
                    (reason[:200], gid))
    event(gid, "publish_failed", reason)
    db.conn.commit()


def get(gid: int):
    return db.conn.execute("SELECT * FROM giveaways WHERE id=?", (gid,)).fetchone()


def channels(gid: int):
    return db.conn.execute("SELECT * FROM giveaway_channels WHERE giveaway_id=? ORDER BY id", (gid,)).fetchall()


def participants_count(gid: int) -> int:
    return db.conn.execute("SELECT COUNT(*) FROM giveaway_participants WHERE giveaway_id=?", (gid,)).fetchone()[0]


def can_manage(uid: int, g) -> bool:
    """Faqat o'z konkursi; adminlar (giveaway huquqi bilan) har qanday konkursni boshqaradi."""
    return bool(g) and (g["owner_id"] == uid or perms.has_perm(uid, "giveaway"))


# ---------- qatnashish ----------

def is_open(g, now: datetime | None = None) -> bool:
    return bool(g) and g["status"] == "active" and parse_utc(g["ends_at"]) > (now or datetime.now(timezone.utc))


def min_referrals(gid: int) -> int:
    v13_schema.ensure()
    row = db.conn.execute("SELECT min_referrals FROM v13_giveaway_rules WHERE giveaway_id=?", (gid,)).fetchone()
    return row["min_referrals"] if row else 0


def referrals_since(gid: int, uid: int) -> int:
    """Konkurs yaratilgandan keyin taklif qilingan va hozir haqiqiy referallar."""
    return db.conn.execute("SELECT COUNT(*) FROM referrals r JOIN giveaways g ON g.id=? WHERE r.referrer_id=? "
                           "AND r.status='valid' AND r.invited_at>=g.created", (gid, uid)).fetchone()[0]


def eligible(gid: int, uid: int) -> bool:
    """Kanaldan tashqari shartlar: bloklanmagan va referal sharti bajarilgan."""
    u = db.conn.execute("SELECT banned FROM users WHERE id=?", (uid,)).fetchone()
    if u and u["banned"]:
        return False
    need = min_referrals(gid)
    return not need or referrals_since(gid, uid) >= need


def join(gid: int, uid: int, username: str | None, now: datetime | None = None) -> str:
    """'joined' | 'already' | 'closed' | 'own' | 'banned' | 'referrals'. Kanal obunasi oldindan tekshiriladi."""
    v13_schema.ensure()
    with migrations.tx(db.conn):
        g = get(gid)
        if not is_open(g, now):
            return "closed"
        if g["owner_id"] == uid:
            return "own"
        u = db.conn.execute("SELECT banned FROM users WHERE id=?", (uid,)).fetchone()
        if u and u["banned"]:
            return "banned"
        if not has_joined(gid, uid) and not eligible(gid, uid):
            return "referrals"
        cur = db.conn.execute(
            "INSERT OR IGNORE INTO giveaway_participants(giveaway_id, user_id, username) VALUES(?, ?, ?)",
            (gid, uid, username))
        if not cur.rowcount:
            return "already"
        event(gid, "joined", f"user={uid}", uid)
    activity.log(uid, "giveaway_join", g["title"], str(gid))
    return "joined"


def has_joined(gid: int, uid: int) -> bool:
    return db.conn.execute("SELECT 1 FROM giveaway_participants WHERE giveaway_id=? AND user_id=?",
                           (gid, uid)).fetchone() is not None


def participants_page(gid: int, before_id: int = 0, size: int = 15):
    sql = ("SELECT p.id, p.user_id, p.username, u.name FROM giveaway_participants p "
           "LEFT JOIN users u ON u.id=p.user_id WHERE p.giveaway_id=?" + (" AND p.id<?" if before_id else "")
           + " ORDER BY p.id DESC LIMIT ?")
    args = [gid] + ([before_id] if before_id else []) + [size + 1]
    rows = db.conn.execute(sql, args).fetchall()
    return rows[:size], len(rows) > size


# ---------- yakunlash va g'olib tanlash ----------

def due(now: datetime | None = None, limit: int = 20):
    return db.conn.execute("SELECT * FROM giveaways WHERE status='active' AND ends_at<=? ORDER BY ends_at LIMIT ?",
                           (_utc(now or datetime.now(timezone.utc)), limit)).fetchall()


def begin_finish(gid: int, actor: int | None) -> bool:
    """Yakunlashni BOSHLASH: faqat bitta chaqiruv True oladi (qayta-qayta yakunlanmaydi)."""
    n = db.conn.execute("UPDATE giveaways SET status='finishing', finished_by=? WHERE id=? AND status='active'",
                        (actor, gid)).rowcount
    if n:
        event(gid, "finishing", "", actor)
    db.conn.commit()
    return bool(n)


def draw_order(gid: int, exclude: set[int] | None = None) -> list[int]:
    """Qatnashuvchilarning tasodifiy tartibi (har safar yangi aralashtirish; natija saqlanadi)."""
    ids = [r[0] for r in db.conn.execute(
        "SELECT user_id FROM giveaway_participants WHERE giveaway_id=?", (gid,))]
    ids = [i for i in ids if not exclude or i not in exclude]
    _rng.shuffle(ids)
    return ids


def winners_of(gid: int, active_only: bool = True):
    sql = ("SELECT w.*, u.username, u.name FROM giveaway_winners w LEFT JOIN users u ON u.id=w.user_id "
           "WHERE w.giveaway_id=?" + (" AND w.status='active'" if active_only else "") + " ORDER BY w.draw_no, w.place")
    return db.conn.execute(sql, (gid,)).fetchall()


def save_winners(gid: int, winner_ids: list[int], actor: int | None) -> bool:
    """G'oliblarni saqlab konkursni 'finished' qiladi (faqat 'finishing' holatidan)."""
    with migrations.tx(db.conn):
        g = get(gid)
        if not g or g["status"] != "finishing":
            return False
        joined = {r[0] for r in db.conn.execute(
            "SELECT user_id FROM giveaway_participants WHERE giveaway_id=?", (gid,))}
        winner_ids = [u for u in dict.fromkeys(winner_ids) if u in joined]
        for place, uid in enumerate(winner_ids, 1):
            db.conn.execute("INSERT OR IGNORE INTO giveaway_winners(giveaway_id, user_id, place, draw_no) VALUES(?, ?, ?, 1)",
                            (gid, uid, place))
        db.conn.execute("UPDATE giveaways SET status='finished', finished_at=CURRENT_TIMESTAMP WHERE id=?", (gid,))
        event(gid, "finished", f"winners={winner_ids}", actor)
    for uid in winner_ids:
        activity.log(uid, "giveaway_win", g["title"], str(gid))
    return True


def replace_winner(gid: int, old_uid: int, new_uid: int, admin_id: int, reason: str,
                   by_owner: bool = False) -> tuple[bool, str]:
    """G'olibni almashtirish (sabab bilan). Admin (giveaway huquqi) yoki by_owner=True bo'lsa konkurs egasi.
    Eski g'olib yozuvi o'chirilmaydi, 'replaced' bo'ladi."""
    if by_owner:
        if not can_manage(admin_id, get(gid)):
            return False, "Ruxsat yo'q."
    elif not perms.has_perm(admin_id, "giveaway"):
        return False, "Ruxsat yo'q."
    with migrations.tx(db.conn):
        if not has_joined(gid, new_uid):
            return False, "Yangi g'olib ishtirokchilar ro'yxatida yo'q."
        if db.conn.execute("SELECT 1 FROM giveaway_winners WHERE giveaway_id=? AND user_id=?", (gid, new_uid)).fetchone():
            return False, "Bu ishtirokchi allaqachon g'olib bo'lgan."
        w = db.conn.execute("SELECT * FROM giveaway_winners WHERE giveaway_id=? AND user_id=? AND status='active'",
                            (gid, old_uid)).fetchone()
        if not w:
            return False, "Bunday faol g'olib yo'q."
        draw_no = db.conn.execute("SELECT COALESCE(MAX(draw_no),1)+1 FROM giveaway_winners WHERE giveaway_id=?",
                                  (gid,)).fetchone()[0]
        db.conn.execute("UPDATE giveaway_winners SET status='replaced' WHERE id=?", (w["id"],))
        db.conn.execute("INSERT INTO giveaway_winners(giveaway_id, user_id, place, draw_no) VALUES(?, ?, ?, ?)",
                        (gid, new_uid, w["place"], draw_no))
        event(gid, "winner_replaced", f"{old_uid}->{new_uid}: {reason}", admin_id)
    perms.audit(admin_id, "gw_reroll", "giveaway", gid, f"{old_uid}->{new_uid}: {reason}")
    activity.log(new_uid, "giveaway_win", f"#{gid} (almashtirish)", str(gid))
    return True, "G'olib almashtirildi."


def cancel(gid: int, actor: int, reason: str = "") -> tuple[bool, str]:
    g = get(gid)
    if not can_manage(actor, g):
        return False, "Bu konkursni boshqarishga ruxsatingiz yo'q."
    n = db.conn.execute("UPDATE giveaways SET status='cancelled', stop_reason=?, finished_at=CURRENT_TIMESTAMP "
                        "WHERE id=? AND status IN ('active','suspended','pending')", (reason[:200], gid)).rowcount
    if not n:
        return False, "Konkursni bekor qilib bo'lmaydi (allaqachon yakunlangan)."
    event(gid, "cancelled", reason, actor)
    db.conn.commit()
    if actor != g["owner_id"]:
        perms.audit(actor, "gw_cancel", "giveaway", gid, reason)
    return True, "Konkurs bekor qilindi."


def suspend(gid: int, admin_id: int, reason: str = "") -> tuple[bool, str]:
    if not perms.has_perm(admin_id, "giveaway"):
        return False, "Ruxsat yo'q."
    n = db.conn.execute("UPDATE giveaways SET status='suspended', stop_reason=? WHERE id=? AND status='active'",
                        (reason[:200], gid)).rowcount
    if not n:
        return False, "Faqat faol konkursni to'xtatish mumkin."
    event(gid, "suspended", reason, admin_id)
    db.conn.commit()
    perms.audit(admin_id, "gw_suspend", "giveaway", gid, reason)
    g = get(gid)
    notifier.enqueue(g["owner_id"], f"⛔ Konkursingiz «{escape(g['title'])}» admin tomonidan to'xtatildi. Sabab: "
                     f"{escape(reason) or 'ko‘rsatilmagan'}.", "giveaway_suspended")
    return True, "Konkurs to'xtatildi."


def resume(gid: int, admin_id: int) -> tuple[bool, str]:
    if not perms.has_perm(admin_id, "giveaway"):
        return False, "Ruxsat yo'q."
    n = db.conn.execute("UPDATE giveaways SET status='active', stop_reason='' WHERE id=? AND status='suspended'",
                        (gid,)).rowcount
    if not n:
        return False, "Konkurs to'xtatilgan holatda emas."
    event(gid, "resumed", "", admin_id)
    db.conn.commit()
    perms.audit(admin_id, "gw_resume", "giveaway", gid)
    return True, "Konkurs davom ettirildi."


EDITABLE = {"title", "description", "prize", "post_text", "button_text", "winners_count", "ends_at"}


def edit(gid: int, actor: int, field: str, value, now: datetime | None = None) -> tuple[bool, str]:
    g = get(gid)
    if not can_manage(actor, g):
        return False, "Bu konkursni boshqarishga ruxsatingiz yo'q."
    if field not in EDITABLE:
        return False, "Bu maydonni o'zgartirib bo'lmaydi."
    if g["status"] not in ("active", "suspended"):
        return False, "Faqat faol konkursni tahrirlash mumkin."
    d = dict(g)
    d[field] = value
    if field == "ends_at":
        end = parse_utc(value)
        if end <= (now or datetime.now(timezone.utc)) + timedelta(minutes=1):
            return False, "Tugash vaqti kelajakda bo'lsin."
    else:
        d["ends_at"] = g["ends_at"] if field != "ends_at" else value
        err = None
        if field == "winners_count" and not 1 <= int(value) <= 100:
            err = "G'oliblar soni 1-100 oralig'ida bo'lsin."
        if field in ("title", "prize") and not str(value).strip():
            err = "Bo'sh bo'lmasin."
        if err:
            return False, err
    db.conn.execute(f"UPDATE giveaways SET {field}=? WHERE id=?", (value, gid))
    event(gid, "edited", f"{field}", actor)
    db.conn.commit()
    if actor != g["owner_id"]:
        perms.audit(actor, "gw_edit", "giveaway", gid, field)
    return True, "Saqlandi."


# ---------- shikoyat ----------

def complain(gid: int, uid: int, reason: str = "") -> tuple[str, int]:
    """('ok'|'dup'|'missing', jami shikoyatlar soni)."""
    if not get(gid):
        return "missing", 0
    cur = db.conn.execute("INSERT OR IGNORE INTO giveaway_complaints(giveaway_id, user_id, reason) VALUES(?, ?, ?)",
                          (gid, uid, reason[:300]))
    if cur.rowcount:
        event(gid, "complaint", reason, uid)
    db.conn.commit()
    n = db.conn.execute("SELECT COUNT(*) FROM giveaway_complaints WHERE giveaway_id=?", (gid,)).fetchone()[0]
    return ("ok" if cur.rowcount else "dup"), n


# ---------- g'olib tasdig'i va tarix ----------

def reply_winner(gid: int, uid: int, accept: bool) -> tuple[bool, str]:
    """Faol g'olib sovrinni bir marta tasdiqlaydi yoki rad etadi."""
    v13_schema.ensure()
    with migrations.tx(db.conn):
        if not any(w["user_id"] == uid for w in winners_of(gid)):
            return False, "Siz bu konkursning faol g'olibi emassiz."
        answer = "confirmed" if accept else "declined"
        n = db.conn.execute("INSERT OR IGNORE INTO v13_winner_replies(giveaway_id,user_id,answer) VALUES(?,?,?)",
                            (gid, uid, answer)).rowcount
        if not n:
            return False, "Javobingiz allaqachon qabul qilingan."
        event(gid, "winner_" + answer, str(uid), uid)
    return True, "Tasdiqlandi." if accept else "Rad etildi. Tashkilotchi qayta tanlashi mumkin."


def winner_replies(gid: int) -> dict:
    v13_schema.ensure()
    return {r["user_id"]: r["answer"] for r in db.conn.execute(
        "SELECT user_id,answer FROM v13_winner_replies WHERE giveaway_id=?", (gid,))}


def history(gid: int, limit: int = 25):
    """Muhim amallar tarixi (har bir qatnashishsiz)."""
    return db.conn.execute("SELECT * FROM giveaway_events WHERE giveaway_id=? AND event!='joined' "
                           "ORDER BY id DESC LIMIT ?", (gid, limit)).fetchall()


# ---------- ro'yxatlar ----------

def list_by_owner(uid: int, before_id: int = 0, size: int = 6):
    sql = "SELECT * FROM giveaways WHERE owner_id=? AND status!='failed'" + (" AND id<?" if before_id else "") + \
          " ORDER BY id DESC LIMIT ?"
    args = [uid] + ([before_id] if before_id else []) + [size + 1]
    rows = db.conn.execute(sql, args).fetchall()
    return rows[:size], len(rows) > size


def list_active(before_id: int = 0, size: int = 6):
    sql = "SELECT * FROM giveaways WHERE status='active'" + (" AND id<?" if before_id else "") + " ORDER BY id DESC LIMIT ?"
    args = ([before_id] if before_id else []) + [size + 1]
    rows = db.conn.execute(sql, args).fetchall()
    return rows[:size], len(rows) > size


def list_joined(uid: int, before_id: int = 0, size: int = 6):
    sql = ("SELECT g.*, p.id AS pid FROM giveaway_participants p JOIN giveaways g ON g.id=p.giveaway_id "
           "WHERE p.user_id=?" + (" AND p.id<?" if before_id else "") + " ORDER BY p.id DESC LIMIT ?")
    args = [uid] + ([before_id] if before_id else []) + [size + 1]
    rows = db.conn.execute(sql, args).fetchall()
    return rows[:size], len(rows) > size


def user_stats(uid: int) -> dict:
    q = lambda sql, *a: db.conn.execute(sql, a).fetchone()[0]
    return {
        "created": q("SELECT COUNT(*) FROM giveaways WHERE owner_id=? AND status!='failed'", uid),
        "joined": q("SELECT COUNT(*) FROM giveaway_participants WHERE user_id=?", uid),
        "won": q("SELECT COUNT(*) FROM giveaway_winners WHERE user_id=? AND status='active'", uid),
    }


STATUS_UZ = {"pending": "⏳ joylanmoqda", "active": "🟢 faol", "finishing": "⏳ yakunlanmoqda", "finished": "🏁 yakunlangan",
             "cancelled": "❌ bekor qilingan", "suspended": "⛔ to'xtatilgan", "failed": "⚠️ joylanmadi"}


# ---------- post matni ----------

def who(uid: int) -> str:
    u = db.get_user(uid)
    if not u:
        return str(uid)
    return ("@" + u["username"]) if u["username"] else (u["name"] or str(uid))


def render_post(g, chans, joined: int | None = None, finished: bool = False) -> str:
    """Kanal/guruh posti: faqat kerakli ma'lumot (nom, sovrin, tugash vaqti, shart va qatnashchilar soni).
    G'oliblar soni, tashkilotchi va javobgarlik izohi postda yo'q: ular boshqaruv va arxivda."""
    if g["post_text"]:
        head = g["post_text"]
    else:
        head = f"<b>🎁 {escape(g['title'])}</b>"
        if g["description"]:
            head += f"\n\n{escape(g['description'])}"
    lines = ["", f"⏰ <b>Tugaydi:</b> {fmt_local(g['ends_at'])}"]
    if (g["prize"] or "").strip():
        lines.insert(1, f"🏆 <b>Sovrin:</b> {escape(g['prize'])}")
    if chans:
        lines.append("📢 <b>Shart:</b> " + ", ".join(f"<a href=\"{escape(c['url'])}\">{escape(c['title'])}</a>" for c in chans)
                     + " kanaliga obuna")
    if joined is not None:
        lines.append(f"🎟 <b>Qatnashmoqda:</b> {joined}")
    if finished:
        lines.append("🏁 <b>Konkurs yakunlandi.</b>")
    return head + "\n" + "\n".join(lines)


def parse_payload(payload: str) -> int | None:
    """/start havolasidagi konkurs id si: `ga_<id>` (yangi) yoki `gw_<id>` (eski postlar)."""
    p = (payload or "").strip()
    for pre in ("ga_", "gw_"):
        if p.startswith(pre) and p[len(pre):].isdigit():
            return int(p[len(pre):])
    return None


def deep_link(bot_username: str, gid: int) -> str:
    return f"https://t.me/{bot_username}?start=ga_{gid}"


# ---------- host uchun: arxiv, qayta tanlash, topshirish, shikoyatlar ----------

ARCHIVE_STATUSES = ("finished", "cancelled")
ACTIVE_STATUSES = ("active", "suspended", "finishing", "pending")


def list_owner_status(uid: int, statuses: tuple, before_id: int = 0, size: int = 6):
    q = ",".join("?" * len(statuses))
    sql = (f"SELECT * FROM giveaways WHERE owner_id=? AND status IN ({q})" + (" AND id<?" if before_id else "")
           + " ORDER BY id DESC LIMIT ?")
    args = [uid, *statuses] + ([before_id] if before_id else []) + [size + 1]
    rows = db.conn.execute(sql, args).fetchall()
    return rows[:size], len(rows) > size


def delivered_ids(gid: int) -> set[int]:
    return {int(r[0]) for r in db.conn.execute(
        "SELECT detail FROM giveaway_events WHERE giveaway_id=? AND event='delivered'", (gid,)) if str(r[0]).isdigit()}


def mark_delivered(gid: int, uid: int, actor: int) -> tuple[bool, str]:
    g = get(gid)
    if not can_manage(actor, g):
        return False, "Ruxsat yo'q."
    if not any(w["user_id"] == uid for w in winners_of(gid)):
        return False, "Bu faol g'olib emas."
    if uid in delivered_ids(gid):
        return False, "Allaqachon topshirilgan deb belgilangan."
    event(gid, "delivered", str(uid), actor)
    db.conn.commit()
    return True, "Topshirildi deb belgilandi."


def complaints_of(gid: int):
    return db.conn.execute("SELECT * FROM giveaway_complaints WHERE giveaway_id=? ORDER BY id DESC LIMIT 20", (gid,)).fetchall()


def reroll_candidates(gid: int) -> list[int]:
    """Qayta tanlash uchun nomzodlar: hech qachon g'olib bo'lmagan qatnashuvchilar (tasodifiy tartibda)."""
    used = {r[0] for r in db.conn.execute("SELECT user_id FROM giveaway_winners WHERE giveaway_id=?", (gid,))}
    return draw_order(gid, exclude=used)


def result_text(g, winners) -> str:
    if not winners:
        return f"🏁 <b>{escape(g['title'])}</b> yakunlandi.\nQatnashuvchi yetarli bo'lmadi, g'olib aniqlanmadi."
    names = "\n".join(
        f"{i}. " + (f"@{w['username']}" if w["username"] else escape(w["name"] or str(w["user_id"])))
        for i, w in enumerate(winners, 1))
    return (f"🏁 <b>{escape(g['title'])}</b> yakunlandi!\n\n🏆 Sovrin: <b>{escape(g['prize'])}</b>\n\n"
            f"<b>G'oliblar:</b>\n{names}\n\nTabriklaymiz! 🎉 Sovrinni tashkilotchi "
            f"({escape(who(g['owner_id']))}) bilan bog'lanib oling.")
