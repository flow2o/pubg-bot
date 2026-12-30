"""AVTO XABAR tugmasi, /back, hamma ichki ekranda «asosiy menyu», screenshot yoqish-o'chirish va soddalashtirilgan konkurs."""
import json

import conftest  # noqa: F401
import botcfg
import cmds
import common
import db
import giveaway as gw
import giveaway_ui as gu
import menu_ui
import pts
from test_community import fut, mk
from test_community_ui import FM, labels


class FState:
    """Xotiradagi soxta FSMContext."""

    def __init__(self, st=None, data=None):
        self.st, self.data = st, dict(data or {})

    async def get_state(self):
        return self.st

    async def set_state(self, s):
        self.st = getattr(s, "state", None) or next(
            (f"GWC:{n}" for n in gu.STEPS if getattr(gu.GWC, n, None) is s), str(s))

    async def get_data(self):
        return dict(self.data)

    async def update_data(self, **k):
        self.data.update(k)

    async def clear(self):
        self.st, self.data = None, {}


def flat(kb):
    return [b.text for r in kb.inline_keyboard for b in r]


def test_automsg_button_first_and_only_for_allowed():
    adm = 9001
    db.upsert_user(adm, "boss", "Boss")
    kb = common.community_kb(adm)
    assert labels(kb)[0] == ["AVTO XABAR"]
    plain = mk()
    assert "AVTO XABAR" in [b for r in labels(common.community_kb(plain)) for b in r]  # V8: hammaga ochiq


def test_automsg_added_to_start_of_old_saved_layout():
    old = [["host"], ["scrims"], ["profile"]]
    botcfg.set_raw("menu_layout", json.dumps(old), None, record=False)
    botcfg.set_raw("cfg:automsg_added", None, None, record=False)
    lay = botcfg.layout()
    # Scrims/Free Agents foydalanuvchi menyusidan ataylab yashiriladi.
    expected = [["host"], ["profile"]]
    assert lay[0] == ["automsg"] and [r for r in lay[1:] if r not in (["groupmgr"], ["tgsvc"])] == expected
    botcfg.set_layout([list(r) for r in botcfg.DEFAULT_LAYOUT])
    assert botcfg.layout() == [list(r) for r in botcfg.DEFAULT_LAYOUT]


async def test_back_command_levels():
    uid = mk()
    common.set_section(uid, "host")
    # amal ichida bo'lsa: holat yopiladi va host menyusiga qaytadi
    st = FState("PT:title")
    m = FM(uid, text="/back")
    await cmds.c_back(m, st)
    assert st.st is None and common.main_kb(uid) is not None
    assert "FOR HOST" in m.sent[-1][0]
    # host menyusida (amalsiz): asosiy menyuga
    st = FState()
    m = FM(uid, text="/back")
    await cmds.c_back(m, st)
    assert m.sent[-1][0] == "🏠 Asosiy menyu"
    row = db.conn.execute("SELECT menu_section FROM users WHERE id=?", (uid,)).fetchone()
    assert row["menu_section"] == "main"


def test_back_in_command_menu():
    assert ("back", "Orqaga") in cmds.PUBLIC


async def test_inner_screens_have_home_button():
    uid = mk()
    for fn, key in ((menu_ui.open_profile, "PROFIL"), (menu_ui.open_pro, "PRO"), (menu_ui.open_help, "YORDAM")):
        m = FM(uid, text=key)
        await fn(m, FState())
        assert "🏠 Asosiy menyu" in flat(m.sent[0][1]), key
    import referral_ui
    text, kb = referral_ui.view(uid)
    assert "🏠 Asosiy menyu" in flat(kb)
    text, kb = gu.menu_view(uid)
    assert "🏠 Asosiy menyu" in flat(kb)


def test_screenshot_rez_open_by_default_and_admin_toggle():
    plain = mk()
    assert pts.pro_beta() and pts.pro_allowed(plain)
    pts.set_pro_open(False, 9001)
    try:
        assert not pts.pro_allowed(plain) and pts.pro_allowed(9001)
        db.set_text("pro_users", str(plain))
        assert pts.pro_allowed(plain)                       # ro'yxatdagi ruxsat saqlanadi
    finally:
        db.set_text("pro_users", "")
        pts.set_pro_open(True, 9001)
    assert pts.pro_allowed(plain)


async def test_giveaway_wizard_is_five_questions():
    owner = mk(role="admin")
    st = FState(data={"channels": [], "button_text": "🎁 Qatnashish", "accepted": False})
    m = FM(owner, text="x")
    assert gu.STEPS == ["title", "prize", "winners", "ends", "channel", "preview"]
    await gu.ask(m, st, "title")
    assert "1/5" in m.sent[-1][0]
    m.text = "Haftalik konkurs"
    await gu.in_title(m, st)
    assert "2/5" in m.sent[-1][0]
    m.text = "3 ta HOST SLOT"
    await gu.in_prize(m, st)
    assert "3/5" in m.sent[-1][0] and "5" in flat(m.sent[-1][1])           # tezkor tugmalar 1,2,3,5,10
    m.text = "2"
    await gu.in_winners(m, st)
    assert "4/5" in m.sent[-1][0] and "+1 kun" in flat(m.sent[-1][1])
    await st.update_data(ends_at=fut(days=1))
    await gu.next_step(m, st, "ends")
    assert "5/5" in m.sent[-1][0] and "⏭ O'tkazib yuborish" in flat(m.sent[-1][1])

    class CB:
        data = "nx:gwc:skip"
        message = m
        from_user = m.from_user

        async def answer(self, *a, **k):
            pass

    await gu.gwc_skip(CB(), st)
    # preview: bitta «E'lon qilish» tugmasi, qoidalarni alohida qabul qilish shart emas
    last = [x for x in m.sent if x[1] is not None and hasattr(x[1], "inline_keyboard")][-1]
    assert flat(last[1])[0] == "🚀 E'lon qilish" and "Qoidalarni qabul" not in " ".join(flat(last[1]))
    d = await st.get_data()
    assert d["accepted"] is True and d["winners_count"] == 2 and d["title"] == "Haftalik konkurs"
    ok, msg, gid = gw.create(owner, d, admin_bypass=True)
    assert ok, msg
    g = gw.get(gid)
    assert g["prize"] == "3 ta HOST SLOT" and g["winners_count"] == 2 and g["publish_chat_id"] is None
    assert gw.channels(gid) == []
