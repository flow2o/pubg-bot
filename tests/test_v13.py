"""V13: turnir hayot sikli, roster, ruxsatlar, leaderboard, giveaway, referral anti-fraud, takroriy yozilish."""
import sqlite3
import uuid

import pytest

import conftest  # noqa: F401
import db
import esports_db as E
import esports_results as R
import giveaway as gw
import referral
import reg
import v13_schema
from test_community import fut, gdata, mk

ADMIN = 9001


def uid():
    return int(uuid.uuid4().int % 800_000_000) + 100_000_000


def team(owner, n=4, prefix=None):
    p = prefix or uuid.uuid4().hex[:6]
    tid = E.create_team(owner, "T" + p, captain_nickname=p + "a")
    for i in range(1, n):
        E.add_member(tid, owner, p + "abcdef"[i])
    return tid, p


def tour(owner, fmt="squad", **kw):
    tid = E.create_tournament(owner, "Cup " + uuid.uuid4().hex[:6], game_format=fmt, **kw)
    E.transition_tournament(tid, owner, "registration")
    return tid


def live_match(owner=None, teams=2):
    owner = owner or uid()
    tid = tour(owner)
    ts = []
    for _ in range(teams):
        cap = uid()
        t, p = team(cap)
        E.register_team(tid, t, cap)
        ts.append((t, p, cap))
    E.transition_tournament(tid, owner, "check_in")
    for t, _, cap in ts:
        E.check_in_team(tid, t, cap)
    E.transition_tournament(tid, owner, "live")
    mid = E.create_round_match(E.create_round(tid, owner, 1), owner, 1)
    assert E.auto_assign_slots(mid, owner) == teams
    return owner, tid, mid, ts


# ---------- turnir hayot sikli va natija ----------

def test_full_lifecycle_results_and_recalculation():
    owner, tid, mid, ts = live_match()
    (a, pa, _), (b, pb, _) = ts
    rows, mvp = R.parse_result_text(mid, f"1; 1; {pa}a=3, {pa}b=1\n2; 2; {pb}a=2\nmvp: {pa}a")
    rev = R.submit_result(mid, owner, rows, mvp)
    assert R.tournament_leaderboard(tid) == []                      # tasdiqlanmagan
    E.transition_tournament(tid, owner, "review")
    with pytest.raises(ValueError):
        E.transition_tournament(tid, owner, "completed")
    R.decide_result(mid, owner, rev, True)
    lb = R.tournament_leaderboard(tid)
    assert [(x["team_id"], x["total"]) for x in lb] == [(a, 14), (b, 8)]
    # tahrir: qayta tasdiqlanmaguncha reytingdan chiqadi, keyin qayta hisoblanadi
    rows, mvp = R.parse_result_text(mid, "1; 2; 0\n2; 1; 9")
    rev2 = R.submit_result(mid, owner, rows, mvp)
    assert R.tournament_leaderboard(tid) == []
    with pytest.raises(ValueError):
        R.decide_result(mid, owner, rev, True)                      # eski tugma
    R.decide_result(mid, owner, rev2, True)
    assert [x["team_id"] for x in R.tournament_leaderboard(tid)] == [b, a]
    E.transition_tournament(tid, owner, "completed")
    with pytest.raises(ValueError):
        E.set_rules(tid, owner, {"place": [1], "kill": 1})
    with pytest.raises(ValueError):
        R.submit_result(mid, owner, rows)
    assert E.conn.execute("SELECT COUNT(*) FROM v13_result_revisions WHERE match_id=?", (mid,)).fetchone()[0] == 2


def test_tie_break_wins_then_last_match():
    owner, tid, mid, ts = live_match()
    E.conn.execute("""UPDATE es_tournaments SET rules_json='{"place":[5,5],"kill":0}' WHERE id=?""", (tid,))
    E.conn.commit()
    R.decide_result(mid, owner, R.submit_result(mid, owner, *R.parse_result_text(mid, "1; 1; 0\n2; 2; 0")), True)
    assert R.tournament_leaderboard(tid)[0]["team_id"] == ts[0][0]     # ball teng: g'alaba soni
    rid = E.rounds(tid)[0]["id"]
    m2 = E.create_round_match(rid, owner, 2)
    E.auto_assign_slots(m2, owner)
    R.decide_result(m2, owner, R.submit_result(m2, owner, *R.parse_result_text(m2, "1; 2; 0\n2; 1; 0")), True)
    assert R.tournament_leaderboard(tid)[0]["team_id"] == ts[1][0]     # oxirgi match


def test_result_validation_and_player_stats_without_fabrication():
    owner, tid, mid, ts = live_match()
    (a, pa, cap), (_, pb, _) = ts
    for bad in ("1; 1; stranger=2", f"1; 1; {pb}a=2", f"1; 1; {pa}a=1, {pa}a=1", "7; 1; 2", "1; 1; 1\n2; 1; 1",
                f"1; 1; {pa}a=1\nmvp: nobody"):
        with pytest.raises(ValueError):
            R.submit_result(mid, owner, *R.parse_result_text(mid, bad))
    assert R.player_stats(cap) == {"matches": 0, "kills": None, "mvp": None, "wins": None, "avg_place": None,
                                   "history": []}
    R.decide_result(mid, owner, R.submit_result(mid, owner, *R.parse_result_text(mid, "1; 1; 7")), True)
    assert list(R.player_table(tid)) == []                            # faqat jamoa killi: o'yinchi uydirilmaydi


def test_global_rating_counts_only_official_tournaments():
    owner, tid, mid, ts = live_match()
    R.decide_result(mid, owner, R.submit_result(mid, owner, *R.parse_result_text(mid, "1; 1; 50")), True)
    assert ts[0][0] not in [x["team_id"] for x in R.team_rating(10_000)]
    _, _, mid2, ts2 = live_match(owner=ADMIN)
    R.decide_result(mid2, ADMIN, R.submit_result(mid2, ADMIN, *R.parse_result_text(mid2, "1; 1; 3")), True)
    assert ts2[0][0] in [x["team_id"] for x in R.team_rating(10_000)]


def test_go_live_marks_no_show_and_locks_roster():
    owner, a_cap, b_cap = uid(), uid(), uid()
    tid = tour(owner)
    a, _ = team(a_cap)
    b, _ = team(b_cap)
    E.register_team(tid, a, a_cap)
    E.register_team(tid, b, b_cap)
    E.transition_tournament(tid, owner, "check_in")
    with pytest.raises(ValueError):
        E.transition_tournament(tid, owner, "live")                  # hech kim check-in qilmagan
    E.check_in_team(tid, a, a_cap)
    with pytest.raises(ValueError):
        E.check_in_team(tid, a, a_cap)
    E.transition_tournament(tid, owner, "live")
    st = {e["team_id"]: (e["status"], e["roster_locked"]) for e in E.entries(tid)}
    assert st == {a: ("checked_in", 1), b: ("no_show", 0)}
    with pytest.raises(ValueError):
        E.add_member(a, a_cap, "late", role="substitute")             # roster lock


# ---------- takroriy yozilish va roster ----------

def test_duplicate_registration_and_one_roster_per_player():
    owner, c1, c2 = uid(), uid(), uid()
    tid = tour(owner)
    a, pa = team(c1)
    E.register_team(tid, a, c1)
    with pytest.raises(ValueError, match="allaqachon"):
        E.register_team(tid, a, c1)
    b, _ = team(c2, n=3)
    E.add_member(b, c2, (pa + "a").upper())                          # boshqa rosterdagi o'yinchi
    with pytest.raises(ValueError, match="boshqa rosterda"):
        E.register_team(tid, b, c2)
    E.withdraw_entry(tid, a, c1)
    E.register_team(tid, b, c2)                                      # bo'shagan o'yinchi
    with pytest.raises(ValueError):
        E.register_team(tid, a, c1)


def test_reregister_after_withdraw_deadline_and_waitlist_priority():
    owner, c1, c2, c3 = uid(), uid(), uid(), uid()
    tid = tour(owner, max_teams=1)
    a, _ = team(c1)
    b, _ = team(c2)
    c, _ = team(c3)
    with pytest.raises(ValueError, match="Bo'sh slot"):
        E.join_waitlist(tid, b, c2)
    E.register_team(tid, a, c1)
    E.join_waitlist(tid, b, c2)
    with pytest.raises(ValueError, match="allaqachon"):
        E.join_waitlist(tid, b, c2)
    E.withdraw_entry(tid, a, c1)
    with pytest.raises(ValueError, match="navbat"):
        E.register_team(tid, c, c3)
    assert E.promote_waitlist(tid, owner) == b
    E.withdraw_entry(tid, b, c2)
    E.register_team(tid, a, c1)                                      # qayta yozilish
    old = tour(owner, registration_deadline="2000-01-01T10:00:00+05:00")
    with pytest.raises(ValueError, match="muddati"):
        E.register_team(old, a, c1)


def test_solo_and_duo_sizes():
    owner, player = uid(), uid()
    tid = tour(owner, "solo")
    with pytest.raises(ValueError):
        E.register_solo(tid, player)
    E.set_profile(player, "Solo" + str(player)[-6:])
    E.register_solo(tid, player)
    with pytest.raises(ValueError, match="allaqachon"):
        E.register_solo(tid, player)
    cap = uid()
    four, _ = team(cap)
    with pytest.raises(ValueError, match="aynan"):
        E.register_team(tour(owner, "duo"), four, cap)


def test_invites_accept_decline_transfers_and_captain_swap():
    owner, guest, other = uid(), uid(), uid()
    t, _ = team(owner)
    code = E.create_invite(t, owner, max_uses=3)
    E.decline_invite(code, other)
    with pytest.raises(ValueError):
        E.accept_invite(code, other, "Other")
    E.accept_invite(code, guest, "Guest" + str(guest)[-5:])          # asosiy to'la -> zaxira
    with pytest.raises(ValueError, match="allaqachon"):
        E.accept_invite(code, guest, "Guest2")
    sub = next(m for m in E.members(t) if m["user_id"] == guest)
    assert sub["role"] == "substitute"
    E.set_captain(t, sub["id"], owner)
    roles = [m["role"] for m in E.members(t)]
    assert roles.count("captain") == 1 and roles.count("substitute") == 1 and len(roles) == 5
    E.leave_team(t, guest)
    assert [h["action"] for h in E.team_history(guest)] == ["left", "joined"]


# ---------- ruxsatlar ----------

def test_permissions():
    owner, stranger = uid(), uid()
    tid = tour(owner)
    t, _ = team(owner)
    E.register_team(tid, t, owner)
    member = E.members(t)[1]["id"]
    for call in (lambda: E.transition_tournament(tid, stranger, "cancelled"),
                 lambda: E.set_rules(tid, stranger, {"place": [1], "kill": 1}),
                 lambda: E.add_member(t, stranger, "x"),
                 lambda: E.remove_member(t, member, stranger),
                 lambda: E.create_invite(t, stranger),
                 lambda: E.register_team(tid, t, stranger),
                 lambda: E.withdraw_entry(tid, t, stranger),
                 lambda: E.set_team_logo(t, stranger, "f")):
        with pytest.raises(PermissionError):
            call()
    owner2, tid2, mid, ts = live_match()
    for call in (lambda: E.set_room(mid, stranger, "1"), lambda: E.my_room(mid, stranger),
                 lambda: E.auto_assign_slots(mid, stranger),
                 lambda: R.submit_result(mid, stranger, [{"team_id": ts[0][0], "placement": 1, "kills": 0}])):
        with pytest.raises(PermissionError):
            call()
    E.set_room(mid, owner2, "555", "pw")
    assert E.my_room(mid, ts[0][2])["room_id"] == "555"              # jamoa egasi ko'radi
    E.assign_room_slot  # noqa: B018
    E.set_room(mid, ADMIN, "777")                                    # admin override
    assert E.my_room(mid, owner2) == {"slot": None, "room_id": "777", "password": "pw"}


# ---------- referral ----------

def invite(ref):
    new = mk(registered=False)
    assert referral.register_invite(ref, new, "u", is_new_user=True)
    return new


def confirm(u, phone=None):
    assert reg.register_phone(u, phone or "+99890" + str(u)[-7:].zfill(7))[0] == "ok"
    referral.on_registered(u)
    referral.set_sub_ok(u)


def status(u):
    return referral.get_by_referred(u)["status"]


def test_referral_ledger_no_double_count():
    ref = mk()
    u = invite(ref)
    confirm(u)
    referral.on_registered(u)
    referral.set_sub_ok(u)
    referral.set_sub_ok(u)
    assert referral.ledger_balance(ref) == 1
    referral.set_left(u, "x")
    assert referral.ledger_balance(ref) == 0
    referral.set_sub_ok(u)
    assert referral.ledger_balance(ref) == 1 == referral.counts(ref)["available"]
    assert not referral.admin_confirm(referral.get_by_referred(u)["id"], ADMIN)[0]
    with pytest.raises(sqlite3.IntegrityError):
        db.conn.execute("DELETE FROM v13_bonus_ledger WHERE user_id=?", (ref,))
    db.conn.rollback()


def test_referral_reused_phone_is_rejected():
    ref = mk()
    a = invite(ref)
    phone = "+99893" + str(a)[-7:].zfill(7)
    confirm(a, phone)
    reg.unlink_phone(a)
    b = invite(ref)
    confirm(b, phone)
    assert status(b) == "cancelled" and referral.get_by_referred(b)["cancel_kind"] == "fraud"
    assert referral.ledger_balance(ref) == 1


def test_referral_mutual_self_velocity_and_permission():
    a = mk()
    b = invite(a)
    assert not referral.register_invite(b, a, "x", is_new_user=True)
    assert not referral.register_invite(a, a, "x", is_new_user=True)
    assert not referral.register_invite(a, b, "x", is_new_user=True)
    ref = mk()
    users = [invite(ref) for _ in range(referral.HOURLY_LIMIT + 1)]
    last = users[-1]
    confirm(last)
    assert status(last) == "pending"                                  # admin tekshiruvigacha ushlab turiladi
    rid = referral.get_by_referred(last)["id"]
    assert not referral.admin_confirm(rid, a)[0]
    assert referral.admin_confirm(rid, ADMIN)[0] and status(last) == "valid"
    assert referral.grant(ref, 1, a)[0] is False
    assert referral.request_reward(ref, 1) and not referral.request_reward(ref, 1)


# ---------- giveaway ----------

def make_gw(owner, **kw):
    ok, msg, gid = gw.create(owner, gdata(**kw))
    assert ok, msg
    gw.mark_published(gid, -1, 1)
    return gid


def test_giveaway_referral_condition_and_duplicate_join():
    owner, user = mk(), mk()
    gid = make_gw(owner, min_referrals=1)
    assert gw.join(gid, user, "u") == "referrals"
    confirm(invite(user))
    assert gw.join(gid, user, "u") == "joined"
    assert gw.join(gid, user, "u") == "already"
    assert gw.participants_count(gid) == 1


def test_giveaway_reroll_rules_and_winner_reply():
    owner, a, b, outsider = mk(), mk(), mk(), mk()
    gid = make_gw(owner)
    gw.join(gid, a, "a")
    gw.join(gid, b, "b")
    assert gw.begin_finish(gid, owner) and gw.save_winners(gid, [a, outsider, a], owner)
    assert [w["user_id"] for w in gw.winners_of(gid)] == [a]
    assert not gw.replace_winner(gid, a, outsider, ADMIN, "x")[0]
    assert not gw.replace_winner(gid, a, a, ADMIN, "x")[0]
    assert not gw.replace_winner(gid, a, b, outsider, "x")[0]
    assert not gw.reply_winner(gid, b, True)[0]
    assert gw.reply_winner(gid, a, False)[0] and not gw.reply_winner(gid, a, True)[0]
    assert gw.replace_winner(gid, a, b, owner, "rad etdi", by_owner=True)[0]
    assert gw.reply_winner(gid, b, True)[0]
    assert gw.winner_replies(gid) == {a: "declined", b: "confirmed"}
    assert {"winner_declined", "winner_replaced", "winner_confirmed"} <= {x["event"] for x in gw.history(gid)}
    assert gw.complain(999999, a)[0] == "missing"


async def test_giveaway_finish_error_does_not_leave_it_stuck(monkeypatch):
    import giveaway_ui
    owner = mk()
    gid = make_gw(owner)

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(gw, "draw_order", boom)
    with pytest.raises(RuntimeError):
        await giveaway_ui.finish(None, gid, owner)
    assert gw.get(gid)["status"] == "active"


# ---------- migratsiya ----------

def test_schema_rebuilds_and_keeps_data_after_old_restore():
    ref = mk()
    confirm(invite(ref))
    v13_schema.ensure()
    for r in db.conn.execute("SELECT type,name FROM sqlite_master WHERE name LIKE 'v13\\_%' ESCAPE '\\' "
                             "AND type IN ('trigger','table')").fetchall()[::-1]:
        db.conn.execute(f"DROP {r['type']} IF EXISTS {r['name']}")
    db.conn.commit()
    assert referral.ledger_balance(ref) == 1                          # backfill


async def test_referral_link_survives_subscription_gate():
    """Obuna middleware /start ni to'xtatsa ham referal yozilib qoladi."""
    from types import SimpleNamespace as NS

    import reg_ui
    ref, new = mk(), uid()

    async def blocked(event, data):
        return None

    ev = NS(text=f"/start ref_{ref}", chat=NS(type="private"), contact=None)
    who = NS(id=new, is_bot=False, username="n", full_name="N")
    await reg_ui.RegistrationMiddleware()(blocked, ev, {"event_from_user": who})
    assert referral.get_by_referred(new)["referrer_id"] == ref
