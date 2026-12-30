import json
import uuid

import pytest

import esports_db as E
import pts_quality
import ptsdb


def uid():
    return int(uuid.uuid4().int % 800_000_000) + 100_000_000


def test_tournament_lifecycle_and_rules_are_versioned():
    owner = uid()
    tid = E.create_tournament(owner, "Winter Cup " + str(owner), game_format="squad", map_name="Erangel")
    assert E.get_tournament(tid)["status"] == "draft"
    E.transition_tournament(tid, owner, "registration")
    version = E.set_rules(tid, owner, {"place": [15, 12, 10, 8], "kill": 2,
                                      "tie_break": ["total", "wins", "slot"]})
    assert version == 2
    assert E.get_tournament(tid)["rules"]["kill"] == 2
    E.transition_tournament(tid, owner, "check_in")
    with pytest.raises(ValueError):
        E.transition_tournament(tid, owner, "completed")


def test_team_roster_invite_registration_and_lock():
    owner = uid()
    team_id = E.create_team(owner, "Squad " + str(owner), tag="SQ", captain_nickname="Captain")
    for nick in ("Player2", "Player3", "Player4"):
        E.add_member(team_id, owner, nick)
    E.add_member(team_id, owner, "Sub1", role="substitute")
    E.add_member(team_id, owner, "Sub2", role="substitute")
    with pytest.raises(ValueError):
        E.add_member(team_id, owner, "Sub3", role="substitute")
    with pytest.raises(ValueError):
        E.add_member(team_id, owner, "Player5")

    tid = E.create_tournament(owner, "Cup " + str(owner), game_format="squad")
    E.transition_tournament(tid, owner, "registration")
    entry_id = E.register_team(tid, team_id, owner)
    assert entry_id > 0
    E.transition_tournament(tid, owner, "check_in")
    E.lock_roster(tid, team_id, owner)
    row = E.conn.execute("SELECT roster_locked,roster_snapshot FROM es_tournament_entries WHERE id=?", (entry_id,)).fetchone()
    assert row["roster_locked"] == 1
    assert len(json.loads(row["roster_snapshot"])) == 6


def test_invite_acceptance_and_audit_events():
    owner = uid()
    team_id = E.create_team(owner, "InviteTeam " + str(owner))
    code = E.create_invite(team_id, owner, max_uses=1)
    member_id = E.accept_invite(code, uid(), "GuestNick")
    assert member_id > 0
    with pytest.raises(ValueError):
        E.accept_invite(code, uid(), "SecondGuest")
    assert any(r["action"] == "invite_accepted" for r in E.events("team", team_id))


def test_pts_quality_and_audit_records():
    owner = uid()
    tid = E.create_tournament(owner, "Audit " + str(owner))
    pv = {"teams": [{"place": 1, "place_ok": True, "slot": 3, "slot_auto": True,
                      "players": [{"name": "Nick", "conf": 96, "kills": 4, "ok": True}]}], "issues": []}
    score = pts_quality.confidence(pv, [{"kind": "result"}])
    assert 90 <= score <= 100
    rid, stored = pts_quality.audit_preview(E, tid, 1, owner, pv, [{"sha": "abc", "kind": "result"}])
    assert rid and stored == score
    run = E.conn.execute("SELECT * FROM pts_ocr_runs WHERE request_id=?", (rid,)).fetchone()
    assert run["status"] == "confirmed"
    assert E.conn.execute("SELECT COUNT(*) FROM pts_result_audit WHERE request_id=?", (rid,)).fetchone()[0] == 4


def test_rules_validation_rejects_bad_values():
    with pytest.raises(ValueError):
        E.create_tournament(uid(), "Bad rules", rules={"place": [10, -1], "kill": 1})


def test_schedule_waitlist_rounds_rooms_and_checkin():
    owner = uid()
    tid = E.create_tournament(owner, "Full cup " + str(owner), game_format="duo", max_teams=1)
    E.update_tournament_schedule(tid, owner, map_name="Miramar", starts_at="2027-01-10T18:00:00+05:00",
                                 registration_deadline="2027-01-10T17:00:00+05:00", max_teams=1)
    team_a = E.create_team(owner, "DuoA" + str(owner), captain_nickname="A1")
    E.add_member(team_a, owner, "A2")
    team_b = E.create_team(owner, "DuoB" + str(owner), captain_nickname="B1")
    E.add_member(team_b, owner, "B2")
    E.transition_tournament(tid, owner, "registration")
    E.register_team(tid, team_a, owner)
    E.join_waitlist(tid, team_b, owner)
    E.withdraw_entry(tid, team_a, owner)
    assert E.promote_waitlist(tid, owner) == team_b
    E.transition_tournament(tid, owner, "check_in")
    E.check_in_team(tid, team_b, owner)
    round_id = E.create_round(tid, owner, 1, "Final")
    match_id = E.create_round_match(round_id, owner, 1, map_name="Miramar")
    E.assign_room_slot(match_id, team_b, 1, owner, room_id="123456", room_password="abc")
    row = E.conn.execute("SELECT room_id,room_password FROM es_round_matches WHERE id=?", (match_id,)).fetchone()
    assert tuple(row) == ("123456", "abc")
    assert E.conn.execute("SELECT COUNT(*) FROM es_room_assignments WHERE match_id=?", (match_id,)).fetchone()[0] == 1


def test_free_agent_privacy_and_recruitment():
    owner, candidate = uid(), uid()
    team_id = E.create_team(owner, "Recruit" + str(owner))
    E.free_agent_register(candidate, "Candidate", position="fragger", language="Uzbek", contact_consent=False)
    found = E.search_free_agents(position="fragger", language="Uzbek")
    assert any(r["user_id"] == candidate and r["contact_consent"] == 0 for r in found)
    code = E.create_invite(team_id, owner)
    E.accept_invite(code, candidate, "Candidate")
    status = E.conn.execute("SELECT status FROM es_free_agents WHERE user_id=?", (candidate,)).fetchone()[0]
    assert status == "recruited"


def test_legacy_pts_ruleset_versioning_does_not_collide_with_esports_ids():
    owner = uid()
    legacy_tid = ptsdb.create_tournament(owner, "Legacy PTS", "Host")
    esports_tid = E.create_tournament(owner, "Esports separate " + str(owner))
    version = ptsdb.save_ruleset(legacy_tid, owner, {"place": [10, 8, 6], "kill": 2})
    assert version == 1
    assert ptsdb._rules(legacy_tid)["kill"] == 2
    assert E.get_tournament(esports_tid)["rules"] == {}


def test_esports_telegram_router_imports():
    import esports
    assert esports.router is not None
