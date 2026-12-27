"""Telegram xizmatlari: Stars (XTR) bilan Premium sotuvi testlari."""
import tgsvc


class FB:
    """Telegram Bot API o'rnini bosuvchi soxta bot."""

    def __init__(self, gift_fail=False, refund_fail=False):
        self.gift_fail = gift_fail
        self.refund_fail = refund_fail
        self.gifts = []
        self.refunds = []

    async def gift_premium_subscription(self, user_id, month_count, star_count, text=None):
        if self.gift_fail:
            raise RuntimeError("boom")
        self.gifts.append((user_id, month_count, star_count))

    async def refund_star_payment(self, user_id, telegram_payment_charge_id):
        if self.refund_fail:
            raise RuntimeError("refund boom")
        self.refunds.append((user_id, telegram_payment_charge_id))

    async def get_chat(self, _):
        raise RuntimeError("no chat")


def _uid(n):
    return 720000 + n


def _paid_order(uid, months, charge):
    oid = tgsvc.create_order(uid, uid, months)
    assert tgsvc.check_precheckout(f"tgs:{oid}", tgsvc.price_of(months), uid)[0] is True
    assert tgsvc.mark_paid(f"tgs:{oid}", charge, tgsvc.price_of(months), uid) == oid
    return oid


def test_price_never_below_telegram_official():
    tgsvc.set_enabled(True)
    assert tgsvc.price_of(3) == 1000
    assert tgsvc.set_price(3, 900)[0] is False
    assert tgsvc.set_price(3, 1200)[0] is True
    assert tgsvc.price_of(3) == 1200
    tgsvc.set_price(3, 1000)


def test_one_month_is_admin_only_price_not_settable():
    assert tgsvc.set_price(1, 500)[0] is False
    assert 1 in tgsvc.ADMIN_ONLY_MONTHS


def test_precheckout_checks_owner_amount_and_state():
    uid = _uid(1)
    oid = tgsvc.create_order(uid, uid, 3)
    price = tgsvc.price_of(3)
    assert tgsvc.check_precheckout(f"tgs:{oid}", price, uid)[0] is True
    assert tgsvc.check_precheckout(f"tgs:{oid}", price - 1, uid)[0] is False
    assert tgsvc.check_precheckout(f"tgs:{oid}", price, uid + 1)[0] is False
    assert tgsvc.check_precheckout("tgs:999999", price, uid)[0] is False
    assert tgsvc.check_precheckout("junk", price, uid)[0] is False


def test_mark_paid_once_per_charge_id():
    uid = _uid(2)
    oid = tgsvc.create_order(uid, uid, 3)
    price = tgsvc.price_of(3)
    assert tgsvc.mark_paid(f"tgs:{oid}", "stars-c1", price, uid) == oid
    # takror to'lov — qabul qilinmaydi
    assert tgsvc.mark_paid(f"tgs:{oid}", "stars-c1", price, uid) is None
    oid2 = tgsvc.create_order(uid, uid, 3)
    assert tgsvc.mark_paid(f"tgs:{oid2}", "stars-c1", price, uid) is None
    # to'langan buyurtma qayta to'lanmaydi
    assert tgsvc.check_precheckout(f"tgs:{oid}", price, uid)[0] is False


async def test_deliver_success_marks_done():
    uid = _uid(3)
    oid = _paid_order(uid, 6, "stars-s1")
    bot = FB()
    assert await tgsvc.deliver(bot, oid) == "done"
    assert bot.gifts == [(uid, 6, 1500)]
    assert bot.refunds == []
    assert tgsvc.get_order(oid)["status"] == "done"


async def test_deliver_failure_refunds_stars():
    uid = _uid(4)
    oid = _paid_order(uid, 12, "stars-f1")
    admins = []

    async def notify(t):
        admins.append(t)

    bot = FB(gift_fail=True)
    assert await tgsvc.deliver(bot, oid, notify_admins=notify) == "refunded"
    assert bot.refunds == [(uid, "stars-f1")]
    assert tgsvc.get_order(oid)["status"] == "refunded"
    assert admins
    # takror chaqiruv qayta yuborilmaydi va qayta qaytarilmaydi
    bot2 = FB()
    assert await tgsvc.deliver(bot2, oid) == "refunded"
    assert bot2.gifts == [] and bot2.refunds == []


async def test_deliver_failure_and_refund_failure_marks_failed():
    uid = _uid(5)
    oid = _paid_order(uid, 3, "stars-x1")
    assert await tgsvc.deliver(FB(gift_fail=True, refund_fail=True), oid) == "failed"
    assert tgsvc.get_order(oid)["status"] == "failed"


def test_stats_counts_done_sale_and_cost():
    s = tgsvc.stats()
    assert "profit" in s and s["profit"] == s["sale"] - s["cost"]
