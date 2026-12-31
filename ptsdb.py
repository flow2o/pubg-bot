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
        CREATE TABLE IF NOT EXISTS pts_v14_match_log(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tid INTEGER NOT NULL,
            match_id INTEGER NOT NULL,
            num INTEGER NOT NULL,
            action TEXT NOT NULL,
            actor_id INTEGER NOT NULL DEFAULT 0,
            rules_version INTEGER NOT NULL DEFAULT 0,
            rules_json TEXT NOT NULL,
            entries_json TEXT NOT NULL,
            input_hash TEXT NOT NULL,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS pts_v14_shot_src(
            tid INTEGER NOT NULL,
            num INTEGER NOT NULL,
            sha TEXT NOT NULL,
            file_id TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'document',
            PRIMARY KEY(tid, num, sha)
        );
        CREATE INDEX IF NOT EXISTS i_pts_v14_log ON pts_v14_match_log(tid, num);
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
    conn.execute("DELETE FROM pts_v14_match_log WHERE tid=?", (tid,))
    conn.execute("DELETE FROM pts_v14_shot_src WHERE tid=?", (tid,))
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
    team = get_team(team_id)
    if team and team["slot"] > 0:     # o'chgan jamoaning o'yinchilari fragger ro'yxatida qolib ketmasin
        conn.execute("DELETE FROM t_players WHERE tid=? AND slot=?", (team["tid"], team["slot"]))
        conn.execute("DELETE FROM t_roster WHERE tid=? AND slot=?", (team["tid"], team["slot"]))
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


def validate_entries(tid: int, entries) -> list[tuple[int, int, int]]:
    """Bazaga yozishdan oldingi qat'iy tekshiruv. Xatoda ValueError (hech narsa yozilmaydi)."""
    ids = {t["id"] for t in teams(tid)}
    out = [(int(t), int(p), int(k)) for t, p, k in entries]
    if not out:
        raise ValueError("Natija bo'sh")
    if any(t not in ids for t, _, _ in out):
        raise ValueError("Jamoa bu turnirga tegishli emas")
    if len({t for t, _, _ in out}) != len(out):
        raise ValueError("Bir jamoa ikki marta kiritilgan")
    if len({p for _, p, _ in out}) != len(out):
        raise ValueError("Bir o'rin ikki jamoaga berilgan")
    if any(not 1 <= p <= ptscalc.MAX_SLOT for _, p, _ in out):
        raise ValueError(f"O'rin 1-{ptscalc.MAX_SLOT} oralig'ida bo'lishi kerak")
    if any(not 0 <= k <= 400 for _, _, k in out):
        raise ValueError("Kill soni noto'g'ri")
    return out


def _log_match(tid: int, mid: int, num: int, action: str, entries, actor_id: int) -> None:
    """Tranzaksiya ichida chaqiriladi (commit qilmaydi)."""
    import hashlib
    import json
    rules = json.dumps(ptscalc.normalize_rules(_rules(tid)), sort_keys=True)
    data = json.dumps(sorted([list(e) for e in entries]))
    conn.execute(
        "INSERT INTO pts_v14_match_log(tid,match_id,num,action,actor_id,rules_version,rules_json,entries_json,input_hash)"
        " VALUES(?,?,?,?,?,?,?,?,?)",
        (tid, mid, num, action, actor_id, rules_version(tid), rules, data,
         hashlib.sha256((rules + data).encode()).hexdigest()))


def rules_version(tid: int) -> int:
    """Turnirning joriy reglament versiyasi (0 = standart, hali o'zgartirilmagan)."""
    try:
        row = conn.execute("SELECT MAX(version) AS v FROM pts_rulesets WHERE scope='legacy' AND tournament_id=?",
                           (tid,)).fetchone()
    except Exception:          # migratsiyalarsiz (faqat ptsdb.init) muhit
        return 0
    return row["v"] or 0


def save_match(tid: int, num: int, entries, replace_mid: int | None = None, actor_id: int = 0) -> int:
    """entries: [(team_id, place, kills)]. replace_mid berilsa, shu o'yin natijasi almashtiriladi. Atomik."""
    with getattr(conn, "lock", nullcontext()):
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            entries = validate_entries(tid, entries)
            if replace_mid:
                m = conn.execute("SELECT * FROM t_matches WHERE id=? AND tid=?", (replace_mid, tid)).fetchone()
                if not m:
                    raise ValueError("Tahrirlanayotgan match topilmadi")
                mid, num = replace_mid, m["num"]
                conn.execute("DELETE FROM t_results WHERE match_id=?", (mid,))
            else:
                if conn.execute("SELECT 1 FROM t_matches WHERE tid=? AND num=?", (tid, num)).fetchone():
                    raise ValueError(f"Match {num} allaqachon tasdiqlangan")
                mid = conn.execute("INSERT INTO t_matches(tid, num) VALUES(?, ?)", (tid, num)).lastrowid
            conn.executemany("INSERT INTO t_results(match_id, team_id, place, kills) VALUES(?, ?, ?, ?)",
                             [(mid, t, p, k) for t, p, k in entries])
            _log_match(tid, mid, num, "manual_replace" if replace_mid else "manual", entries, actor_id)
            conn.commit()
            return mid
        except Exception:
            conn.rollback()
            raise


def delete_match(mid: int) -> None:
    m = get_match(mid)
    if m:
        conn.execute("DELETE FROM t_players WHERE tid=? AND num=?", (m["tid"], m["num"]))
        conn.execute("DELETE FROM t_shots WHERE tid=? AND num=?", (m["tid"], m["num"]))
        conn.execute("DELETE FROM pts_v14_shot_src WHERE tid=? AND num=?", (m["tid"], m["num"]))
        _log_match(m["tid"], mid, m["num"], "delete",
                   [(r["team_id"], r["place"], r["kills"]) for r in match_results(mid)], 0)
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


def commit_match(tid: int, num: int, entries, players, roster: dict, shas, replace_mid: int | None = None,
                 actor_id: int = 0, sources=None) -> int:
    with getattr(conn, "lock", nullcontext()):          # boshqa oqim tranzaksiya o'rtasiga kira olmasin
        return _commit_match(tid, num, entries, players, roster, shas, replace_mid, actor_id, sources)


def _commit_match(tid: int, num: int, entries, players, roster: dict, shas, replace_mid: int | None = None,
                  actor_id: int = 0, sources=None) -> int:
    """Tasdiqlangan matchni BITTA atomik tranzaksiyada yozadi.

    entries: [(team_id, place, kills)]; players: [(slot, nik, kills)]; roster: {slot: [nik]};
    shas: [screenshot sha256]. replace_mid berilsa eski natija, o'yinchi killari va hashlar to'liq
    almashtiriladi (kill ustiga kill qo'shilmaydi). Xatoda hech narsa yozilmaydi.
    """
    import json
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        entries = validate_entries(tid, entries)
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
        for h in shas:
            used = conn.execute("SELECT num FROM t_shots WHERE tid=? AND sha=? AND num<>?", (tid, h, num)).fetchone()
            if used:
                raise ValueError(f"Bu screenshot Match {used['num']} da ishlatilgan")
        conn.executemany("INSERT INTO t_results(match_id, team_id, place, kills) VALUES(?, ?, ?, ?)",
                         [(mid, t, p, k) for t, p, k in entries])
        conn.execute("DELETE FROM t_players WHERE tid=? AND num=?", (tid, num))
        conn.executemany("INSERT INTO t_players(tid, num, slot, name, kills) VALUES(?, ?, ?, ?, ?)",
                         [(tid, num, s, n, k) for s, n, k in players])
        conn.execute("DELETE FROM t_shots WHERE tid=? AND num=?", (tid, num))
        conn.executemany("INSERT OR IGNORE INTO t_shots(tid, num, sha) VALUES(?, ?, ?)", [(tid, num, h) for h in shas])
        conn.execute("DELETE FROM pts_v14_shot_src WHERE tid=? AND num=?", (tid, num))
        conn.executemany("INSERT OR IGNORE INTO pts_v14_shot_src(tid, num, sha, file_id, kind) VALUES(?,?,?,?,?)",
                         [(tid, num, x["sha"], x["file_id"], x.get("kind", "document")) for x in sources or []])
        _log_match(tid, mid, num, "ocr_replace" if replace_mid else "ocr", entries, actor_id)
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


# ---------- V14: dublikat, audit, tarix, tashqi interfeys ----------

def match_signatures(tid: int) -> dict[int, list[tuple[int, int, int]]]:
    """{match raqami: [(team_id, place, kills)]} - bir xil natijani aniqlash uchun."""
    out: dict[int, list] = {}
    for r in all_results(tid):
        out.setdefault(r["num"], []).append((r["team_id"], r["place"], r["kills"]))
    return {n: sorted(v) for n, v in out.items()}


def find_same_result(tid: int, entries, exclude_num: int | None = None) -> int | None:
    sig = sorted((int(t), int(p), int(k)) for t, p, k in entries)
    for num, other in sorted(match_signatures(tid).items()):
        if num != exclude_num and other == sig:
            return num
    return None


def shot_sources(tid: int, num: int):
    """Tasdiqlangan matchning original screenshotlari (Telegram file_id)."""
    return conn.execute("SELECT * FROM pts_v14_shot_src WHERE tid=? AND num=? ORDER BY rowid", (tid, num)).fetchall()


def match_log(tid: int, limit: int = 50):
    return conn.execute("SELECT * FROM pts_v14_match_log WHERE tid=? ORDER BY id DESC LIMIT ?", (tid, limit)).fetchall()


def correction_history(tid: int, limit: int = 15):
    """Qo'lda tuzatishlar (eski -> yangi qiymat)."""
    try:
        return conn.execute(
            "SELECT * FROM pts_result_audit WHERE tournament_id=? AND source='manual' AND old_value IS NOT new_value "
            "AND old_value IS NOT NULL ORDER BY id DESC LIMIT ?", (tid, limit)).fetchall()
    except Exception:
        return []


def audit_tournament(tid: int) -> list[str]:
    """Saqlangan ma'lumotdagi nomuvofiqliklar ro'yxati (bo'sh = muammo topilmadi). Hech narsani o'zgartirmaydi."""
    problems: list[str] = []
    by_id = {t["id"]: t for t in teams(tid)}
    nums = [m["num"] for m in matches(tid)]
    for n in sorted({n for n in nums if nums.count(n) > 1}):
        problems.append(f"Match {n} ikki marta yozilgan")
    for m in matches(tid):
        rows = match_results(m["id"])
        if not rows:
            problems.append(f"Match {m['num']}: natija yo'q")
            continue
        places = [r["place"] for r in rows]
        for p in sorted({p for p in places if places.count(p) > 1}):
            problems.append(f"Match {m['num']}: Top {p} takrorlangan")
        if any(not 1 <= p <= ptscalc.MAX_SLOT for p in places):
            problems.append(f"Match {m['num']}: o'rin oraliqdan tashqarida")
        if any(r["kills"] < 0 for r in rows):
            problems.append(f"Match {m['num']}: manfiy kill")
        if any(r["team_id"] not in by_id for r in rows):
            problems.append(f"Match {m['num']}: o'chirilgan jamoaga tegishli natija bor")
        players: dict[int, int] = {}
        for p in conn.execute("SELECT slot, kills FROM t_players WHERE tid=? AND num=?", (tid, m["num"])):
            players[p["slot"]] = players.get(p["slot"], 0) + p["kills"]
        for r in rows:
            t = by_id.get(r["team_id"])
            if t and t["slot"] in players and players[t["slot"]] != r["kills"]:
                problems.append(f"Match {m['num']}: {t['name']} kill {r['kills']}, o'yinchilar yig'indisi {players[t['slot']]}")
    return problems


def fingerprint(tid: int) -> str:
    """Umumiy jadval barmoq izi: bir xil ma'lumot va reglament har doim bir xil qiymat beradi."""
    import hashlib
    import json
    rows = [[r["slot"], r["mp"], r["cd"], r["pp"], r["kp"], r["bonus"], r["tt"], r["pos"]] for r in standings_of(tid)]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


def export_standings(tid: int) -> dict:
    """Tashqi modullar (V13 turnir/jamoa) uchun barqaror, faqat o'qiladigan ko'rinish."""
    t = get_tournament(tid)
    if not t:
        raise ValueError("Turnir topilmadi")
    return {"schema": 1, "tournament_id": tid, "owner_id": t["user_id"], "title": t["title"],
            "matches": len(matches(tid)), "rules_version": rules_version(tid),
            "rules": ptscalc.normalize_rules(_rules(tid)), "fingerprint": fingerprint(tid),
            "standings": [{k: r[k] for k in ("pos", "slot", "name", "mp", "cd", "pp", "kp", "bonus", "tt")}
                          for r in standings_of(tid)]}


def import_teams(tid: int, actor_id: int, pairs) -> int:
    """Tashqi moduldan jamoalarni [(slot, nom)] ko'rinishida kiritish. Faqat turnir egasi. Atomik tekshiruv."""
    t = get_tournament(tid)
    if not t or t["user_id"] != actor_id:
        raise PermissionError("Turnir topilmadi yoki ruxsat yo'q")
    clean = [(int(s), str(n).strip()[:40]) for s, n in pairs]
    if any(not 1 <= s <= ptscalc.MAX_SLOT or not n for s, n in clean) or len({s for s, _ in clean}) != len(clean):
        raise ValueError("Slot yoki nom noto'g'ri")
    for slot, name in clean:
        set_team(tid, slot, name)
    return len(clean)


def record_name_fix(tid: int, actor_id: int, slot: int, old: str, new: str) -> None:
    """Jamoa nomi tuzatilishini tarixga yozadi (migratsiyasiz muhitda jim o'tadi)."""
    if old == new:
        return
    try:
        from esports_db import record_result_edit
        record_result_edit(tid, None, actor_id, f"team[{slot}].name", old, new, "manual")
    except Exception:
        import logging
        logging.exception("nom tuzatish tarixi yozilmadi: tid=%s slot=%s", tid, slot)
