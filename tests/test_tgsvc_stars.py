"""Do'stga Stars (Fragment API) oqimi testlari. Fragment API soxta funksiya bilan almashtiriladi."""
import pytest

import fragment_api
import tgsvc


class FB:
    def __init__(self, refund_fail=False):
        self.refund_fail = refund_fail
        self.refunds = []

    async def refund_star_payment(self, user_id, telegram_payment_charge_id):
        if self.refund_fail:
            raise RuntimeError("refund boom")
        self.refunds.append((user_id, telegram_payment_charge_id))


def _uid(n):
    return 730000 + n


def _paid_stars(uid, amount, charge, uname="tanish"):
    oid = tgsvc.create_stars_order(uid, uname, amount)
    price = tgsvc.stars_price(amount)
    assert tgsvc.check_precheckout(f"tgs:{oid}", price, uid)[0] is True
    assert tgsvc.mark_paid(f"tgs:{oid}", charge, price, uid) == oid
    return oid


def test_package_price_is_manual_and_defaults_to_amount():
    assert tgsvc.stars_price(100) == 100
    assert tgsvc.set_stars_price(100, 120)[0] is True
    assert tgsvc.stars_price(100) == 120
    assert tgsvc.set_stars_price(100, 0)[0] is False
    assert tgsvc.set_stars_price(777, 10)[0] is False       # paket emas
    tgsvc.set_stars_price(100, 100)


def test_order_stores_username_and_amount():
    uid = _uid(1)
    oid = tgsvc.create_stars_order(uid, "@Tanish", 250)
    row = tgsvc.get_order(oid)
    assert row["kind"] == "stars"
    assert row["note"] == "@Tanish"
    assert row["cost_stars"] == 250
    assert row["price_stars"] == tgsvc.stars_price(250)


async def test_stars_delivered_then_sent(monkeypatch):
    calls = []

    async def fake_buy(username, amount):
        calls.append((username, amount))
        return {"order_id": 555, "username": username, "amount": amount, "cost": "0.1"}

    monkeypatch.setattr(fragment_api, "stars_buy", fake_buy)
    uid = _uid(2)
    oid = _paid_stars(uid, 50, "st-ok-1", uname="@tanish")
    assert await tgsvc.deliver_stars(FB(), oid) == "sent"
    assert calls == [("tanish", 50)]
    row = tgsvc.get_order(oid)
    assert row["status"] == "sent"
    assert "555" in row["note"]


async def test_definite_failure_refunds_stars(monkeypatch):
    async def fake_buy(username, amount):
        raise fragment_api.FragmentError(400, "INSUFFICIENT_FUNDS", "mablag' yetarli emas", ambiguous=False)

    monkeypatch.setattr(fragment_api, "stars_buy", fake_buy)
    uid = _uid(3)
    oid = _paid_stars(uid, 100, "st-def-1")
    bot = FB()
    assert await tgsvc.deliver_stars(bot, oid) == "refunded"
    assert bot.refunds == [(uid, "st-def-1")]
    assert tgsvc.get_order(oid)["status"] == "refunded"


async def test_ambiguous_failure_never_refunds_or_resends(monkeypatch):
    calls = []

    async def fake_buy(username, amount):
        calls.append(1)
        raise fragment_api.FragmentError(502, "BLOCKCHAIN_FAIL", "tarmoq", ambiguous=True)

    monkeypatch.setattr(fragment_api, "stars_buy", fake_buy)
    admins = []

    async def notify(t):
        admins.append(t)

    uid = _uid(4)
    oid = _paid_stars(uid, 100, "st-amb-1")
    bot = FB()
    assert await tgsvc.deliver_stars(bot, oid, notify_admins=notify) == "check"
    assert bot.refunds == []
    assert tgsvc.get_order(oid)["status"] == "check"
    assert admins
    # takror chaqiruv qayta yubormaydi
    assert await tgsvc.deliver_stars(bot, oid) == "check"
    assert len(calls) == 1


async def test_refund_failure_marks_failed(monkeypatch):
    async def fake_buy(username, amount):
        raise fragment_api.FragmentError(403, "IP_NOT_ALLOWED", "ip", ambiguous=False)

    monkeypatch.setattr(fragment_api, "stars_buy", fake_buy)
    uid = _uid(5)
    oid = _paid_stars(uid, 50, "st-rf-1")
    assert await tgsvc.deliver_stars(FB(refund_fail=True), oid) == "failed"
    assert tgsvc.get_order(oid)["status"] == "failed"


def test_configured_requires_key(monkeypatch):
    monkeypatch.delenv("FRAGMENT_API_KEY", raising=False)
    assert fragment_api.configured() is False
    monkeypatch.setenv("FRAGMENT_API_KEY", "k")
    assert fragment_api.configured() is True


async def test_missing_key_is_definite_not_charged(monkeypatch):
    monkeypatch.delenv("FRAGMENT_API_KEY", raising=False)
    with pytest.raises(fragment_api.FragmentError) as ei:
        await fragment_api.stars_buy("tanish", 50)
    assert ei.value.ambiguous is False
    assert ei.value.code == "NOT_CONFIGURED"
