"""Guruh boshqaruvi va himoya moduli (guard*.py) uchun baza jadvallari.

Mavjud jadvallarga tegilmaydi: hammasi `gg_` prefiksli yangi jadvallar, `CREATE IF NOT EXISTS`
bilan qo'shiladi. Ulanish umumiy db.conn (LockedConnection) orqali ishlaydi.
"""
import time

import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS gg_chats(
    chat_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    added_by INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    updated REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS gg_settings(
    chat_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(chat_id, key)
);
CREATE TABLE IF NOT EXISTS gg_required(
    chat_id INTEGER NOT NULL,
    req_id INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(chat_id, req_id)
);
CREATE TABLE IF NOT EXISTS gg_warns(
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS gg_trusted(
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    PRIMARY KEY(chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS gg_pending(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,              -- 'c' = guruhdagi captcha, 'j' = qo'shilish so'rovi
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | passed | failed | approved | declined | expired
    answer TEXT NOT NULL DEFAULT '',
    msg_id INTEGER NOT NULL DEFAULT 0,
    dm_chat_id INTEGER NOT NULL DEFAULT 0,
    expires_at REAL NOT NULL DEFAULT 0,
    created REAL NOT NULL DEFAULT 0,
    decided REAL NOT NULL DEFAULT 0,
    UNIQUE(kind, chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS gg_jobs(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    msg_id INTEGER NOT NULL,
    run_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS gg_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL DEFAULT 0,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS gg_log_chat_ts ON gg_log(chat_id, ts);
CREATE TABLE IF NOT EXISTS gg_mutes(
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    until REAL NOT NULL DEFAULT 0,   -- 0 = abadiy
    PRIMARY KEY(chat_id, user_id)
);
"""


def init() -> None:
    db.conn.executescript(SCHEMA)


# ---------- guruhlar ----------

def upsert_chat(chat_id: int, title: str, added_by: int = 0, active: bool = True) -> None:
    db.conn.execute(
        "INSERT INTO gg_chats(chat_id, title, added_by, active, updated) VALUES(?,?,?,?,?) "
        "ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title, active=excluded.active, "
        "added_by=CASE WHEN excluded.added_by>0 THEN excluded.added_by ELSE gg_chats.added_by END, "
        "updated=excluded.updated",
        (chat_id, title or "", added_by, 1 if active else 0, time.time()),
    )
    db.conn.commit()


def get_chat(chat_id: int):
    return db.conn.execute("SELECT * FROM gg_chats WHERE chat_id=?", (chat_id,)).fetchone()


def list_chats(active_only: bool = True):
    q = "SELECT * FROM gg_chats" + (" WHERE active=1" if active_only else "") + " ORDER BY title"
    return db.conn.execute(q).fetchall()


# ---------- sozlamalar (kalit-qiymat, har guruh alohida) ----------

def get_setting(chat_id: int, key: str, default: str = "") -> str:
    row = db.conn.execute("SELECT value FROM gg_settings WHERE chat_id=? AND key=?", (chat_id, key)).fetchone()
    return row["value"] if row else default


def set_setting(chat_id: int, key: str, value: str) -> None:
    db.conn.execute(
        "INSERT INTO gg_settings(chat_id, key, value) VALUES(?,?,?) "
        "ON CONFLICT(chat_id, key) DO UPDATE SET value=excluded.value",
        (chat_id, key, str(value)),
    )
    db.conn.commit()


# ---------- majburiy obuna kanallari (guruhga xos) ----------

def list_required(chat_id: int):
    return db.conn.execute("SELECT * FROM gg_required WHERE chat_id=? ORDER BY title", (chat_id,)).fetchall()


def add_required(chat_id: int, req_id: int, title: str, url: str) -> None:
    db.conn.execute(
        "INSERT INTO gg_required(chat_id, req_id, title, url) VALUES(?,?,?,?) "
        "ON CONFLICT(chat_id, req_id) DO UPDATE SET title=excluded.title, url=excluded.url",
        (chat_id, req_id, title, url),
    )
    db.conn.commit()


def del_required(chat_id: int, req_id: int) -> None:
    db.conn.execute("DELETE FROM gg_required WHERE chat_id=? AND req_id=?", (chat_id, req_id))
    db.conn.commit()


# ---------- ogohlantirishlar va ishonchlilar ----------

def add_warn(chat_id: int, user_id: int) -> int:
    db.conn.execute(
        "INSERT INTO gg_warns(chat_id, user_id, count) VALUES(?,?,1) "
        "ON CONFLICT(chat_id, user_id) DO UPDATE SET count=count+1",
        (chat_id, user_id),
    )
    db.conn.commit()
    row = db.conn.execute("SELECT count FROM gg_warns WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()
    return row["count"]


def get_warns(chat_id: int, user_id: int) -> int:
    row = db.conn.execute("SELECT count FROM gg_warns WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()
    return row["count"] if row else 0


def set_warns(chat_id: int, user_id: int, count: int) -> None:
    db.conn.execute(
        "INSERT INTO gg_warns(chat_id, user_id, count) VALUES(?,?,?) "
        "ON CONFLICT(chat_id, user_id) DO UPDATE SET count=excluded.count",
        (chat_id, user_id, max(0, count)),
    )
    db.conn.commit()


def is_trusted(chat_id: int, user_id: int) -> bool:
    return db.conn.execute("SELECT 1 FROM gg_trusted WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone() is not None


def set_trusted(chat_id: int, user_id: int, on: bool) -> None:
    if on:
        db.conn.execute("INSERT OR IGNORE INTO gg_trusted(chat_id, user_id) VALUES(?,?)", (chat_id, user_id))
    else:
        db.conn.execute("DELETE FROM gg_trusted WHERE chat_id=? AND user_id=?", (chat_id, user_id))
    db.conn.commit()


def count_trusted(chat_id: int) -> int:
    return db.conn.execute("SELECT COUNT(*) AS n FROM gg_trusted WHERE chat_id=?", (chat_id,)).fetchone()["n"]


# ---------- kutilayotgan amallar: captcha va qo'shilish so'rovlari ----------

def get_pending(kind: str, chat_id: int, user_id: int):
    return db.conn.execute(
        "SELECT * FROM gg_pending WHERE kind=? AND chat_id=? AND user_id=?", (kind, chat_id, user_id)
    ).fetchone()


def put_pending(kind: str, chat_id: int, user_id: int, **fields) -> None:
    """Yozuvni yaratadi yoki yangilaydi (kind+chat+user bo'yicha yagona)."""
    now = time.time()
    base = {"status": "pending", "answer": "", "msg_id": 0, "dm_chat_id": 0, "expires_at": 0.0,
            "created": now, "decided": 0.0}
    base.update(fields)
    cols = ",".join(base.keys())
    marks = ",".join("?" * (len(base) + 3))
    sets = ",".join(f"{k}=excluded.{k}" for k in base)
    db.conn.execute(
        f"INSERT INTO gg_pending(kind, chat_id, user_id, {cols}) VALUES({marks}) "
        f"ON CONFLICT(kind, chat_id, user_id) DO UPDATE SET {sets}",
        (kind, chat_id, user_id, *base.values()),
    )
    db.conn.commit()


def set_pending_status(kind: str, chat_id: int, user_id: int, status: str) -> None:
    db.conn.execute(
        "UPDATE gg_pending SET status=?, decided=? WHERE kind=? AND chat_id=? AND user_id=?",
        (status, time.time(), kind, chat_id, user_id),
    )
    db.conn.commit()


def due_pending(kind: str, now: float):
    return db.conn.execute(
        "SELECT * FROM gg_pending WHERE kind=? AND status='pending' AND expires_at>0 AND expires_at<=?",
        (kind, now),
    ).fetchall()


def list_pending_joins(chat_id: int, status: str = "pending"):
    return db.conn.execute(
        "SELECT * FROM gg_pending WHERE kind='j' AND chat_id=? AND status=? ORDER BY created", (chat_id, status)
    ).fetchall()


def count_joins(chat_id: int, status: str, since: float = 0.0) -> int:
    return db.conn.execute(
        "SELECT COUNT(*) AS n FROM gg_pending WHERE kind='j' AND chat_id=? AND status=? AND decided>=?",
        (chat_id, status, since),
    ).fetchone()["n"]


def approved_since(chat_id: int, since: float) -> int:
    return count_joins(chat_id, "approved", since)


# ---------- rejalashtirilgan xabarni o'chirish ----------

def add_job(chat_id: int, msg_id: int, delay: float) -> None:
    db.conn.execute("INSERT INTO gg_jobs(chat_id, msg_id, run_at) VALUES(?,?,?)", (chat_id, msg_id, time.time() + delay))
    db.conn.commit()


def due_jobs(now: float):
    return db.conn.execute("SELECT * FROM gg_jobs WHERE run_at<=? ORDER BY run_at LIMIT 50", (now,)).fetchall()


def del_job(job_id: int) -> None:
    db.conn.execute("DELETE FROM gg_jobs WHERE id=?", (job_id,))
    db.conn.commit()


# ---------- harakatlar jurnali ----------

def log(chat_id: int, action: str, user_id: int = 0, detail: str = "") -> None:
    db.conn.execute(
        "INSERT INTO gg_log(chat_id, user_id, action, detail, ts) VALUES(?,?,?,?,?)",
        (chat_id, user_id, action, detail[:300], time.time()),
    )
    db.conn.commit()


def count_log(chat_id: int, action: str, since: float = 0.0) -> int:
    return db.conn.execute(
        "SELECT COUNT(*) AS n FROM gg_log WHERE chat_id=? AND action=? AND ts>=?", (chat_id, action, since)
    ).fetchone()["n"]


def recent_log(chat_id: int, limit: int = 5):
    return db.conn.execute(
        "SELECT * FROM gg_log WHERE chat_id=? ORDER BY ts DESC LIMIT ?", (chat_id, limit)
    ).fetchall()


# ---------- cheklangan a'zolar (mute) ro'yxati: /unmute tugmalari uchun ----------

def add_mute(chat_id: int, user_id: int, name: str, until: float) -> None:
    db.conn.execute(
        "INSERT INTO gg_mutes(chat_id, user_id, name, until) VALUES(?,?,?,?) "
        "ON CONFLICT(chat_id, user_id) DO UPDATE SET name=excluded.name, until=excluded.until",
        (chat_id, user_id, name or "", until or 0),
    )
    db.conn.commit()


def del_mute(chat_id: int, user_id: int) -> None:
    db.conn.execute("DELETE FROM gg_mutes WHERE chat_id=? AND user_id=?", (chat_id, user_id))
    db.conn.commit()


def list_mutes(chat_id: int, now: float, limit: int = 20):
    """Hali cheklangan (muddati tugamagan) a'zolar. Muddati tugaganlar o'chiriladi."""
    db.conn.execute("DELETE FROM gg_mutes WHERE chat_id=? AND until>0 AND until<=?", (chat_id, now))
    db.conn.commit()
    return db.conn.execute(
        "SELECT * FROM gg_mutes WHERE chat_id=? ORDER BY name, user_id LIMIT ?", (chat_id, limit)
    ).fetchall()
