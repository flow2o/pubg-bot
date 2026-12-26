"""Guruh boshqaruvi moduli (guard*.py) testlari. Telegram chaqiruvlari soxta bot orqali tekshiriladi.

Haqiqiy aiogram kerak (ChatPermissions, TelegramAPIError): python -m pytest tests/test_guard.py
"""
import asyncio
import time
from types import SimpleNamespace

import pytest

try:
    import aiogram
    _REAL_AIOGRAM = bool(getattr(aiogram, "__version__", None))
except ImportError:
    _REAL_AIOGRAM = False
if not _REAL_AIOGRAM:   # sandbox stub'ida ChatPermissions va Router.chat_join_request yo'q
    pytest.skip("haqiqiy aiogram kerak: pip install -r requirements.txt", allow_module_level=True)

import guard  # noqa: E402
import guard_db as gdb  # noqa: E402
import sub
from aiogram.exceptions import TelegramAPIError

gdb.init()

CHAT = -1001111111111
CHAT2 = -1002222222222


class FakeBot:
    def __init__(self):
        self.id = 999
        self.calls: list[tuple] = []
        self.status: dict[int, str] = {999: "administrator"}   # uid -> Telegram status (bot o'zi admin)
        self.dm_fail: set[int] = set()        # bu uid ga DM yuborib bo'lmaydi
        self._mid = 100

    def _rec(self, *a):
        self.calls.append(a)

    def names(self):
        return [c[0] for c in self.calls]

    async def get_chat_member(self, chat_id, uid):
        st = self.status.get(uid, "member")
        return SimpleNamespace(status=st, can_delete_messages=True, can_restrict_members=True,
                               can_invite_users=True)

    async def restrict_chat_member(self, chat_id, user_id, permissions=None, until_date=None, **kw):
        self._rec("restrict", chat_id, user_id, permissions, until_date)

    async def ban_chat_member(self, chat_id, user_id, until_date=None, **kw):
        self._rec("ban", chat_id, user_id, until_date)

    async def unban_chat_member(self, chat_id, user_id, **kw):
        self._rec("unban", chat_id, user_id)

    async def delete_message(self, chat_id, message_id):
        self._rec("delete", chat_id, message_id)

    async def send_message(self, chat_id, text, **kw):
        if isinstance(chat_id, int) and chat_id > 0 and chat_id in self.dm_fail:
            raise TelegramAPIError(method=None, message="bot can't initiate conversation")
        self._mid += 1
        self._rec("send", chat_id, text)
        return SimpleNamespace(message_id=self._mid)

    async def send_photo(self, chat_id, photo, caption=None, **kw):
        self._mid += 1
        self._rec("photo", chat_id, caption)
        return SimpleNamespace(message_id=self._mid)

    async def approve_chat_join_request(self, chat_id, user_id):
        self._rec("approve", chat_id, user_id)

    async def decline_chat_join_request(self, chat_id, user_id):
        self._rec("decline", chat_id, user_id)


@pytest.fixture(autouse=True)
def clean():
    with gdb.db.conn:
        for t in ("gg_settings", "gg_pending", "gg_jobs", "gg_warns", "gg_trusted", "gg_required", "gg_log", "gg_mutes"):
            gdb.db.conn.execute(f"DELETE FROM {t}")
    gdb.db.conn.commit()
    guard._flood.clear()
    guard._repeat.clear()
    guard._sub_cache.clear()
    guard._admin_cache.clear()
    guard._sub_warned.clear()
    gdb.upsert_chat(CHAT, "Test guruh", 0, True)
    gdb.upsert_chat(CHAT2, "Ikkinchi guruh", 0, True)
    yield


def msg(text="", **kw):
    base = dict(text=text, caption=None, entities=None, caption_entities=None,
                forward_origin=None, forward_date=None)
    base.update(kw)
    return SimpleNamespace(**base)


def run(coro):
    return asyncio.run(coro)


# ---------- muddat ----------

def test_parse_duration_variants():
    assert guard.parse_duration(["2h"]) == (7200, [])
    assert guard.parse_duration(["2", "soat"]) == (7200, [])
    assert guard.parse_duration(["30m", "spam"]) == (1800, ["spam"])
    assert guard.parse_duration(["1d"]) == (86400, [])
    assert guard.parse_duration(["15"]) == (900, [])          # birlik yo'q: daqiqa
    assert guard.parse_duration(["abadiy"]) == (0, [])
    assert guard.parse_duration(["xyz"]) == (None, ["xyz"])
    assert guard.parse_duration([]) == (None, [])


def test_until_ts_forever_and_minimum():
    assert guard.until_ts(0) is None
    assert guard.until_ts(10) >= int(time.time()) + 60   # Telegram 30 s dan kam bo'lmasin


# ---------- guruhlar ajratilgan ----------

def test_settings_are_per_group():
    guard.set_cfg(CHAT, "warn_lim", "7")
    assert guard.cfg_int(CHAT, "warn_lim") == 7
    assert guard.cfg_int(CHAT2, "warn_lim") == 3   # ikkinchi guruh standartda qoladi


# ---------- 4-modul: anti-spam ----------

def test_links_blocked_unless_allowed():
    guard.set_cfg(CHAT, "ap_links", "1")
    assert guard.find_violation(CHAT, 1, msg("kiring https://spam.example/x")) == "links"
    guard.set_cfg(CHAT, "allow_links", "example.org")
    assert guard.find_violation(CHAT, 2, msg("https://docs.example.org/a")) is None


def test_plain_mention_not_punished_but_promo_bot_is():
    assert guard.find_violation(CHAT, 3, msg("salom @ali_karim nima gap")) is None
    assert guard.find_violation(CHAT, 4, msg("yutuq uchun @promo_bot ga yoz")) == "usernames"


def test_tg_invite_link_flagged_as_usernames():
    assert guard.find_violation(CHAT, 5, msg("guruhga kiring t.me/+AbCdEf123")) == "usernames"


def test_forward_flagged_when_enabled():
    m = msg("x", forward_origin=SimpleNamespace())
    assert guard.find_violation(CHAT, 6, m) == "forward"
    guard.set_cfg(CHAT, "ap_forward", "0")
    assert guard.find_violation(CHAT, 6, m) is None


def test_flood_and_repeat_detected():
    t0 = 1000.0
    for i in range(guard.FLOOD_COUNT - 1):
        assert guard.find_violation(CHAT, 7, msg(f"xabar {i} matn"), now=t0 + i * 0.1) is None
    assert guard.find_violation(CHAT, 7, msg("oxirgi xabar"), now=t0 + 1) == "flood"
    guard._flood.clear()
    guard._repeat.clear()
    kinds = [guard.find_violation(CHAT, 8, msg("bir xil matn"), now=t0 + 100 * i) for i in range(3)]
    assert kinds[-1] == "repeat"


def test_ads_and_bad_words_respect_allowed_words():
    guard.set_cfg(CHAT, "ap_ads", "1")
    assert guard.find_violation(CHAT, 9, msg("Reklama uchun yoz")) == "ads"
    guard.set_cfg(CHAT, "allow_words", "yutuq")
    assert guard.find_violation(CHAT, 9, msg("reklama yutuq bilan")) is None


def test_protection_action_defaults_and_cycle():
    assert guard.protection_action(CHAT, "links") == "DELETE"
    assert guard.protection_action(CHAT, "flood") == "MUTE"


# ---------- 7-modul: moderatsiya ----------

def test_warn_escalates_to_ban_at_limit():
    bot = FakeBot()
    guard.set_cfg(CHAT, "warn_lim", "2")
    guard.set_cfg(CHAT, "warn_act", "BAN")
    run(guard.warn(bot, CHAT, 50, "Ali"))
    assert "ban" not in bot.names()
    text = run(guard.warn(bot, CHAT, 50, "Ali"))
    assert "ban" in bot.names()
    assert "limiti" in text
    assert gdb.get_warns(CHAT, 50) == 0      # limitdan keyin hisob nolga tushadi


def test_warn_escalates_to_mute_when_configured():
    bot = FakeBot()
    guard.set_cfg(CHAT, "warn_lim", "1")
    guard.set_cfg(CHAT, "warn_act", "MUTE")
    run(guard.warn(bot, CHAT, 51, "Vali"))
    assert bot.names() == ["restrict"]
    assert bot.calls[0][3] is guard.MUTED


def test_apply_action_mute_uses_default_minutes():
    bot = FakeBot()
    text = run(guard.apply_action(bot, CHAT, 52, "Gani", "MUTE", "flood"))
    assert "cheklandi" in text
    assert bot.names() == ["restrict"] and bot.calls[0][4] is not None


def test_admin_cannot_be_punished_via_exempt_check():
    bot = FakeBot()
    bot.status[60] = "administrator"
    assert run(guard.is_exempt(bot, CHAT, 60)) is True
    bot.status[61] = "member"
    assert run(guard.is_exempt(bot, CHAT, 61)) is False
    gdb.set_trusted(CHAT, 61, True)
    assert run(guard.is_exempt(bot, CHAT, 61)) is True


# ---------- 2-modul: majburiy obuna ----------

def test_missing_subs_reports_only_unsubscribed(monkeypatch):
    bot = FakeBot()
    gdb.add_required(CHAT, -100500, "Kanal A", "https://t.me/a")
    gdb.add_required(CHAT, -100600, "Kanal B", "https://t.me/b")
    guard.set_cfg(CHAT, "sub_on", "1")

    async def fake_is_member(bot_, chat_id, uid):
        return chat_id == -100500   # A da bor, B da yo'q

    monkeypatch.setattr(sub, "is_member", fake_is_member)
    missing = run(guard.missing_subs(bot, CHAT, 70))
    assert [r["title"] for r in missing] == ["Kanal B"]


def test_sub_check_error_is_not_treated_as_missing(monkeypatch):
    bot = FakeBot()
    gdb.add_required(CHAT, -100700, "Kanal C", "")
    guard.set_cfg(CHAT, "sub_on", "1")

    async def broken(bot_, chat_id, uid):
        return None   # tekshirib bo'lmadi

    monkeypatch.setattr(sub, "is_member", broken)
    assert run(guard.missing_subs(bot, CHAT, 71)) == []
    assert "send" in bot.names()   # adminlarga ogohlantirish (ADMIN_IDS)


# ---------- 8-modul: CAPTCHA ----------

def test_math_captcha_options_contain_answer():
    for _ in range(20):
        q, ans, opts = guard.make_math()
        assert ans in opts and len(set(opts)) == 4 and q.endswith("= ?")


def test_group_captcha_button_pass_restores_and_welcomes():
    bot = FakeBot()
    guard.set_cfg(CHAT, "cp_on", "1")
    guard.set_cfg(CHAT, "wc_on", "1")
    user = SimpleNamespace(id=80, full_name="Yangi Odam")
    run(guard.start_group_captcha(bot, CHAT, user, "Test guruh"))
    assert bot.names()[0] == "restrict"
    row = gdb.get_pending("c", CHAT, 80)
    assert row["status"] == "pending" and row["answer"] == "ok"
    run(guard.captcha_passed(bot, "c", CHAT, 80, "Yangi Odam"))
    # cheklov -> captcha xabari -> o'tdi: ruxsat qaytadi, captcha xabari o'chadi, xush kelibsiz yuboriladi
    assert bot.names() == ["restrict", "send", "restrict", "delete", "send"]
    assert bot.calls[2][3] is guard.FULL
    assert gdb.get_pending("c", CHAT, 80)["status"] == "passed"


def test_captcha_timeout_kicks_by_default():
    bot = FakeBot()
    user = SimpleNamespace(id=81, full_name="Kech")
    run(guard.start_group_captcha(bot, CHAT, user, "T"))
    gdb.put_pending("c", CHAT, 81, answer="ok", msg_id=0, expires_at=time.time() - 1)
    run(guard.run_due(bot))
    assert "ban" in bot.names() and "unban" in bot.names()   # kick = ban + unban
    assert gdb.get_pending("c", CHAT, 81)["status"] == "failed"


def test_captcha_fail_mute_keeps_restriction():
    bot = FakeBot()
    guard.set_cfg(CHAT, "cp_fail", "MUTE")
    gdb.put_pending("c", CHAT, 82, answer="ok", msg_id=0, expires_at=time.time() - 1)
    run(guard.run_due(bot))
    assert "ban" not in bot.names()


# ---------- 5-modul: qo'shilish so'rovlari ----------

def test_join_request_auto_approve_without_captcha():
    bot = FakeBot()
    guard.set_cfg(CHAT, "jr_on", "1")
    res = run(guard.on_join_request(bot, CHAT, "Test", 90, "Ali", 90))
    assert res == "approved" and "approve" in bot.names()
    assert gdb.get_pending("j", CHAT, 90)["status"] == "approved"


def test_join_request_with_captcha_waits_for_pass():
    bot = FakeBot()
    guard.set_cfg(CHAT, "jr_on", "1")
    guard.set_cfg(CHAT, "jr_captcha", "1")
    res = run(guard.on_join_request(bot, CHAT, "Test", 91, "Vali", 91))
    assert res == "captcha" and "approve" not in bot.names()
    assert "send" in bot.names()           # DM captcha
    run(guard.captcha_passed(bot, "j", CHAT, 91, "Vali"))
    assert "approve" in bot.names()


def test_join_request_dm_blocked_never_approved():
    bot = FakeBot()
    bot.dm_fail.add(92)
    guard.set_cfg(CHAT, "jr_on", "1")
    guard.set_cfg(CHAT, "jr_captcha", "1")
    res = run(guard.on_join_request(bot, CHAT, "Test", 92, "Ali", 92))
    assert res == "blocked" and "approve" not in bot.names()
    # qo'lda "kutayotganlarni qabul qilish" ham captcha o'tmagan bunday so'rovni o'tkazmasligi kerak
    assert run(guard.approve_waiting(bot, CHAT)) == 0
    assert "approve" not in bot.names()


def test_join_request_needs_bot_invite_right():
    bot = FakeBot()
    bot.status[999] = "member"          # bot admin emas: hech narsa tasdiqlanmaydi
    guard.set_cfg(CHAT, "jr_on", "1")
    assert run(guard.on_join_request(bot, CHAT, "T", 97, "E", 97)) == "no_rights"
    assert "approve" not in bot.names()


def test_join_request_daily_limit():
    bot = FakeBot()
    guard.set_cfg(CHAT, "jr_on", "1")
    guard.set_cfg(CHAT, "jr_limit", "1")
    assert run(guard.on_join_request(bot, CHAT, "T", 93, "A", 93)) == "approved"
    assert run(guard.on_join_request(bot, CHAT, "T", 94, "B", 94)) == "limit"
    assert gdb.get_pending("j", CHAT, 94)["status"] == "pending"


def test_manual_queue_does_not_expire():
    bot = FakeBot()
    res = run(guard.on_join_request(bot, CHAT, "T", 95, "C", 95))
    assert res == "pending"
    assert gdb.get_pending("j", CHAT, 95)["expires_at"] == 0
    run(guard.run_due(bot))
    assert gdb.get_pending("j", CHAT, 95)["status"] == "pending"


def test_approve_waiting_approves_manual_rows():
    bot = FakeBot()
    run(guard.on_join_request(bot, CHAT, "T", 96, "D", 96))
    assert run(guard.approve_waiting(bot, CHAT)) == 1


# ---------- 9-modul: xush kelibsiz ----------

def test_welcome_placeholders_and_buttons():
    bot = FakeBot()
    guard.set_cfg(CHAT, "wc_on", "1")
    guard.set_cfg(CHAT, "wc_text", "Salom {name}, {group}!")
    guard.set_cfg(CHAT, "wc_buttons", "Qoida - https://t.me/c/1\nbu qator havola emas")
    run(guard.send_welcome(bot, CHAT, 100, "Olim"))
    text = bot.calls[-1][2]
    assert "Olim" in text and "Test guruh" in text and "{name}" not in text


def test_welcome_auto_delete_job_runs():
    bot = FakeBot()
    guard.set_cfg(CHAT, "wc_on", "1")
    guard.set_cfg(CHAT, "wc_del", "30")
    run(guard.send_welcome(bot, CHAT, 101, "Sami"))
    assert gdb.due_jobs(time.time()) == []
    assert len(gdb.due_jobs(time.time() + 31)) == 1
    run(guard.run_due(bot, now=time.time() + 31))
    assert "delete" in bot.names()


def test_left_message_only_when_enabled():
    bot = FakeBot()
    run(guard.send_left(bot, CHAT, 102, "Chiqdi"))
    assert bot.calls == []
    guard.set_cfg(CHAT, "wc_left_on", "1")
    run(guard.send_left(bot, CHAT, 102, "Chiqdi"))
    assert "Chiqdi" in bot.calls[-1][2]


# ---------- bot admin bo'lganda yo'riqnoma ----------

def test_explanation_covers_reply_and_duration_examples():
    text = guard.explanation_text("Mening guruhim")
    assert "/mute 2h" in text and "Reply" in text and "/guruh" in text and "Mening guruhim" in text
    for cmd in ("mute", "ban", "warn", "unmute", "unban", "kick", "trust"):
        assert f"/{cmd}" in text


def test_admin_commands_list_is_complete():
    names = [c for c, _ in guard.ADMIN_COMMANDS]
    for c in ("mute", "unmute", "ban", "unban", "warn", "unwarn", "kick", "trust", "untrust"):
        assert c in names


# ---------- handlerlar: haqiqiy aiogram Message bilan ----------

from datetime import datetime  # noqa: E402

from aiogram.filters import CommandObject  # noqa: E402
from aiogram.types import Chat, Message, User  # noqa: E402

import guard_ui  # noqa: E402

ACTOR = 9100     # guruh admini (Telegram)
MEMBER = 9200    # oddiy a'zo


def _tg_msg(uid, text, name="Ism", reply=None, chat_id=CHAT, mid=1, **extra):
    return Message(message_id=mid, date=datetime.now(), chat=Chat(id=chat_id, type="supergroup", title="Test guruh"),
                   from_user=User(id=uid, is_bot=False, first_name=name), text=text, reply_to_message=reply, **extra)


@pytest.fixture
def answers(monkeypatch):
    out: list[str] = []

    async def fake_answer(self, text, **kw):
        out.append(text)
        return SimpleNamespace(message_id=1)

    monkeypatch.setattr(Message, "answer", fake_answer)
    return out


def test_mute_with_reply_and_duration(answers):
    bot = FakeBot()
    bot.status[ACTOR] = "administrator"
    reply = _tg_msg(MEMBER, "salom", name="Bezovta", mid=7)
    cmd_msg = _tg_msg(ACTOR, "/mute 2h", name="Admin", reply=reply, mid=8)
    run(guard_ui.on_admin_command(cmd_msg, CommandObject(prefix="/", command="mute", args="2h"), bot))
    assert bot.names() == ["restrict", "send"]
    assert bot.calls[0][2] == MEMBER and bot.calls[0][3] is guard.MUTED and bot.calls[0][4] is not None
    notice = bot.calls[1][2]
    assert "2 soat" in notice and "Bezovta" in notice   # guruhda bitta xabar, sabab va admin yozuvisiz


def test_mute_without_duration_shows_buttons(answers, monkeypatch):
    bot = FakeBot()
    bot.status[ACTOR] = "administrator"
    reply = _tg_msg(MEMBER, "salom", name="Bezovta", mid=9)
    cmd_msg = _tg_msg(ACTOR, "/mute", name="Admin", reply=reply, mid=10)
    captured = {}

    async def fake_send(chat_id, text, reply_markup=None, **kw):
        captured["to"] = chat_id           # V8: tugmalar guruhda chiqadi
        captured["markup"] = reply_markup
        return SimpleNamespace(message_id=1)

    bot.send_message = fake_send        # V8: tanlash oynasi o'sha guruhda chiqadi (lichkaga emas)
    run(guard_ui.on_admin_command(cmd_msg, CommandObject(prefix="/", command="mute", args=None), bot))
    assert bot.names() == []            # hali cheklanmaydi: avval muddat tanlanadi
    assert captured["to"] == CHAT
    data = [b.callback_data for row in captured["markup"].inline_keyboard for b in row]
    labels = [b.text for row in captured["markup"].inline_keyboard for b in row]
    assert f"gg:mt:{CHAT}:{MEMBER}:7200:9" in data and f"gg:mt:{CHAT}:{MEMBER}:43200:9" in data
    assert f"gg:mt:{CHAT}:{MEMBER}:0:9" not in data and "Abadiy" not in labels
    assert labels == ["30 daqiqa", "1 soat", "2 soat", "12 soat", "24 soat"]


def test_non_admin_command_is_ignored(answers):
    bot = FakeBot()
    reply = _tg_msg(MEMBER, "salom", mid=11)
    cmd_msg = _tg_msg(9300, "/ban", name="Oddiy", reply=reply, mid=12)
    run(guard_ui.on_admin_command(cmd_msg, CommandObject(prefix="/", command="ban", args=None), bot))
    assert bot.calls == [] and answers == []


def test_admin_target_is_refused(answers):
    bot = FakeBot()
    bot.status[ACTOR] = "administrator"
    bot.status[9400] = "administrator"
    reply = _tg_msg(9400, "men admin", name="Boshqa admin", mid=13)
    cmd_msg = _tg_msg(ACTOR, "/ban", name="Admin", reply=reply, mid=14)
    run(guard_ui.on_admin_command(cmd_msg, CommandObject(prefix="/", command="ban", args=None), bot))
    assert bot.calls == [] and "Adminni" in answers[-1]


def test_ban_by_id_argument(answers):
    bot = FakeBot()
    bot.status[ACTOR] = "administrator"
    cmd_msg = _tg_msg(ACTOR, "/ban 9500 1d", name="Admin", mid=15)
    run(guard_ui.on_admin_command(cmd_msg, CommandObject(prefix="/", command="ban", args="9500 1d"), bot))
    assert bot.names() == ["ban", "send"] and bot.calls[0][2] == 9500 and bot.calls[0][3] is not None


def test_middleware_flood_deletes_and_blocks():
    bot = FakeBot()
    handler_calls = []

    async def handler(event, data):
        handler_calls.append(event.text)
        return "ok"

    mw = guard_ui.GroupGuardMiddleware()
    guard.set_cfg(CHAT, "apa_flood", "DELETE")

    async def go():
        results = []
        for i in range(guard.FLOOD_COUNT):
            ev = _tg_msg(MEMBER, f"xabar raqami {i}", mid=200 + i)
            results.append(await mw(handler, ev, {"bot": bot}))
        return results

    results = run(go())
    assert results[-1] is None                      # oxirgisi bloklandi
    assert "delete" in bot.names()
    assert len(handler_calls) == guard.FLOOD_COUNT - 1


def test_middleware_skips_admins_and_private_chats():
    bot = FakeBot()
    bot.status[ACTOR] = "administrator"
    handler_calls = []

    async def handler(event, data):
        handler_calls.append(1)

    mw = guard_ui.GroupGuardMiddleware()
    for i in range(guard.FLOOD_COUNT + 2):
        run(mw(handler, _tg_msg(ACTOR, f"admin {i}", mid=300 + i), {"bot": bot}))
    assert len(handler_calls) == guard.FLOOD_COUNT + 2 and bot.calls == []


# ---------- /guruh paneli va tugmalar ----------

class FakeState:
    def __init__(self):
        self.data = {}
        self.state = None

    async def get_data(self):
        return dict(self.data)

    async def update_data(self, **kw):
        self.data.update(kw)

    async def set_state(self, st):
        self.state = st

    async def clear(self):
        self.data.clear()
        self.state = None


class FakeCB:
    def __init__(self, data, uid, bot_msg=None):
        self.data = data
        self.from_user = SimpleNamespace(id=uid, full_name="Admin")
        self.answers: list[str] = []
        self.message = SimpleNamespace(edits=[], answers=[])

        async def edit_text(text, reply_markup=None, **kw):
            self.message.edits.append((text, reply_markup))

        async def answer_msg(text, reply_markup=None, **kw):
            self.message.answers.append((text, reply_markup))

        async def delete():
            self.message.deleted = True

        self.message.edit_text = edit_text
        self.message.answer = answer_msg
        self.message.delete = delete

    async def answer(self, text=None, show_alert=False, **kw):
        self.answers.append(text)


def _all_callbacks(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]


async def _screens_for(cid):
    out = {}
    bot = FakeBot()
    bot.status[ACTOR] = "administrator"
    for name in ("mod", "def", "sub", "ap", "jr", "cp", "wc"):
        fn = guard_ui._SCREENS[name]
        _, kb = await fn(cid)
        out[name] = kb
    _, kb = await guard_ui._home(cid, bot)
    out["home"] = kb
    return out


def test_panel_callbacks_fit_telegram_limit():
    kbs = run(_screens_for(CHAT))
    for name, kb in kbs.items():
        for data in _all_callbacks(kb):
            assert len(data.encode()) <= 64, (name, data)
    assert len(_all_callbacks(kbs["home"])) == 3


def test_panel_admin_toggles_and_cycles(monkeypatch):
    async def go():
        bot = FakeBot()
        bot.status[ACTOR] = "administrator"
        st = FakeState()
        monkeypatch.setattr(guard_ui.common, "is_admin", lambda uid: uid == ACTOR)
        cb = FakeCB(f"gg:ui:{CHAT}:tg:cp_on", ACTOR)
        await guard_ui.on_ui(cb, bot, st)
        assert guard.cfg_on(CHAT, "cp_on")
        cb2 = FakeCB(f"gg:ui:{CHAT}:cy:warn_lim", ACTOR)
        await guard_ui.on_ui(cb2, bot, st)
        assert guard.cfg_int(CHAT, "warn_lim") == 5           # 3 -> 5 (ro'yxat: 2,3,5,10)
        cb3 = FakeCB(f"gg:ui:{CHAT}:apa:links", ACTOR)
        await guard_ui.on_ui(cb3, bot, st)
        assert guard.cfg(CHAT, "apa_links") == "WARN"          # DELETE -> WARN
        # begona guruh adminlari boshqara olmaydi
        cb4 = FakeCB(f"gg:ui:{CHAT}:tg:cp_on", 9999)
        await guard_ui.on_ui(cb4, bot, st)
        assert cb4.answers[-1] == "Faqat adminlar."         # oddiy foydalanuvchi: rad etiladi
        assert guard.cfg_on(CHAT, "cp_on")                   # o'zgarmadi
    run(go())


def test_text_setting_flow_saves_per_group(monkeypatch, answers):
    async def go():
        bot = FakeBot()
        bot.status[ACTOR] = "administrator"
        st = FakeState()
        monkeypatch.setattr(guard_ui.common, "is_admin", lambda uid: uid == ACTOR)
        cb = FakeCB(f"gg:ui:{CHAT}:txt:wc_text", ACTOR)
        await guard_ui.on_ui(cb, bot, st)
        assert st.state == guard_ui.GG.text and st.data["key"] == "wc_text"
        msg = _tg_msg(ACTOR, "Salom {name}, xush kelibsiz!", name="Admin", mid=500)
        await guard_ui.on_text_input(msg, st)
        assert guard.cfg(CHAT, "wc_text") == "Salom {name}, xush kelibsiz!"
        assert guard.cfg(CHAT2, "wc_text") == guard.DEFAULT_WC_TEXT   # boshqa guruh o'zgarmadi
        assert st.state is None
    run(go())


def test_math_captcha_button_flow():
    async def go():
        bot = FakeBot()
        guard.set_cfg(CHAT, "cp_on", "1")
        guard.set_cfg(CHAT, "cp_type", "math")
        user = SimpleNamespace(id=610, full_name="Matematik")
        await guard.start_group_captcha(bot, CHAT, user, "T")
        row = gdb.get_pending("c", CHAT, 610)
        wrong = "0" if row["answer"] != "0" else "1"
        bad = FakeCB(f"gg:ch:c:{CHAT}:610:{wrong}", 610)
        await guard_ui.on_captcha_math(bad, bot)
        assert "restrict" not in bot.names()[1:]             # noto'g'ri javob: hali cheklangan
        good = FakeCB(f"gg:ch:c:{CHAT}:610:{row['answer']}", 610)
        await guard_ui.on_captcha_math(good, bot)
        assert gdb.get_pending("c", CHAT, 610)["status"] == "passed"
    run(go())


def test_captcha_button_rejects_other_users():
    async def go():
        bot = FakeBot()
        cb = FakeCB(f"gg:ok:c:{CHAT}:620", 621)
        await guard_ui.on_captcha_button(cb, bot)
        assert cb.answers and "siz uchun emas" in cb.answers[-1]
    run(go())


def test_left_member_clears_pending_captcha():
    async def go():
        bot = FakeBot()
        user = SimpleNamespace(id=630, full_name="Ketdi")
        await guard.start_group_captcha(bot, CHAT, user, "T")
        assert gdb.get_pending("c", CHAT, 630)["status"] == "pending"
        ev = _tg_msg(630, None, name="Ketdi", mid=700,
                     left_chat_member=User(id=630, is_bot=False, first_name="Ketdi"))
        await guard_ui.on_left_member(ev, bot)
        assert gdb.get_pending("c", CHAT, 630)["status"] == "left"
        assert "delete" in bot.names()
    run(go())


def test_obuna_command_adds_and_removes_channel(answers, monkeypatch):
    bot = FakeBot()
    bot.status[ACTOR] = "administrator"

    async def fake_resolve(bot_, ref):
        assert ref == "@yangiliklar_kanali"
        return {"req_id": -100800, "title": "Yangiliklar", "url": "https://t.me/yangiliklar_kanali"}, ""

    monkeypatch.setattr(guard, "resolve_channel", fake_resolve)
    cmd_msg = _tg_msg(ACTOR, "/obuna @yangiliklar_kanali", name="Admin", mid=800)
    run(guard_ui.on_sub_command(cmd_msg, CommandObject(prefix="/", command="obuna", args="@yangiliklar_kanali"), bot))
    rows = gdb.list_required(CHAT)
    assert [r["title"] for r in rows] == ["Yangiliklar"]
    assert guard.cfg_on(CHAT, "sub_on")                       # qo'shilganda yoqiladi
    assert "qo'shildi" in answers[-1]

    rm = _tg_msg(ACTOR, "/obunaolib @yangiliklar_kanali", name="Admin", mid=801)
    run(guard_ui.on_sub_command(rm, CommandObject(prefix="/", command="obunaolib", args="@yangiliklar_kanali"), bot))
    assert gdb.list_required(CHAT) == []


def test_obuna_command_refused_for_non_admin(answers):
    bot = FakeBot()
    cmd_msg = _tg_msg(9600, "/obuna @x", name="Oddiy", mid=802)
    run(guard_ui.on_sub_command(cmd_msg, CommandObject(prefix="/", command="obuna", args="@x"), bot))
    assert answers == [] and gdb.list_required(CHAT) == []


def test_mute_list_only_active_and_removed_on_unmute():
    import time as _t
    now = _t.time()
    gdb.add_mute(CHAT, 701, "Ali", now + 3600)     # faol
    gdb.add_mute(CHAT, 702, "Vali", now - 10)       # muddati tugagan
    gdb.add_mute(CHAT, 703, "Abadiy", 0)            # abadiy
    ids = {r["user_id"] for r in gdb.list_mutes(CHAT, now)}
    assert ids == {701, 703}
    gdb.del_mute(CHAT, 701)
    assert {r["user_id"] for r in gdb.list_mutes(CHAT, now)} == {703}
