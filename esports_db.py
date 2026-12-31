"""Transactional data layer for Tournament Manager and Team Management.

All writes are additive to the existing bot database. No legacy PTS tables are rewritten.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import db
import migrations
import v13_schema
from common import is_admin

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
TZ = ZoneInfo("Asia/Tashkent")
ACTIVE_LOCK_STATUSES = ("check_in", "live", "review")


def init() -> None:
    """Apply the same versioned, pre-backup migration path as db.init()."""
    migrations.run(conn, db.DATA_DIR / "backups")
    v13_schema.ensure()


def can_manage(actor_id: int, owner_id: int) -> bool:
    """Egasi yoki bot admini."""
    return int(actor_id) == int(owner_id) or is_admin(int(actor_id))


def owned_tournament(tournament_id: int, actor_id: int):
    row = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (int(tournament_id),)).fetchone()
    if not row or not can_manage(actor_id, row["owner_id"]):
        raise PermissionError("Turnir topilmadi yoki sizga tegishli emas")
    return row


def owned_team(team_id: int, actor_id: int):
    row = conn.execute("SELECT * FROM es_teams WHERE id=?", (int(team_id),)).fetchone()
    if not row or not can_manage(actor_id, row["owner_id"]):
        raise PermissionError("Jamoa topilmadi yoki sizga tegishli emas")
    return row


def parse_when(value):
    """'31.12.2026 20:00' (Toshkent) yoki offsetli ISO-8601 -> ISO (Asia/Tashkent). Bo'sh: None."""
    value = str(value or "").strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, "%d.%m.%Y %H:%M").replace(tzinfo=TZ).isoformat()
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Vaqt formati: 31.12.2026 20:00") from exc
    if dt.tzinfo is None:
        raise ValueError("ISO vaqt timezone offset bilan yuborilsin (+05:00)")
    return dt.astimezone(TZ).isoformat()


def fmt_when(value) -> str:
    if not value:
        return "belgilanmagan"
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(TZ).strftime("%d.%m.%Y %H:%M")


def _deadline_passed(tour) -> bool:
    raw = tour["registration_deadline"]
    return bool(raw) and datetime.fromisoformat(raw.replace("Z", "+00:00")) < datetime.now(timezone.utc)


def _roster_frozen(team_id: int) -> None:
    q = ",".join("?" * len(ACTIVE_LOCK_STATUSES))
    if conn.execute(f"""SELECT 1 FROM es_tournament_entries e JOIN es_tournaments t ON t.id=e.tournament_id
                        WHERE e.team_id=? AND e.roster_locked=1 AND e.status IN ('registered','checked_in')
                        AND t.status IN ({q})""", (team_id, *ACTIVE_LOCK_STATUSES)).fetchone():
        raise ValueError("Roster lock: turnir davom etmoqda, tarkibni o'zgartirib bo'lmaydi")


def _starters(roster, fmt: str) -> None:
    need = FORMATS[fmt]
    n = sum(m["role"] in {"captain", "player"} for m in roster)
    if n < need:
        raise ValueError(f"{fmt} uchun kamida {need} nafar asosiy o'yinchi kerak")
    if fmt != "squad" and n > need:
        raise ValueError(f"{fmt} jamoasida aynan {need} nafar asosiy o'yinchi bo'lishi kerak")


def _claim_players(tournament_id: int, team_id: int, roster) -> None:
    """Bir o'yinchi bir turnirda faqat bitta rosterda (DB darajasida UNIQUE)."""
    conn.execute("DELETE FROM v13_entry_players WHERE tournament_id=? AND team_id=?", (tournament_id, team_id))
    for m in roster:
        key = v13_schema.player_key(m["nickname"])
        clash = conn.execute("SELECT 1 FROM v13_entry_players WHERE tournament_id=? AND (player_key=? OR user_id=?)",
                             (tournament_id, key, m.get("user_id"))).fetchone()
        if clash:
            raise ValueError(f"{m['nickname']} bu turnirda boshqa rosterda (yoki ikki marta) yozilgan")
        conn.execute("INSERT INTO v13_entry_players VALUES(?,?,?,?,?,?)",
                     (tournament_id, team_id, key, m.get("user_id"), m["nickname"], m["role"]))


def _release_players(tournament_id: int, team_id: int) -> None:
    conn.execute("DELETE FROM v13_entry_players WHERE tournament_id=? AND team_id=?", (tournament_id, team_id))


def _active_count(tournament_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM es_tournament_entries WHERE tournament_id=? AND status!='withdrawn'",
                        (tournament_id,)).fetchone()[0]


def _add_entry(tour, team_id: int) -> int:
    """Tranzaksiya ichida chaqiriladi."""
    tid = tour["id"]
    old = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                       (tid, team_id)).fetchone()
    if old and old["status"] != "withdrawn":
        raise ValueError("Jamoa bu turnirga allaqachon yozilgan")
    if _active_count(tid) >= tour["max_teams"]:
        raise ValueError("Turnir slotlari to'lgan")
    roster = [dict(m) for m in members(team_id)]
    _starters(roster, tour["format"])
    _claim_players(tid, team_id, roster)
    snapshot = json.dumps(roster, ensure_ascii=False)
    if old:
        conn.execute("UPDATE es_tournament_entries SET status='registered',checked_in_at=NULL,roster_locked=0,"
                     "roster_snapshot=? WHERE id=?", (snapshot, old["id"]))
        return old["id"]
    return conn.execute("INSERT INTO es_tournament_entries(tournament_id,team_id,roster_snapshot) VALUES(?,?,?)",
                        (tid, team_id, snapshot)).lastrowid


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
    v13_schema.ensure()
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
    v13_schema.ensure()
    with migrations.tx(conn):
        row = owned_tournament(tournament_id, actor_id)
        if new_status not in TRANSITIONS[row["status"]]:
            raise ValueError(f"{row['status']} holatidan {new_status} holatiga o'tib bo'lmaydi")
        if row["status"] == "check_in" and new_status == "live":
            _go_live(tournament_id, actor_id, row["format"])
        if new_status == "completed":
            _require_results(tournament_id)
        conn.execute("UPDATE es_tournaments SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (new_status, tournament_id))
        _event(actor_id, "tournament", tournament_id, "status_changed", {"from": row["status"], "to": new_status})


def _go_live(tournament_id: int, actor_id: int, fmt: str) -> None:
    ready = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND status='checked_in'",
                         (tournament_id,)).fetchall()
    if not ready:
        raise ValueError("Live uchun kamida bitta check-in qilgan jamoa kerak")
    for e in ready:
        if not e["roster_locked"]:
            _lock_entry(tournament_id, e, fmt, actor_id)
    for e in conn.execute("SELECT team_id FROM es_tournament_entries WHERE tournament_id=? AND status='registered'",
                          (tournament_id,)).fetchall():
        conn.execute("UPDATE es_tournament_entries SET status='no_show' WHERE tournament_id=? AND team_id=?",
                     (tournament_id, e["team_id"]))
        _event(actor_id, "tournament", tournament_id, "team_no_show", {"team_id": e["team_id"], "auto": True})


def _require_results(tournament_id: int) -> None:
    rows = conn.execute("""SELECT p.status FROM v13_match_reports p JOIN es_round_matches m ON m.id=p.match_id
                           JOIN es_tournament_rounds r ON r.id=m.round_id WHERE r.tournament_id=?""",
                        (tournament_id,)).fetchall()
    if any(r["status"] == "pending" for r in rows):
        raise ValueError("Tasdiqlanmagan natija bor: avval tasdiqlang yoki rad eting")
    if not any(r["status"] == "approved" for r in rows):
        raise ValueError("Yakunlash uchun kamida bitta tasdiqlangan match natijasi kerak (yoki turnirni bekor qiling)")


def create_team(owner_id: int, name: str, *, tag="", captain_nickname=None, captain_user_id=None) -> int:
    name = _clean(name, 48, "Jamoa nomi")
    tag = " ".join(str(tag or "").split())[:8]
    captain_nickname = _clean(captain_nickname, 32, "Kapitan nikname") if captain_nickname else None
    v13_schema.ensure()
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
    v13_schema.ensure()
    with migrations.tx(conn):
        owned_team(team_id, actor_id)
        _roster_frozen(team_id)
        if user_id is not None and _in_team(team_id, user_id):
            raise ValueError("Bu foydalanuvchi jamoada allaqachon bor")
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


def _in_team(team_id: int, user_id: int) -> bool:
    return bool(conn.execute("SELECT 1 FROM es_team_members WHERE team_id=? AND user_id=? AND status='active'",
                             (team_id, user_id)).fetchone())


def _drop_member(team_id: int, row, actor_id: int, action: str) -> None:
    conn.execute("UPDATE es_team_members SET status=? WHERE id=?",
                 ("left" if action == "member_left" else "removed", row["id"]))
    if row["role"] == "captain":
        conn.execute("UPDATE es_teams SET captain_user_id=NULL WHERE id=?", (team_id,))
    _event(actor_id, "team", team_id, action, {"nickname": row["nickname"]})


def remove_member(team_id: int, member_id: int, actor_id: int) -> None:
    v13_schema.ensure()
    with migrations.tx(conn):
        owned_team(team_id, actor_id)
        _roster_frozen(team_id)
        row = conn.execute("SELECT * FROM es_team_members WHERE id=? AND team_id=? AND status='active'",
                           (member_id, team_id)).fetchone()
        if not row:
            raise ValueError("Faol o'yinchi topilmadi")
        _drop_member(team_id, row, actor_id, "member_removed")


def leave_team(team_id: int, user_id: int) -> None:
    v13_schema.ensure()
    with migrations.tx(conn):
        row = conn.execute("SELECT * FROM es_team_members WHERE team_id=? AND user_id=? AND status='active'",
                           (team_id, user_id)).fetchone()
        if not row:
            raise ValueError("Siz bu jamoada emassiz")
        _roster_frozen(team_id)
        _drop_member(team_id, row, user_id, "member_left")


def create_invite(team_id: int, actor_id: int, *, expires_at=None, max_uses=1) -> str:
    with migrations.tx(conn):
        owned_team(team_id, actor_id)
        if expires_at is None:
            expires_at = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        code = secrets.token_urlsafe(9)
        conn.execute("INSERT INTO es_team_invites(team_id,code,created_by,expires_at,max_uses) VALUES(?,?,?,?,?)",
                     (team_id, code, actor_id, expires_at, max(1, min(int(max_uses), 6))))
        _event(actor_id, "team", team_id, "invite_created", {"expires_at": expires_at})
        return code


def _live_invite(code: str, user_id: int):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    inv = conn.execute("SELECT * FROM es_team_invites WHERE code=? AND status='active'", (str(code),)).fetchone()
    if not inv or inv["uses"] >= inv["max_uses"] or (inv["expires_at"] and inv["expires_at"] < now):
        raise ValueError("Taklif havolasi yaroqsiz yoki muddati o'tgan")
    if conn.execute("SELECT 1 FROM v13_invite_declines WHERE invite_id=? AND user_id=?",
                    (inv["id"], user_id)).fetchone():
        raise ValueError("Siz bu taklifni rad etgansiz. Kapitandan yangi taklif so'rang")
    team = conn.execute("SELECT * FROM es_teams WHERE id=? AND status='active'", (inv["team_id"],)).fetchone()
    if not team:
        raise ValueError("Jamoa faol emas")
    return inv, team


def invite_info(code: str, user_id: int) -> dict:
    v13_schema.ensure()
    _, team = _live_invite(code, user_id)
    return dict(team)


def decline_invite(code: str, user_id: int) -> None:
    v13_schema.ensure()
    with migrations.tx(conn):
        inv, team = _live_invite(code, user_id)
        conn.execute("INSERT INTO v13_invite_declines(invite_id,user_id) VALUES(?,?)", (inv["id"], user_id))
        _event(user_id, "team", team["id"], "invite_declined")


def accept_invite(code: str, user_id: int, nickname: str) -> int:
    nickname = _clean(nickname, 32, "O'yinchi nickname")
    v13_schema.ensure()
    with migrations.tx(conn):
        inv, team = _live_invite(code, user_id)
        if _in_team(team["id"], user_id):
            raise ValueError("Siz bu jamoada allaqachon borsiz")
        _roster_frozen(team["id"])
        active = conn.execute("SELECT role FROM es_team_members WHERE team_id=? AND status='active'", (team["id"],)).fetchall()
        role = "player"
        if sum(r["role"] in {"captain", "player"} for r in active) >= 4:
            if sum(r["role"] == "substitute" for r in active) >= MAX_SUBSTITUTES:
                raise ValueError("Jamoa tarkibi to'lgan")
            role = "substitute"
        try:
            cur = conn.execute(
                "INSERT INTO es_team_members(team_id,user_id,nickname,role,status,added_by) VALUES(?,?,?,?,'active',?)",
                (team["id"], int(user_id), nickname, role, int(inv["created_by"])),
            )
        except Exception as exc:
            if "UNIQUE" in str(exc).upper():
                raise ValueError("Bu nickname jamoada allaqachon mavjud") from exc
            raise
        conn.execute("UPDATE es_team_invites SET uses=uses+1 WHERE id=?", (inv["id"],))
        conn.execute("UPDATE es_free_agents SET status='recruited',updated_at=CURRENT_TIMESTAMP WHERE user_id=?", (int(user_id),))
        _event(user_id, "team", team["id"], "invite_accepted", {"nickname": nickname, "role": role})
        return cur.lastrowid


def register_team(tournament_id: int, team_id: int, actor_id: int) -> int:
    v13_schema.ensure()
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (tournament_id,)).fetchone()
        team = conn.execute("SELECT * FROM es_teams WHERE id=? AND owner_id=? AND status='active'",
                            (team_id, actor_id)).fetchone()
        if not tour or not team:
            raise PermissionError("Turnir yoki jamoa topilmadi/ruxsat yo'q")
        if tour["status"] != "registration":
            raise ValueError("Turnir ro'yxatdan o'tish holatida emas")
        if _deadline_passed(tour):
            raise ValueError("Ro'yxatdan o'tish muddati tugagan")
        first = conn.execute("SELECT team_id FROM es_waitlist WHERE tournament_id=? AND status='waiting' "
                             "ORDER BY queue_no LIMIT 1", (tournament_id,)).fetchone()
        if first and first["team_id"] != team_id:
            raise ValueError("Kutish ro'yxatida navbat bor: avval navbatdagi jamoa qabul qilinadi")
        entry_id = _add_entry(tour, team_id)
        conn.execute("UPDATE es_waitlist SET status='promoted' WHERE tournament_id=? AND team_id=?",
                     (tournament_id, team_id))
        _event(actor_id, "tournament", tournament_id, "team_registered", {"team_id": team_id})
        return entry_id


def register_solo(tournament_id: int, user_id: int) -> int:
    """Solo turnir: o'yinchi profilidagi nickname bilan 1 kishilik jamoa orqali yoziladi."""
    v13_schema.ensure()
    tour = get_tournament(tournament_id)
    if not tour or tour["format"] != "solo":
        raise ValueError("Bu solo turnir emas")
    prof = get_profile(user_id)
    if not prof:
        raise ValueError("Avval profilingizda PUBG nickname kiriting")
    name = f"{prof['nickname']} [solo {int(user_id)}]"[:48]
    team = conn.execute("SELECT id FROM es_teams WHERE owner_id=? AND name=?", (user_id, name)).fetchone()
    if team:
        team_id = team["id"]
    else:
        team_id = create_team(user_id, name, captain_nickname=prof["nickname"], captain_user_id=int(user_id))
    return register_team(tournament_id, team_id, user_id)


def _lock_entry(tournament_id: int, entry, fmt: str, actor_id: int) -> None:
    roster = [dict(m) for m in members(entry["team_id"])]
    _starters(roster, fmt)
    _claim_players(tournament_id, entry["team_id"], roster)
    conn.execute("UPDATE es_tournament_entries SET roster_locked=1,roster_snapshot=? WHERE id=?",
                 (json.dumps(roster, ensure_ascii=False), entry["id"]))
    _event(actor_id, "tournament", tournament_id, "roster_locked", {"team_id": entry["team_id"]})


def lock_roster(tournament_id: int, team_id: int, actor_id: int) -> None:
    v13_schema.ensure()
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (tournament_id,)).fetchone()
        team = conn.execute("SELECT * FROM es_teams WHERE id=?", (team_id,)).fetchone()
        entry = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                             (tournament_id, team_id)).fetchone()
        if (not tour or not entry or not team
                or not (can_manage(actor_id, tour["owner_id"]) or actor_id == team["owner_id"])):
            raise PermissionError("Turnir/jamoa ro'yxati topilmadi yoki ruxsat yo'q")
        if tour["status"] not in {"check_in", "live"}:
            raise ValueError("Roster faqat check-in yoki live bosqichida lock qilinadi")
        if entry["roster_locked"] or entry["status"] not in {"registered", "checked_in"}:
            return
        _lock_entry(tournament_id, entry, tour["format"], actor_id)


def mark_no_show(tournament_id: int, team_id: int, actor_id: int) -> None:
    with migrations.tx(conn):
        tour = owned_tournament(tournament_id, actor_id)
        entry = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                             (tournament_id, team_id)).fetchone()
        if not entry or tour["status"] != "live" or entry["status"] == "withdrawn":
            raise PermissionError("No-show faqat turnir egasi tomonidan live bosqichida belgilanadi")
        conn.execute("UPDATE es_tournament_entries SET status='no_show' WHERE id=?", (entry["id"],))
        _event(actor_id, "tournament", tournament_id, "team_no_show", {"team_id": team_id})


def check_in_team(tournament_id: int, team_id: int, actor_id: int) -> None:
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (tournament_id,)).fetchone()
        team = conn.execute("SELECT * FROM es_teams WHERE id=?", (team_id,)).fetchone()
        entry = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                             (tournament_id, team_id)).fetchone()
        if not tour or not team or not entry or actor_id not in {team["owner_id"], team["captain_user_id"]}:
            raise PermissionError("Turnirga yozilgan jamoa topilmadi yoki ruxsat yo'q")
        if tour["status"] != "check_in":
            raise ValueError("Check-in faqat check_in bosqichida mumkin")
        if entry["status"] == "checked_in":
            raise ValueError("Jamoa allaqachon check-in qilgan")
        if entry["status"] != "registered":
            raise ValueError("Bu jamoa turnirda faol emas")
        conn.execute("UPDATE es_tournament_entries SET status='checked_in',checked_in_at=CURRENT_TIMESTAMP WHERE id=?",
                     (entry["id"],))
        _event(actor_id, "tournament", tournament_id, "team_checked_in", {"team_id": team_id})


def set_captain(team_id: int, member_id: int, actor_id: int) -> None:
    with migrations.tx(conn):
        team = owned_team(team_id, actor_id)
        _roster_frozen(team_id)
        member = conn.execute("SELECT * FROM es_team_members WHERE id=? AND team_id=? AND status='active'",
                              (member_id, team_id)).fetchone()
        if not member:
            raise PermissionError("Jamoa yoki faol o'yinchi topilmadi")
        old = conn.execute("SELECT id FROM es_team_members WHERE team_id=? AND role='captain' AND status='active'",
                           (team_id,)).fetchone()
        # zaxiradagi o'yinchi kapitan bo'lsa, eski kapitan uning o'rniga o'tadi (4 asosiy + 2 zaxira saqlanadi)
        demote = "substitute" if member["role"] == "substitute" else "player"
        if old and old["id"] != member_id:
            conn.execute("UPDATE es_team_members SET role=? WHERE id=?", (demote, old["id"]))
        elif not old and member["role"] == "substitute":
            if conn.execute("SELECT COUNT(*) FROM es_team_members WHERE team_id=? AND status='active' AND role='player'",
                            (team_id,)).fetchone()[0] >= 4:
                raise ValueError("Asosiy tarkib to'lgan")
        conn.execute("UPDATE es_team_members SET role='captain' WHERE id=?", (member_id,))
        conn.execute("UPDATE es_teams SET captain_user_id=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (member["user_id"], team_id))
        _event(actor_id, "team", team_id, "captain_changed", {"nickname": member["nickname"]})


def set_rules(tournament_id: int, actor_id: int, rules: dict) -> int:
    _validate_rules(rules)
    with migrations.tx(conn):
        if owned_tournament(tournament_id, actor_id)["status"] in {"completed", "cancelled"}:
            raise ValueError("Yakunlangan turnir reglamenti o'zgartirilmaydi")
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
        tour = owned_tournament(tournament_id, actor_id)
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
    v13_schema.ensure()
    with migrations.tx(conn):
        tour = conn.execute("SELECT * FROM es_tournaments WHERE id=?", (tournament_id,)).fetchone()
        team = conn.execute("SELECT * FROM es_teams WHERE id=? AND owner_id=? AND status='active'", (team_id, actor_id)).fetchone()
        if not tour or not team:
            raise PermissionError("Turnir yoki jamoa topilmadi/ruxsat yo'q")
        if tour["status"] != "registration" or _deadline_passed(tour):
            raise ValueError("Kutish ro'yxati faqat ochiq registration bosqichida")
        if conn.execute("SELECT 1 FROM es_tournament_entries WHERE tournament_id=? AND team_id=? AND status!='withdrawn'",
                        (tournament_id, team_id)).fetchone():
            raise ValueError("Jamoa allaqachon ro'yxatdan o'tgan")
        waiting = conn.execute("SELECT 1 FROM es_waitlist WHERE tournament_id=? AND status='waiting'",
                               (tournament_id,)).fetchone()
        if _active_count(tournament_id) < tour["max_teams"] and not waiting:
            raise ValueError("Bo'sh slot bor: to'g'ridan-to'g'ri ro'yxatdan o'ting")
        _starters([dict(m) for m in members(team_id)], tour["format"])
        old = conn.execute("SELECT * FROM es_waitlist WHERE tournament_id=? AND team_id=?",
                           (tournament_id, team_id)).fetchone()
        if old and old["status"] == "waiting":
            raise ValueError("Jamoa kutish ro'yxatida allaqachon bor")
        queue_no = conn.execute("SELECT COALESCE(MAX(queue_no),0)+1 FROM es_waitlist WHERE tournament_id=?",
                                (tournament_id,)).fetchone()[0]
        if old:
            conn.execute("UPDATE es_waitlist SET status='waiting',queue_no=? WHERE id=?", (queue_no, old["id"]))
            row_id = old["id"]
        else:
            row_id = conn.execute("INSERT INTO es_waitlist(tournament_id,team_id,queue_no) VALUES(?,?,?)",
                                  (tournament_id, team_id, queue_no)).lastrowid
        _event(actor_id, "tournament", tournament_id, "team_waitlisted", {"team_id": team_id, "queue_no": queue_no})
        return row_id


def withdraw_entry(tournament_id: int, team_id: int, actor_id: int) -> None:
    v13_schema.ensure()
    with migrations.tx(conn):
        team = conn.execute("SELECT id FROM es_teams WHERE id=? AND owner_id=?", (team_id, actor_id)).fetchone()
        entry = conn.execute("SELECT * FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                             (tournament_id, team_id)).fetchone()
        tour = conn.execute("SELECT status FROM es_tournaments WHERE id=?", (tournament_id,)).fetchone()
        if not team or not entry or entry["status"] == "withdrawn":
            raise PermissionError("Turnir yozuvi topilmadi yoki ruxsat yo'q")
        if tour["status"] not in {"registration", "check_in"}:
            raise ValueError("Bu bosqichda turnirdan chiqib bo'lmaydi")
        if entry["roster_locked"]:
            raise ValueError("Roster lock qilingan; bekor qilish uchun turnir tashkilotchisiga murojaat qiling")
        conn.execute("UPDATE es_tournament_entries SET status='withdrawn' WHERE id=?", (entry["id"],))
        _release_players(tournament_id, team_id)
        _event(actor_id, "tournament", tournament_id, "team_withdrawn", {"team_id": team_id})


def promote_waitlist(tournament_id: int, actor_id: int) -> int | None:
    """Tashkilotchi navbatdagi yaroqli jamoani bo'sh slotga oladi."""
    v13_schema.ensure()
    with migrations.tx(conn):
        tour = owned_tournament(tournament_id, actor_id)
        if tour["status"] != "registration":
            raise PermissionError("Turnir egasi bo'lish va registration holati talab qilinadi")
        if _active_count(tournament_id) >= tour["max_teams"]:
            raise ValueError("Hozir bo'sh slot yo'q")
        waits = conn.execute("SELECT * FROM es_waitlist WHERE tournament_id=? AND status='waiting' ORDER BY queue_no",
                             (tournament_id,)).fetchall()
        for wait in waits:
            conn.execute("SAVEPOINT v13_promote")
            try:
                _add_entry(tour, wait["team_id"])
            except ValueError as exc:
                conn.execute("ROLLBACK TO v13_promote")
                conn.execute("RELEASE v13_promote")
                conn.execute("UPDATE es_waitlist SET status='invalid' WHERE id=?", (wait["id"],))
                _event(actor_id, "tournament", tournament_id, "waitlist_invalid",
                       {"team_id": wait["team_id"], "reason": str(exc)})
                continue
            conn.execute("RELEASE v13_promote")
            conn.execute("UPDATE es_waitlist SET status='promoted' WHERE id=?", (wait["id"],))
            _event(actor_id, "tournament", tournament_id, "waitlist_promoted", {"team_id": wait["team_id"]})
            return wait["team_id"]
        return None


def create_round(tournament_id: int, actor_id: int, round_no: int, title="") -> int:
    with migrations.tx(conn):
        tour = owned_tournament(tournament_id, actor_id)
        if tour["status"] not in {"check_in", "live"}:
            raise PermissionError("Round faqat turnir egasi uchun check-in/live bosqichida yaratiladi")
        if not 1 <= int(round_no) <= 100:
            raise ValueError("Round raqami 1-100 oralig'ida")
        if conn.execute("SELECT 1 FROM es_tournament_rounds WHERE tournament_id=? AND round_no=?",
                        (tournament_id, int(round_no))).fetchone():
            raise ValueError("Bu round raqami mavjud")
        cur = conn.execute("INSERT INTO es_tournament_rounds(tournament_id,round_no,title) VALUES(?,?,?)",
                           (tournament_id, int(round_no), str(title)[:60]))
        _event(actor_id, "tournament", tournament_id, "round_created", {"round_no": round_no})
        return cur.lastrowid


def create_round_match(round_id: int, actor_id: int, match_no: int, *, map_name="Erangel", starts_at=None) -> int:
    with migrations.tx(conn):
        row = conn.execute("""SELECT r.*,t.owner_id,t.status AS tournament_status FROM es_tournament_rounds r
                              JOIN es_tournaments t ON t.id=r.tournament_id WHERE r.id=?""", (round_id,)).fetchone()
        if not row or not can_manage(actor_id, row["owner_id"]) or row["tournament_status"] not in {"check_in", "live"}:
            raise PermissionError("Round topilmadi yoki ruxsat yo'q")
        if not 1 <= int(match_no) <= 100:
            raise ValueError("Match raqami 1-100 oralig'ida")
        starts_at = parse_when(starts_at)
        if conn.execute("SELECT 1 FROM es_round_matches WHERE round_id=? AND match_no=?",
                        (round_id, int(match_no))).fetchone():
            raise ValueError("Bu match raqami mavjud")
        cur = conn.execute("INSERT INTO es_round_matches(round_id,match_no,map_name,starts_at) VALUES(?,?,?,?)",
                           (round_id, int(match_no), _clean(map_name, 32, "Xarita"), starts_at))
        _event(actor_id, "round", round_id, "match_created", {"match_no": match_no})
        return cur.lastrowid


def assign_room_slot(match_id: int, team_id: int, slot_no: int, actor_id: int, *, room_id="", room_password="") -> int:
    with migrations.tx(conn):
        match = get_match(match_id)
        if not match or not can_manage(actor_id, match["owner_id"]):
            raise PermissionError("Match topilmadi yoki ruxsat yo'q")
        if match["tournament_status"] in {"completed", "cancelled"}:
            raise ValueError("Turnir yopilgan")
        entry = conn.execute("SELECT 1 FROM es_tournament_entries WHERE tournament_id=? AND team_id=? "
                             "AND status IN ('registered','checked_in')",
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
        _write_room(match_id, room_id, room_password)
        _event(actor_id, "match", match_id, "room_slot_assigned", {"team_id": team_id, "slot_no": slot_no})
        return cur.lastrowid


def _write_room(match_id: int, room_id, room_password) -> None:
    """Bo'sh qiymat mavjud Room ID/parolni o'chirib yubormaydi."""
    conn.execute("UPDATE es_round_matches SET room_id=COALESCE(NULLIF(?,''),room_id),"
                 "room_password=COALESCE(NULLIF(?,''),room_password) WHERE id=?",
                 (str(room_id)[:64], str(room_password)[:64], match_id))


def set_room(match_id: int, actor_id: int, room_id: str, room_password: str = "") -> None:
    with migrations.tx(conn):
        match = get_match(match_id)
        if not match or not can_manage(actor_id, match["owner_id"]):
            raise PermissionError("Match topilmadi yoki ruxsat yo'q")
        if match["tournament_status"] in {"completed", "cancelled"}:
            raise ValueError("Turnir yopilgan")
        _write_room(match_id, _clean(room_id, 64, "Room ID"), room_password)
        _event(actor_id, "match", match_id, "room_set")


def auto_assign_slots(match_id: int, actor_id: int) -> int:
    """Faol jamoalarga bo'sh slot raqamlarini tartib bilan beradi."""
    with migrations.tx(conn):
        match = get_match(match_id)
        if not match or not can_manage(actor_id, match["owner_id"]):
            raise PermissionError("Match topilmadi yoki ruxsat yo'q")
        if match["tournament_status"] not in {"check_in", "live"}:
            raise ValueError("Slotlar check-in/live bosqichida beriladi")
        status = "checked_in"
        teams = conn.execute("SELECT team_id FROM es_tournament_entries WHERE tournament_id=? AND status=? "
                             "AND team_id NOT IN (SELECT team_id FROM es_room_assignments WHERE match_id=?) ORDER BY id",
                             (match["tournament_id"], status, match_id)).fetchall()
        used = {r[0] for r in conn.execute("SELECT slot_no FROM es_room_assignments WHERE match_id=?", (match_id,))}
        free = (n for n in range(1, 101) if n not in used)
        for row in teams:
            conn.execute("INSERT INTO es_room_assignments(match_id,team_id,slot_no) VALUES(?,?,?)",
                         (match_id, row["team_id"], next(free)))
        _event(actor_id, "match", match_id, "slots_assigned", {"count": len(teams)})
        return len(teams)


def get_match(match_id: int):
    return conn.execute("""SELECT m.*,r.tournament_id,r.round_no,t.owner_id,t.status AS tournament_status,t.format
                           FROM es_round_matches m JOIN es_tournament_rounds r ON r.id=m.round_id
                           JOIN es_tournaments t ON t.id=r.tournament_id WHERE m.id=?""", (int(match_id),)).fetchone()


def my_room(match_id: int, user_id: int) -> dict:
    """Room ma'lumoti faqat shu matchga biriktirilgan jamoa a'zosiga (yoki tashkilotchiga)."""
    v13_schema.ensure()
    match = get_match(match_id)
    if not match:
        raise PermissionError("Match topilmadi")
    slot = conn.execute("""SELECT a.slot_no FROM es_room_assignments a JOIN es_tournament_entries e
                             ON e.tournament_id=? AND e.team_id=a.team_id AND e.status IN ('registered','checked_in')
                           JOIN es_teams t ON t.id=a.team_id
                           WHERE a.match_id=? AND (t.owner_id=? OR EXISTS(SELECT 1 FROM v13_entry_players p
                             WHERE p.tournament_id=e.tournament_id AND p.team_id=a.team_id AND p.user_id=?))""",
                        (match["tournament_id"], match_id, user_id, user_id)).fetchone()
    if not slot and not can_manage(user_id, match["owner_id"]):
        raise PermissionError("Siz bu matchga biriktirilmagansiz")
    return {"slot": slot["slot_no"] if slot else None, "room_id": match["room_id"],
            "password": match["room_password"]}


# ---------- profil va ro'yxatlar ----------

def set_profile(user_id: int, nickname: str) -> None:
    nickname = _clean(nickname, 32, "PUBG nickname")
    v13_schema.ensure()
    with migrations.tx(conn):
        conn.execute("INSERT INTO v13_player_profiles(user_id,nickname) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE "
                     "SET nickname=excluded.nickname,updated_at=CURRENT_TIMESTAMP", (int(user_id), nickname))
        _event(user_id, "player", user_id, "nickname_set", {"nickname": nickname})


def get_profile(user_id: int):
    v13_schema.ensure()
    return conn.execute("SELECT * FROM v13_player_profiles WHERE user_id=?", (int(user_id),)).fetchone()


def team_history(user_id: int, limit=10):
    v13_schema.ensure()
    return conn.execute("""SELECT x.*,t.name FROM v13_team_transfers x JOIN es_teams t ON t.id=x.team_id
                           WHERE x.user_id=? ORDER BY x.id DESC LIMIT ?""", (user_id, limit)).fetchall()


def transfers(team_id: int, limit=15):
    v13_schema.ensure()
    return conn.execute("SELECT * FROM v13_team_transfers WHERE team_id=? ORDER BY id DESC LIMIT ?",
                        (team_id, limit)).fetchall()


def my_teams(user_id: int, limit=30):
    """Egalik qiladigan yoki a'zo bo'lgan jamoalar."""
    return conn.execute(
        """SELECT t.*, (SELECT COUNT(*) FROM es_team_members x WHERE x.team_id=t.id AND x.status='active') AS active_members
           FROM es_teams t WHERE t.owner_id=? OR EXISTS(SELECT 1 FROM es_team_members m WHERE m.team_id=t.id
           AND m.user_id=? AND m.status='active') ORDER BY t.id DESC LIMIT ?""", (user_id, user_id, limit)).fetchall()


def open_tournaments(limit=20):
    """Hamma ko'ra oladigan turnirlar (draft ko'rinmaydi)."""
    return conn.execute("SELECT * FROM es_tournaments WHERE status IN ('registration','check_in','live','review',"
                        "'completed') ORDER BY CASE status WHEN 'registration' THEN 0 WHEN 'completed' THEN 2 ELSE 1 END,"
                        " id DESC LIMIT ?", (limit,)).fetchall()


def entries(tournament_id: int):
    return conn.execute("""SELECT e.*,t.name,t.owner_id AS team_owner,t.captain_user_id FROM es_tournament_entries e
                           JOIN es_teams t ON t.id=e.team_id WHERE e.tournament_id=? ORDER BY e.id""",
                        (tournament_id,)).fetchall()


def rounds(tournament_id: int):
    return conn.execute("SELECT * FROM es_tournament_rounds WHERE tournament_id=? ORDER BY round_no",
                        (tournament_id,)).fetchall()


def matches(tournament_id: int):
    return conn.execute("""SELECT m.*,r.round_no FROM es_round_matches m JOIN es_tournament_rounds r ON r.id=m.round_id
                           WHERE r.tournament_id=? ORDER BY r.round_no,m.match_no""", (tournament_id,)).fetchall()


def set_team_tag(team_id: int, actor_id: int, tag: str) -> None:
    tag = _clean(tag, 8, "Tag")
    with migrations.tx(conn):
        owned_team(team_id, actor_id)
        conn.execute("UPDATE es_teams SET tag=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (tag, team_id))
        _event(actor_id, "team", team_id, "tag_set", {"tag": tag})


def set_team_logo(team_id: int, actor_id: int, file_id: str) -> None:
    with migrations.tx(conn):
        owned_team(team_id, actor_id)
        conn.execute("UPDATE es_teams SET logo_file_id=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                     (str(file_id)[:256], team_id))
        _event(actor_id, "team", team_id, "logo_set")


def free_agent_register(user_id: int, nickname: str, *, position="", language="", contact_consent=False) -> None:
    nickname = _clean(nickname, 32, "PUBG nickname")
    position = str(position or "")[:32]
    language = str(language or "")[:32]
    conn.execute("INSERT INTO es_events(actor_id,entity_type,entity_id,action) VALUES(?,'player',?,'free_agent_saved')",
                 (int(user_id), int(user_id)))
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
