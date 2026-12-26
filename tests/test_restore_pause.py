"""Tiklash (integrity) va pauza xabari (guruhda jim) uchun testlar."""
import sqlite3
from types import SimpleNamespace

import pytest

try:
    import aiogram
    _REAL_AIOGRAM = bool(getattr(aiogram, "__version__", None))
except ImportError:
    _REAL_AIOGRAM = False
if not _REAL_AIOGRAM:   # sandbox stub'ida backup.py dagi aiogram importlari yo'q
    pytest.skip("haqiqiy aiogram kerak: pip install -r requirements.txt", allow_module_level=True)

import backup  # noqa: E402
import db  # noqa: E402


def _make_backup(path, users=3, posts=2, corrupt=False):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")
    con.execute("CREATE TABLE posts (id INTEGER PRIMARY KEY, body TEXT)")
    con.executemany("INSERT INTO users(id,name) VALUES(?,?)", [(i, f"u{i}") for i in range(users)])
    con.executemany("INSERT INTO posts(id,body) VALUES(?,?)", [(i, "x" * 200) for i in range(posts)])
    con.commit()
    con.close()
    if corrupt:
        # Sahifalar tuzilishini buzamiz: fayl ochiladi, lekin integrity_check xato beradi
        data = bytearray(path.read_bytes())
        for off in range(4096, len(data) - 8, 4096):
            data[off + 1:off + 4] = b"\xff\x00\xff"
        path.write_bytes(bytes(data))


def _live_counts():
    return (db.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            db.conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0])


def test_restore_valid_backup_replaces_live_db(tmp_path):
    # Haqiqiy, to'liq sxemali zaxira: joriy bazadan nusxa olinadi
    db.conn.commit()   # testlardan qolgan ochiq tranzaksiya zaxirani bloklamasin
    snap = backup.snapshot()
    f = tmp_path / "good.db"
    f.write_bytes(snap.read_bytes())
    snap.unlink(missing_ok=True)
    n_users, n_posts = _live_counts()
    ok, info = backup.restore_from(f)
    assert ok, info
    # restore_from adminlarni qayta yozadi: foydalanuvchi soni o'zgarishi mumkin, postlar esa aynan qolishi kerak
    assert _live_counts()[1] == n_posts
    assert _live_counts()[0] >= n_users


def test_restore_schema_mismatch_rolls_back(tmp_path):
    # Minimal sxemali fayl (users/posts bor, lekin kerakli ustunlar yo'q): init xato beradi,
    # eski baza esa o'zgarishsiz qolishi kerak
    before = _live_counts()
    f = tmp_path / "minimal.db"
    _make_backup(f, users=7, posts=7)
    ok, info = backup.restore_from(f)
    assert not ok and "eski baza tiklandi" in info
    assert _live_counts() == before


def test_restore_rejects_non_bot_file_and_keeps_live_db(tmp_path):
    before = _live_counts()
    f = tmp_path / "other.db"
    con = sqlite3.connect(f)
    con.execute("CREATE TABLE t (x)")
    con.commit()
    con.close()
    ok, info = backup.restore_from(f)
    assert not ok and "PUBG bot zaxirasi emas" in info
    assert _live_counts() == before


def test_restore_rejects_corrupt_backup_before_overwrite(tmp_path):
    before = _live_counts()
    f = tmp_path / "bad.db"
    _make_backup(f, users=50, posts=50, corrupt=True)
    ok, info = backup.restore_from(f)
    # Buzilgan fayl jonli bazani o'chirmasligi kerak
    assert not ok
    assert _live_counts() == before


# ---------- pauza: guruhda jim, shaxsiyda javob ----------

class _Answers:
    def __init__(self):
        self.calls = []

    async def answer(self, text, **kw):
        self.calls.append(text)


def _event(chat_type):
    """Oddiy obyekt: aiogram Message'i frozen bo'lgani uchun answer'ni o'zgartirib bo'lmaydi."""
    rec = _Answers()
    chat = SimpleNamespace(id=-100 if chat_type != "private" else 5, type=chat_type)
    m = SimpleNamespace(chat=chat, from_user=SimpleNamespace(id=777), text="salom", answer=rec.answer)
    return m, rec


async def _run_pause(event):
    called = []

    async def handler(ev, data):
        called.append(True)
        return "handled"

    import bot as bot_mod
    res = await bot_mod.PauseMiddleware()(handler, event, {})
    return res, called


async def test_pause_silent_in_group():
    db.set_text("paused", "1")
    try:
        m, rec = _event("supergroup")
        res, called = await _run_pause(m)
        # guruhda "ta'mirda" javobi yuborilmaydi, xabar esa handler'ga o'tadi
        assert res == "handled" and called == [True]
        assert rec.calls == []
    finally:
        db.set_text("paused", "0")


async def test_pause_answers_in_private():
    db.set_text("paused", "1")
    try:
        m, rec = _event("private")
        res, called = await _run_pause(m)
        assert res is None and not called
        assert len(rec.calls) == 1 and "ta'mirda" in rec.calls[0]
    finally:
        db.set_text("paused", "0")


def test_restore_recreates_guard_tables(tmp_path):
    # Zaxirada gg_* jadvallari yo'q bo'lsa (eski versiya), tiklashdan keyin ular qayta yaratilishi kerak;
    # aks holda guruh fon vazifasi "no such table: gg_jobs" bilan har tsiklda yiqiladi
    db.conn.commit()
    snap = backup.snapshot()
    f = tmp_path / "old.db"
    f.write_bytes(snap.read_bytes())
    snap.unlink(missing_ok=True)
    con = sqlite3.connect(f)
    for t in ("gg_jobs", "gg_log", "gg_pending", "gg_required", "gg_settings", "gg_chats",
              "gg_warns", "gg_trusted"):
        con.execute(f"DROP TABLE IF EXISTS {t}")
    con.commit()
    con.close()
    ok, info = backup.restore_from(f)
    assert ok, info
    names = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "gg_jobs" in names and "gg_pending" in names
    db.conn.execute("SELECT COUNT(*) FROM gg_jobs").fetchone()
