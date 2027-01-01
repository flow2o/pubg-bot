import hashlib
import hmac
import json
import sqlite3
from datetime import date
from urllib.parse import urlencode

import pytest

import mn_core

TOKEN = "1:test"


def signed(uid=5, ts=1000):
    data = {"auth_date": str(ts), "user": json.dumps({"id": uid})}
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


def test_init_data():
    assert mn_core.check_init_data(signed(), TOKEN, now=1010) == 5
    assert mn_core.check_init_data(signed(), "2:other", now=1010) is None
    assert mn_core.check_init_data(signed(), TOKEN, now=1000 + 90000) is None
    assert mn_core.check_init_data(signed().replace("5", "6"), TOKEN, now=1010) is None
    assert mn_core.check_init_data("", TOKEN) is None


def test_challenge_and_isolation():
    conn = sqlite3.connect(":memory:")
    d1, d2 = date(2027, 1, 1), date(2027, 1, 2)   # juma, shanba
    st = mn_core.state(conn, 1, d1)
    assert (st["number"], st["percent"], len(st["grid"])) == (1, 0, 30)
    assert "Turnik" not in [t["title"] for t in st["tasks"]]
    assert "Turnik" in [t["title"] for t in mn_core.state(conn, 1, d2)["tasks"]]
    for task in st["tasks"]:
        mn_core.act(conn, 1, d1, {"action": "check", "id": task["id"], "done": True})
    st2 = mn_core.state(conn, 1, d2)
    assert (st2["number"], st2["streak"], st2["grid"][0]) == (2, 1, 100)
    tid = st["tasks"][0]["id"]
    mn_core.act(conn, 1, d2, {"action": "task_delete", "id": tid})
    assert mn_core.state(conn, 1, d2)["grid"][0] == 100       # tarix o'zgarmaydi
    mn_core.state(conn, 2, d1)
    with pytest.raises(ValueError):
        mn_core.act(conn, 2, d1, {"action": "check", "id": tid, "done": True})
    assert mn_core.due_reminder(conn, 1, d2)
    mn_core.mark_reminded(conn, 1, d2)
    assert not mn_core.due_reminder(conn, 1, d2)
    assert mn_core.state(conn, 1, d2)["notes"] == []
    mn_core.act(conn, 1, d2, {"action": "reflect", "good": "sport"})
    assert mn_core.state(conn, 1, d2)["notes"][0]["good"] == "sport"
