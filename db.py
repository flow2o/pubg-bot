import os
import sqlite3
import threading
from pathlib import Path

import logsafe

# DATA_DIR: bot.db va .session_key saqlanadigan papka (Render/Docker'da doimiy disk, masalan /data)
DATA_DIR = Path(os.getenv("DATA_DIR") or Path(__file__).parent)
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "bot.db"
class LockedConnection(sqlite3.Connection):
    """Bitta umumiy ulanish bir nechta oqimdan (to_thread, scheduler, testlar) ishlatilganda so'rovlar bir-birining
    tranzaksiyasi ichiga kirib ketmasligi uchun: har bir amal RLock ostida, tranzaksiya bloklari (migrations.tx,
    ptsdb.commit_match) esa butun blok davomida shu qulfni ushlab turadi. RLock bo'lgani uchun bir oqim ichida
    ichma-ich chaqiruvlar muammo emas."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.lock = threading.RLock()

    def execute(self, *a, **k):
        with self.lock:
            return super().execute(*a, **k)

    def executemany(self, *a, **k):
        with self.lock:
            return super().executemany(*a, **k)

    def executescript(self, *a, **k):
        with self.lock:
            return super().executescript(*a, **k)

    def commit(self):
        with self.lock:
            return super().commit()

    def rollback(self):
        with self.lock:
            return super().rollback()


conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30, factory=LockedConnection)
conn.row_factory = sqlite3.Row
conn.execute("PRAGMA busy_timeout=30000")

def tx():
    """Atomik yozish bloki: `with db.tx(): ...` (BEGIN IMMEDIATE, xatoda ROLLBACK)."""
    import migrations
    return migrations.tx(conn)


DEFAULT_NOTE = "Har ehtimolga qarshi screenshot olib qo‘ying !"
DEFAULT_TEMPLATE = (
    "<b>Match {n} - {map}</b>\n"
    "ID: {id}\n"
    "P: {pw}\n"
    "Start time: {time}\n"
    "Kik va zaddeshka uchun: {contact}\n"
    "<blockquote>{note}</blockquote>"
)
DEFAULT_SHIFT = 4
DEFAULT_PREFIX = "g"
DEFAULT_MAPS = ["Erangel", "Miramar", "Rondo", "Erangel", "Miramar"]

# Host sozlamalari (settings bo'limida o'zgartiriladi)
SETTING_KEYS = {"shift", "prefix", "contact", "note", "template", "maps", "autosend"}


def init() -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY,
            role TEXT NOT NULL DEFAULT 'user',
            username TEXT,
            name TEXT,
            shift INTEGER NOT NULL DEFAULT 4,
            prefix TEXT NOT NULL DEFAULT 'g',
            contact TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            template TEXT NOT NULL DEFAULT '',
            maps TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1,
            session TEXT NOT NULL DEFAULT '',
            autosend INTEGER NOT NULL DEFAULT 0,
            joined TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS texts(
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS posts(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            map TEXT,
            lobby_id TEXT,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS channels(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            url TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS fsm(
            key TEXT PRIMARY KEY,
            state TEXT,
            data TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE IF NOT EXISTS required_chats(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL UNIQUE,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'channel'
        );
        CREATE TABLE IF NOT EXISTS ocr_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            kind TEXT NOT NULL,
            file_id TEXT,
            guess TEXT,
            final TEXT,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS errors(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            place TEXT,
            message TEXT,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS activity(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS post_msgs(
            post_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            msg_id INTEGER NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(post_id, chat_id)
        );
        CREATE TABLE IF NOT EXISTS targets(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            UNIQUE(user_id, chat_id)
        );
        """
    )
    # 1-bosqichda yaratilgan bazani yangilash
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    if "maps" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN maps TEXT NOT NULL DEFAULT ''")
    if "active" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
    if "session" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN session TEXT NOT NULL DEFAULT ''")
    if "autosend" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN autosend INTEGER NOT NULL DEFAULT 0")
    pcols = {r["name"] for r in conn.execute("PRAGMA table_info(posts)")}
    for col, ddl in (
        ("card", "INTEGER NOT NULL DEFAULT 0"),
        ("html", "TEXT NOT NULL DEFAULT ''"),
        ("start", "TEXT NOT NULL DEFAULT ''"),
        ("sent_ts", "REAL NOT NULL DEFAULT 0"),
        ("chat_id", "INTEGER NOT NULL DEFAULT 0"),
        ("msg_id", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if col not in pcols:
            conn.execute(f"ALTER TABLE posts ADD COLUMN {col} {ddl}")
    conn.commit()
    # TOURNAMENT COMMUNITY: versiyalangan migratsiyalar (avval zaxira nusxa olinadi)
    import migrations
    migrations.run(conn, DATA_DIR / "backups")


# ---------- foydalanuvchilar ----------

def upsert_user(uid: int, username: str | None, name: str | None) -> None:
    conn.execute(
        """
        INSERT INTO users(id, username, name) VALUES(?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            username=excluded.username, name=excluded.name, active=1
        """,
        (uid, username, name),
    )
    conn.commit()


def get_role(uid: int) -> str:
    row = conn.execute("SELECT role FROM users WHERE id=?", (uid,)).fetchone()
    return row["role"] if row else "user"


def set_role(uid: int, role: str) -> None:
    """Rol uch jadvalda bir vaqtda (atomik) o'zgaradi."""
    with tx():
        conn.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
        conn.execute("UPDATE users SET role=? WHERE id=?", (role, uid))
        have = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('user_roles','admin_users')")}
        if "user_roles" in have:
            conn.execute("DELETE FROM user_roles WHERE user_id=? AND role IN ('host','admin')", (uid,))
            if role in ("host", "admin"):
                conn.execute("INSERT OR IGNORE INTO user_roles(user_id, role) VALUES(?, ?)", (uid, role))
        if "admin_users" in have:
            if role == "admin":
                conn.execute("INSERT OR IGNORE INTO admin_users(user_id) VALUES(?)", (uid,))
            else:
                conn.execute("DELETE FROM admin_users WHERE user_id=?", (uid,))


def list_users(role: str):
    return conn.execute(
        "SELECT id, username, name FROM users WHERE role=? ORDER BY joined, id", (role,)
    ).fetchall()


def get_user(uid: int):
    return conn.execute(
        "SELECT id, username, name, role FROM users WHERE id=?", (uid,)
    ).fetchone()


def get_username(uid: int) -> str | None:
    row = conn.execute("SELECT username FROM users WHERE id=?", (uid,)).fetchone()
    return row["username"] if row else None


def find_by_username(username: str) -> int | None:
    row = conn.execute(
        "SELECT id FROM users WHERE lower(username)=lower(?)", (username.lstrip("@"),)
    ).fetchone()
    return row["id"] if row else None


def mark_inactive(uid: int) -> None:
    conn.execute("UPDATE users SET active=0 WHERE id=?", (uid,))
    conn.commit()


def broadcast_ids(audience: str) -> list[int]:
    if audience == "hosts":
        sql = "SELECT id FROM users WHERE active=1 AND role IN ('host','admin')"
    else:
        sql = "SELECT id FROM users WHERE active=1"
    return [r["id"] for r in conn.execute(sql)]


# ---------- host sozlamalari ----------

def _parse_maps(raw: str) -> list[str]:
    items = [x.strip() for x in (raw or "").split(",") if x.strip()]
    return items if len(items) == 5 else list(DEFAULT_MAPS)


def raw_contact(uid: int) -> str:
    row = conn.execute("SELECT contact FROM users WHERE id=?", (uid,)).fetchone()
    return (row["contact"] or "") if row else ""


def get_settings(uid: int) -> dict:
    s = _get_settings(uid)
    s["pwmode"] = get_text(f"pwmode_{uid}", "seq")  # seq: g1,g2,... | fixed: hamma cartada bir xil
    s["pwfixed"] = get_text(f"pwfixed_{uid}", "")
    return s


def _get_settings(uid: int) -> dict:
    row = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if row is None:
        return {
            "shift": DEFAULT_SHIFT,
            "prefix": DEFAULT_PREFIX,
            "contact": "",
            "note": DEFAULT_NOTE,
            "template": DEFAULT_TEMPLATE,
            "maps": list(DEFAULT_MAPS),
            "autosend": 0,
        }
    contact = row["contact"] or (f"@{row['username']}" if row["username"] else "")
    return {
        "shift": row["shift"],
        "prefix": row["prefix"],
        "contact": contact,
        "note": row["note"] or DEFAULT_NOTE,
        "template": row["template"] or DEFAULT_TEMPLATE,
        "maps": _parse_maps(row["maps"]),
        "autosend": row["autosend"],
    }


def set_setting(uid: int, key: str, value) -> None:
    if key not in SETTING_KEYS:
        raise ValueError(f"noma'lum sozlama: {key}")
    conn.execute(f"UPDATE users SET {key}=? WHERE id=?", (value, uid))
    conn.commit()


# ---------- matnlar va menyu tugmalari (admin o'zgartiradi) ----------

def get_text(key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM texts WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_text(key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO texts(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
    conn.commit()


def delete_text(key: str) -> None:
    conn.execute("DELETE FROM texts WHERE key=?", (key,))
    conn.commit()


def get_flag(key: str) -> bool:
    return get_text(key, "1") != "0"


def set_flag(key: str, on: bool) -> None:
    set_text(key, "1" if on else "0")


# ---------- kanallar ----------

def add_channel(title: str, url: str) -> None:
    conn.execute("INSERT INTO channels(title, url) VALUES(?, ?)", (title, url))
    conn.commit()


def list_channels():
    return conn.execute("SELECT id, title, url FROM channels ORDER BY id").fetchall()


def get_channel(cid: int):
    return conn.execute("SELECT id, title, url FROM channels WHERE id=?", (cid,)).fetchone()


def del_channel(cid: int) -> None:
    conn.execute("DELETE FROM channels WHERE id=?", (cid,))
    conn.commit()


# ---------- ulangan akkaunt (shifrlangan sessiya) va yuborish chatlari ----------

def get_session(uid: int) -> str:
    row = conn.execute("SELECT session FROM users WHERE id=?", (uid,)).fetchone()
    return row["session"] if row else ""


def set_session(uid: int, encrypted: str) -> None:
    conn.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
    conn.execute("UPDATE users SET session=? WHERE id=?", (encrypted, uid))
    conn.commit()


def clear_session(uid: int) -> None:
    """Sessiyani, avto yuborishni va tanlangan chatlarni o'chiradi."""
    with tx():
        conn.execute("UPDATE users SET session='', autosend=0 WHERE id=?", (uid,))
        conn.execute("DELETE FROM targets WHERE user_id=?", (uid,))


def add_target(uid: int, chat_id: int, title: str) -> None:
    conn.execute(
        "INSERT INTO targets(user_id, chat_id, title) VALUES(?, ?, ?) "
        "ON CONFLICT(user_id, chat_id) DO UPDATE SET title=excluded.title",
        (uid, chat_id, title),
    )
    conn.commit()


def del_target(uid: int, chat_id: int) -> None:
    conn.execute("DELETE FROM targets WHERE user_id=? AND chat_id=?", (uid, chat_id))
    conn.commit()


def list_targets(uid: int):
    return conn.execute(
        "SELECT chat_id, title FROM targets WHERE user_id=? ORDER BY id", (uid,)
    ).fetchall()


def target_ids(uid: int) -> set[int]:
    return {r["chat_id"] for r in list_targets(uid)}


# ---------- postlar va statistika ----------

def add_post(uid: int, map_: str, lobby_id: str, card: int = 0, html: str = "",
             start: str = "", sent_ts: float = 0, chat_id: int = 0, msg_id: int = 0) -> int:
    cur = conn.execute(
        "INSERT INTO posts(user_id, map, lobby_id, card, html, start, sent_ts, chat_id, msg_id) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (uid, map_, lobby_id, card, html, start, sent_ts, chat_id, msg_id),
    )
    conn.commit()
    return cur.lastrowid


def get_post(post_id: int):
    return conn.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()


def recent_posts(uid: int, limit: int = 5):
    return conn.execute(
        "SELECT * FROM posts WHERE user_id=? AND html!='' ORDER BY id DESC LIMIT ?", (uid, limit)
    ).fetchall()


def update_post(post_id: int, lobby_id: str, html: str) -> None:
    conn.execute("UPDATE posts SET lobby_id=?, html=? WHERE id=?", (lobby_id, html, post_id))
    conn.commit()


def set_post_msg(post_id: int, chat_id: int, msg_id: int, title: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO post_msgs(post_id, chat_id, msg_id, title) VALUES(?, ?, ?, ?)",
        (post_id, chat_id, msg_id, title),
    )
    conn.commit()


def list_post_msgs(post_id: int):
    return conn.execute(
        "SELECT chat_id, msg_id, title FROM post_msgs WHERE post_id=?", (post_id,)
    ).fetchall()


# ---------- FSM (bot qayta ishga tushsa ham holat saqlanadi) ----------

def fsm_get(key: str):
    row = conn.execute("SELECT state, data FROM fsm WHERE key=?", (key,)).fetchone()
    return (row["state"], row["data"]) if row else (None, "{}")


def fsm_set_state(key: str, state) -> None:
    conn.execute(
        "INSERT INTO fsm(key, state) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET state=excluded.state",
        (key, state),
    )
    _fsm_gc(key)


def fsm_set_data(key: str, data: str) -> None:
    conn.execute(
        "INSERT INTO fsm(key, data) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET data=excluded.data",
        (key, data),
    )
    _fsm_gc(key)


def _fsm_gc(key: str) -> None:
    conn.execute("DELETE FROM fsm WHERE key=? AND state IS NULL AND data='{}'", (key,))
    conn.commit()


# ---------- majburiy obuna ----------

def add_required(chat_id: int, title: str, url: str, kind: str) -> None:
    conn.execute(
        "INSERT INTO required_chats(chat_id, title, url, kind) VALUES(?, ?, ?, ?) "
        "ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title, url=excluded.url, kind=excluded.kind",
        (chat_id, title, url, kind),
    )
    conn.commit()


def list_required(only_active: bool = True):
    """Majburiy obuna chatlari. only_active=False: vaqtincha o'chirilganlari ham (admin ko'rinishi uchun)."""
    if only_active:
        return conn.execute("SELECT * FROM required_chats WHERE active=1 ORDER BY id").fetchall()
    return conn.execute("SELECT * FROM required_chats ORDER BY id").fetchall()


def set_required_active(rid: int, on: bool) -> None:
    conn.execute("UPDATE required_chats SET active=? WHERE id=?", (1 if on else 0, rid))
    conn.commit()


def get_required(rid: int):
    return conn.execute("SELECT * FROM required_chats WHERE id=?", (rid,)).fetchone()


def del_required(rid: int) -> None:
    conn.execute("DELETE FROM required_chats WHERE id=?", (rid,))
    conn.commit()


# ---------- OCR hodisalari va xatolar ----------

def log_ocr(uid: int, kind: str, file_id: str = "", guess: str = "", final: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO ocr_events(user_id, kind, file_id, guess, final) VALUES(?, ?, ?, ?, ?)",
        (uid, kind, file_id, guess, final),
    )
    conn.commit()
    return cur.lastrowid


def set_ocr(event_id: int, kind: str, final: str = "") -> None:
    conn.execute("UPDATE ocr_events SET kind=?, final=? WHERE id=?", (kind, final, event_id))
    conn.commit()


def ocr_stats(since_utc: str = "") -> dict:
    rows = conn.execute(
        "SELECT kind, COUNT(*) c FROM ocr_events WHERE created>=? GROUP BY kind", (since_utc,)
    ).fetchall()
    return {r["kind"]: r["c"] for r in rows}


def ocr_problems(limit: int = 8):
    return conn.execute(
        "SELECT * FROM ocr_events WHERE kind IN ('none','edited','alt') AND file_id!='' "
        "ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()


def log_activity(uid: int, kind: str) -> None:
    conn.execute("INSERT INTO activity(user_id, kind) VALUES(?, ?)", (uid, kind))
    conn.commit()


def log_error(place: str, message: str) -> None:
    conn.execute("INSERT INTO errors(place, message) VALUES(?, ?)", (logsafe.redact(place)[:100], logsafe.redact(message)[:1500]))
    conn.commit()


def recent_errors(limit: int = 5):
    return conn.execute("SELECT * FROM errors ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def error_count(since_utc: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM errors WHERE created>=?", (since_utc,)).fetchone()[0]


def daily_counts(table: str, since_utc: str, offset_hours: int) -> dict:
    """{'YYYY-MM-DD': soni} (mahalliy kun bo'yicha). table: posts yoki users."""
    if table not in ("posts", "users"):
        raise ValueError("noma'lum jadval")
    col = "created" if table == "posts" else "joined"
    rows = conn.execute(
        f"SELECT date({col}, ?) d, COUNT(*) c FROM {table} WHERE {col}>=? GROUP BY d",
        (f"{offset_hours:+d} hours", since_utc),
    ).fetchall()
    return {r["d"]: r["c"] for r in rows}


def count_posts_since(since_utc: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM posts WHERE created>=?", (since_utc,)).fetchone()[0]


def top_hosts(since_utc: str = "", limit: int = 5):
    return conn.execute(
        """
        SELECT u.id, u.username, u.name, COUNT(*) AS c
        FROM posts p JOIN users u ON u.id = p.user_id
        WHERE p.created>=?
        GROUP BY u.id ORDER BY c DESC LIMIT ?
        """,
        (since_utc, limit),
    ).fetchall()


def stats(today_utc: str, week_utc: str) -> dict:
    """today_utc / week_utc: 'YYYY-MM-DD HH:MM:SS' (UTC) chegaralari."""

    def one(sql: str, *args) -> int:
        return conn.execute(sql, args).fetchone()[0]

    return {
        "users": one("SELECT COUNT(*) FROM users"),
        "active": one("SELECT COUNT(*) FROM users WHERE active=1"),
        "hosts": one("SELECT COUNT(*) FROM users WHERE role='host'"),
        "admins": one("SELECT COUNT(*) FROM users WHERE role='admin'"),
        "connected": one("SELECT COUNT(*) FROM users WHERE session!=''"),
        "blocked": one("SELECT COUNT(*) FROM users WHERE active=0"),
        "autosend": one("SELECT COUNT(*) FROM users WHERE autosend=1 AND session!=''"),
        "new_week": one("SELECT COUNT(*) FROM users WHERE joined>=?", week_utc),
        "active_hosts_week": one(
            "SELECT COUNT(DISTINCT user_id) FROM posts WHERE created>=?", week_utc
        ),
        "lobby_ids_week": one(
            "SELECT COUNT(DISTINCT lobby_id) FROM posts WHERE created>=?", week_utc
        ),
        "new_today": one("SELECT COUNT(*) FROM users WHERE joined>=?", today_utc),
        "posts_today": one("SELECT COUNT(*) FROM posts WHERE created>=?", today_utc),
        "posts_week": one("SELECT COUNT(*) FROM posts WHERE created>=?", week_utc),
        "posts_total": one("SELECT COUNT(*) FROM posts"),
        "top": conn.execute(
            """
            SELECT u.id, u.username, u.name, COUNT(*) AS c
            FROM posts p JOIN users u ON u.id = p.user_id
            WHERE p.created>=?
            GROUP BY u.id ORDER BY c DESC LIMIT 5
            """,
            (week_utc,),
        ).fetchall(),
    }
