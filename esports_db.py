"""Transactional data layer for Tournament Manager and Team Management.

All writes are additive to the existing bot database. No legacy PTS tables are rewritten.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone

import db
import migrations

conn = db.conn

TOURNAMENT_STATUSES = {"draft", "registration", "check_in", "live", "review", "completed", "cancelled"}
TRANSITIONS = {
    "draft": {"registration", "cancelled"},
    "registration": {"check_in", "cancelled"},
    "check_in": {"live", "cancelled"},
    "live": {"review", "cancelled"},
    "review": {"live", "completed", "cancelled"},
    "completed": set(), "cancelled": set(),
}
FORMATS = {"solo": 1, "duo": 2, "squad": 4}
MAX_SUBSTITUTES = 2


def init() -> None:
    """Apply the same versioned, pre-backup migration path as db.init()."""
    migrations.run(conn, db.DATA_DIR / "backups")


def _event(actor: int, kind: str, entity_id: int, action: str, details=None) -> None:
    conn.execute(
        "INSERT INTO es_events(actor_id, entity_type, entity_id, action, details_json) VALUES(?,?,?,?,?)",
        (int(actor), kind, int(entity_id), action, json.dumps(details or {}, ensure_ascii=False, sort_keys=True)),
    )


def _clean(value, limit: int, label: str) -> str:
    value = " ".join(str(value or "").split())
    if not value or len(value) > limit:
        raise ValueError(f"{label}: 1-{limit} belgi bo'lishi kerak")
    return value


def _validate_schedule(starts_at, registration_deadline):
    parsed = []
    for value, label in ((starts_at, "Boshlanish vaqti"), (registration_deadline, "Ro'yxat muddati")):
        if not value:
            parsed.append(None)
            continue
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{label} ISO-8601 formatida bo'lishi kerak") from exc
        if dt.tzinfo is None:
            raise ValueError(f"{label} timezone offset bilan yuborilsin (masalan +05:00)")
        parsed.append(dt)
    if parsed[0] and parsed[1] and parsed[1] > parsed[0]:
        raise ValueError("Ro'yxatdan o'tish muddati turnir boshlanishidan keyin bo'lishi mumkin emas")


def create_tournament(owner_id: int, title: str, *, game_format="squad", map_name="Erangel",
                      starts_at=None, registration_deadline=None, max_teams=25, rules=None) -> int:
    title = _clean(title, 80, "Turnir nomi")
    if game_format not in FORMATS:
        raise ValueError("Format solo, duo yoki squad bo'lishi kerak")
    map_name = _clean(map_name, 32, "Xarita nomi")
    max_teams = int(max_teams)
    if not 1 <= max_teams <= 100:
        raise ValueError("Jamoalar soni 1-100 oralig'ida bo'lishi kerak")
    _validate_rules(rules or {})
    _validate_schedule(starts_at, registration_deadline)
    with migrations.tx(conn):
        cur = conn.execute(
            """INSERT INTO es_tournaments(owner_id,title,format,map_name,starts_at,registration_deadline,max_teams,rules_json)
               VALUES(?,?,?,?,?,?,?,?)""",
            (int(owner_id), title, game_format, map_name, starts_at, registration_deadline,
             max_teams, json.dumps(rules or {}, ensure_ascii=False)),
        )
        tid = cur.lastrowid
        conn.execute("INSERT INTO pts_rulesets(scope,tournament_id,version,rules_json,created_by) VALUES('esports',?,?,?,?)",
                     (tid, 1, json.dumps(rules or {}, ensure_ascii=False), int(owner_id)))
        _event(owner_id, "tournament", tid, "created", {"format": game_format, "map": map_name})
        return tid


def get_tournament(tournament_id: int):
    row = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (int(tournament_id),)).fetchone()
    if not row:
        return None
    data = dict(row)
    data["rules"] = json.loads(data.pop("rules_json") or "{}")
    return data


def list_tournaments(owner_id: int, limit=20):
    return conn.execute(
        """SELECT t.*, COUNT(e.id) AS registered_teams FROM es_tournaments t
           LEFT JOIN es_tournament_entries e ON e.tournament_id=t.id AND e.status!='withdrawn'
           WHERE t.owner_id=? GROUP BY t.id ORDER BY t.id DESC LIMIT ?""",
        (int(owner_id), max(1, min(int(limit), 100))),
    ).fetchall()


def transition_tournament(tournament_id: int, actor_id: int, new_status: str) -> None:
    if new_status not in TOURNAMENT_STATUSES:
        raise ValueError("Noto'g'ri turnir holati")
    with migrations.tx(conn):
        row = conn.execute("SELECT * FROM es_tournaments WHERE id=? AND owner_id=?", (tournament_id, actor_id)).fetchone()
        if not row:
            raise PermissionError("Turnir topilmadi yoki sizga tegishli emas")
        if new_status not in TRANSITIONS[row["status"]]:
            raise ValueError(f"{row['status']} holatidan {new_status} holatiga o'tib bo'lmaydi")
        conn.execute("UPDATE es_tournaments SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (new_status, tournament_id))
        _event(actor_id, "tournament", tournament_id, "status_changed", {"from": row["status"], "to": new_status})


def create_team(owner_id: int, name: str, *, tag="", captain_nickname=None, captain_user_id=None) -> int:
    name = _clean(name, 48, "Jamoa nomi")
    tag = " ".join(str(tag or "").split())[:8]
    captain_nickname = _clean(captain_nickname, 32, "Kapitan nikname") if captain_nickname else None
    with migrations.tx(conn):
        try:
            cur = conn.execute("INSERT INTO es_teams(owner_id,name,tag,captain_user_id) VALUES(?,?,?,?)",
                               (int(owner_id), name, tag, captain_user_id))
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise ValueError("Sizda shu nomdagi jamoa mavjud") from exc
            raise
        team_id = cur.lastrowid
        if captain_nickname:
            conn.execute(
                "INSERT INTO es_team_members(team_id,user_id,nickname,role,status,added_by) VALUES(?,?,?,'captain','active',?)",
                (team_id, captain_user_id, captain_nickname, int(owner_id)),
            )
        _event(owner_id, "team", team_id, "created", {"name": name})
        return team_id


def get_team(team_id: int):
    row = conn.execute("SELECT * FROM es_teams WHERE id=?", (int(team_id),)).fetchone()
    return dict(row) if row else None


def list_teams(owner_id: int, limit=50):
    return conn.execute(
        """SELECT t.*, SUM(CASE WHEN m.status='active' THEN 1 ELSE 0 END) AS active_members
           FROM es_teams t LEFT JOIN es_team_members m ON m.team_id=t.id
           WHERE t.owner_id=? GROUP BY t.id ORDER BY t.id DESC LIMIT ?""",
        (int(owner_id), max(1, min(int(limit), 100))),
    ).fetchall()


def members(team_id: int, *, include_inactive=False):
    sql = "SELECT * FROM es_team_members WHERE team_id=?"
    if not include_inactive:
        sql += " AND status='active'"
    return conn.execute(sql + " ORDER BY CASE role WHEN 'captain' THEN 0 WHEN 'player' THEN 1 ELSE 2 END,id", (team_id,)).fetchall()


def add_member(team_id: int, actor_id: int, nickname: str, *, user_id=None, role="player",
               position="", language="", contact_consent=False) -> int:
    nickname = _clean(nickname, 32, "O'yinchi nickname")
    if role not in {"captain", "player", "substitute"}:
        raise ValueError("Rol captain/player/substitute bo'lishi kerak")
    with migrations.tx(conn):
        team = conn.execute("SELECT * FROM es_teams WHERE id=? AND owner_id=?", (team_id, actor_id)).fetchone()
        if not team:
            raise PermissionError("Jamoa topilmadi yoki sizga tegishli emas")
        active = conn.execute("SELECT role FROM es_team_members WHERE team_id=? AND status='active'", (team_id,)).fetchall()
        if role == "captain" and any(r["role"] == "captain" for r in active):
            raise ValueError("Jamoada kapitan bor; kapitan almashtirish uchun set_captain ishlating")
        if role == "substitute" and sum(r["role"] == "substitute" for r in active) >= MAX_SUBSTITUTES:
            raise ValueError("Ko'pi bilan 2 ta zaxira o'yinchi qo'shiladi")
        if role != "substitute" and sum(r["role"] in {"captain", "player"} for r in active) >= 4:
            raise ValueError("Asosiy tarkib 4 kishidan oshmasligi kerak")
        try:
            cur = conn.execute(
                "INSERT INTO es_team_members(team_id,user_id,nickname,role,position,language,contact_consent,status,added_by) VALUES(?,?,?,?,?,?,?,'active',?)",
                (team_id, user_id, nickname, role, str(position)[:32], str(language)[:32], int(bool(contact_consent)), actor_id),
            )
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise ValueError("Bu nickname jamoada allaqachon mavjud") from exc
            raise
        if role == "captain":
            conn.execute("UPDATE es_teams SET captain_user_id=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                         (user_id, team_id))
        if user_id is not None:
            conn.execute("UPDATE es_free_agents SET status='recruited',updated_at=CURRENT_TIMESTAMP WHERE user_id=?", (user_id,))
        _event(actor_id, "team", team_id, "member_added", {"nickname": nickname, "role": role})
        return cur.lastrowid


def remove_member(team_id: int, member_id: int, actor_id: int) -> None:
    with migrations.tx(conn):
        team = conn.execute("SELECT * FROM es_teams WHERE id=? AND owner_id=?", (team_id, actor_id)).fetchone()
        if not team:
            raise PermissionError("Jamoa topilmadi yoki sizga tegishli emas")
        row = conn.execute("SELECT * FROM es_team_members WHERE id=? AND team_id=? AND status='active'",
                           (member_id, team_id)).fetchone()
        if not row:
            raise ValueError("Faol o'yinchi topilmadi")
        conn.execute("UPDATE es_team_members SET status='removed' WHERE id=?", (member_id,))
        if row["role"] == "captain":
            conn.execute("UPDATE es_teams SET captain_user_id=NULL WHERE id=?", (team_id,))
        _event(actor_id, "team", team_id, "member_removed", {"nickname": row["nickname"]})


def create_invite(team_id: int, actor_id: int, *, expires_at=None, max_uses=1) -> str:
    with migrations.tx(conn):
        team = conn.execute("SELECT id FROM es_teams WHERE id=? AND owner_id=?", (team_id, actor_id)).fetchone()
        if not team:
            raise PermissionError("Jamoa topilmadi yoki sizga tegishli emas")
        code = secrets.token_urlsafe(9)
        conn.execute("INSERT INTO es_team_invites(team_id,code,created_by,expires_at,max_uses) VALUES(?,?,?,?,?)",
                     (team_id, code, actor_id, expires_at, max(1, min(int(max_uses), 6))))
        _event(actor_id, "team", team_id, "invite_created", {"expires_at": expires_at})
        return code


def accept_invite(code: str, user_id: int, nickname: str) -> int:
    nickname = _clean(nickname, 32, "O'yinchi nickname")
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
    with migrations.tx(conn):
        inv = conn.execute("SELECT * FROM es_team_invites WHERE code=? AND status='active'", (code,)).fetchone()
        if not inv or inv["uses"] >= inv["max_uses"] or (inv["expires_at"] and inv["expires_at"] < now):
            raise ValueError("Taklif havolasi yaroqsiz yoki muddati o'tgan")
        team = conn.execute("SELECT * FROM es_teams WHERE id=? AND status='active'", (inv["team_id"],)).fetchone()
        if not team:
            raise ValueError("Jamoa faol emas")
        active = conn.execute("SELECT role FROM es_team_members WHERE team_id=? AND status='active'", (team["id"],)).fetchall()
        if sum(r["role"] in {"captain", "player"} for r in active) >= 4:
            raise ValueError("Jamoaning asosiy tarkibi to'lgan")
        cur = conn.execute(
            "INSERT INTO es_team_members(team_id,user_id,nickname,role,status,added_by) VALUES(?,?,?,'player','active',?)",
            (team["id"], int(user_id), nickname, int(inv["created_by"])),
        )
        conn.execute("UPDATE es_team_invites SET uses=uses+1 WHERE id=?", (inv["id"],))
        conn.execute("UPDATE es_free_agents SET status='recruited',updated_at=CURRENT_TIMESTAMP WHERE user_id=?", (int(user_id),))
        _event(user_id, "team", team["id"], "invite_accepted", {"nickname": nickname})
        return cur.lastrowid


def register_team(tournament_id: int, team_id: int, actor_id: int) -> int:
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (tournament_id,)).fetchone()
        team = conn.execute("SELECT * FROM es_teams WHERE id=? AND owner_id=?", (team_id, actor_id)).fetchone()
        if not tour or not team:
            raise PermissionError("Turnir yoki jamoa topilmadi/ruxsat yo'q")
        if tour["status"] != "registration":
            raise ValueError("Turnir ro'yxatdan o'tish holatida emas")
        count = conn.execute("SELECT COUNT(*) FROM es_tournament_entries WHERE tournament_id=? AND status!='withdrawn'",
                             (tournament_id,)).fetchone()[0]
        if count >= tour["max_teams"]:
            raise ValueError("Turnir slotlari to'lgan")
        roster = [dict(m) for m in members(team_id)]
        needed = FORMATS[tour["format"]]
        starters = [m for m in roster if m["role"] in {"captain", "player"}]
        if len(starters) < needed:
            raise ValueError(f"{tour['format']} uchun kamida {needed} nafar asosiy o'yinchi kerak")
        snapshot = json.dumps(roster, ensure_ascii=False)
        try:
            cur = conn.execute(
                "INSERT INTO es_tournament_entries(tournament_id,team_id,roster_snapshot) VALUES(?,?,?)",
                (tournament_id, team_id, snapshot),
            )
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise ValueError("Jamoa bu turnirga allaqachon yozilgan") from exc
            raise
        _event(actor_id, "tournament", tournament_id, "team_registered", {"team_id": team_id})
        return cur.lastrowid


def lock_roster(tournament_id: int, team_id: int, actor_id: int) -> None:
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (tournament_id,)).fetchone()
        team = conn.execute("SELECT * FROM es_teams WHERE id=?", (team_id,)).fetchone()
        entry = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                             (tournament_id, team_id)).fetchone()
        if not tour or not entry or not team or actor_id not in {tour["owner_id"], team["owner_id"]}:
            raise PermissionError("Turnir/jamoa ro'yxati topilmadi yoki ruxsat yo'q")
        if tour["status"] not in {"check_in", "live"}:
            raise ValueError("Roster faqat check-in yoki live bosqichida lock qilinadi")
        if entry["roster_locked"]:
            return
        roster = [dict(m) for m in members(team_id)]
        if len([m for m in roster if m["role"] in {"captain", "player"}]) < FORMATS[tour["format"]]:
            raise ValueError("Roster lock uchun formatga mos asosiy o'yinchilar yetarli emas")
        conn.execute("UPDATE es_tournament_entries SET roster_locked=1,roster_snapshot=? WHERE id=?",
                     (json.dumps(roster, ensure_ascii=False), entry["id"]))
        _event(actor_id, "tournament", tournament_id, "roster_locked", {"team_id": team_id})


def mark_no_show(tournament_id: int, team_id: int, actor_id: int) -> None:
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=? AND owner_id=?", (tournament_id, actor_id)).fetchone()
        entry = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                             (tournament_id, team_id)).fetchone()
        if not tour or not entry or tour["status"] != "live":
            raise PermissionError("No-show faqat turnir egasi tomonidan live bosqichida belgilanadi")
        conn.execute("UPDATE es_tournament_entries SET status='no_show' WHERE id=?", (entry["id"],))
        _event(actor_id, "tournament", tournament_id, "team_no_show", {"team_id": team_id})


def check_in_team(tournament_id: int, team_id: int, actor_id: int) -> None:
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (tournament_id,)).fetchone()
        team = conn.execute("SELECT * FROM es_teams WHERE id=? AND owner_id=?", (team_id, actor_id)).fetchone()
        entry = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                             (tournament_id, team_id)).fetchone()
        if not tour or not team or not entry:
            raise PermissionError("Turnirga yozilgan jamoa topilmadi yoki ruxsat yo'q")
        if tour["status"] != "check_in":
            raise ValueError("Check-in faqat check_in bosqichida mumkin")
        conn.execute("UPDATE es_tournament_entries SET status='checked_in',checked_in_at=CURRENT_TIMESTAMP WHERE id=?",
                     (entry["id"],))
        _event(actor_id, "tournament", tournament_id, "team_checked_in", {"team_id": team_id})


def set_captain(team_id: int, member_id: int, actor_id: int) -> None:
    with migrations.tx(conn):
        team = conn.execute("SELECT * FROM es_teams WHERE id=? AND owner_id=?", (team_id, actor_id)).fetchone()
        member = conn.execute("SELECT * FROM es_team_members WHERE id=? AND team_id=? AND status='active'",
                              (member_id, team_id)).fetchone()
        if not team or not member:
            raise PermissionError("Jamoa yoki faol o'yinchi topilmadi")
        conn.execute("UPDATE es_team_members SET role='player' WHERE team_id=? AND role='captain'", (team_id,))
        conn.execute("UPDATE es_team_members SET role='captain' WHERE id=?", (member_id,))
        conn.execute("UPDATE es_teams SET captain_user_id=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (member["user_id"], team_id))
        _event(actor_id, "team", team_id, "captain_changed", {"nickname": member["nickname"]})


def set_rules(tournament_id: int, actor_id: int, rules: dict) -> int:
    _validate_rules(rules)
    with migrations.tx(conn):
        tour = conn.execute("SELECT id FROM es_tournaments WHERE id=? AND owner_id=?", (tournament_id, actor_id)).fetchone()
        if not tour:
            raise PermissionError("Turnir topilmadi yoki ruxsat yo'q")
        version = conn.execute("SELECT COALESCE(MAX(version),0)+1 FROM pts_rulesets WHERE scope='esports' AND tournament_id=?",
                               (tournament_id,)).fetchone()[0]
        raw = json.dumps(rules, ensure_ascii=False, sort_keys=True)
        conn.execute("INSERT INTO pts_rulesets(scope,tournament_id,version,rules_json,created_by) VALUES('esports',?,?,?,?)",
                     (tournament_id, version, raw, actor_id))
        conn.execute("UPDATE es_tournaments SET rules_json=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (raw, tournament_id))
        _event(actor_id, "tournament", tournament_id, "rules_updated", {"version": version})
        return version


def _validate_rules(rules: dict) -> None:
    if not isinstance(rules, dict):
        raise ValueError("Reglament JSON object bo'lishi kerak")
    place = rules.get("place", [10, 6, 5, 4, 3, 2, 1, 1])
    kill = rules.get("kill", 1)
    if not isinstance(place, list) or not 1 <= len(place) <= 25 or any(type(x) is not int or x < 0 or x > 1000 for x in place):
        raise ValueError("Placement ochkolari 1-25 ta, 0-1000 oralig'idagi butun son bo'lishi kerak")
    if type(kill) is not int or not 0 <= kill <= 100:
        raise ValueError("Kill ochkosi 0-100 oralig'ida butun son bo'lishi kerak")
    tie = rules.get("tie_break", ["total", "wins", "placement", "last_match"])
    if not isinstance(tie, list) or any(x not in {"total", "wins", "placement", "last_match", "slot"} for x in tie):
        raise ValueError("Tie-break qiymatlari qo'llab-quvvatlanmaydi")


def record_ocr_run(request_id: str, tournament_id: int, match_num: int, source: str,
                   confidence: float, status="review", payload_sha="") -> int:
    if not 0 <= float(confidence) <= 100:
        raise ValueError("Confidence 0-100 oralig'ida bo'lishi kerak")
    cur = conn.execute(
        "INSERT INTO pts_ocr_runs(request_id,tournament_id,match_num,source,confidence,status,payload_sha) VALUES(?,?,?,?,?,?,?)",
        (str(request_id)[:64], int(tournament_id), int(match_num), source[:16], float(confidence), status[:16], payload_sha[:64]),
    )
    conn.commit()
    return cur.lastrowid


def record_result_edit(tournament_id: int, match_id: int | None, actor_id: int,
                       field_path: str, old_value, new_value, source="manual", request_id="") -> int:
    cur = conn.execute(
        "INSERT INTO pts_result_audit(tournament_id,match_id,actor_id,field_path,old_value,new_value,source,request_id) VALUES(?,?,?,?,?,?,?,?)",
        (tournament_id, match_id, actor_id, field_path[:120], None if old_value is None else str(old_value),
         None if new_value is None else str(new_value), source[:20], request_id[:64]),
    )
    conn.commit()
    return cur.lastrowid


def events(entity_type: str, entity_id: int, limit=50):
    return conn.execute("SELECT * FROM es_events WHERE entity_type=? AND entity_id=? ORDER BY id DESC LIMIT ?",
                        (entity_type, entity_id, max(1, min(int(limit), 200)))).fetchall()


def update_tournament_schedule(tournament_id: int, actor_id: int, *, map_name=None,
                               starts_at=None, registration_deadline=None, max_teams=None) -> None:
    """Update scheduling metadata before the event goes live. ISO-8601 strings are stored as supplied."""
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=? AND owner_id=?", (tournament_id, actor_id)).fetchone()
        if not tour:
            raise PermissionError("Turnir topilmadi yoki ruxsat yo'q")
        if tour["status"] not in {"draft", "registration"}:
            raise ValueError("Jadval faqat draft/registration holatida o'zgartiriladi")
        mp = _clean(map_name, 32, "Xarita") if map_name is not None else tour["map_name"]
        st = starts_at if starts_at is not None else tour["starts_at"]
        deadline = registration_deadline if registration_deadline is not None else tour["registration_deadline"]
        cap = int(max_teams) if max_teams is not None else tour["max_teams"]
        if not 1 <= cap <= 100:
            raise ValueError("Jamoalar soni 1-100 oralig'ida bo'lishi kerak")
        _validate_schedule(st, deadline)
        conn.execute("""UPDATE es_tournaments SET map_name=?,starts_at=?,registration_deadline=?,max_teams=?,
                       updated_at=CURRENT_TIMESTAMP WHERE id=?""", (mp, st, deadline, cap, tournament_id))
        _event(actor_id, "tournament", tournament_id, "schedule_updated", {"map": mp, "starts_at": st,
                "registration_deadline": deadline, "max_teams": cap})


def join_waitlist(tournament_id: int, team_id: int, actor_id: int) -> int:
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (tournament_id,)).fetchone()
        team = conn.execute("SELECT * FROM es_teams WHERE id=? AND owner_id=? AND status='active'", (team_id, actor_id)).fetchone()
        if not tour or not team:
            raise PermissionError("Turnir yoki jamoa topilmadi/ruxsat yo'q")
        if tour["status"] != "registration":
            raise ValueError("Kutish ro'yxati faqat registration bosqichida")
        if conn.execute("SELECT 1 FROM es_tournament_entries WHERE tournament_id=? AND team_id=? AND status!='withdrawn'",
                        (tournament_id, team_id)).fetchone():
            raise ValueError("Jamoa allaqachon ro'yxatdan o'tgan")
        queue_no = conn.execute("SELECT COALESCE(MAX(queue_no),0)+1 FROM es_waitlist WHERE tournament_id=?",
                                (tournament_id,)).fetchone()[0]
        cur = conn.execute("INSERT INTO es_waitlist(tournament_id,team_id,queue_no) VALUES(?,?,?)",
                           (tournament_id, team_id, queue_no))
        _event(actor_id, "tournament", tournament_id, "team_waitlisted", {"team_id": team_id, "queue_no": queue_no})
        return cur.lastrowid


def withdraw_entry(tournament_id: int, team_id: int, actor_id: int) -> None:
    with migrations.tx(conn):
        team = conn.execute("SELECT id FROM es_teams WHERE id=? AND owner_id=?", (team_id, actor_id)).fetchone()
        entry = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                             (tournament_id, team_id)).fetchone()
        if not team or not entry:
            raise PermissionError("Turnir yozuvi topilmadi yoki ruxsat yo'q")
        if entry["roster_locked"]:
            raise ValueError("Roster lock qilingan; bekor qilish uchun turnir tashkilotchisiga murojaat qiling")
        conn.execute("UPDATE es_tournament_entries SET status='withdrawn' WHERE id=?", (entry["id"],))
        _event(actor_id, "tournament", tournament_id, "team_withdrawn", {"team_id": team_id})


def promote_waitlist(tournament_id: int, actor_id: int) -> int | None:
    """Tournament owner promotes the first waiting team if a registration slot is available."""
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=? AND owner_id=?", (tournament_id, actor_id)).fetchone()
        if not tour or tour["status"] != "registration":
            raise PermissionError("Turnir egasi bo'lish va registration holati talab qilinadi")
        count = conn.execute("SELECT COUNT(*) FROM es_tournament_entries WHERE tournament_id=? AND status!='withdrawn'",
                             (tournament_id,)).fetchone()[0]
        if count >= tour["max_teams"]:
            raise ValueError("Hozir bo'sh slot yo'q")
        wait = conn.execute("SELECT * FROM es_waitlist WHERE tournament_id=? AND status='waiting' ORDER BY queue_no LIMIT 1",
                            (tournament_id,)).fetchone()
        if not wait:
            return None
        team = conn.execute("SELECT * FROM es_teams WHERE id=?", (wait["team_id"],)).fetchone()
        roster = [dict(m) for m in members(team["id"])]
        if len([m for m in roster if m["role"] in {"captain", "player"}]) < FORMATS[tour["format"]]:
            conn.execute("UPDATE es_waitlist SET status='invalid' WHERE id=?", (wait["id"],))
            _event(actor_id, "tournament", tournament_id, "waitlist_invalid", {"team_id": team["id"]})
            return None
        conn.execute("INSERT INTO es_tournament_entries(tournament_id,team_id,roster_snapshot) VALUES(?,?,?)",
                     (tournament_id, team["id"], json.dumps(roster, ensure_ascii=False)))
        conn.execute("UPDATE es_waitlist SET status='promoted' WHERE id=?", (wait["id"],))
        _event(actor_id, "tournament", tournament_id, "waitlist_promoted", {"team_id": team["id"]})
        return team["id"]


def create_round(tournament_id: int, actor_id: int, round_no: int, title="") -> int:
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=? AND owner_id=?", (tournament_id, actor_id)).fetchone()
        if not tour or tour["status"] not in {"check_in", "live"}:
            raise PermissionError("Round faqat turnir egasi uchun check-in/live bosqichida yaratiladi")
        if not 1 <= int(round_no) <= 100:
            raise ValueError("Round raqami 1-100 oralig'ida")
        cur = conn.execute("INSERT INTO es_tournament_rounds(tournament_id,round_no,title) VALUES(?,?,?)",
                           (tournament_id, int(round_no), str(title)[:60]))
        _event(actor_id, "tournament", tournament_id, "round_created", {"round_no": round_no})
        return cur.lastrowid


def create_round_match(round_id: int, actor_id: int, match_no: int, *, map_name="Erangel", starts_at=None) -> int:
    with migrations.tx(conn):
        row = conn.execute("""SELECT r.*,t.owner_id,t.status AS tournament_status FROM es_tournament_rounds r
                              JOIN es_tournaments t ON t.id=r.tournament_id WHERE r.id=?""", (round_id,)).fetchone()
        if not row or row["owner_id"] != actor_id or row["tournament_status"] not in {"check_in", "live"}:
            raise PermissionError("Round topilmadi yoki ruxsat yo'q")
        if not 1 <= int(match_no) <= 100:
            raise ValueError("Match raqami 1-100 oralig'ida")
        if starts_at:
            _validate_schedule(starts_at, None)
        cur = conn.execute("INSERT INTO es_round_matches(round_id,match_no,map_name,starts_at) VALUES(?,?,?,?)",
                           (round_id, int(match_no), _clean(map_name, 32, "Xarita"), starts_at))
        _event(actor_id, "round", round_id, "match_created", {"match_no": match_no})
        return cur.lastrowid


def assign_room_slot(match_id: int, team_id: int, slot_no: int, actor_id: int, *, room_id="", room_password="") -> int:
    with migrations.tx(conn):
        match = conn.execute("""SELECT m.*,r.tournament_id,t.owner_id FROM es_round_matches m
                               JOIN es_tournament_rounds r ON r.id=m.round_id
                               JOIN es_tournaments t ON t.id=r.tournament_id WHERE m.id=?""", (match_id,)).fetchone()
        if not match or match["owner_id"] != actor_id:
            raise PermissionError("Match topilmadi yoki ruxsat yo'q")
        entry = conn.execute("SELECT 1 FROM es_tournament_entries WHERE tournament_id=? AND team_id=? AND status!='withdrawn'",
                             (match["tournament_id"], team_id)).fetchone()
        if not entry:
            raise ValueError("Faqat turnirga yozilgan jamoaga room slot beriladi")
        if not 1 <= int(slot_no) <= 100:
            raise ValueError("Room slot 1-100 oralig'ida")
        try:
            cur = conn.execute("INSERT INTO es_room_assignments(match_id,team_id,slot_no) VALUES(?,?,?)",
                               (match_id, team_id, int(slot_no)))
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise ValueError("Jamoa yoki room slot allaqachon biriktirilgan") from exc
            raise
        conn.execute("UPDATE es_round_matches SET room_id=?,room_password=? WHERE id=?",
                     (str(room_id)[:64], str(room_password)[:64], match_id))
        _event(actor_id, "match", match_id, "room_slot_assigned", {"team_id": team_id, "slot_no": slot_no})
        return cur.lastrowid


def free_agent_register(user_id: int, nickname: str, *, position="", language="", contact_consent=False) -> None:
    nickname = _clean(nickname, 32, "PUBG nickname")
    position = str(position or "")[:32]
    language = str(language or "")[:32]
    conn.execute("""INSERT INTO es_free_agents(user_id,nickname,position,language,contact_consent,status)
                    VALUES(?,?,?,?,?,'available') ON CONFLICT(user_id) DO UPDATE SET
                    nickname=excluded.nickname,position=excluded.position,language=excluded.language,
                    contact_consent=excluded.contact_consent,status='available',updated_at=CURRENT_TIMESTAMP""",
                 (int(user_id), nickname, position, language, int(bool(contact_consent))))
    conn.commit()


def search_free_agents(*, position=None, language=None, limit=30):
    sql = "SELECT * FROM es_free_agents WHERE status='available'"
    args = []
    if position:
        sql += " AND position=?"; args.append(str(position)[:32])
    if language:
        sql += " AND language=?"; args.append(str(language)[:32])
    sql += " ORDER BY created_at DESC LIMIT ?"; args.append(max(1, min(int(limit), 100)))
    return conn.execute(sql, args).fetchall()
