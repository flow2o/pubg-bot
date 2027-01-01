"""AVTO XABAR: vazifalar, guruhlar, tarix va sozlamalar bazasi.

Mavjud V17 bazasi (bot.db) o'chirilmaydi: yangi jadvallar `init()` orqali qo'shiladi
(CREATE TABLE IF NOT EXISTS + kerak bo'lsa ALTER TABLE), shuning uchun eski baza bilan ham,
zaxiradan tiklangan baza bilan ham xavfsiz ishlaydi.
"""
import time

import db

conn = db.conn

# vazifa holatlari
DRAFT, RUNNING, PAUSED, STOPPED, DONE, DELETED = (
    "draft", "running", "paused", "stopped", "done", "deleted")
STATUS_LABEL = {
    DRAFT: "📝 Qoralama", RUNNING: "🟢 Ishlamoqda", PAUSED: "⏸ Pauza",
    STOPPED: "⏹ To'xtatilgan", DONE: "✅ Yakunlangan", DELETED: "🗑 O'chirilgan",
}

# standart sozlamalar (admin o'zgartiradi)
DEFAULTS = {
    "interval_min": "120",       # sikllar orasidagi interval (daqiqa)
    "gap_sec": "5",              # guruhlar orasidagi kutish (soniya)
    "min_gap_sec": "2",          # xavfsizlik: guruhlar orasidagi eng kam kutish
    "min_interval_min": "5",     # xavfsizlik: eng kam interval
    "max_groups": "50",          # bitta vazifadagi eng ko'p guruh
    "daily_limit": "500",        # bitta akkauntdan kuniga eng ko'p xabar
    "disable_after": "3",        # shuncha ketma-ket xatodan keyin guruh o'chiriladi
    "perm_mode": "all",          # all = hamma adminlar, list = faqat ro'yxatdagilar
    "allowed_admins": "",        # perm_mode=list bo'lsa: vergul bilan ID lar
    "notify_done": "1",          # sikl yakunida hisobot yuborish
}

_JOB_COLS = (
    ("name", "TEXT NOT NULL DEFAULT ''"),
    ("status", "TEXT NOT NULL DEFAULT 'draft'"),
    ("pause_reason", "TEXT NOT NULL DEFAULT ''"),
    ("text", "TEXT NOT NULL DEFAULT ''"),             # oddiy matn (yoki rasm/video izohi)
    ("entities", "TEXT NOT NULL DEFAULT '[]'"),       # formatlash (JSON): qalin, havola, spoyler ...
    ("media_type", "TEXT NOT NULL DEFAULT ''"),        # '', photo, video
    ("media_file_id", "TEXT NOT NULL DEFAULT ''"),
    ("media_uid", "TEXT NOT NULL DEFAULT ''"),         # file_unique_id (mahalliy kesh nomi)
    ("interval_min", "INTEGER NOT NULL DEFAULT 120"),
    ("gap_sec", "INTEGER NOT NULL DEFAULT 5"),
    ("repeat", "INTEGER NOT NULL DEFAULT 1"),          # 1 = takrorlash, 0 = bir marta
    ("start_ts", "INTEGER NOT NULL DEFAULT 0"),        # 0 = ishga tushirilishi bilan
    ("end_ts", "INTEGER NOT NULL DEFAULT 0"),          # 0 = cheksiz
    ("max_cycles", "INTEGER NOT NULL DEFAULT 0"),      # 0 = cheksiz
    ("cycle_no", "INTEGER NOT NULL DEFAULT 0"),
    ("cycle_active", "INTEGER NOT NULL DEFAULT 0"),    # 1 = sikl o'rtasida
    ("next_run_ts", "INTEGER NOT NULL DEFAULT 0"),
    ("last_run_ts", "INTEGER NOT NULL DEFAULT 0"),
    ("created_ts", "INTEGER NOT NULL DEFAULT 0"),
    ("fwd_from", "TEXT NOT NULL DEFAULT ''"),       # uzatiladigan kanal (@nom yoki -100...)
    ("fwd_msg", "INTEGER NOT NULL DEFAULT 0"),
    ("updated_ts", "INTEGER NOT NULL DEFAULT 0"),
)


def init() -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS auto_message_jobs(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS auto_message_accounts(
            owner_id INTEGER PRIMARY KEY,
            tg_id INTEGER NOT NULL DEFAULT 0,
            username TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL DEFAULT '',
            phone_mask TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL DEFAULT 'ok',
            flood_until INTEGER NOT NULL DEFAULT 0,
            last_ok_ts INTEGER NOT NULL DEFAULT 0,
            connected_ts INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS auto_message_lease(
            name TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            expires_ts INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS auto_message_chats(
            job_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            username TEXT NOT NULL DEFAULT '',
            pos INTEGER NOT NULL DEFAULT 0,
            enabled INTEGER NOT NULL DEFAULT 1,
            fail_streak INTEGER NOT NULL DEFAULT 0,
            last_status TEXT NOT NULL DEFAULT '',
            last_error TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(job_id, chat_id)
        );
        CREATE TABLE IF NOT EXISTS auto_message_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER NOT NULL,
            cycle INTEGER NOT NULL DEFAULT 0,
            chat_id INTEGER NOT NULL,
            chat_title TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,            -- sending | ok | error | test
            error TEXT NOT NULL DEFAULT '',
            msg_id INTEGER NOT NULL DEFAULT 0,
            ts INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS ix_amlogs_job ON auto_message_logs(job_id, id);
        CREATE INDEX IF NOT EXISTS ix_amlogs_ts ON auto_message_logs(ts);
        -- bir siklda bir guruhga ikki marta yuborilmasligining bazadagi kafolati
        CREATE UNIQUE INDEX IF NOT EXISTS ux_amlogs_once
            ON auto_message_logs(job_id, cycle, chat_id) WHERE status IN ('sending','ok');
        CREATE TABLE IF NOT EXISTS auto_message_settings(
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS auto_message_templates(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            text TEXT NOT NULL DEFAULT '',
            entities TEXT NOT NULL DEFAULT '[]',
            media_type TEXT NOT NULL DEFAULT '',
            media_file_id TEXT NOT NULL DEFAULT '',
            media_uid TEXT NOT NULL DEFAULT '',
            created_by INTEGER NOT NULL DEFAULT 0,
            created_ts INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS auto_message_audit(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts INTEGER NOT NULL,
            actor_id INTEGER NOT NULL,
            job_id INTEGER NOT NULL DEFAULT 0,
            action TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT ''
        );
        """
    )
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(auto_message_jobs)")}
    ccols = {r[1] for r in conn.execute("PRAGMA table_info(auto_message_chats)")}
    if "kind" not in ccols:      # eski bazalar: guruh/kanal turi (bo'sh = guruh)
        conn.execute("ALTER TABLE auto_message_chats ADD COLUMN kind TEXT NOT NULL DEFAULT ''")
    tcols = {r[1] for r in conn.execute("PRAGMA table_info(auto_message_templates)")}
    for col, ddl in (("fwd_from", "TEXT NOT NULL DEFAULT ''"), ("fwd_msg", "INTEGER NOT NULL DEFAULT 0")):
        if col not in tcols:
            conn.execute(f"ALTER TABLE auto_message_templates ADD COLUMN {col} {ddl}")
    for col, ddl in _JOB_COLS:
        if col not in cols:
            conn.execute(f"ALTER TABLE auto_message_jobs ADD COLUMN {col} {ddl}")
    conn.commit()


def now() -> int:
    return int(time.time())


def acquire_lease(owner: str, ttl: int = 30, name: str = "scheduler") -> bool:
    """Bir nechta nusxa ishga tushsa (Render deploy paytida eski va yangi) faqat bittasi yuboradi.
    Ijara `ttl` soniyaga beriladi va har tickda uzaytiriladi; egasi o'lsa, ijara o'zi tugaydi."""
    import migrations
    t = now()
    with migrations.tx(conn):
        row = conn.execute("SELECT owner, expires_ts FROM auto_message_lease WHERE name=?", (name,)).fetchone()
        if row and row["owner"] != owner and row["expires_ts"] > t:
            return False
        conn.execute(
            "INSERT INTO auto_message_lease(name, owner, expires_ts) VALUES(?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET owner=excluded.owner, expires_ts=excluded.expires_ts",
            (name, owner, t + ttl))
    return True


# ---------- akkaunt holati (avto xabar uchun) ----------

def account_get(owner_id: int):
    return conn.execute("SELECT * FROM auto_message_accounts WHERE owner_id=?", (owner_id,)).fetchone()


def mask_phone(phone: str) -> str:
    d = "".join(ch for ch in (phone or "") if ch.isdigit())
    return f"+{d[:3]}{'*' * max(0, len(d) - 7)}{d[-4:]}" if len(d) >= 8 else ("+" + d if d else "")


def account_save(owner_id: int, tg_id: int, username: str, name: str, phone: str) -> None:
    conn.execute(
        "INSERT INTO auto_message_accounts(owner_id, tg_id, username, name, phone_mask, state, flood_until, connected_ts) "
        "VALUES(?,?,?,?,?,'ok',0,?) ON CONFLICT(owner_id) DO UPDATE SET tg_id=excluded.tg_id, username=excluded.username, "
        "name=excluded.name, phone_mask=excluded.phone_mask, state='ok', flood_until=0, connected_ts=excluded.connected_ts",
        (owner_id, tg_id, username or "", name or "", mask_phone(phone), now()))
    conn.commit()


def account_mark(owner_id: int, state: str | None = None, flood_until: int | None = None, ok: bool = False) -> None:
    """Holat: 'ok' | 'expired'. Muvaffaqiyatli yuborishda ok=True (FloodWait tugagan hisoblanadi)."""
    if not account_get(owner_id):
        conn.execute("INSERT INTO auto_message_accounts(owner_id) VALUES(?)", (owner_id,))
    if state is not None:
        conn.execute("UPDATE auto_message_accounts SET state=? WHERE owner_id=?", (state, owner_id))
    if flood_until is not None:
        conn.execute("UPDATE auto_message_accounts SET flood_until=? WHERE owner_id=?", (flood_until, owner_id))
    if ok:
        conn.execute("UPDATE auto_message_accounts SET last_ok_ts=?, flood_until=0, state='ok' WHERE owner_id=?",
                     (now(), owner_id))
    conn.commit()


def account_forget(owner_id: int) -> None:
    conn.execute("DELETE FROM auto_message_accounts WHERE owner_id=?", (owner_id,))
    conn.commit()


def account_state(owner_id: int, has_session: bool) -> tuple[str, str]:
    """(kod, o'zbekcha holat): connected | none | expired | flood."""
    a = account_get(owner_id)
    t = now()
    if not has_session:
        if a and a["state"] == "expired":
            return "expired", "Sessiya eskirgan"
        return "none", "Ulanmagan"
    if a and a["state"] == "expired":
        return "expired", "Sessiya eskirgan"
    if a and a["flood_until"] > t:
        return "flood", f"FloodWait {a['flood_until'] - t} soniya"
    return "connected", "Ulangan"


def last_send_ts(owner_id: int) -> int:
    r = conn.execute("SELECT MAX(l.ts) FROM auto_message_logs l JOIN auto_message_jobs j ON j.id=l.job_id "
                     "WHERE l.status='ok' AND j.owner_id=?", (owner_id,)).fetchone()
    return int(r[0] or 0)


def kind_counts(owner_id: int) -> tuple[int, int]:
    """(guruhlar, kanallar): akkauntning faol vazifalaridagi tanlangan chatlar (takrorlarsiz)."""
    rows = conn.execute(
        "SELECT c.chat_id, MAX(c.kind) AS k FROM auto_message_chats c JOIN auto_message_jobs j ON j.id=c.job_id "
        "WHERE j.owner_id=? AND j.status!='deleted' AND c.enabled=1 GROUP BY c.chat_id", (owner_id,)).fetchall()
    ch = sum(1 for r in rows if r["k"] == "kanal")
    return len(rows) - ch, ch


def release_lease(owner: str, name: str = "scheduler") -> None:
    conn.execute("DELETE FROM auto_message_lease WHERE name=? AND owner=?", (name, owner))
    conn.commit()


def is_allowed(uid: int) -> bool:
    """AVTO XABAR bo'limiga kirish: hamma uchun ochiq (har kim o'z akkauntini ulab ishlatadi)."""
    return True
    from common import is_admin, is_super  # eski (admin cheklovi) mantiq: endi ishlatilmaydi
    if is_super(uid):
        return True
    if not is_admin(uid):
        return False
    if get_setting("perm_mode") != "list":
        return True
    return str(uid) in {x.strip() for x in get_setting("allowed_admins").split(",") if x.strip()}


# ---------- sozlamalar ----------

def get_setting(key: str) -> str:
    r = conn.execute("SELECT value FROM auto_message_settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else DEFAULTS.get(key, "")


def get_int(key: str) -> int:
    try:
        return int(get_setting(key))
    except ValueError:
        return int(DEFAULTS.get(key, "0") or 0)


def set_setting(key: str, value) -> None:
    conn.execute(
        "INSERT INTO auto_message_settings(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
    conn.commit()


# ---------- vazifalar ----------

def create_job(owner_id: int, name: str) -> int:
    t = now()
    cur = conn.execute(
        "INSERT INTO auto_message_jobs(owner_id, name, interval_min, gap_sec, created_ts, updated_ts) "
        "VALUES(?,?,?,?,?,?)",
        (owner_id, name, get_int("interval_min"), get_int("gap_sec"), t, t))
    conn.commit()
    jid = cur.lastrowid
    if not name:
        conn.execute("UPDATE auto_message_jobs SET name=? WHERE id=?", (f"Vazifa #{jid:03d}", jid))
        conn.commit()
    return jid


def get_job(job_id: int):
    return conn.execute("SELECT * FROM auto_message_jobs WHERE id=?", (job_id,)).fetchone()


def list_jobs(owner_id: int | None = None, statuses: tuple | None = None):
    q, args = "SELECT * FROM auto_message_jobs WHERE status!='deleted'", []
    if owner_id is not None:
        q += " AND owner_id=?"
        args.append(owner_id)
    if statuses:
        q += f" AND status IN ({','.join('?' * len(statuses))})"
        args += list(statuses)
    return conn.execute(q + " ORDER BY id DESC", args).fetchall()


_JOB_FIELDS = {c for c, _ in _JOB_COLS}


def update_job(job_id: int, **fields) -> None:
    bad = set(fields) - _JOB_FIELDS
    if bad:
        raise ValueError(f"noto'g'ri maydon: {bad}")
    fields["updated_ts"] = now()
    sets = ", ".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE auto_message_jobs SET {sets} WHERE id=?", (*fields.values(), job_id))
    conn.commit()


# ---------- guruhlar ----------

def job_chats(job_id: int, only_enabled: bool = False):
    q = "SELECT * FROM auto_message_chats WHERE job_id=?"
    if only_enabled:
        q += " AND enabled=1"
    return conn.execute(q + " ORDER BY pos, rowid", (job_id,)).fetchall()


def chat_ids(job_id: int) -> set[int]:
    return {r["chat_id"] for r in job_chats(job_id)}


def add_chat(job_id: int, chat_id: int, title: str, username: str = "", kind: str = "") -> None:
    pos = conn.execute("SELECT COALESCE(MAX(pos),0)+1 FROM auto_message_chats WHERE job_id=?",
                       (job_id,)).fetchone()[0]
    conn.execute(
        "INSERT OR IGNORE INTO auto_message_chats(job_id,chat_id,title,username,pos,kind) VALUES(?,?,?,?,?,?)",
        (job_id, chat_id, title, username, pos, kind))
    conn.execute("UPDATE auto_message_chats SET title=?, username=?, kind=CASE WHEN ?!='' THEN ? ELSE kind END "
                 "WHERE job_id=? AND chat_id=?", (title, username, kind, kind, job_id, chat_id))
    conn.commit()


def del_chat(job_id: int, chat_id: int) -> None:
    conn.execute("DELETE FROM auto_message_chats WHERE job_id=? AND chat_id=?", (job_id, chat_id))
    conn.commit()


def clear_chats(job_id: int) -> None:
    conn.execute("DELETE FROM auto_message_chats WHERE job_id=?", (job_id,))
    conn.commit()


def set_chat_enabled(job_id: int, chat_id: int, enabled: bool) -> None:
    conn.execute("UPDATE auto_message_chats SET enabled=?, fail_streak=0 WHERE job_id=? AND chat_id=?",
                 (1 if enabled else 0, job_id, chat_id))
    conn.commit()


def chat_result(job_id: int, chat_id: int, ok: bool, error: str = "") -> int:
    """Guruhning oxirgi holatini yangilaydi; ketma-ket xatolar sonini qaytaradi."""
    if ok:
        conn.execute("UPDATE auto_message_chats SET fail_streak=0,last_status='ok',last_error='' "
                     "WHERE job_id=? AND chat_id=?", (job_id, chat_id))
    else:
        conn.execute("UPDATE auto_message_chats SET fail_streak=fail_streak+1,last_status='error',"
                     "last_error=? WHERE job_id=? AND chat_id=?", (error[:200], job_id, chat_id))
    conn.commit()
    r = conn.execute("SELECT fail_streak FROM auto_message_chats WHERE job_id=? AND chat_id=?",
                     (job_id, chat_id)).fetchone()
    return r["fail_streak"] if r else 0


def chat_health(owner_id: int) -> dict[int, str]:
    """Egasining vazifalaridagi guruhlar: oxirgi yuborish xatosi bo'lganlar {chat_id: xato}."""
    rows = conn.execute(
        "SELECT c.chat_id, c.last_error FROM auto_message_chats c JOIN auto_message_jobs j ON j.id=c.job_id "
        "WHERE j.owner_id=? AND j.status!='deleted' AND c.last_status='error'", (owner_id,)).fetchall()
    return {r["chat_id"]: r["last_error"] for r in rows}


# ---------- tarix ----------

def reserve_send(job_id: int, cycle: int, chat_id: int, title: str) -> int | None:
    """Yuborishdan OLDIN 'sending' yozuvi ochadi. Shu siklda bu guruhga allaqachon
    yuborilgan/yuborilmoqda bo'lsa None qaytaradi (takroriy yuborish yo'q)."""
    try:
        cur = conn.execute(
            "INSERT INTO auto_message_logs(job_id,cycle,chat_id,chat_title,status,ts) "
            "VALUES(?,?,?,?,'sending',?)", (job_id, cycle, chat_id, title, now()))
        conn.commit()
        return cur.lastrowid
    except Exception:  # UNIQUE: allaqachon bor
        conn.rollback()
        return None


def drop_log(log_id: int) -> None:
    """Urinish hisobga olinmaydi (masalan FloodWait): yozuv o'chiriladi, guruh qayta uriniladi."""
    conn.execute("DELETE FROM auto_message_logs WHERE id=?", (log_id,))
    conn.commit()


def finish_send(log_id: int, ok: bool, error: str = "", msg_id: int = 0) -> None:
    conn.execute("UPDATE auto_message_logs SET status=?, error=?, msg_id=?, ts=? WHERE id=?",
                 ("ok" if ok else "error", error[:300], msg_id or 0, now(), log_id))
    conn.commit()


def log_test(job_id: int, chat_id: int, title: str, ok: bool, error: str = "", msg_id: int = 0) -> None:
    conn.execute(
        "INSERT INTO auto_message_logs(job_id,cycle,chat_id,chat_title,status,error,msg_id,ts) "
        "VALUES(?,0,?,?,?,?,?,?)",
        (job_id, chat_id, title, "test" if ok else "error", error[:300], msg_id or 0, now()))
    conn.commit()


def done_in_cycle(job_id: int, cycle: int) -> set[int]:
    """Shu siklda qayta ishlangan guruhlar (ok / xato / noaniq 'sending')."""
    rows = conn.execute("SELECT chat_id FROM auto_message_logs WHERE job_id=? AND cycle=?",
                        (job_id, cycle)).fetchall()
    return {r["chat_id"] for r in rows}


def recover_sending() -> int:
    """Bot yo'qolgan paytda 'sending' da qolganlar: xabar ketgan-ketmaganini bilib bo'lmaydi,
    shuning uchun takror yubormaslik uchun 'noaniq' deb belgilanadi."""
    cur = conn.execute(
        "UPDATE auto_message_logs SET status='error', error='noaniq: bot qayta ishga tushgan' "
        "WHERE status='sending'")
    conn.commit()
    # 'error' bo'lgani uchun UNIQUE indeksdan chiqadi, lekin done_in_cycle baribir ko'radi
    return cur.rowcount


def logs(job_id: int, limit: int = 10, offset: int = 0, errors_only: bool = False):
    q = "SELECT * FROM auto_message_logs WHERE job_id=?"
    if errors_only:
        q += " AND status='error'"
    return conn.execute(q + " ORDER BY id DESC LIMIT ? OFFSET ?", (job_id, limit, offset)).fetchall()


def logs_count(job_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM auto_message_logs WHERE job_id=?", (job_id,)).fetchone()[0]


def all_logs(job_id: int):
    return conn.execute("SELECT * FROM auto_message_logs WHERE job_id=? ORDER BY id", (job_id,)).fetchall()


def job_stats(job_id: int) -> dict:
    r = conn.execute(
        "SELECT SUM(status IN ('ok','test')) ok, SUM(status='error') err, MAX(ts) last "
        "FROM auto_message_logs WHERE job_id=?", (job_id,)).fetchone()
    return {"ok": r["ok"] or 0, "err": r["err"] or 0, "last": r["last"] or 0}


def cycle_stats(job_id: int, cycle: int) -> dict:
    r = conn.execute(
        "SELECT SUM(status='ok') ok, SUM(status='error') err FROM auto_message_logs "
        "WHERE job_id=? AND cycle=?", (job_id, cycle)).fetchone()
    return {"ok": r["ok"] or 0, "err": r["err"] or 0}


def sent_since(ts: int, owner_id: int | None = None) -> int:
    q = ("SELECT COUNT(*) FROM auto_message_logs l JOIN auto_message_jobs j ON j.id=l.job_id "
         "WHERE l.status='ok' AND l.ts>=?")
    args = [ts]
    if owner_id is not None:
        q += " AND j.owner_id=?"
        args.append(owner_id)
    return conn.execute(q, args).fetchone()[0]


def errors_since(ts: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM auto_message_logs WHERE status='error' AND ts>=?",
                        (ts,)).fetchone()[0]


def per_job_since(ts: int):
    return conn.execute(
        "SELECT j.id, j.name, SUM(l.status='ok') ok, SUM(l.status='error') err "
        "FROM auto_message_logs l JOIN auto_message_jobs j ON j.id=l.job_id "
        "WHERE l.ts>=? GROUP BY j.id ORDER BY ok DESC", (ts,)).fetchall()


# ---------- shablonlar ----------

def add_template(name: str, text: str, entities: str, media_type: str, file_id: str, uid: str,
                 by: int, fwd_from: str = "", fwd_msg: int = 0) -> int:
    cur = conn.execute(
        "INSERT INTO auto_message_templates(name,text,entities,media_type,media_file_id,media_uid,"
        "created_by,created_ts,fwd_from,fwd_msg) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (name, text, entities, media_type, file_id, uid, by, now(), fwd_from, fwd_msg))
    conn.commit()
    return cur.lastrowid


def list_templates():
    return conn.execute("SELECT * FROM auto_message_templates ORDER BY id DESC").fetchall()


def get_template(tid: int):
    return conn.execute("SELECT * FROM auto_message_templates WHERE id=?", (tid,)).fetchone()


def del_template(tid: int) -> None:
    conn.execute("DELETE FROM auto_message_templates WHERE id=?", (tid,))
    conn.commit()


# ---------- adminlar tarixi ----------

def audit(actor_id: int, action: str, job_id: int = 0, details: str = "") -> None:
    conn.execute("INSERT INTO auto_message_audit(ts,actor_id,job_id,action,details) VALUES(?,?,?,?,?)",
                 (now(), actor_id, job_id, action, details[:300]))
    conn.commit()


def audit_list(limit: int = 15, job_id: int | None = None):
    if job_id:
        return conn.execute("SELECT * FROM auto_message_audit WHERE job_id=? ORDER BY id DESC LIMIT ?",
                            (job_id, limit)).fetchall()
    return conn.execute("SELECT * FROM auto_message_audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
