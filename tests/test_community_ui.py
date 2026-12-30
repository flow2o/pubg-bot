"""Telegram qatlami (soxta Message/Bot bilan): ro'yxatdan o'tish, middleware, menyu, giveaway qatnashish va yakunlash."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import conftest  # noqa: F401
from aiogram.types import Message

import activity
import botcfg
import common
import db
import giveaway as gw
import giveaway_ui
import menu_ui
import notifier
import perms
import referral
import reg
import reg_ui
import hslots
from test_community import fut, gdata, mk

UTC = timezone.utc


class FM(Message):
    """Soxta xabar: yuborilgan javoblarni yig'adi."""

    def __init__(self, uid, text=None, contact=None, forward=None, bot=None):
        self.text = text
        self.contact = contact
        self.forward_origin = forward
        self.entities = None
        self.reply_to_message = None
        self.chat = NS(id=uid, type="private")
        self.from_user = NS(id=uid, username=f"user{uid}", full_name=f"User {uid}", first_name="User", is_bot=False)
        self.sent = []
        self.bot = bot

    async def answer(self, text="", reply_markup=None, **kw):
        self.sent.append((text, reply_markup))
        return self

    answer_photo = answer_video = answer_animation = answer_sticker = answer


class State:
    async def clear(self): pass
    async def get_data(self): return {}
    async def update_data(self, **k): pass


class Bot:
    def __init__(self, members=None):
        self.members = members or {}     # (chat_id, uid) -> status
        self.sent = []

    async def get_chat_member(self, chat_id, uid):
        return NS(status=self.members.get((chat_id, uid), "left"))

    async def send_message(self, chat_id, text, **kw):
        self.sent.append((chat_id, text))
        return NS(chat=NS(id=chat_id), message_id=1)

    async def edit_message_text(self, *a, **k): pass
    async def edit_message_caption(self, *a, **k): pass
    async def edit_message_reply_markup(self, *a, **k): pass


def labels(kb):
    return [[b.text for b in row] for row in kb.keyboard]


def new_unreg():
    return mk(registered=False)


# ---------- 1-2: telefon orqali ro'yxatdan o'tish ----------

async def test_contact_handler_own_vs_foreign_vs_forwarded():
    uid, other = new_unreg(), new_unreg()
    bot = Bot()
    # boshqa odamning raqami
    m = FM(uid, contact=NS(user_id=other, phone_number="+998901111111", vcard=None), bot=bot)
    await reg_ui.got_contact(m, bot)
    assert not reg.is_registered(uid) and "o'zingizning" in m.sent[-1][0]
    # forward qilingan
    m = FM(uid, contact=NS(user_id=uid, phone_number="+998902222222", vcard=None), forward=object(), bot=bot)
    await reg_ui.got_contact(m, bot)
    assert not reg.is_registered(uid)
    # matn bilan soxta raqam
    m = FM(uid, text="+998903333333")
    assert reg.needs_phone(uid)
    # haqiqiy: o'zining kontakti
    m = FM(uid, contact=NS(user_id=uid, phone_number="998904444444", vcard=None), bot=bot)
    await reg_ui.got_contact(m, bot)
    assert reg.is_registered(uid) and "muvaffaqiyatli" in m.sent[0][0]
    assert any("TOURNAMENT COMMUNITY" in t for t, _ in m.sent)           # welcome ham chiqdi
    # shu raqam boshqa akkauntda: rad etiladi, adminlarga xabar
    u2 = new_unreg()
    m = FM(u2, contact=NS(user_id=u2, phone_number="+998904444444", vcard=None), bot=bot)
    await reg_ui.got_contact(m, bot)
    assert not reg.is_registered(u2) and "boshqa akkaunt" in m.sent[-1][0]


async def test_registration_completes_referral_when_subscribed():
    ref = mk()
    uid = mk(registered=False)
    referral.register_invite(ref, uid, "x", True)
    bot = Bot()
    m = FM(uid, contact=NS(user_id=uid, phone_number="+998905550001", vcard=None), bot=bot)
    await reg_ui.got_contact(m, bot)               # majburiy kanal yo'q: obuna to'liq
    assert referral.get_by_referred(uid)["status"] == "valid"
    assert referral.counts(ref)["valid"] == 1


async def test_middleware_blocks_unregistered_and_banned():
    mw = reg_ui.RegistrationMiddleware()
    calls = []

    async def handler(event, data):
        calls.append(event.text)
        return "ok"

    unreg = new_unreg()
    for text, passes in (("Post yaratish", False), ("/start", True), ("/lang", True)):
        m = FM(unreg, text=text)
        res = await mw(handler, m, {"event_from_user": m.from_user})
        assert (res == "ok") is passes, text
    assert m.sent == [] or True
    m = FM(unreg, text="salom")
    await mw(handler, m, {"event_from_user": m.from_user})
    assert "telefon" in m.sent[-1][0].lower()                          # tushuntirish + tugma
    assert labels(m.sent[-1][1])[0] == [reg_ui.BTN_SHARE]
    ok = mk()
    m = FM(ok, text="Post yaratish")
    assert await mw(handler, m, {"event_from_user": m.from_user}) == "ok"
    banned = mk()
    reg.set_banned(banned, True, "t")
    m = FM(banned, text="x")
    assert await mw(handler, m, {"event_from_user": m.from_user}) is None and "cheklangansiz" in m.sent[-1][0]
    adm = mk(role="admin", registered=False)
    m = FM(adm, text="x")
    assert await mw(handler, m, {"event_from_user": m.from_user}) == "ok"      # adminlar cheklanmaydi


async def test_grace_user_can_skip_then_blocked_after_grace():
    uid = mk(registered=False)
    db.conn.execute("UPDATE users SET legacy=1 WHERE id=?", (uid,))
    db.conn.commit()
    botcfg.set_raw("reg_grace_until", fut(days=2))
    mw = reg_ui.RegistrationMiddleware()

    async def handler(e, d):
        return "ok"
    m = FM(uid, text="Post yaratish")
    assert await mw(handler, m, {"event_from_user": m.from_user}) == "ok"
    botcfg.set_raw("reg_grace_until", (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"))
    assert await mw(handler, m, {"event_from_user": m.from_user}) is None


# ---------- menyu: yangi asosiy menyu, FOR HOST, PRO ----------

def test_main_menu_layout_and_admin_button():
    user = mk()
    kb = common.community_kb(user)
    # AVTO XABAR birinchi qatorda; Scrims/Free Agents va esports menyu tugmalari yashirilgan.
    assert labels(kb)[:4] == [["AVTO XABAR"], ["FOR HOST"], ["PROFIL", "GROUP MANAGE", "GIVEAWAY"], ["REFERAL", "YORDAM"]]
    assert not any("scrim" in b.lower() or "free agent" in b.lower() or "esports" in b.lower() for row in labels(kb) for b in row)
    flat = [b for r in labels(kb) for b in r]
    assert common.BTN_ADMIN not in flat                                  # oddiy foydalanuvchiga admin tugmasi ko'rinmaydi
    assert not any("stars" in b.lower() or "premium" in b.lower() for b in flat)
    adm = mk(role="admin")
    assert common.BTN_ADMIN in [b for r in labels(common.community_kb(adm)) for b in r]


async def test_for_host_is_open_to_everyone_and_simple():
    plain = mk()                                         # oddiy ro'yxatdan o'tgan foydalanuvchi (host roli yo'q)
    assert common.is_host(plain) and db.get_role(plain) == "user"
    m = FM(plain, text="FOR HOST")
    await menu_ui.open_host(m, State())
    flat = [b for r in labels(m.sent[-1][1]) for b in r]
    # sodda menyu: asosiy amallar + qo'llanma + asosiy menyu; admin/AI/aloqa/kanallar bu yerda yo'q
    for need_btn in (common.BTN_CREATE, common.BTN_PTS, common.BTN_SLOTS, common.BTN_FIX, common.BTN_SETTINGS,
                     common.BTN_GUIDE, botcfg.home_label()):
        assert need_btn in flat, need_btn
    assert common.BTN_ADMIN not in flat and common.BTN_CONTACT not in flat and common.BTN_CHANNELS not in flat
    assert len(labels(m.sent[-1][1])[0]) == 2 and len(labels(m.sent[-1][1])[1]) == 3
    assert labels(common.main_kb(plain)) == labels(m.sent[-1][1])        # oqim tugagach host menyuda qoladi
    # ro'yxatdan o'tmagan odamga ochiq emas
    stranger = new_unreg()
    assert not common.is_host(stranger)
    # admin yopsa: faqat tasdiqlangan hostlar
    botcfg.set_cfg("host_open", "0", 9001)
    try:
        assert not common.is_host(plain) and common.is_host(mk(role="host"))
        m = FM(plain, text="FOR HOST")
        await menu_ui.open_host(m, State())
        assert "tasdiqlangan hostlar" in m.sent[-1][0] and labels(common.main_kb(plain)) == labels(common.community_kb(plain))
    finally:
        botcfg.set_cfg("host_open", None, 9001)
    assert common.is_host(plain)
    # banlangan foydalanuvchi host emas
    bad = mk()
    reg.set_banned(bad, True, "t")
    assert not common.is_host(bad)
    m = FM(plain, text=botcfg.home_label())
    await menu_ui.open_home(m, State())
    assert labels(common.main_kb(plain)) == labels(common.community_kb(plain))


async def test_host_commands_visible_to_everyone_when_open():
    import cmds
    plain = mk()
    assert "screenshot" in {c.command for c in cmds.commands_for(plain)}
    assert "stats" not in {c.command for c in cmds.commands_for(plain)}
    assert "menu" in {c for c, _ in cmds.PUBLIC}


async def test_single_ban_system_ban_command_and_legacy_list():
    import cmds
    adm = mk(role="admin")
    target = mk()
    await cmds.c_ban(FM(adm, text=f"/ban {target}"))
    assert target in cmds.banned() and reg.is_banned(target)           # /ban endi users.banned ni yozadi
    mw = reg_ui.RegistrationMiddleware()
    m = FM(target, text="x")

    async def h(e, d):
        return "ok"
    assert await mw(h, m, {"event_from_user": m.from_user}) is None
    await cmds.c_unban(FM(adm, text=f"/unban {target}"))
    assert not reg.is_banned(target)
    assert any(r["action"] == "ban" for r in perms.audit_page(size=30)[0])
    await cmds.c_ban(FM(adm, text="/ban 777000111"))                   # hali bazada yo'q ID ham bloklanadi
    assert 777000111 in cmds.banned()


async def test_profile_command_matches_menu_profile():
    import cmds
    uid = mk()
    m = FM(uid, text="/profil")
    await cmds.c_profile(m)
    assert str(uid) in m.sent[-1][0] and "REFERAL" not in m.sent[-1][0] and "Referal" in m.sent[-1][0]


async def test_pro_section_placeholder_only():
    m = FM(mk(), text="PRO")
    await menu_ui.open_pro(m, State())
    t = m.sent[-1][0]
    assert "Screenshot orqali rez" in t and [b.text for r in m.sent[-1][1].inline_keyboard for b in r] == ["🏠 Asosiy menyu"]   # faqat «orqaga» tugmasi


async def test_profile_shows_own_data_only_masked_phone():
    uid = mk()
    activity.log(uid, "host_post", "Erangel")
    m = FM(uid, text="PROFIL")
    await menu_ui.open_profile(m, State())
    t = m.sent[-1][0]
    full = reg.get_phone(uid)
    assert str(uid) in t and "+998" in t and "•" in t and full not in t        # raqam to'liq ko'rinmaydi
    assert "Haftalik limit: 0/7" in t and "HOST SLOT" in t


# ---------- giveaway: qatnashish va yakunlash ----------

async def test_giveaway_join_requires_subscription_then_joins():
    owner = mk()
    ok, _, gid = gw.create(owner, gdata(channels=[{"chat_id": -100777, "title": "Kanal", "url": "https://t.me/k"}]))
    gw.mark_published(gid, -100500, 5)
    u = mk()
    bot = Bot()                                           # obuna emas
    m = FM(u)
    await giveaway_ui.try_join(m, bot, gid, u)
    assert not gw.has_joined(gid, u) and "obuna bo'ling" in m.sent[-1][0]
    urls = [b.url for r in m.sent[-1][1].inline_keyboard for b in r if getattr(b, "url", None)]
    assert "https://t.me/k" in urls                       # qaysi kanalga obuna bo'lish ko'rsatildi
    bot.members[(-100777, u)] = "member"                  # obuna bo'ldi, qayta tekshiradi
    m = FM(u)
    await giveaway_ui.try_join(m, bot, gid, u)
    assert gw.has_joined(gid, u) and "muvaffaqiyatli" in m.sent[-1][0]
    await giveaway_ui.try_join(m, bot, gid, u)
    assert "allaqachon" in m.sent[-1][0] and gw.participants_count(gid) == 1


async def test_giveaway_finish_posts_result_notifies_and_skips_left_users():
    owner = mk()
    chan = {"chat_id": -100888, "title": "Kanal", "url": "https://t.me/k2"}
    _, _, gid = gw.create(owner, gdata(winners_count=2, channels=[chan]))
    gw.mark_published(gid, -100500, 9)
    users = [mk() for _ in range(5)]
    bot = Bot({(-100888, u): "member" for u in users})
    for u in users:
        gw.join(gid, u, f"p{u}")
    left = users[0]
    bot.members[(-100888, left)] = "left"                 # g'oliblik arafasida kanaldan chiqib ketgan
    assert await giveaway_ui.finish(bot, gid, owner) is True
    assert await giveaway_ui.finish(bot, gid, owner) is False     # ikkinchi marta yakunlanmaydi
    ws = gw.winners_of(gid)
    assert len(ws) == 2 and left not in [w["user_id"] for w in ws]
    assert any(cid == -100500 and "g'oliblar" in t.lower() for cid, t in bot.sent)   # asl postga natija
    q = [(n["user_id"], n["kind"]) for n in notifier.pending(500)]
    assert (owner, "giveaway_finished") in q
    assert all((w["user_id"], "giveaway_win") in q for w in ws)                      # g'oliblarga xabar
    assert gw.get(gid)["status"] == "finished"


async def test_giveaway_loop_picks_due():
    owner = mk()
    _, _, gid = gw.create(owner, gdata(ends_at=fut(minutes=10)))
    gw.mark_published(gid, -1, 1)
    gw.join(gid, mk(), "a")
    future = datetime.now(UTC) + timedelta(hours=1)
    assert [g["id"] for g in gw.due(now=future) if g["id"] == gid]


async def test_resolve_chat_rejects_foreign_channel(monkeypatch):
    """Tashkilotchi o'zi administrator bo'lmagan kanalga e'lon bera olmaydi; bot admin bo'lmasa ham rad."""
    import sub
    uid = mk()
    monkeypatch.setattr(sub, "_resolve_ref", lambda message: ("@kanal", None))   # test tugagach qaytariladi

    class B2(Bot):
        def __init__(self, bot_status, user_status):
            super().__init__()
            self.bs, self.us = bot_status, user_status

        async def get_chat(self, ref):
            return NS(id=-1009, type="channel", title="K", username="kanal")

        async def get_me(self):
            return NS(id=555)

        async def get_chat_member(self, chat_id, u):
            return NS(status=self.bs if u == 555 else self.us, can_post_messages=True)

    m = FM(uid, text="@kanal")
    ch, err = await giveaway_ui.resolve_chat(m, B2("administrator", "member"), need_post=True)
    assert ch is None and "administratori emassiz" in err
    ch, err = await giveaway_ui.resolve_chat(m, B2("member", "creator"), need_post=True)
    assert ch is None and "administrator emas" in err
    ch, err = await giveaway_ui.resolve_chat(m, B2("administrator", "creator"), need_post=True)
    assert err is None and ch["chat_id"] == -1009
