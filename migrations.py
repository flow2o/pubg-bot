"""Baza migratsiyalari (TOURNAMENT COMMUNITY).

Qoidalar:
- Eski jadvallar va ma'lumotlar HECH QACHON o'chirilmaydi, faqat yangi jadval/ustun qo'shiladi.
- Har bir migratsiya `schema_migrations` jadvalida belgilanadi va faqat bir marta bajariladi.
- Migratsiya bajarilishidan oldin (baza bo'sh bo'lmasa) `backups/` papkasiga to'liq nusxa olinadi.
- Har bir migratsiya bitta tranzaksiyada: xato bo'lsa hammasi orqaga qaytadi, baza avvalgi holatda qoladi.
- `db.init()` oxirida avtomatik chaqiriladi (shu jumladan zaxiradan tiklagandan keyin ham).
"""
import logging
import sqlite3
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path

KEEP_BACKUPS = 5


# ---------- yordamchilar ----------

@contextmanager
def tx(conn: sqlite3.Connection):
    """Atomik blok: BEGIN IMMEDIATE ... COMMIT (xatoda ROLLBACK).

    Ketma-ket (bir vaqtdagi) so'rovlar bir-birining orasiga kirmasligi uchun mukofot/limit
    amallarida shuni ishlating.
    """
    with getattr(conn, "lock", nullcontext()):      # butun blok davomida boshqa oqim tranzaksiyaga kira olmaydi
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.rollback()
            raise
        else:
            conn.commit()


def exec_script(conn: sqlite3.Connection, script: str) -> None:
    """executescript o'rniga: tranzaksiya ichida statement-ma-statement bajaradi."""
    buf = ""
    for line in script.splitlines():
        buf += line + "\n"
        if sqlite3.complete_statement(buf):
            stmt = buf.strip()
            buf = ""
            if stmt:
                conn.execute(stmt)
    if buf.strip():
        conn.execute(buf)


def columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def add_column(conn, table: str, col: str, ddl: str) -> None:
    if col not in columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ---------- 1-migratsiya: community yadro ----------

M1_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles(
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    about TEXT NOT NULL DEFAULT '',
    last_seen TEXT,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS user_roles(
    user_id INTEGER NOT NULL REFERENCES users(id),
    role TEXT NOT NULL,
    granted_by INTEGER,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(user_id, role)
);
CREATE TABLE IF NOT EXISTS user_activity(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    kind TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    ref TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS i_uact_user ON user_activity(user_id, id DESC);
CREATE INDEX IF NOT EXISTS i_uact_kind ON user_activity(user_id, kind);
CREATE TABLE IF NOT EXISTS phone_verifications(
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    phone_enc TEXT NOT NULL,
    phone_hash TEXT NOT NULL UNIQUE,
    verified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    source TEXT NOT NULL DEFAULT 'contact'
);
CREATE TABLE IF NOT EXISTS user_permissions(
    user_id INTEGER NOT NULL,
    perm TEXT NOT NULL,
    granted INTEGER NOT NULL DEFAULT 1,
    set_by INTEGER,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(user_id, perm)
);
CREATE TABLE IF NOT EXISTS admin_users(
    user_id INTEGER PRIMARY KEY,
    added_by INTEGER,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS admin_audit_logs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT '',
    target_id TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS i_audit_admin ON admin_audit_logs(admin_id, id DESC);
CREATE INDEX IF NOT EXISTS i_audit_target ON admin_audit_logs(target_type, target_id, id DESC);
CREATE TABLE IF NOT EXISTS bot_settings(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_by INTEGER,
    updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS bot_editor_versions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    editor_id INTEGER,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS i_edv_key ON bot_editor_versions(key, id DESC);
CREATE TABLE IF NOT EXISTS announcements(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER NOT NULL,
    audience TEXT NOT NULL DEFAULT 'all',
    preview TEXT NOT NULL DEFAULT '',
    sent INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS notifications(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    tries INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at TEXT
);
CREATE INDEX IF NOT EXISTS i_notif_status ON notifications(status, id);
CREATE TABLE IF NOT EXISTS host_slots(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    amount INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    source TEXT NOT NULL DEFAULT 'admin',
    source_id INTEGER,
    note TEXT NOT NULL DEFAULT '',
    granted_by INTEGER,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_by INTEGER,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS i_slots_user ON host_slots(user_id, status);
CREATE TABLE IF NOT EXISTS referral_tiers(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    need INTEGER NOT NULL,
    slots INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    conditions TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS referral_rewards(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    tier_id INTEGER,
    title TEXT NOT NULL,
    slots INTEGER NOT NULL DEFAULT 0,
    referral_count INTEGER NOT NULL DEFAULT 0,
    granted_by INTEGER,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS i_rrew_user ON referral_rewards(user_id);
CREATE TABLE IF NOT EXISTS referrals(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    referrer_id INTEGER NOT NULL REFERENCES users(id),
    referred_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
    username TEXT,
    invited_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reg_status TEXT NOT NULL DEFAULT 'pending',
    sub_status TEXT NOT NULL DEFAULT 'unknown',
    status TEXT NOT NULL DEFAULT 'pending',
    cancel_kind TEXT NOT NULL DEFAULT '',
    cancel_reason TEXT NOT NULL DEFAULT '',
    cancelled_at TEXT,
    restored_at TEXT,
    reward_id INTEGER REFERENCES referral_rewards(id),
    recheck_due INTEGER NOT NULL DEFAULT 0,
    last_checked TEXT,
    CHECK(referrer_id != referred_id)
);
CREATE INDEX IF NOT EXISTS i_ref_referrer ON referrals(referrer_id, status);
CREATE INDEX IF NOT EXISTS i_ref_recheck ON referrals(recheck_due, last_checked);
CREATE TABLE IF NOT EXISTS referral_events(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    referral_id INTEGER NOT NULL REFERENCES referrals(id),
    event TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    actor_id INTEGER,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS i_revt_ref ON referral_events(referral_id, id);
CREATE TABLE IF NOT EXISTS giveaways(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    prize TEXT NOT NULL,
    media_type TEXT NOT NULL DEFAULT '',
    media_file_id TEXT NOT NULL DEFAULT '',
    publish_chat_id INTEGER,
    publish_chat_title TEXT NOT NULL DEFAULT '',
    post_text TEXT NOT NULL DEFAULT '',
    button_text TEXT NOT NULL DEFAULT '🎁 Qatnashish',
    winners_count INTEGER NOT NULL DEFAULT 1,
    ends_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    post_chat_id INTEGER,
    post_message_id INTEGER,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    finished_by INTEGER,
    stop_reason TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS i_gw_owner ON giveaways(owner_id, id DESC);
CREATE INDEX IF NOT EXISTS i_gw_status ON giveaways(status, ends_at);
CREATE TABLE IF NOT EXISTS giveaway_channels(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    giveaway_id INTEGER NOT NULL REFERENCES giveaways(id),
    chat_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    UNIQUE(giveaway_id, chat_id)
);
CREATE TABLE IF NOT EXISTS giveaway_participants(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    giveaway_id INTEGER NOT NULL REFERENCES giveaways(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    username TEXT,
    joined_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(giveaway_id, user_id)
);
CREATE INDEX IF NOT EXISTS i_gwp_user ON giveaway_participants(user_id, giveaway_id);
CREATE TABLE IF NOT EXISTS giveaway_winners(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    giveaway_id INTEGER NOT NULL REFERENCES giveaways(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    place INTEGER NOT NULL DEFAULT 1,
    draw_no INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active',
    picked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(giveaway_id, user_id, draw_no)
);
CREATE INDEX IF NOT EXISTS i_gww_user ON giveaway_winners(user_id);
CREATE TABLE IF NOT EXISTS giveaway_events(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    giveaway_id INTEGER NOT NULL REFERENCES giveaways(id),
    actor_id INTEGER,
    event TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS i_gwe_gw ON giveaway_events(giveaway_id, id);
CREATE TABLE IF NOT EXISTS giveaway_complaints(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    giveaway_id INTEGER NOT NULL REFERENCES giveaways(id),
    user_id INTEGER NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(giveaway_id, user_id)
);
CREATE TABLE IF NOT EXISTS community_sections(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    sort INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS community_links(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_id INTEGER NOT NULL REFERENCES community_sections(id),
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    sort INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS i_clink_sec ON community_links(section_id, sort);
"""


def m1_community_core(conn: sqlite3.Connection) -> None:
    # --- mavjud jadvallarga yangi ustunlar (eski ustunlar o'zgarmaydi) ---
    for col, ddl in (
        ("phone_verified", "INTEGER NOT NULL DEFAULT 0"),
        ("registered_at", "TEXT"),
        ("legacy", "INTEGER NOT NULL DEFAULT 0"),
        ("banned", "INTEGER NOT NULL DEFAULT 0"),
        ("ban_reason", "TEXT NOT NULL DEFAULT ''"),
        ("menu_section", "TEXT NOT NULL DEFAULT 'main'"),
    ):
        add_column(conn, "users", col, ddl)
    add_column(conn, "required_chats", "active", "INTEGER NOT NULL DEFAULT 1")
    add_column(conn, "required_chats", "added_by", "INTEGER")
    add_column(conn, "required_chats", "created", "TEXT")

    exec_script(conn, M1_SCHEMA)

    # --- standart qiymatlar ---
    if not conn.execute("SELECT 1 FROM referral_tiers LIMIT 1").fetchone():
        conn.execute(
            "INSERT INTO referral_tiers(need, slots, title, conditions) VALUES(20, 1, '1 ta HOST SLOT', "
            "'20 ta haqiqiy referal (majburiy kanallarda qolgan)')"
        )
    if not conn.execute("SELECT 1 FROM community_sections LIMIT 1").fetchone():
        conn.execute("INSERT INTO community_sections(title, sort) VALUES('🌐 Scrims kanallar', 1)")
        conn.execute("INSERT INTO community_sections(title, sort) VALUES('🔎 Free Agents', 2)")

    # --- eski foydalanuvchilarni saqlab qolish (migratsiya siyosati) ---
    old = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if old:
        # Eski foydalanuvchilar ma'lumotlari (PTS, hostlik, postlar) o'zgarmaydi. Ular "legacy" deb
        # belgilanadi: telefon raqamini ulashish uchun grace davri (standart 7 kun) beriladi.
        conn.execute("UPDATE users SET legacy=1, registered_at=joined WHERE registered_at IS NULL")
        conn.execute("INSERT OR IGNORE INTO profiles(user_id) SELECT id FROM users")
        conn.execute(
            "INSERT OR IGNORE INTO user_roles(user_id, role) SELECT id, role FROM users WHERE role IN ('host','admin')"
        )
        conn.execute("INSERT OR IGNORE INTO admin_users(user_id) SELECT id FROM users WHERE role='admin'")
        until = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT OR IGNORE INTO bot_settings(key, value) VALUES('reg_grace_until', ?)", (until,)
        )
    conn.execute("UPDATE required_chats SET created=CURRENT_TIMESTAMP WHERE created IS NULL")


def m2_unify_bans(conn: sqlite3.Connection) -> None:
    """v17.2 dagi /ban ro'yxati (texts.banned_users) endi users.banned ustunida: bitta bloklash tizimi."""
    row = conn.execute("SELECT value FROM texts WHERE key='banned_users'").fetchone()
    ids = [int(x) for x in (row[0] if row else "").split(",") if x.strip().lstrip("-").isdigit()]
    for uid in ids:
        conn.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
        conn.execute("UPDATE users SET banned=1 WHERE id=?", (uid,))
        conn.execute("INSERT OR IGNORE INTO profiles(user_id) VALUES(?)", (uid,))
    if row:
        conn.execute("DELETE FROM texts WHERE key='banned_users'")


def m3_tgsvc(conn: sqlite3.Connection) -> None:
    """Telegram xizmatlari: buyurtmalar va sozlamalar (narx, yoqish/o'chirish). Faqat yangi jadvallar."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS tgsvc_orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            buyer_id INTEGER NOT NULL,
            recipient_id INTEGER NOT NULL,
            kind TEXT NOT NULL DEFAULT 'premium',
            months INTEGER NOT NULL,
            price_stars INTEGER NOT NULL,
            cost_stars INTEGER NOT NULL,
            status TEXT NOT NULL,
            charge_id TEXT UNIQUE,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS tgsvc_orders_buyer ON tgsvc_orders(buyer_id)")
    conn.execute("CREATE TABLE IF NOT EXISTS tgsvc_settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)")


def m4_tgsvc_wallet(conn: sqlite3.Connection) -> None:
    """Telegram xizmatlari: ichki balans (Stars bilan to'ldiriladi, xizmatlar shu balansdan yechiladi)."""
    conn.execute("CREATE TABLE IF NOT EXISTS tgsvc_wallet(user_id INTEGER PRIMARY KEY, "
                 "balance INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS tgsvc_ledger(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            delta INTEGER NOT NULL,
            reason TEXT NOT NULL,
            ref TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS tgsvc_ledger_user ON tgsvc_ledger(user_id)")



def m5_esports_platform(conn: sqlite3.Connection) -> None:
    """Tournament Manager + Team Management + PTS/OCR audit. Additive only."""
    exec_script(conn, 
        """
        CREATE TABLE IF NOT EXISTS es_tournaments(
            id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL, title TEXT NOT NULL,
            format TEXT NOT NULL DEFAULT 'squad', map_name TEXT NOT NULL DEFAULT 'Erangel',
            starts_at TEXT, registration_deadline TEXT, max_teams INTEGER NOT NULL DEFAULT 25,
            status TEXT NOT NULL DEFAULT 'draft', timezone TEXT NOT NULL DEFAULT 'Asia/Tashkent',
            rules_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS es_tournaments_owner ON es_tournaments(owner_id, id DESC);
        CREATE INDEX IF NOT EXISTS es_tournaments_status ON es_tournaments(status, starts_at);
        CREATE TABLE IF NOT EXISTS es_teams(
            id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL, name TEXT NOT NULL,
            tag TEXT NOT NULL DEFAULT '', logo_file_id TEXT NOT NULL DEFAULT '',
            captain_user_id INTEGER, status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS es_teams_owner ON es_teams(owner_id, id DESC);
        CREATE UNIQUE INDEX IF NOT EXISTS es_teams_owner_name ON es_teams(owner_id, name COLLATE NOCASE);
        CREATE TABLE IF NOT EXISTS es_team_members(
            id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER NOT NULL, user_id INTEGER,
            nickname TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'player', position TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT '', contact_consent INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active', added_by INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(team_id) REFERENCES es_teams(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS es_members_team ON es_team_members(team_id, status, role);
        CREATE UNIQUE INDEX IF NOT EXISTS es_members_nick_active ON es_team_members(team_id, nickname COLLATE NOCASE) WHERE status='active';
        CREATE TABLE IF NOT EXISTS es_team_invites(
            id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER NOT NULL, code TEXT NOT NULL UNIQUE,
            created_by INTEGER NOT NULL, expires_at TEXT, max_uses INTEGER NOT NULL DEFAULT 1,
            uses INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(team_id) REFERENCES es_teams(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS es_tournament_entries(
            id INTEGER PRIMARY KEY AUTOINCREMENT, tournament_id INTEGER NOT NULL, team_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'registered', checked_in_at TEXT, roster_locked INTEGER NOT NULL DEFAULT 0,
            roster_snapshot TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(tournament_id, team_id),
            FOREIGN KEY(tournament_id) REFERENCES es_tournaments(id) ON DELETE CASCADE,
            FOREIGN KEY(team_id) REFERENCES es_teams(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS es_entries_tournament ON es_tournament_entries(tournament_id, status);
        CREATE TABLE IF NOT EXISTS es_waitlist(
            id INTEGER PRIMARY KEY AUTOINCREMENT, tournament_id INTEGER NOT NULL, team_id INTEGER NOT NULL,
            queue_no INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'waiting',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(tournament_id,team_id),
            UNIQUE(tournament_id,queue_no)
        );
        CREATE TABLE IF NOT EXISTS es_tournament_rounds(
            id INTEGER PRIMARY KEY AUTOINCREMENT, tournament_id INTEGER NOT NULL, round_no INTEGER NOT NULL,
            title TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'scheduled',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(tournament_id,round_no)
        );
        CREATE TABLE IF NOT EXISTS es_round_matches(
            id INTEGER PRIMARY KEY AUTOINCREMENT, round_id INTEGER NOT NULL, match_no INTEGER NOT NULL,
            map_name TEXT NOT NULL DEFAULT 'Erangel', room_id TEXT NOT NULL DEFAULT '',
            room_password TEXT NOT NULL DEFAULT '', starts_at TEXT, status TEXT NOT NULL DEFAULT 'scheduled',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(round_id,match_no),
            FOREIGN KEY(round_id) REFERENCES es_tournament_rounds(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS es_room_assignments(
            id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER NOT NULL, team_id INTEGER NOT NULL,
            slot_no INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(match_id,team_id), UNIQUE(match_id,slot_no),
            FOREIGN KEY(match_id) REFERENCES es_round_matches(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS es_free_agents(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL UNIQUE, nickname TEXT NOT NULL,
            position TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT '',
            contact_consent INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'available',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS es_free_agents_search ON es_free_agents(status,position,language);
        CREATE TABLE IF NOT EXISTS es_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id INTEGER NOT NULL, entity_type TEXT NOT NULL,
            entity_id INTEGER NOT NULL, action TEXT NOT NULL, details_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS es_events_entity ON es_events(entity_type, entity_id, id DESC);
        CREATE TABLE IF NOT EXISTS pts_rulesets(
            id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL DEFAULT 'legacy', tournament_id INTEGER NOT NULL, version INTEGER NOT NULL,
            rules_json TEXT NOT NULL, created_by INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(scope, tournament_id, version)
        );
        CREATE TABLE IF NOT EXISTS pts_result_audit(
            id INTEGER PRIMARY KEY AUTOINCREMENT, tournament_id INTEGER NOT NULL, match_id INTEGER,
            actor_id INTEGER NOT NULL, field_path TEXT NOT NULL, old_value TEXT, new_value TEXT,
            source TEXT NOT NULL DEFAULT 'manual', request_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS pts_audit_match ON pts_result_audit(tournament_id, match_id, id DESC);
        CREATE TABLE IF NOT EXISTS pts_ocr_runs(
            id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT NOT NULL, tournament_id INTEGER NOT NULL,
            match_num INTEGER NOT NULL, source TEXT NOT NULL DEFAULT 'local', confidence REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'review', payload_sha TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS pts_ocr_tournament ON pts_ocr_runs(tournament_id, match_num, id DESC);
        """
    )


def m6_core_hardening(conn: sqlite3.Connection) -> None:
    """V12: tez-tez ishlatiladigan so'rovlar uchun indekslar va xabarnoma navbatiga backoff/idempotency.
    Faqat qo'shadi; V11 kodi ham shu baza bilan ishlayveradi."""
    add_column(conn, "notifications", "next_attempt", "TEXT")
    add_column(conn, "notifications", "dedup_key", "TEXT")
    exec_script(conn, """
        CREATE UNIQUE INDEX IF NOT EXISTS i_notif_dedup ON notifications(dedup_key) WHERE dedup_key IS NOT NULL;
        CREATE INDEX IF NOT EXISTS i_posts_user ON posts(user_id, id DESC);
        CREATE INDEX IF NOT EXISTS i_posts_created ON posts(created);
        CREATE INDEX IF NOT EXISTS i_users_role ON users(role, active);
        CREATE INDEX IF NOT EXISTS i_users_username ON users(lower(username));
        CREATE INDEX IF NOT EXISTS i_errors_created ON errors(created);
        CREATE INDEX IF NOT EXISTS i_ocr_created ON ocr_events(created, kind);
    """)


MIGRATIONS = [
    (1, "community_core", m1_community_core),
    (2, "unify_bans", m2_unify_bans),
    (3, "tgsvc", m3_tgsvc),
    (4, "tgsvc_wallet", m4_tgsvc_wallet),
    (5, "esports_platform", m5_esports_platform),
    (6, "core_hardening", m6_core_hardening),
]


# ---------- ishga tushirish ----------

def current_version(conn) -> int:
    try:
        row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        return row[0] or 0
    except sqlite3.OperationalError:
        return 0


def applied(conn) -> list[tuple]:
    try:
        return conn.execute("SELECT version, name, applied_at FROM schema_migrations ORDER BY version").fetchall()
    except sqlite3.OperationalError:
        return []


def make_backup(conn, backup_dir: Path, tag: str) -> Path | None:
    """Joriy bazaning to'liq nusxasi. Bo'sh baza uchun kerak emas."""
    try:
        has_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    except sqlite3.OperationalError:
        return None
    if not has_users:
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    path = backup_dir / f"bot-{tag}-{time.strftime('%Y%m%d-%H%M%S')}.db"
    dst = sqlite3.connect(path)
    try:
        conn.commit()
        conn.backup(dst)
        ok = dst.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        dst.close()
    if ok != "ok":
        path.unlink(missing_ok=True)
        raise RuntimeError(f"zaxira nusxasi buzilgan ({ok})")
    try:
        path.chmod(0o600)   # ichida foydalanuvchi ma'lumotlari bor
    except OSError:
        pass
    old = sorted(backup_dir.glob("bot-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in old[KEEP_BACKUPS:]:
        try:
            p.unlink()
        except OSError:
            pass
    return path


def list_backups(backup_dir: Path) -> list[Path]:
    if not backup_dir.exists():
        return []
    return sorted(backup_dir.glob("bot-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)


def run(conn: sqlite3.Connection, backup_dir: Path | None = None) -> list[int]:
    """Kutilayotgan migratsiyalarni bajaradi. Bajarilgan versiyalar ro'yxatini qaytaradi."""
    conn.commit()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations("
        "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    conn.commit()
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    pending = [m for m in MIGRATIONS if m[0] not in done]
    if not pending:
        _fk(conn)
        return []
    if backup_dir is not None:
        try:
            p = make_backup(conn, backup_dir, f"pre-migration-v{pending[0][0]}")
            if p:
                logging.info("migratsiyadan oldin zaxira: %s", p)
        except Exception:
            logging.exception("migratsiyadan oldingi zaxira yaratilmadi")
            raise  # zaxirasiz migratsiya qilmaymiz
    ran = []
    for version, name, fn in pending:
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            fn(conn)
            conn.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES(?, ?, ?)",
                (version, name, utc_now()),
            )
            conn.commit()
        except BaseException:
            conn.rollback()
            logging.exception("migratsiya %s (%s) bajarilmadi, baza o'zgarmadi", version, name)
            raise
        ran.append(version)
        logging.info("migratsiya bajarildi: %s %s", version, name)
    _fk(conn)
    return ran


def _fk(conn) -> None:
    conn.commit()
    conn.execute("PRAGMA foreign_keys=ON")
