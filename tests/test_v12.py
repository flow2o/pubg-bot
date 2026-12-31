"""V12 yadro: migratsiya, eski baza, backup/restore, huquqlar, xavfsizlik, navbat."""
import asyncio
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

import backup
import common
import db
import logsafe
import migrations
import notifier
import perms
import ratelimit
import secure

ROOT = Path(__file__).resolve().parent.parent
SUPER = common.ADMIN_IDS[0]


def _init_in(folder: str) -> None:
    env = {**os.environ, "DATA_DIR": folder}
    subprocess.run([sys.executable, "-c", "import db; db.init()"], cwd=ROOT, env=env, check=True,
                   capture_output=True)


def _counts(path) -> dict:
    con = sqlite3.connect(path)
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                           "AND name NOT LIKE 'sqlite_%'")]
        return {n: con.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in names}
    finally:
        con.close()


def test_legacy_v17_database_keeps_all_rows_and_gets_backup():
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "bot.db"
        shutil.copy(ROOT / "tests" / "fixtures" / "legacy_v17.db", path)
        before = _counts(path)
        _init_in(d)
        after = _counts(path)
        for table, n in before.items():
            assert after[table] >= n, table
        assert list((Path(d) / "backups").glob("bot-pre-migration-*.db"))
        con = sqlite3.connect(path)
        assert migrations.current_version(con) == 6
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        con.close()
        _init_in(d)                                       # ikkinchi ishga tushish hech narsani o'zgartirmaydi
        assert _counts(path) == after


def test_v11_schema_upgrades_to_6_with_indexes():
    old = migrations.MIGRATIONS
    with tempfile.TemporaryDirectory() as d:
        con = sqlite3.connect(Path(d) / "x.db")
        con.executescript(
            "CREATE TABLE users(id INTEGER PRIMARY KEY, role TEXT DEFAULT 'user', username TEXT, active INTEGER "
            "DEFAULT 1, joined TEXT); CREATE TABLE posts(id INTEGER PRIMARY KEY, user_id INTEGER, created TEXT);"
            "CREATE TABLE texts(key TEXT PRIMARY KEY, value TEXT); CREATE TABLE errors(id INTEGER, created TEXT);"
            "CREATE TABLE ocr_events(id INTEGER, created TEXT, kind TEXT);"
            "CREATE TABLE required_chats(id INTEGER PRIMARY KEY); INSERT INTO users(id) VALUES(1);")
        try:
            migrations.MIGRATIONS = old[:5]
            migrations.run(con)
            con.execute("INSERT INTO notifications(user_id, text) VALUES(1, 'eski')")
            con.commit()
        finally:
            migrations.MIGRATIONS = old
        assert migrations.run(con, Path(d) / "b") == [6]
        assert con.execute("SELECT text, dedup_key FROM notifications").fetchone() == ("eski", None)
        assert con.execute("SELECT 1 FROM sqlite_master WHERE name='i_posts_user'").fetchone()
        con.close()


def test_backup_restore_roundtrip_and_rejects_bad_files():
    db.set_text("v12_marker", "bor")
    a, b = backup.snapshot(), backup.snapshot()
    assert a != b and oct(a.stat().st_mode & 0o777) == "0o600"
    b.unlink()
    db.delete_text("v12_marker")
    ok, info = backup.restore_from(a)
    assert ok, info
    assert db.get_text("v12_marker", "") == "bor"
    con = sqlite3.connect(a)
    con.execute("INSERT INTO schema_migrations VALUES(99, 'kelajak', 'now')")
    con.commit()
    con.close()
    db.delete_text("v12_marker")
    ok, info = backup.restore_from(a)
    assert not ok and "yangiroq" in info and db.get_text("v12_marker", "") == ""
    a.write_bytes(b"bu baza emas" * 500)
    assert not backup.restore_from(a)[0]
    a.unlink()


class Bot:
    def __init__(self):
        self.docs, self.msgs = [], []

    async def send_document(self, chat, doc, **k):
        self.docs.append(chat)

    async def send_message(self, chat, text, **k):
        self.msgs.append((chat, text))


async def test_backup_export_needs_permission_and_leaves_no_file():
    bot = Bot()
    assert await backup.send_backup(bot, "t", only=555001) == 0 and not bot.docs
    db.set_role(555002, "admin")
    perms.set_perm(SUPER, 555002, "db", False)
    assert await backup.send_backup(bot, "t", only=555002) == 0
    assert await backup.send_backup(bot, "t", only=SUPER) == 1
    assert not list(db.DATA_DIR.glob("*-tmp-*.db"))


async def test_only_super_admin_can_restore():
    db.set_role(555003, "admin")
    answers = []

    async def answer(text="", **k):
        answers.append(text)

    msg = NS(from_user=NS(id=555003), document=NS(file_id="f", file_size=10), answer=answer)
    await backup.got_db(msg)
    assert 555003 not in backup._pending and "bosh admin" in answers[-1]
    await backup.restore_cb(NS(from_user=NS(id=555003), data="bk:yes", answer=answer), Bot())
    assert "Ruxsat" in answers[-1]


async def test_backup_failure_alerts_once():
    bot = Bot()
    backup._failures = 0
    for _ in range(5):
        await backup.note_result(bot, False)
    assert len(bot.msgs) == len(common.ADMIN_IDS)
    await backup.note_result(bot, True)
    assert backup._failures == 0


def test_permissions_fail_closed():
    db.set_role(555004, "admin")
    assert perms.has_perm(555004, "users") and not perms.has_perm(555004, "phone_view")
    assert not perms.has_perm(555004, "yozuvxatosi") and not perms.has_perm(555004, "manage_admins")
    assert not perms.has_perm(555005, "users")
    assert not perms.set_perm(555004, 555004, "phone_view", True)[0]
    db.set_role(555004, "user")
    assert db.conn.execute("SELECT COUNT(*) FROM admin_users WHERE user_id=555004").fetchone()[0] == 0


def test_secrets_are_redacted_everywhere():
    token = "123456789:" + "A" * 35
    raw = f"https://api.telegram.org/bot{token}/x +998901234567 api_hash=abcdef AIza{'b' * 35}"
    out = logsafe.redact(raw)
    for secret in (token, "998901234567", "abcdef", "AIza"):
        assert secret not in out
    assert logsafe.redact("chat -1001234567890 user 123456789") == "chat -1001234567890 user 123456789"
    try:
        raise RuntimeError(raw)
    except RuntimeError:
        rec = logging.getLogger("t").makeRecord("t", 40, "f", 1, "xato %s", (token,), sys.exc_info())
    assert token not in logging.Formatter().format(rec)
    db.log_error("t", raw)
    assert token not in db.recent_errors(1)[0]["message"]


def test_config_and_sql_guards():
    assert common.parse_ids("1, 2,abc,,2,-5") == [1, 2]
    for bad in (lambda: db.set_setting(1, "role", "admin"), lambda: db.daily_counts("fsm; DROP", "", 0)):
        try:
            bad()
            raise AssertionError("rad etilishi kerak edi")
        except ValueError:
            pass


def test_phone_encryption_and_health():
    enc = secure.encrypt("+998901234567")
    assert "998" not in enc and secure.decrypt(enc) == "+998901234567"
    assert not [w for w in secure.diagnostics() if "quick_check" in w]


async def test_rate_limit():
    mw = ratelimit.RateLimitMiddleware(limit=2, window=10)
    assert [mw.allow(1, 0), mw.allow(1, 1), mw.allow(1, 2), mw.allow(1, 11)] == [True, True, False, True]
    seen, warned = [], []

    async def handler(event, data):
        seen.append(1)

    async def answer(text):
        warned.append(text)

    ev = NS(from_user=NS(id=777), chat=NS(type="private"), answer=answer)
    for _ in range(5):
        await mw(handler, ev, {})
    assert len(seen) == 2 and len(warned) == 1
    for _ in range(5):
        await mw(handler, NS(from_user=NS(id=SUPER), chat=NS(type="private")), {})
    assert len(seen) == 7


async def test_notifications_dedup_and_backoff():
    db.conn.execute("DELETE FROM notifications")
    assert notifier.enqueue(1, "a", dedup="k1") and notifier.enqueue(1, "a", dedup="k1") == 0

    class Fail:
        async def send_message(self, *a):
            raise RuntimeError("tarmoq")

    assert await notifier.flush(Fail()) == 0
    row = db.conn.execute("SELECT tries, status, next_attempt FROM notifications").fetchone()
    assert row["tries"] == 1 and row["status"] == "pending" and row["next_attempt"]
    assert notifier.pending() == []                      # backoff tugamaguncha qayta urinmaydi
    db.conn.execute("DELETE FROM notifications")
    db.conn.commit()
