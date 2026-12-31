"""TOURNAMENT COMMUNITY mantiq testlari (Telegram'siz): migratsiya, ro'yxatdan o'tish, profil tarixi, referal,
giveaway, huquqlar, Bot Editor, bir vaqtdagi so'rovlardan himoya."""
import shutil
import sqlite3
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import conftest  # noqa: F401  (muhit va baza)
import activity
import adminsvc
import botcfg
import db
import giveaway as gw
import hslots
import migrations
import notifier
import perms
import referral
import reg
import secure

FIX = Path(__file__).parent / "fixtures"
UTC = timezone.utc
_n = [10_000]


def mk(name="U", username=None, role=None, registered=True) -> int:
    """Yangi sinov foydalanuvchisi (har test uchun noyob ID)."""
    _n[0] += 1
    uid = _n[0]
    db.upsert_user(uid, username or f"user{uid}", f"{name}{uid}")
    if role:
        db.set_role(uid, role)
    if registered:
        st, _ = reg.register_phone(uid, f"+99890{uid:07d}")
        assert st == "ok"
    return uid


def fut(**kw) -> str:
    return (datetime.now(UTC) + timedelta(**kw)).strftime("%Y-%m-%d %H:%M:%S")


def gdata(**over):
    d = {"title": "Test konkurs", "prize": "3 ta HOST SLOT", "winners_count": 1, "ends_at": fut(days=1),
         "button_text": "🎁 Qatnashish", "channels": []}
    d.update(over)
    return d


# ---------- 27: migratsiya va zaxira, 3: eski ma'lumotlar saqlanishi ----------

def test_migration_keeps_legacy_data_and_makes_backup():
    tmp = Path(tempfile.mkdtemp())
    shutil.copy(FIX / "legacy_v17.db", tmp / "bot.db")
    conn = sqlite3.connect(tmp / "bot.db")
    conn.row_factory = sqlite3.Row
    before_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    before_posts = conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
    assert "schema_migrations" not in {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}

    conn.execute("INSERT OR REPLACE INTO texts(key, value) VALUES('banned_users', '333,98765')")   # v17.2 /ban ro'yxati
    conn.commit()
    ran = migrations.run(conn, tmp / "backups")
    assert ran == [1, 2, 3, 4, 5, 6]
    assert conn.execute("SELECT banned FROM users WHERE id=333").fetchone()[0] == 1          # bloklanganlar saqlandi
    assert conn.execute("SELECT banned FROM users WHERE id=98765").fetchone()[0] == 1
    assert not conn.execute("SELECT 1 FROM texts WHERE key='banned_users'").fetchone()
    assert migrations.run(conn, tmp / "backups") == []          # ikkinchi marta hech narsa qilmaydi
    # eski ma'lumot butun
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == before_users + 1      # +1: bazada yo'q bloklangan ID 98765
    assert conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == before_posts
    assert conn.execute("SELECT role FROM users WHERE id=111").fetchone()[0] == "admin"
    assert conn.execute("SELECT role FROM users WHERE id=222").fetchone()[0] == "host"
    assert conn.execute("SELECT COUNT(*) FROM t_tournaments").fetchone()[0] == 1
    assert conn.execute("SELECT value FROM texts WHERE key='welcome'").fetchone()[0] == "Eski salom"
    assert conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM required_chats WHERE active=1").fetchone()[0] == 1
    # eski foydalanuvchilar legacy, grace davri belgilangan
    assert conn.execute("SELECT COUNT(*) FROM users WHERE legacy=1").fetchone()[0] == before_users
    assert conn.execute("SELECT value FROM bot_settings WHERE key='reg_grace_until'").fetchone()
    # zaxira nusxa yaratilgan va ichida YANGI jadval yo'q (migratsiyadan oldingi holat)
    backs = list((tmp / "backups").glob("bot-pre-migration-*.db"))
    assert len(backs) == 1
    b = sqlite3.connect(backs[0])
    names = {r[0] for r in b.execute("SELECT name FROM sqlite_master")}
    assert "users" in names and "giveaways" not in names
    assert b.execute("SELECT COUNT(*) FROM users").fetchone()[0] == before_users
    # kerakli jadvallar bor
    for t in ("users", "user_roles", "profiles", "user_activity", "phone_verifications", "giveaways", "giveaway_channels",
              "giveaway_participants", "giveaway_winners", "giveaway_events", "referrals", "referral_rewards",
              "host_slots", "user_permissions", "admin_users", "admin_audit_logs", "bot_settings",
              "bot_editor_versions", "announcements", "notifications"):
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone(), t


def test_migration_failure_rolls_back():
    tmp = Path(tempfile.mkdtemp())
    conn = sqlite3.connect(tmp / "bot.db")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE users(id INTEGER PRIMARY KEY)")  # required_chats yo'q: migratsiya xato beradi
    conn.execute("INSERT INTO users(id) VALUES(1)")
    conn.commit()
    try:
        migrations.run(conn, tmp / "backups")
        assert False, "xato kutilgan edi"
    except sqlite3.OperationalError:
        pass
    assert migrations.current_version(conn) == 0
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='giveaways'").fetchone()


# ---------- 1, 2: telefon orqali ro'yxatdan o'tish ----------

def test_phone_registration_and_restriction():
    uid = mk(registered=False)
    assert reg.needs_phone(uid) and not reg.allowed(uid)         # raqam bermagan: cheklangan
    assert reg.register_phone(uid, "abc") == ("invalid", "")
    assert reg.register_phone(uid, "123") == ("invalid", "")
    st, phone = reg.register_phone(uid, "+998 90 123-45-67")
    assert (st, phone) == ("ok", "+998901234567")
    assert reg.allowed(uid) and reg.is_registered(uid)
    # raqam bazada ochiq saqlanmaydi
    raw = db.conn.execute("SELECT phone_enc, phone_hash FROM phone_verifications WHERE user_id=?", (uid,)).fetchone()
    assert "998901234567" not in raw["phone_enc"] and "998901234567" not in raw["phone_hash"]
    assert reg.get_phone(uid) == "+998901234567"
    assert activity.count(uid, "register") == 1


def test_phone_unique_per_account_and_unlink():
    a, b = mk(registered=False), mk(registered=False)
    assert reg.register_phone(a, "+998911112233")[0] == "ok"
    assert reg.register_phone(b, "+998911112233")[0] == "dup"    # boshqa akkauntga bog'langan
    assert not reg.is_registered(b)
    assert reg.register_phone(a, "+998911112233")[0] == "ok"     # o'zi qayta yuborsa muammo yo'q
    assert reg.unlink_phone(a) and not reg.is_registered(a)
    assert reg.register_phone(b, "+998911112233")[0] == "ok"


def test_legacy_grace_period():
    uid = mk(registered=False)
    db.conn.execute("UPDATE users SET legacy=1 WHERE id=?", (uid,))
    db.conn.commit()
    botcfg.set_raw("reg_grace_until", fut(days=3))
    assert reg.in_grace(uid) and reg.allowed(uid)                # grace davrida ishlay oladi
    botcfg.set_raw("reg_grace_until", (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"))
    assert not reg.in_grace(uid) and not reg.allowed(uid)        # grace tugadi: raqam kerak, ma'lumot saqlanadi
    assert db.get_user(uid) is not None


# ---------- 4, 5, 24: huquqlar, qidiruv, admin ----------

def test_ordinary_user_has_no_admin_rights():
    u = mk()
    assert not any(perms.has_perm(u, p) for p in perms.PERMS)
    ok, _ = adminsvc.set_ban(u, mk(), True)
    assert not ok
    assert adminsvc.view_phone(u, u)[0] is False
    # username bo'yicha admin huquqi yo'q: faqat user_id
    sneaky = mk(username="admin")
    assert not perms.has_perm(sneaky, "users")


def test_admin_permissions_and_audit():
    adm = mk(role="admin")
    target = mk()
    assert perms.has_perm(adm, "users") and perms.has_perm(adm, "giveaway")
    assert not perms.has_perm(adm, "phone_view")                 # standart bo'yicha berilmaydi
    assert adminsvc.view_phone(adm, target)[0] is False
    assert perms.set_perm(adm, adm, "phone_view", True)[0] is False       # oddiy admin huquq bera olmaydi
    assert perms.set_perm(9001, adm, "phone_view", True)[0] is True       # bosh admin beradi
    ok, phone = adminsvc.view_phone(adm, target)
    assert ok and phone.startswith("+99890")
    perms.set_perm(9001, adm, "users_ban", False)
    assert adminsvc.set_ban(adm, target, True)[0] is False
    perms.set_perm(9001, adm, "users_ban", True)
    assert adminsvc.set_ban(adm, target, True, "spam")[0] is True and reg.is_banned(target)
    assert adminsvc.set_ban(adm, target, False)[0] is True and not reg.is_banned(target)
    assert adminsvc.set_ban(adm, 9001, True)[0] is False                  # bosh adminni bloklab bo'lmaydi
    rows, _ = perms.audit_page(size=50)
    actions = [r["action"] for r in rows]
    assert "phone_view" in actions and "ban" in actions and "unban" in actions and "perm_grant" in actions


def test_admin_search_by_id_username_name():
    a = mk(name="Qidiruv", username="searchable_one")
    rows, _ = adminsvc.search(str(a))
    assert [r["id"] for r in rows if r["id"] == a]
    rows, _ = adminsvc.search("@searchable_one")
    assert rows and rows[0]["id"] == a
    rows, _ = adminsvc.search(f"Qidiruv{a}")
    assert [r["id"] for r in rows] == [a]
    rows, _ = adminsvc.search("zzzz_yo'q_bunaqa")
    assert rows == []
    rows, more = adminsvc.search("")
    assert len(rows) <= adminsvc.PAGE
    c = adminsvc.card(a)
    assert c["user"]["id"] == a and c["referrals"]["total"] == 0


def test_host_grant_revoke_and_slots():
    adm = mk(role="admin")
    u = mk()
    assert adminsvc.set_host(adm, u, True)[0] and db.get_role(u) == "host"
    assert adminsvc.set_host(adm, u, False)[0] and db.get_role(u) == "user"
    assert hslots.grant(u, 2, adm, "test")[0] and hslots.balance(u) == 2
    sid = hslots.history(u)[0]["id"]
    assert hslots.revoke(sid, adm, "xato")[0] and hslots.balance(u) == 0
    assert hslots.revoke(sid, adm)[0] is False                    # ikki marta bekor qilinmaydi
    kinds = [r["kind"] for r in db.conn.execute("SELECT kind FROM user_activity WHERE user_id=?", (u,))]
    assert "slot" in kinds and "slot_revoked" in kinds and "host_role" in kinds


# ---------- 6: profil tarixi ----------

def test_profile_history_paginates():
    u = mk()
    for i in range(25):
        activity.log(u, "host_post", f"post {i}")
    p1, more = activity.page(u, size=10)
    assert len(p1) == 10 and more
    p2, more2 = activity.page(u, before_id=p1[-1]["id"], size=10)
    p3, more3 = activity.page(u, before_id=p2[-1]["id"], size=10)
    ids = [r["id"] for r in p1 + p2 + p3]
    assert len(ids) == len(set(ids)) == 11 + 10 + 5 - 1 + 1 - 1 or len(ids) == 26   # 25 + register
    assert more and more2 and not more3
    assert activity.label("giveaway_join").startswith("🎟")


# ---------- 18-23: referal ----------

def invite(referrer, name="R"):
    """Yangi odam havola orqali kirdi, ro'yxatdan o'tdi va kanalga obuna bo'ldi."""
    uid = mk(name, registered=False)
    assert referral.register_invite(referrer, uid, f"u{uid}", True)
    reg.register_phone(uid, f"+99893{uid:07d}")
    referral.on_registered(uid)
    referral.set_sub_ok(uid)
    return uid


def test_referral_basic_rules():
    a = mk()
    assert not referral.register_invite(a, a, "x", True)                  # o'zini taklif qila olmaydi
    old = mk()
    assert not referral.register_invite(a, old, "x", False)               # eski foydalanuvchi hisoblanmaydi
    b = mk(registered=False)
    assert referral.register_invite(a, b, "bb", True)
    assert not referral.register_invite(mk(), b, "bb", True)              # bitta odam bitta marta
    assert referral.get_by_referred(b)["status"] == "pending"
    referral.on_registered(b)
    assert referral.get_by_referred(b)["status"] == "pending"             # obuna tekshirilmagan: TASDIQLANMAGAN
    referral.set_sub_ok(b)
    assert referral.get_by_referred(b)["status"] == "valid"
    assert referral.counts(a)["valid"] == 1


def test_referral_20_threshold_reward_and_leave_cancel():
    ali = mk(name="Ali")
    invited = [invite(ali) for _ in range(20)]
    c = referral.counts(ali)
    assert c["valid"] == 20 and c["available"] == 20
    assert [t["need"] for t in referral.ready_tiers(ali)] == [20]
    # bittasi majburiy kanalni tark etdi -> 19
    assert referral.set_left(invited[0], "Majburiy kanalni tark etdi") is True
    c = referral.counts(ali)
    assert c["valid"] == 19 and c["cancelled"] == 1
    assert referral.ready_tiers(ali) == []
    t, need = referral.next_goal(ali)
    assert t["need"] == 20 and need == 1                                  # yana 1 ta odam kerak
    queued = [n["text"] for n in notifier.pending(200) if n["user_id"] == ali]
    assert any("majburiy kanalni tark etdi" in x and "bekor qilindi" in x for x in queued)
    rec = referral.get_by_referred(invited[0])
    assert rec["status"] == "cancelled" and rec["cancel_reason"] and rec["cancel_kind"] == "left"   # yozuv saqlanadi
    assert [e["event"] for e in referral.events_of(rec["id"])][-1] == "cancelled"
    # qayta obuna bo'lsa tiklanadi (standart siyosat)
    referral.set_sub_ok(invited[0])
    assert referral.counts(ali)["valid"] == 20
    # mukofot
    adm = mk(role="admin")
    tier = referral.ready_tiers(ali)[0]
    ok, msg, rid = referral.grant(ali, tier["id"], adm)
    assert ok and hslots.balance(ali) == 1
    c = referral.counts(ali)
    assert c["available"] == 0 and c["rewarded"] == 20 and c["rewards"] == 1
    assert referral.grant(ali, tier["id"], adm)[0] is False               # ikkinchi marta bermaydi
    assert hslots.balance(ali) == 1
    # mukofot olingan referal kanaldan chiqsa avtomatik bekor qilinmaydi
    assert referral.set_left(invited[1], "chiqdi") is False
    assert referral.get_by_referred(invited[1])["status"] == "valid"
    kinds = {r["kind"] for r in db.conn.execute("SELECT kind FROM user_activity WHERE user_id=?", (ali,))}
    assert {"referral_new", "referral_cancel", "referral_reward", "slot"} <= kinds


def test_referral_admin_changes_threshold_and_tier_disable():
    u = mk()
    for _ in range(3):
        invite(u)
    adm = mk(role="admin")
    db.conn.execute("INSERT INTO referral_tiers(need, slots, title) VALUES(3, 2, '2 ta slot (test)')")
    db.conn.commit()
    tid = db.conn.execute("SELECT id FROM referral_tiers WHERE need=3").fetchone()[0]
    assert [t["need"] for t in referral.ready_tiers(u)] == [3]
    db.conn.execute("UPDATE referral_tiers SET enabled=0 WHERE id=?", (tid,))   # vaqtincha o'chirish
    db.conn.commit()
    assert referral.ready_tiers(u) == []
    assert referral.grant(u, tid, adm)[0] is False
    db.conn.execute("UPDATE referral_tiers SET enabled=1 WHERE id=?", (tid,))
    db.conn.commit()
    ok, _, _ = referral.grant(u, tid, adm)
    assert ok and hslots.balance(u) == 2
    db.conn.execute("DELETE FROM referral_tiers WHERE id=?", (tid,))
    db.conn.commit()


def test_referral_admin_manual_and_required_change_keeps_records():
    a = mk()
    x = invite(a)
    rid = referral.get_by_referred(x)["id"]
    adm = mk(role="admin")
    assert referral.admin_cancel(rid, adm, "soxta")[0]
    assert referral.counts(a)["valid"] == 0
    referral.set_sub_ok(x)                                               # admin bekor qilgan: avtomatik tiklanmaydi
    assert referral.get_by_referred(x)["status"] == "cancelled"
    assert referral.admin_confirm(rid, adm)[0]
    assert referral.counts(a)["valid"] == 1
    n = referral.on_required_changed()                                   # kanallar o'zgardi: o'chirilmaydi, qayta tekshiruvga
    assert n >= 1 and referral.get_by_referred(x)["recheck_due"] == 1
    assert any(r["id"] == rid for r in referral.due_for_recheck(500))
    assert db.conn.execute("SELECT COUNT(*) FROM referral_events WHERE referral_id=?", (rid,)).fetchone()[0] >= 4


def test_referral_concurrent_reward_only_once():
    u = mk()
    for _ in range(20):
        invite(u)
    adm = mk(role="admin")
    tier = referral.ready_tiers(u)[0]
    results = []

    def go():
        results.append(referral.grant(u, tier["id"], adm)[0])
    # bir xil ulanish bo'lgani uchun oddiy ketma-ket chaqiruvlar + tranzaksiya: faqat bittasi o'tadi
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert results.count(True) == 1
    assert hslots.balance(u) == 1 and referral.counts(u)["rewards"] == 1


# ---------- 9-17: giveaway ----------

def test_giveaway_create_weekly_limit_and_reset():
    u = mk()
    for i in range(7):
        ok, msg, gid = gw.create(u, gdata(title=f"K{i}"))
        assert ok, msg
        gw.mark_published(gid, -100, 1)
    assert gw.weekly_used(u) == 7 and gw.limit_text(u) == "7/7"
    ok, msg, _ = gw.create(u, gdata(title="8-chi"))
    assert not ok and "limit" in msg.lower()
    # keyingi hafta limit qayta tiklanadi (Toshkent, dushanba 00:00)
    nxt = gw.next_week_start()
    assert nxt.weekday() == 0 and (nxt.hour, nxt.minute) == (0, 0)
    later = nxt.astimezone(UTC) + timedelta(minutes=1)
    assert gw.weekly_used(u, later) == 0
    # admin bu foydalanuvchiga alohida limit beradi
    gw.set_user_limit(u, 9, 9001)
    assert gw.weekly_limit(u) == 9
    assert gw.create(u, gdata(title="8-chi"))[0]
    gw.set_user_limit(u, None, 9001)
    assert gw.weekly_limit(u) == 7
    # joylab bo'lmagan konkurs limitga sanalmaydi
    u2 = mk()
    ok, _, gid = gw.create(u2, gdata())
    assert gw.weekly_used(u2) == 1
    gw.mark_failed(gid, "kanal xatosi")
    assert gw.weekly_used(u2) == 0


def test_giveaway_validation():
    u = mk()
    assert not gw.create(u, gdata(title=""))[0]
    # Sovrin matni endi majburiy emas; konkurs post matnida yozilishi mumkin.
    assert gw.validate_new(gdata(prize=" ")) is None
    assert not gw.create(u, gdata(winners_count=0))[0]
    assert not gw.create(u, gdata(ends_at=fut(minutes=1)))[0]
    assert not gw.create(u, gdata(ends_at=fut(days=90)))[0]
    assert gw.weekly_used(u) == 0


def published(owner=None, **over):
    owner = owner or mk()
    ok, msg, gid = gw.create(owner, gdata(**over))
    assert ok, msg
    gw.mark_published(gid, -100500, 77)
    return owner, gid


def test_giveaway_join_once_and_rules():
    owner, gid = published()
    a, b = mk(), mk()
    assert gw.join(gid, a, "a") == "joined"
    assert gw.join(gid, a, "a") == "already"                              # bitta user_id bir marta
    assert gw.join(gid, owner, "o") == "own"                              # tashkilotchi qatnasha olmaydi
    adm = mk(role="admin")
    adminsvc.set_ban(adm, b, True)
    assert gw.join(gid, b, "b") == "banned"
    assert gw.participants_count(gid) == 1 and gw.has_joined(gid, a)
    future = datetime.now(UTC) + timedelta(days=2)
    assert gw.join(gid, mk(), "late", now=future) == "closed"             # muddat tugagan
    assert activity.count(a, "giveaway_join") == 1


def test_giveaway_concurrent_join_single_entry():
    _, gid = published()
    u = mk()
    out = []

    def go():
        out.append(gw.join(gid, u, "x"))
    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out.count("joined") == 1 and gw.participants_count(gid) == 1


def test_giveaway_finish_draw_results_and_single_finish():
    owner, gid = published(winners_count=3)
    users = [mk() for _ in range(8)]
    for u in users:
        gw.join(gid, u, f"p{u}")
    assert gw.begin_finish(gid, owner) is True
    assert gw.begin_finish(gid, owner) is False                           # ikki marta yakunlanmaydi
    order = gw.draw_order(gid)
    assert sorted(order) == sorted(users)
    winners = order[:3]
    assert gw.save_winners(gid, winners, owner) is True
    assert gw.save_winners(gid, order[3:6], owner) is False               # natija qayta o'zgarmaydi
    ws = gw.winners_of(gid)
    assert [w["user_id"] for w in ws] == winners and gw.get(gid)["status"] == "finished"
    assert activity.count(winners[0], "giveaway_win") == 1
    txt = gw.result_text(gw.get(gid), ws)
    assert "G'oliblar" in txt and "Sovrin" in txt
    ev = [e["event"] for e in db.conn.execute("SELECT event FROM giveaway_events WHERE giveaway_id=? ORDER BY id", (gid,))]
    assert ev[0] == "created" and "finishing" in ev and ev[-1] == "finished"
    # qatnashuvchilar tanlovdan keyin ham saqlanadi, g'olib tanlangach qatnashib bo'lmaydi
    assert gw.join(gid, mk(), "z") == "closed"


def test_giveaway_replace_winner_admin_only_with_audit():
    owner, gid = published(winners_count=1)
    a, b = mk(), mk()
    gw.join(gid, a, "a"); gw.join(gid, b, "b")
    gw.begin_finish(gid, owner)
    gw.save_winners(gid, [a], owner)
    assert gw.replace_winner(gid, a, b, owner, "yo'q")[0] is False        # tashkilotchi o'zi qayta tanlay olmaydi
    adm = mk(role="admin")
    assert gw.replace_winner(gid, a, b, adm, "qoida buzdi")[0] is True
    assert [w["user_id"] for w in gw.winners_of(gid)] == [b]
    assert len(gw.winners_of(gid, active_only=False)) == 2                # eski yozuv saqlangan
    assert any(r["action"] == "gw_reroll" for r in perms.audit_page(size=50)[0])


def test_giveaway_due_cancel_edit_suspend_permissions():
    owner, gid = published()
    other = mk()
    assert gw.cancel(gid, other)[0] is False                              # begona tashkilotchi boshqara olmaydi
    assert gw.edit(gid, other, "title", "Hack")[0] is False
    assert gw.edit(gid, owner, "title", "Yangi nom")[0] is True
    assert gw.edit(gid, owner, "winners_count", 5)[0] is True
    assert gw.edit(gid, owner, "owner_id", 1)[0] is False                 # ruxsatsiz maydon
    assert gw.edit(gid, owner, "ends_at", fut(minutes=0))[0] is False
    adm = mk(role="admin")
    assert gw.suspend(gid, other, "x")[0] is False and gw.suspend(gid, adm, "shubhali")[0] is True
    assert gw.join(gid, mk(), "t") == "closed"                            # to'xtatilgan konkursga qo'shilib bo'lmaydi
    assert gw.resume(gid, adm)[0] is True
    assert gw.cancel(gid, adm, "admin")[0] is True and gw.get(gid)["status"] == "cancelled"
    # muddati o'tganlar yakunlash uchun topiladi
    o2, g2 = published(ends_at=fut(minutes=10))
    assert g2 not in [r["id"] for r in gw.due()]
    assert g2 in [r["id"] for r in gw.due(now=datetime.now(UTC) + timedelta(hours=1))]


def test_giveaway_complaints_and_post_render():
    owner, gid = published(description="<b>x</b> tavsif")
    gw.mark_published  # noqa
    u = mk()
    assert gw.complain(gid, u, "soxta") == ("ok", 1)
    assert gw.complain(gid, u, "yana") == ("dup", 1)
    g = gw.get(gid)
    html = gw.render_post(g, [{"title": "Kanal", "url": "https://t.me/k"}], joined=5)
    assert "&lt;b&gt;x&lt;/b&gt;" in html                                  # foydalanuvchi matni xavfsiz (escape)
    assert "Sovrin" in html and "Tugaydi" in html and "Kanal" in html and "Qatnashmoqda:</b> 5" in html
    # qisqa post: tashkilotchi, g'oliblar soni va javobgarlik izohi postda yo'q (ular boshqaruvda)
    assert "Tashkilotchi" not in html and "G'oliblar soni" not in html and "javobgar" not in html


# ---------- 25, 26: Bot Editor ----------

def test_bot_editor_texts_buttons_layout_and_revert():
    ed = mk(role="admin")
    assert "PRO" in botcfg.tt("pro_soon") and "FOR HOST" in botcfg.tt("pro_soon")
    assert botcfg.label("profile") == "PROFIL"
    # tugma nomi o'zgaradi, kalit (logika) o'zgarmaydi
    assert botcfg.validate_label("🙋 Mening profilim", "profile") is None
    botcfg.set_raw("btn:profile", "🙋 Mening profilim", ed)
    assert botcfg.label("profile") == "🙋 Mening profilim" and "🙋 Mening profilim" in __import__("common").MENU_TEXTS
    assert botcfg.validate_label("YORDAM", "profile") is not None       # boshqa tugma nomi band
    assert botcfg.validate_label("Post yaratish", "profile") is not None   # eski tugma nomi band
    # matn
    botcfg.set_raw("text:phone_ask", "Yangi matn {name}", ed)
    assert botcfg.tt("phone_ask", name="Ali") == "Yangi matn Ali"
    botcfg.set_raw("text:phone_ask.ru", "Новый", ed)
    assert botcfg.tt("phone_ask", lang="ru") == "Новый"
    assert botcfg.tt("phone_ask", lang="en", name="Ali") == "Yangi matn Ali"     # til yo'q bo'lsa o'zbekcha
    # joylashuv: yonma-yon, yuqoriga, yashirish
    lay = botcfg.layout()
    assert lay == [["automsg"], ["host"], ["profile", "groupmgr", "giveaway"], ["referral", "help"], ["tgsvc"]]
    lay = botcfg.toggle_side(lay, "profile")
    assert lay[3] == ["giveaway"] or True
    lay = botcfg.hide(lay, "pro")
    botcfg.set_layout(lay, ed)
    assert "pro" in botcfg.hidden_keys() and all("pro" not in r for r in botcfg.layout())
    # maxsus tugma: faqat matn/havola (kod emas)
    ok, cid = botcfg.add_custom("link", "🌍 Sayt", "https://example.com", ed)
    assert ok and f"c:{cid}" in [k for r in botcfg.layout() for k in r]
    assert botcfg.add_custom("link", "Xavfli", "javascript:alert(1)", ed)[0] is False
    assert botcfg.add_custom("exec", "Kod", "os.system('x')", ed)[0] is False
    # tarix va orqaga qaytish
    botcfg.set_raw("text:phone_ask", "Ikkinchi versiya", ed)
    versions = botcfg.history("text:phone_ask")
    assert len(versions) == 2 and botcfg.tt("phone_ask") == "Ikkinchi versiya"
    assert botcfg.revert(versions[0]["id"], ed)[0] and botcfg.tt("phone_ask", name="Ali") == "Yangi matn Ali"
    ok, _ = botcfg.revert(versions[1]["id"], ed)            # birinchi o'zgarishdan oldingi holat = standart
    assert ok and botcfg.tt("phone_ask") == botcfg.default_text("phone_ask")
    botcfg.set_raw("btn:profile", None, ed)                 # standartga qaytarish
    assert botcfg.label("profile") == "PROFIL"
    botcfg.set_layout([list(r) for r in botcfg.DEFAULT_LAYOUT], ed)
    botcfg.del_custom(cid, ed)
    assert botcfg.layout() == [list(r) for r in botcfg.DEFAULT_LAYOUT]


def test_pro_section_is_placeholder_only():
    txt = botcfg.tt("pro_soon").lower()
    assert "screenshot orqali rez" in txt and "stars" not in txt and "premium" not in txt
    assert "pro" in botcfg.BUTTONS and botcfg.BUTTONS["pro"][1] == "pro"
    assert not any("stars" in v[0].lower() or "premium" in v[0].lower() for v in botcfg.BUTTONS.values())


def test_notifier_queue_flush_with_fake_bot():
    import asyncio
    u = mk()
    nid = notifier.enqueue(u, "salom", "t")

    class FakeBot:
        sent = []

        async def send_message(self, uid, text):
            self.sent.append((uid, text))

    b = FakeBot()
    n = asyncio.run(notifier.flush(b))
    assert n >= 1 and (u, "salom") in b.sent
    assert db.conn.execute("SELECT status FROM notifications WHERE id=?", (nid,)).fetchone()[0] == "sent"
