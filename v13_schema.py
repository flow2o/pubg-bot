"""V13 jadvallari. migrations.py ga TEGILMAYDI (V12 bilan versiya raqami to'qnashmasligi uchun).

Alohida hisob: `v13_migrations`. Faqat yangi jadval/indeks/trigger qo'shiladi, eski ma'lumot o'zgartirilmaydi.
`ensure()` arzon tekshiruv: eski zaxiradan tiklangandan keyin ham jadvallar o'zi qayta yaratiladi.
"""
import json
import logging

import db
import migrations

VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS v13_player_profiles(
    user_id INTEGER PRIMARY KEY, nickname TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS v13_entry_players(
    tournament_id INTEGER NOT NULL, team_id INTEGER NOT NULL, player_key TEXT NOT NULL,
    user_id INTEGER, nickname TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'player',
    UNIQUE(tournament_id, player_key)
);
CREATE UNIQUE INDEX IF NOT EXISTS v13_entry_user ON v13_entry_players(tournament_id, user_id) WHERE user_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS v13_entry_team ON v13_entry_players(tournament_id, team_id);
CREATE TABLE IF NOT EXISTS v13_team_transfers(
    id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER NOT NULL, user_id INTEGER, nickname TEXT NOT NULL,
    action TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS v13_transfer_team ON v13_team_transfers(team_id, id DESC);
CREATE TRIGGER IF NOT EXISTS v13_tr_member_join AFTER INSERT ON es_team_members WHEN NEW.status='active'
BEGIN
    INSERT INTO v13_team_transfers(team_id,user_id,nickname,action) VALUES(NEW.team_id,NEW.user_id,NEW.nickname,'joined');
END;
CREATE TRIGGER IF NOT EXISTS v13_tr_member_left AFTER UPDATE OF status ON es_team_members
WHEN OLD.status='active' AND NEW.status!='active'
BEGIN
    INSERT INTO v13_team_transfers(team_id,user_id,nickname,action) VALUES(NEW.team_id,NEW.user_id,NEW.nickname,NEW.status);
END;
CREATE TABLE IF NOT EXISTS v13_invite_declines(
    invite_id INTEGER NOT NULL, user_id INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(invite_id, user_id)
);
CREATE TABLE IF NOT EXISTS v13_match_reports(
    match_id INTEGER PRIMARY KEY, status TEXT NOT NULL DEFAULT 'pending', revision INTEGER NOT NULL DEFAULT 1,
    submitted_by INTEGER NOT NULL, decided_by INTEGER, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS v13_team_results(
    match_id INTEGER NOT NULL, team_id INTEGER NOT NULL, placement INTEGER NOT NULL, kills INTEGER NOT NULL,
    UNIQUE(match_id, team_id), UNIQUE(match_id, placement)
);
CREATE TABLE IF NOT EXISTS v13_player_results(
    match_id INTEGER NOT NULL, team_id INTEGER NOT NULL, player_key TEXT NOT NULL, user_id INTEGER,
    nickname TEXT NOT NULL, kills INTEGER NOT NULL, mvp INTEGER NOT NULL DEFAULT 0,
    UNIQUE(match_id, player_key)
);
CREATE INDEX IF NOT EXISTS v13_presult_user ON v13_player_results(user_id);
CREATE TABLE IF NOT EXISTS v13_result_revisions(
    id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, revision INTEGER NOT NULL,
    actor_id INTEGER NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(match_id, revision)
);
CREATE TABLE IF NOT EXISTS v13_bonus_ledger(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, delta INTEGER NOT NULL, kind TEXT NOT NULL,
    ref_id INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS v13_ledger_user ON v13_bonus_ledger(user_id, id DESC);
CREATE UNIQUE INDEX IF NOT EXISTS v13_ledger_reward ON v13_bonus_ledger(ref_id) WHERE kind='reward';
CREATE TRIGGER IF NOT EXISTS v13_ledger_ro_u BEFORE UPDATE ON v13_bonus_ledger
BEGIN SELECT RAISE(ABORT, 'ledger o''zgarmas'); END;
CREATE TRIGGER IF NOT EXISTS v13_ledger_ro_d BEFORE DELETE ON v13_bonus_ledger
BEGIN SELECT RAISE(ABORT, 'ledger o''zgarmas'); END;
CREATE TRIGGER IF NOT EXISTS v13_tr_ref_valid AFTER UPDATE OF status ON referrals
WHEN OLD.status!='valid' AND NEW.status='valid'
BEGIN
    INSERT INTO v13_bonus_ledger(user_id,delta,kind,ref_id) VALUES(NEW.referrer_id,1,'referral_valid',NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS v13_tr_ref_invalid AFTER UPDATE OF status ON referrals
WHEN OLD.status='valid' AND NEW.status!='valid'
BEGIN
    INSERT INTO v13_bonus_ledger(user_id,delta,kind,ref_id) VALUES(NEW.referrer_id,-1,'referral_cancel',NEW.id);
END;
CREATE TRIGGER IF NOT EXISTS v13_tr_reward AFTER INSERT ON referral_rewards WHEN NEW.referral_count>0
BEGIN
    INSERT INTO v13_bonus_ledger(user_id,delta,kind,ref_id) VALUES(NEW.user_id,-NEW.referral_count,'reward',NEW.id);
END;
CREATE TABLE IF NOT EXISTS v13_phone_history(
    phone_hash TEXT NOT NULL, user_id INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(phone_hash, user_id)
);
CREATE TABLE IF NOT EXISTS v13_referral_flags(
    referral_id INTEGER PRIMARY KEY, reason TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS v13_reward_requests(
    user_id INTEGER NOT NULL, tier_id INTEGER NOT NULL, day TEXT NOT NULL, UNIQUE(user_id, tier_id, day)
);
CREATE TABLE IF NOT EXISTS v13_giveaway_rules(
    giveaway_id INTEGER PRIMARY KEY, min_referrals INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS v13_winner_replies(
    giveaway_id INTEGER NOT NULL, user_id INTEGER NOT NULL, answer TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(giveaway_id, user_id)
)
"""


def player_key(nickname: str) -> str:
    return " ".join(str(nickname).split()).casefold()


def _backfill() -> None:
    c = db.conn
    for r in c.execute("SELECT tournament_id,team_id,roster_snapshot FROM es_tournament_entries "
                       "WHERE status!='withdrawn' ORDER BY id").fetchall():
        try:
            roster = json.loads(r["roster_snapshot"] or "[]")
        except ValueError:
            continue
        for m in roster:
            n = c.execute("INSERT OR IGNORE INTO v13_entry_players VALUES(?,?,?,?,?,?)",
                          (r["tournament_id"], r["team_id"], player_key(m["nickname"]), m.get("user_id"),
                           m["nickname"], m.get("role", "player"))).rowcount
            if not n:
                logging.warning("V13: turnir %s da takroriy o'yinchi: %s", r["tournament_id"], m["nickname"])
    c.execute("INSERT INTO v13_bonus_ledger(user_id,delta,kind,ref_id) "
              "SELECT referrer_id,1,'referral_valid',id FROM referrals WHERE status='valid'")
    c.execute("INSERT INTO v13_bonus_ledger(user_id,delta,kind,ref_id) "
              "SELECT user_id,-referral_count,'reward',id FROM referral_rewards WHERE referral_count>0")
    c.execute("INSERT OR IGNORE INTO v13_phone_history(phone_hash,user_id) "
              "SELECT phone_hash,user_id FROM phone_verifications")


def ensure() -> None:
    c = db.conn
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='v13_migrations'").fetchone():
        return
    with c.lock:
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='v13_migrations'").fetchone():
            return
        migrations.make_backup(c, db.DATA_DIR / "backups", "pre-v13")
        with migrations.tx(c):
            migrations.exec_script(c, SCHEMA)
            _backfill()
            c.execute("CREATE TABLE v13_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            c.execute("INSERT INTO v13_migrations VALUES(?,?)", (VERSION, migrations.utc_now()))
