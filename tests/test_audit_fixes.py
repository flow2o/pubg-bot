"""Audit tuzatishlari: SQLite oqim xavfsizligi, avto-xabar ijarasi va favqulodda pauza, AI ruxsati, menyu/rang siyosati, i18n."""
import re
import threading

import conftest  # noqa: F401
import auto_message as am
import auto_message_db as adb
import botcfg
import common
import db
import giveaway as gw
import migrations
from test_community import gdata, mk, published
from test_community_ui import FM


def test_tx_is_serialized_across_threads():
    """Ko'p oqim bir vaqtda tx() ochganda «cannot start a transaction within a transaction» chiqmasligi kerak."""
    db.conn.execute("CREATE TABLE IF NOT EXISTS _cnt(id INTEGER PRIMARY KEY, n INTEGER)")
    db.conn.execute("INSERT OR REPLACE INTO _cnt(id, n) VALUES(1, 0)")
    db.conn.commit()
    errs = []

    def work():
        try:
            for _ in range(25):
                with migrations.tx(db.conn):
                    n = db.conn.execute("SELECT n FROM _cnt WHERE id=1").fetchone()[0]
                    db.conn.execute("UPDATE _cnt SET n=? WHERE id=1", (n + 1,))
        except Exception as e:  # pragma: no cover
            errs.append(repr(e))

    ts = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs, errs[:2]
    assert db.conn.execute("SELECT n FROM _cnt WHERE id=1").fetchone()[0] == 8 * 25      # birorta yangilanish yo'qolmadi


def test_giveaway_join_many_threads_single_entry():
    _, gid = published()
    u = mk()
    out = []
    ts = [threading.Thread(target=lambda: out.append(gw.join(gid, u, "x"))) for _ in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out.count("joined") == 1 and gw.participants_count(gid) == 1


def test_scheduler_lease_only_one_holder():
    adb.init()
    db.conn.execute("DELETE FROM auto_message_lease")
    db.conn.commit()
    assert adb.acquire_lease("A", 30) is True
    assert adb.acquire_lease("B", 30) is False            # ikkinchi nusxa yubormaydi
    assert adb.acquire_lease("A", 30) is True             # egasi uzaytiradi
    db.conn.execute("UPDATE auto_message_lease SET expires_ts=0")
    db.conn.commit()
    assert adb.acquire_lease("B", 30) is True             # egasi o'lgan: ijara tugagach o'tadi
    adb.release_lease("B")
    assert adb.acquire_lease("A", 30) is True


def test_emergency_pause_scopes():
    adb.init()
    a, b = 9001, 9002
    j1, j2 = adb.create_job(a, "A"), adb.create_job(b, "B")
    adb.update_job(j1, status=adb.RUNNING)
    adb.update_job(j2, status=adb.RUNNING)
    assert am.emergency_pause(b, b) == 1                  # oddiy admin faqat o'zinikini
    assert adb.get_job(j2)["status"] == adb.PAUSED and adb.get_job(j1)["status"] == adb.RUNNING
    assert am.emergency_pause(a, None) == 1               # bosh admin hammasini
    assert adb.get_job(j1)["status"] == adb.PAUSED and adb.get_job(j1)["pause_reason"] == "Favqulodda pauza"


def test_color_only_on_important_buttons():
    assert common._calm("Tasdiqlash", "success") == "success"
    assert common._calm("🚨 FAVQULODDA PAUZA", "danger") == "danger"
    # V8: hamma tugmada rang bor — matnga qarab avtomatik
    assert common._calm("Post yaratish", None) == "success"
    assert common._calm("Bekor qilish", None) == "danger"
    assert common._calm("Men haqimda", None) == "primary"


def test_old_emoji_labels_still_open_sections():
    import asyncio
    f = botcfg.Btn("host")
    assert asyncio.run(f(FM(mk(), text="FOR HOST"))) and asyncio.run(f(FM(mk(), text="🎮 FOR HOST")))
    assert "🎮 FOR HOST" in common.MENU_TEXTS               # eski tugma FSM ichida matn sifatida yutilmaydi


def test_pro_not_in_default_menu():
    assert not any("pro" in r for r in botcfg.DEFAULT_LAYOUT)


def test_i18n_table_consistent():
    from i18n_data import T
    seen = {}
    for row in T:
        assert len(row) == 3 and all(x.strip() for x in row), row
        assert seen.setdefault(row[0], row) == row, f"bir kalit, har xil tarjima: {row[0]}"
        ph = [sorted(re.findall(r"\{\w*\}", x)) for x in row]
        assert ph[0] == ph[1] == ph[2], f"o'rin belgilari mos emas: {row[0]}"
