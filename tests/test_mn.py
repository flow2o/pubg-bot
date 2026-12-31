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


def test_progress_penalty_and_isolation():
    conn = sqlite3.connect(":memory:")
    d1, d2 = date(2027, 1, 1), date(2027, 1, 2)
    mn_core.act(conn, 1, d1, {"action": "add", "title": "Kitob", "period": "day", "target": 15, "penalty": "mashq"})
    assert mn_core.state(conn, 1, d1)["goals"][0]["owed"] is None   # yaratilgan kuni jazo yo'q
    mn_core.act(conn, 1, d1, {"action": "log", "id": 1, "amount": 5, "note": "5 daqiqa"})
    assert mn_core.state(conn, 1, d1)["goals"][0]["percent"] == 33
    g = mn_core.state(conn, 1, d2)["goals"][0]
    assert (g["done"], g["owed"]) == (0, "2027-01-01")
    mn_core.act(conn, 1, d2, {"action": "paid", "id": 1, "key": g["owed"], "note": "qildim"})
    assert mn_core.state(conn, 1, d2)["goals"][0]["owed"] is None
    assert mn_core.state(conn, 2, d2)["goals"] == []
    with pytest.raises(ValueError):
        mn_core.act(conn, 2, d2, {"action": "delete", "id": 1})
    with pytest.raises(ValueError):
        mn_core.act(conn, 1, d2, {"action": "log", "id": 1, "amount": 5, "note": " "})
