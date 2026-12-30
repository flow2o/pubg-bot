"""Pts hisoblagich uchun baza jadvallari va so'rovlar (turnir, jamoa, o'yin, bonus/jarima)."""
from contextlib import nullcontext

import db
import ptscalc

conn = db.conn


def init() -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS t_tournaments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            host TEXT NOT NULL DEFAULT '',
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS t_teams(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tid INTEGER NOT NULL,
            slot INTEGER NOT NULL,
            name TEXT NOT NULL,
            UNIQUE(tid, slot)
        );
        CREATE TABLE IF NOT EXISTS t_matches(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tid INTEGER NOT NULL,
            num INTEGER NOT NULL,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS t_results(
            match_id INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            place INTEGER NOT NULL,
            kills INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(match_id, team_id)
        );
        CREATE TABLE IF NOT EXISTS t_adjust(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tid INTEGER NOT NULL,
            team_id INTEGER NOT NULL,
            delta INTEGER NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS t_roster(
            tid INTEGER NOT NULL,
            slot INTEGER NOT NULL,
            players TEXT NOT NULL DEFAULT '[]',
            PRIMARY KEY(tid, slot)
        );
        CREATE TABLE IF NOT EXISTS t_players(
            tid INTEGER NOT NULL,
            num INTEGER NOT NULL,
            slot INTEGER NOT NULL DEFAULT 0,
            name TEXT NOT NULL,
            kills INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS t_pending(
            user_id INTEGER NOT NULL,
            tid INTEGER NOT NULL,
            data TEXT NOT NULL,
            updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(user_id, tid)
        );
        CREATE TABLE IF NOT EXISTS t_shots(
            tid INTEGER NOT NULL,
            num INTEGER NOT NULL,
            sha TEXT NOT NULL,
            PRIMARY KEY(tid, num, sha)
        );
        CREATE INDEX IF NOT EXISTS i_players_tid ON t_players(tid, num);
        """
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(t_tournaments)")}
    if "total" not in cols:
        conn.execute("ALTER TABLE t_tournaments ADD COLUMN total INTEGER NOT NULL DEFAULT 4")
    conn.commit()


# ---------- turnirlar ----------

def create_tournament(uid: int, title: str, host: str) -> int:
    cur = conn.execute(
        "INSERT INTO t_tournaments(user_id, title, host) VALUES(?, ?, ?)", (uid, title, host)
    )
    conn.commit()
    return cur.lastrowid


def get_tournament(tid: int):
    return conn.execute("SELECT * FROM t_tournaments WHERE id=?", (tid,)).fetchone()


def list_tournaments(uid: int, limit: int = 20):
    return conn.execute(
        """SELECT t.*, (SELECT COUNT(*) FROM t_matches m WHERE m.tid=t.id) AS matches
           FROM t_tournaments t WHERE t.user_id=? ORDER BY t.id DESC LIMIT ?""",
        (uid, limit),
    ).fetchall()


def set_total(tid: int, total: int) -> None:
    conn.execute("UPDATE t_tournaments SET total=? WHERE id=?", (total, tid))
    conn.commit()


def delete_tournament(tid: int) -> None:
    conn.execute("DELETE FROM t_roster WHERE tid=?", (tid,))
    conn.execute("DELETE FROM t_players WHERE tid=?", (tid,))
    conn.execute("DELETE FROM t_pending WHERE tid=?", (tid,))
    conn.execute("DELETE FROM t_shots WHERE tid=?", (tid,))
    conn.execute("DELETE FROM t_results WHERE match_id IN (SELECT id FROM t_matches WHERE tid=?)", (tid,))
    conn.execute("DELETE FROM t_matches WHERE tid=?", (tid,))
    conn.execute("DELETE FROM t_adjust WHERE tid=?", (tid,))
    conn.execute("DELETE FROM t_teams WHERE tid=?", (tid,))
    conn.execute("DELETE FROM t_tournaments WHERE id=?", (tid,))
    conn.commit()


# ---------- jamoalar ----------

def teams(tid: int):
    return conn.execute("SELECT * FROM t_teams WHERE tid=? ORDER BY slot", (tid,)).fetchall()


def get_team(team_id: int):
    return conn.execute("SELECT * FROM t_teams WHERE id=?", (team_id,)).fetchone()


def team_by_slot(tid: int, slot: int):
    return conn.execute("SELECT * FROM t_teams WHERE tid=? AND slot=?", (tid, slot)).fetchone()


def set_team(tid: int, slot: int, name: str) -> int:
    """Slotga jamoa qo'yadi (band bo'lsa nomini almashtiradi, ID saqlanadi)."""
    row = team_by_slot(tid, slot)
    if row:
        conn.execute("UPDATE t_teams SET name=? WHERE id=?", (name, row["id"]))
        conn.commit()
        return row["id"]
    cur = conn.execute("INSERT INTO t_teams(tid, slot, name) VALUES(?, ?, ?)", (tid, slot, name))
    conn.commit()
    return cur.lastrowid


def rename_team(team_id: int, name: str) -> None:
    conn.execute("UPDATE t_teams SET name=? WHERE id=?", (name, team_id))
    conn.commit()


def delete_team(team_id: int) -> None:
    conn.execute("DELETE FROM t_results WHERE team_id=?", (team_id,))
    conn.execute("DELETE FROM t_adjust WHERE team_id=?", (team_id,))
    conn.execute("DELETE FROM t_teams WHERE id=?", (team_id,))
    conn.commit()


# ---------- o'yinlar ----------

def matches(tid: int):
    return conn.execute("SELECT * FROM t_matches WHERE tid=? ORDER BY num", (tid,)).fetchall()


def get_match(mid: int):
    return conn.execute("SELECT * FROM t_matches WHERE id=?", (mid,)).fetchone()


def next_match_num(tid: int) -> int:
    row = conn.execute("SELECT MAX(num) AS m FROM t_matches WHERE tid=?", (tid,)).fetchone()
    return (row["m"] or 0) + 1


def save_match(tid: int, num: int, entries, replace_mid: int | None = None) -> int:
    """entries: [(team_id, place, kills)]. replace_mid berilsa, shu o'yin natijasi almashtiriladi."""
    if replace_mid:
        conn.execute("DELETE FROM t_results WHERE match_id=?", (replace_mid,))
        mid = replace_mid
    else:
        mid = conn.execute("INSERT INTO t_matches(tid, num) VALUES(?, ?)", (tid, num)).lastrowid
    conn.executemany(
        "INSERT INTO t_results(match_id, team_id, place, kills) VALUES(?, ?, ?, ?)",
        [(mid, t, p, k) for t, p, k in entries],
    )
    conn.commit()
    return mid


def delete_match(mid: int) -> None:
    m = get_match(mid)
    if m:
        conn.execute("DELETE FROM t_players WHERE tid=? AND num=?", (m["tid"], m["num"]))
        conn.execute("DELETE FROM t_shots WHERE tid=? AND num=?", (m["tid"], m["num"]))
    conn.execute("DELETE FROM t_results WHERE match_id=?", (mid,))
    conn.execute("DELETE FROM t_matches WHERE id=?", (mid,))
    conn.commit()


def match_results(mid: int):
    return conn.execute(
        "SELECT team_id, place, kills FROM t_results WHERE match_id=? ORDER BY place", (mid,)
    ).fetchall()


def all_results(tid: int):
    return conn.execute(
        """SELECT m.num AS num, r.team_id AS team_id, r.place AS place, r.kills AS kills
           FROM t_results r JOIN t_matches m ON m.id=r.match_id WHERE m.tid=?""",
        (tid,),
    ).fetchall()


# ---------- bonus / jarima ----------

def add_adjust(tid: int, team_id: int, delta: int, note: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO t_adjust(tid, team_id, delta, note) VALUES(?, ?, ?, ?)",
        (tid, team_id, delta, note),
    )
    conn.commit()
    return cur.lastrowid


def adjusts(tid: int):
    return conn.execute("SELECT * FROM t_adjust WHERE tid=? ORDER BY id", (tid,)).fetchall()


def last_adjust(team_id: int):
    return conn.execute(
        "SELECT * FROM t_adjust WHERE team_id=? ORDER BY id DESC LIMIT 1", (team_id,)
    ).fetchone()


def delete_adjust(aid: int) -> None:
    conn.execute("DELETE FROM t_adjust WHERE id=?", (aid,))
    conn.commit()


def team_bonus(team_id: int) -> int:
    row = conn.execute("SELECT COALESCE(SUM(delta), 0) AS s FROM t_adjust WHERE team_id=?", (team_id,)).fetchone()
    return row["s"]


def recent_adjusts(tid: int, limit: int = 15):
    return conn.execute(
        """SELECT a.*, t.name AS name, t.slot AS slot FROM t_adjust a
           JOIN t_teams t ON t.id=a.team_id WHERE a.tid=? ORDER BY a.id DESC LIMIT ?""",
        (tid, limit),
    ).fetchall()


# ---------- PRO: o'yinchilar ro'yxati va o'yinchi killari (Top Fraggers) ----------

def set_roster(tid: int, roster: dict[int, list[str]]) -> None:
    """roster: {slot: [o'yinchi ismlari]} (mavjud slotlar yangilanadi)."""
    import json
    for slot, players in roster.items():
        conn.execute(
            "INSERT INTO t_roster(tid, slot, players) VALUES(?, ?, ?) "
            "ON CONFLICT(tid, slot) DO UPDATE SET players=excluded.players",
            (tid, slot, json.dumps(players, ensure_ascii=False)),
        )
    conn.commit()


def get_roster(tid: int) -> dict[int, list[str]]:
    import json
    return {r["slot"]: json.loads(r["players"]) for r in
            conn.execute("SELECT slot, players FROM t_roster WHERE tid=?", (tid,))}


def set_players(tid: int, num: int, rows) -> None:
    """rows: [(slot, name, kills)] - shu o'yin uchun avvalgilarini almashtiradi."""
    conn.execute("DELETE FROM t_players WHERE tid=? AND num=?", (tid, num))
    conn.executemany("INSERT INTO t_players(tid, num, slot, name, kills) VALUES(?, ?, ?, ?, ?)",
                     [(tid, num, s, n, k) for s, n, k in rows])
    conn.commit()


def _rules(tid: int):
    import json
    raw = db.get_text(f"reg_{tid}", "")
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def save_ruleset(tid: int, actor_id: int, rules: dict) -> int:
    """Legacy PTS tournament reglamentini versionlab saqlaydi; eski reg_<tid> formati ham qoladi."""
    import json
    from esports_db import _validate_rules
    _validate_rules(rules)
    with getattr(conn, "lock", nullcontext()):
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            version = conn.execute("SELECT COALESCE(MAX(version),0)+1 FROM pts_rulesets WHERE scope='legacy' AND tournament_id=?",
                                   (tid,)).fetchone()[0]
            raw = json.dumps(rules, ensure_ascii=False, sort_keys=True)
            conn.execute("INSERT INTO pts_rulesets(scope,tournament_id,version,rules_json,created_by) VALUES('legacy',?,?,?,?)",
                         (tid, version, raw, actor_id))
            conn.execute("INSERT INTO texts(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (f"reg_{tid}", raw))
            conn.commit()
            return version
        except Exception:
            conn.rollback()
            raise


def ruleset_history(tid: int, limit: int = 20):
    return conn.execute("SELECT * FROM pts_rulesets WHERE scope='legacy' AND tournament_id=? ORDER BY version DESC LIMIT ?",
                        (tid, max(1, min(int(limit), 100)))).fetchall()


def standings_of(tid: int, upto: int | None = None):
    """Turnirning (tasdiqlangan o'yinlar bo'yicha) Overall Standings jadvali."""
    res = [dict(r) for r in all_results(tid)]
    if upto:
        res = [r for r in res if r["num"] <= upto]
    return ptscalc.standings([dict(t) for t in teams(tid)], res, [dict(a) for a in adjusts(tid)], _rules(tid))


def player_rows(tid: int, upto: int | None = None):
    sql = "SELECT slot, name, kills FROM t_players WHERE tid=?"
    args = [tid]
    if upto:
        sql += " AND num<=?"
        args.append(upto)
    return [(r["slot"], r["name"], r["kills"]) for r in conn.execute(sql, args)]


def top_fraggers(tid: int, limit: int = 5, upto: int | None = None):
    """Eng ko'p kill qilganlar. Teng bo'lsa - jamoasi Overall Standings da yuqori bo'lgan oldinda."""
    pos = {r["slot"]: r["pos"] for r in standings_of(tid, upto)}
    return ptscalc.rank_fraggers(player_rows(tid, upto), pos, limit)


def add_fragger(tid: int, name: str, kills: int) -> None:
    """Qo'lda kiritilgan o'yinchi (o'yin raqami 0)."""
    conn.execute("INSERT INTO t_players(tid, num, slot, name, kills) VALUES(?, 0, 0, ?, ?)", (tid, name, kills))
    conn.commit()


def clear_manual_fraggers(tid: int) -> None:
    conn.execute("DELETE FROM t_players WHERE tid=? AND num=0", (tid,))
    conn.commit()


# ---------- PRO: kutilayotgan (tasdiqlanmagan) jarayonlar ----------

def save_pending(uid: int, tid: int, obj: dict) -> None:
    import json
    conn.execute(
        "INSERT INTO t_pending(user_id, tid, data, updated) VALUES(?, ?, ?, CURRENT_TIMESTAMP) "
        "ON CONFLICT(user_id, tid) DO UPDATE SET data=excluded.data, updated=CURRENT_TIMESTAMP",
        (uid, tid, json.dumps(obj, ensure_ascii=False)),
    )
    conn.commit()


def find_collect(uid: int, minutes: int = 45):
    """Foydalanuvchining rasm yig'ish bosqichidagi (yaqinda faol) pending'i: (tid, data) yoki None."""
    import json
    row = conn.execute(
        "SELECT tid, data FROM t_pending WHERE user_id=? AND updated > datetime('now', ?) ORDER BY updated DESC",
        (uid, f"-{int(minutes)} minutes")).fetchall()
    for r in row:
        try:
            d = json.loads(r["data"])
        except ValueError:
            continue
        if d.get("stage") == "collect":
            return r["tid"], d
    return None


def load_pending(uid: int, tid: int):
    import json
    row = conn.execute("SELECT data FROM t_pending WHERE user_id=? AND tid=?", (uid, tid)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["data"])
    except ValueError:
        return None


def drop_pending(uid: int, tid: int) -> None:
    conn.execute("DELETE FROM t_pending WHERE user_id=? AND tid=?", (uid, tid))
    conn.commit()


def shot_match(tid: int, sha: str):
    """Shu screenshot qaysi tasdiqlangan matchda ishlatilgan (o'yin raqami) yoki None."""
    row = conn.execute("SELECT num FROM t_shots WHERE tid=? AND sha=? ORDER BY num LIMIT 1", (tid, sha)).fetchone()
    return row["num"] if row else None


def commit_match(tid: int, num: int, entries, players, roster: dict, shas, replace_mid: int | None = None) -> int:
    with getattr(conn, "lock", nullcontext()):          # boshqa oqim tranzaksiya o'rtasiga kira olmasin
        return _commit_match(tid, num, entries, players, roster, shas, replace_mid)


def _commit_match(tid: int, num: int, entries, players, roster: dict, shas, replace_mid: int | None = None) -> int:
    """Tasdiqlangan matchni BITTA atomik tranzaksiyada yozadi.

    entries: [(team_id, place, kills)]; players: [(slot, nik, kills)]; roster: {slot: [nik]};
    shas: [screenshot sha256]. replace_mid berilsa eski natija, o'yinchi killari va hashlar to'liq
    almashtiriladi (kill ustiga kill qo'shilmaydi). Xatoda hech narsa yozilmaydi.
    """
    import json
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if replace_mid:
            m = conn.execute("SELECT * FROM t_matches WHERE id=? AND tid=?", (replace_mid, tid)).fetchone()
            if not m:
                raise ValueError("Tahrirlanayotgan match topilmadi")
            num = m["num"]
            mid = replace_mid
            conn.execute("DELETE FROM t_results WHERE match_id=?", (mid,))
        else:
            if conn.execute("SELECT 1 FROM t_matches WHERE tid=? AND num=?", (tid, num)).fetchone():
                raise ValueError(f"Match {num} allaqachon tasdiqlangan")
            mid = conn.execute("INSERT INTO t_matches(tid, num) VALUES(?, ?)", (tid, num)).lastrowid
        conn.executemany("INSERT INTO t_results(match_id, team_id, place, kills) VALUES(?, ?, ?, ?)",
                         [(mid, t, p, k) for t, p, k in entries])
        conn.execute("DELETE FROM t_players WHERE tid=? AND num=?", (tid, num))
        conn.executemany("INSERT INTO t_players(tid, num, slot, name, kills) VALUES(?, ?, ?, ?, ?)",
                         [(tid, num, s, n, k) for s, n, k in players])
        conn.execute("DELETE FROM t_shots WHERE tid=? AND num=?", (tid, num))
        conn.executemany("INSERT OR IGNORE INTO t_shots(tid, num, sha) VALUES(?, ?, ?)", [(tid, num, h) for h in shas])
        for slot, names in roster.items():
            conn.execute(
                "INSERT INTO t_roster(tid, slot, players) VALUES(?, ?, ?) "
                "ON CONFLICT(tid, slot) DO UPDATE SET players=excluded.players",
                (tid, slot, json.dumps(names, ensure_ascii=False)))
        conn.commit()
        return mid
    except Exception:
        conn.rollback()
        raise
