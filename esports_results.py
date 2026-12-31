"""Match natijalari, tasdiqlash, leaderboard va o'yinchi statistikasi (V13).

Reyting HECH QAYERDA saqlanmaydi: har so'rovda faqat 'approved' natijalardan qayta hisoblanadi,
shuning uchun natija tahrirlansa yoki rad etilsa leaderboard o'zi to'g'ri bo'ladi.
Kiritilmagan ma'lumot (o'yinchi killari, o'limlar, K/D) taxmin qilinmaydi.
"""
import json

import esports_db as E
import migrations
import v13_schema
from common import ADMIN_IDS

conn = E.conn
DEFAULT_PLACE = [10, 6, 5, 4, 3, 2, 1, 1]
DEFAULT_TIE = ["total", "wins", "placement", "last_match"]
FORMAT_HELP = ("Har jamoa alohida qatorda:\n<code>SLOT; O'RIN; Nick1=4, Nick2=1</code>\n"
               "yoki faqat jamoa killari: <code>SLOT; O'RIN; 7</code>\n"
               "MVP (ixtiyoriy): <code>mvp: Nick1</code>")


def parse_result_text(match_id: int, text: str):
    """(rows, mvp). rows: [{team_id, placement, kills, players:[(nick,kills)]}]. Slot -> jamoa: room assignment."""
    slots = {r["slot_no"]: r["team_id"] for r in conn.execute(
        "SELECT slot_no,team_id FROM es_room_assignments WHERE match_id=?", (match_id,))}
    if not slots:
        raise ValueError("Avval jamoalarga room slot biriktiring")
    rows, mvp = [], None
    for num, line in enumerate(str(text or "").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if line.lower().startswith("mvp:"):
            mvp = line[4:].strip() or None
            continue
        parts = [p.strip() for p in line.split(";", 2)]
        if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit() or not parts[2]:
            raise ValueError(f"{num}-qator formati noto'g'ri")
        slot = int(parts[0])
        if slot not in slots:
            raise ValueError(f"{num}-qator: slot {slot} hech bir jamoaga biriktirilmagan")
        players = []
        if parts[2].isdigit():
            kills = int(parts[2])
        else:
            for item in parts[2].split(","):
                nick, sep, k = item.rpartition("=")
                if not sep or not nick.strip() or not k.strip().isdigit():
                    raise ValueError(f"{num}-qator: o'yinchi 'Nick=kill' ko'rinishida yozilsin")
                players.append((" ".join(nick.split()), int(k)))
            kills = sum(k for _, k in players)
        rows.append({"team_id": slots[slot], "placement": int(parts[1]), "kills": kills, "players": players})
    return rows, mvp


def _need_manager(match_id: int, actor_id: int):
    match = E.get_match(match_id)
    if not match or not E.can_manage(actor_id, match["owner_id"]):
        raise PermissionError("Match topilmadi yoki ruxsat yo'q")
    return match


def submit_result(match_id: int, actor_id: int, rows, mvp: str | None = None) -> int:
    """Natijani 'pending' holatda yozadi (avvalgisini almashtiradi). Qaytadi: revision."""
    v13_schema.ensure()
    with migrations.tx(conn):
        match = _need_manager(match_id, actor_id)
        if match["tournament_status"] not in {"live", "review"}:
            raise ValueError("Natija faqat live/review bosqichida kiritiladi")
        if not rows:
            raise ValueError("Natija bo'sh")
        if len({r["team_id"] for r in rows}) != len(rows) or len({r["placement"] for r in rows}) != len(rows):
            raise ValueError("Jamoa yoki o'rin takrorlangan")
        size = E.FORMATS[match["format"]]
        seen, player_rows, mvp_key = set(), [], v13_schema.player_key(mvp) if mvp else None
        for r in rows:
            if not 1 <= r["placement"] <= 100 or not 0 <= r["kills"] <= 200:
                raise ValueError("O'rin 1-100, kill 0-200 oralig'ida")
            entry = conn.execute("SELECT status FROM es_tournament_entries WHERE tournament_id=? AND team_id=?",
                                 (match["tournament_id"], r["team_id"])).fetchone()
            if not entry or entry["status"] != "checked_in":
                raise ValueError("Faqat check-in qilgan (no-show bo'lmagan) jamoa natijasi qabul qilinadi")
            players = r.get("players") or []
            if len(players) > size:
                raise ValueError(f"{match['format']} matchida jamoadan ko'pi bilan {size} o'yinchi qatnashadi")
            roster = {p["player_key"]: p for p in conn.execute(
                "SELECT * FROM v13_entry_players WHERE tournament_id=? AND team_id=?",
                (match["tournament_id"], r["team_id"]))}
            for nick, kills in players:
                key = v13_schema.player_key(nick)
                if key not in roster:
                    raise ValueError(f"{nick} bu jamoaning lock qilingan rosterida yo'q")
                if key in seen:
                    raise ValueError(f"{nick} ikki marta kiritilgan")
                if not 0 <= kills <= 100:
                    raise ValueError("O'yinchi kill soni 0-100 oralig'ida")
                seen.add(key)
                player_rows.append((match_id, r["team_id"], key, roster[key]["user_id"], roster[key]["nickname"],
                                    kills, int(key == mvp_key)))
        if mvp_key and mvp_key not in seen:
            raise ValueError("MVP natijada yozilgan o'yinchilardan biri bo'lishi kerak")
        old = conn.execute("SELECT revision FROM v13_match_reports WHERE match_id=?", (match_id,)).fetchone()
        rev = (old["revision"] if old else 0) + 1
        conn.execute("INSERT INTO v13_match_reports(match_id,status,revision,submitted_by) VALUES(?,'pending',?,?) "
                     "ON CONFLICT(match_id) DO UPDATE SET status='pending',revision=excluded.revision,"
                     "submitted_by=excluded.submitted_by,decided_by=NULL,updated_at=CURRENT_TIMESTAMP",
                     (match_id, rev, actor_id))
        conn.execute("DELETE FROM v13_team_results WHERE match_id=?", (match_id,))
        conn.execute("DELETE FROM v13_player_results WHERE match_id=?", (match_id,))
        for r in rows:
            conn.execute("INSERT INTO v13_team_results VALUES(?,?,?,?)",
                         (match_id, r["team_id"], r["placement"], r["kills"]))
        conn.executemany("INSERT INTO v13_player_results VALUES(?,?,?,?,?,?,?)", player_rows)
        conn.execute("INSERT INTO v13_result_revisions(match_id,revision,actor_id,payload_json) VALUES(?,?,?,?)",
                     (match_id, rev, actor_id, json.dumps({"rows": rows, "mvp": mvp}, ensure_ascii=False)))
        conn.execute("UPDATE es_round_matches SET status='review' WHERE id=?", (match_id,))
        E._event(actor_id, "match", match_id, "result_submitted", {"revision": rev})
        return rev


def decide_result(match_id: int, actor_id: int, revision: int, approve: bool) -> None:
    """Faqat ko'rilgan reviziya tasdiqlanadi (eskirgan tugma yangi natijani tasdiqlab yubormaydi)."""
    v13_schema.ensure()
    with migrations.tx(conn):
        match = _need_manager(match_id, actor_id)
        if match["tournament_status"] not in {"live", "review"}:
            raise ValueError("Turnir bu bosqichda natijani o'zgartirmaydi")
        status = "approved" if approve else "rejected"
        n = conn.execute("UPDATE v13_match_reports SET status=?,decided_by=?,updated_at=CURRENT_TIMESTAMP "
                         "WHERE match_id=? AND revision=? AND status!=?",
                         (status, actor_id, match_id, revision, status)).rowcount
        if not n:
            raise ValueError("Natija o'zgargan yoki allaqachon shu holatda")
        conn.execute("UPDATE es_round_matches SET status=? WHERE id=?", (status, match_id))
        E._event(actor_id, "match", match_id, "result_" + status, {"revision": revision})


def get_report(match_id: int):
    v13_schema.ensure()
    head = conn.execute("SELECT * FROM v13_match_reports WHERE match_id=?", (match_id,)).fetchone()
    if not head:
        return None, [], []
    teams = conn.execute("SELECT r.*,t.name FROM v13_team_results r JOIN es_teams t ON t.id=r.team_id "
                         "WHERE match_id=? ORDER BY placement", (match_id,)).fetchall()
    players = conn.execute("SELECT * FROM v13_player_results WHERE match_id=? ORDER BY kills DESC", (match_id,)).fetchall()
    return head, teams, players


# ---------- leaderboard ----------

_APPROVED = """FROM v13_team_results r
    JOIN v13_match_reports p ON p.match_id=r.match_id AND p.status='approved'
    JOIN es_round_matches m ON m.id=r.match_id
    JOIN es_tournament_rounds rd ON rd.id=m.round_id
    JOIN es_tournaments t ON t.id=rd.tournament_id AND t.status!='cancelled'
    JOIN es_teams tm ON tm.id=r.team_id"""


def _points(rules: dict, placement: int, kills: int):
    place = rules.get("place", DEFAULT_PLACE)
    pp = place[placement - 1] if placement <= len(place) else 0
    return pp, kills * rules.get("kill", 1)


def _aggregate(rows):
    teams = {}
    for r in rows:
        rules = json.loads(r["rules_json"] or "{}")
        pp, kp = _points(rules, r["placement"], r["kills"])
        a = teams.setdefault(r["team_id"], {"team_id": r["team_id"], "name": r["name"], "matches": 0, "wins": 0,
                                            "kills": 0, "placement": 0, "kill_points": 0, "total": 0,
                                            "last": (0, 0, 999)})
        a["matches"] += 1
        a["wins"] += r["placement"] == 1
        a["kills"] += r["kills"]
        a["placement"] += pp
        a["kill_points"] += kp
        a["total"] += pp + kp
        order = (r["round_no"], r["match_no"])
        if order >= a["last"][:2]:
            a["last"] = (*order, r["placement"])
    return list(teams.values())


def _sorted(items, tie):
    keys = {"total": lambda a: -a["total"], "wins": lambda a: -a["wins"], "placement": lambda a: -a["placement"],
            "last_match": lambda a: a["last"][2], "slot": lambda a: a["team_id"]}
    order = ["total"] + [k for k in tie if k != "total"]
    return sorted(items, key=lambda a: tuple(keys[k](a) for k in order) + (-a["kills"], a["team_id"]))


def tournament_leaderboard(tournament_id: int):
    v13_schema.ensure()
    tour = E.get_tournament(tournament_id)
    if not tour:
        raise ValueError("Turnir topilmadi")
    rows = conn.execute(f"SELECT r.*,tm.name,t.rules_json,rd.round_no,m.match_no {_APPROVED} WHERE t.id=?",
                        (tournament_id,)).fetchall()
    return _sorted(_aggregate(rows), tour["rules"].get("tie_break", DEFAULT_TIE))


def _official_owners():
    ids = set(ADMIN_IDS) | {r[0] for r in conn.execute("SELECT id FROM users WHERE role='admin'")}
    return sorted(ids)


def team_rating(limit=20):
    """Umumiy jamoa reytingi: faqat admin o'tkazgan (rasmiy) turnirlar, soxta turnir bilan oshirib bo'lmaydi."""
    v13_schema.ensure()
    owners = _official_owners()
    if not owners:
        return []
    q = ",".join("?" * len(owners))
    rows = conn.execute(f"SELECT r.*,tm.name,t.rules_json,t.id AS round_no,m.id AS match_no {_APPROVED} "
                        f"WHERE t.owner_id IN ({q})", owners).fetchall()
    return _sorted(_aggregate(rows), DEFAULT_TIE)[:limit]


def player_table(tournament_id: int | None = None, limit=20):
    """O'yinchi reytingi: kill, MVP, matchlar. tournament_id yo'q bo'lsa faqat rasmiy turnirlar."""
    v13_schema.ensure()
    if tournament_id is not None:
        where, args = "t.id=?", [tournament_id]
    else:
        owners = _official_owners()
        if not owners:
            return []
        where, args = f"t.owner_id IN ({','.join('?' * len(owners))})", owners
    return conn.execute(f"""SELECT MAX(x.nickname) AS nickname, x.user_id, COUNT(*) AS matches, SUM(x.kills) AS kills,
            SUM(x.mvp) AS mvp
        FROM v13_player_results x
        JOIN v13_match_reports p ON p.match_id=x.match_id AND p.status='approved'
        JOIN es_round_matches m ON m.id=x.match_id JOIN es_tournament_rounds rd ON rd.id=m.round_id
        JOIN es_tournaments t ON t.id=rd.tournament_id AND t.status!='cancelled'
        WHERE {where} GROUP BY COALESCE(CAST(x.user_id AS TEXT),'n:'||x.player_key)
        ORDER BY kills DESC, mvp DESC, matches ASC, nickname LIMIT ?""", (*args, limit)).fetchall()


def player_stats(user_id: int) -> dict:
    v13_schema.ensure()
    base = """FROM v13_player_results x
        JOIN v13_match_reports p ON p.match_id=x.match_id AND p.status='approved'
        JOIN es_round_matches m ON m.id=x.match_id JOIN es_tournament_rounds rd ON rd.id=m.round_id
        JOIN es_tournaments t ON t.id=rd.tournament_id AND t.status!='cancelled'
        JOIN v13_team_results r ON r.match_id=x.match_id AND r.team_id=x.team_id
        JOIN es_teams tm ON tm.id=x.team_id WHERE x.user_id=?"""
    agg = conn.execute(f"SELECT COUNT(*) AS matches, SUM(x.kills) AS kills, SUM(x.mvp) AS mvp, "
                       f"SUM(r.placement=1) AS wins, AVG(r.placement) AS avg_place {base}", (user_id,)).fetchone()
    history = conn.execute(f"SELECT t.title,rd.round_no,m.match_no,tm.name,r.placement,x.kills,x.mvp {base} "
                           "ORDER BY x.rowid DESC LIMIT 8", (user_id,)).fetchall()
    return {**dict(agg), "history": history}
