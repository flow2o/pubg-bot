"""AVTO XABAR (v18) testlari: baza, parsing, mazmun olish, sikl (soxta Telethon klienti bilan),
FloodWait / ruxsat xatolari, qayta ishga tushganda tiklash, jadval va tugmalar oqimi."""
import asyncio
import time
from types import SimpleNamespace as NS

import pytest

import aiogram_stub

aiogram_stub.install()
import auto_message as am  # noqa: E402
import auto_message_db as adb  # noqa: E402
import auto_message_scheduler as sched  # noqa: E402
import auto_message_sender as sender  # noqa: E402
import auto_message_ui as ui  # noqa: E402
import db  # noqa: E402
import userbot  # noqa: E402
from telethon import errors  # noqa: E402

adb.init()
OWNER = 7001


class FakeClient:
    def __init__(self, plan=None):
        self.sent, self.plan = [], plan or {}
        self.on_send = None

    async def get_dialogs(self, limit=None):
        return []

    async def _do(self, target, payload):
        q = self.plan.get(target)
        if q:
            exc = q.pop(0)
            if exc is not None:
                raise exc
        self.sent.append((target, payload))
        if self.on_send:
            self.on_send(len(self.sent))
        return NS(id=1000 + len(self.sent))

    async def send_message(self, target, text, **kw):
        return await self._do(target, ("msg", text, kw))

    async def send_file(self, target, path, **kw):
        return await self._do(target, ("file", path, kw))

    async def forward_messages(self, target, msg_id, from_peer):
        return await self._do(target, ("fwd", from_peer, msg_id))


class FakeBot:
    def __init__(self):
        self.out = []

    async def send_message(self, uid, text, **kw):
        self.out.append((uid, text))

    async def send_document(self, uid, doc, **kw):
        self.out.append((uid, "doc"))

    async def send_photo(self, uid, *a, **kw):
        self.out.append((uid, "photo"))

    async def download(self, file_id, destination=None, **kw):
        destination.write_bytes(b"x")


@pytest.fixture
def env(monkeypatch):
    db.set_role(OWNER, "admin")
    db.set_session(OWNER, "enc")
    client = FakeClient()

    async def get_client(uid):
        return client

    monkeypatch.setattr(userbot, "get_client", get_client)
    monkeypatch.setattr(userbot, "unavailable_reason", lambda: None)
    adb.set_setting("perm_mode", "all")
    adb.set_setting("daily_limit", "0")
    return client, FakeBot()


def make_job(n_chats=3, gap=0, **fields):
    jid = adb.create_job(OWNER, "")
    adb.update_job(jid, text="E'lon", gap_sec=gap, **fields)
    for i in range(n_chats):
        adb.add_chat(jid, -100 - i, f"Guruh {i}", f"g{i}")
    return jid


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- baza va parsing

def test_init_is_idempotent_and_keeps_old_tables():
    n = db.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    adb.init()
    adb.init()
    assert db.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == n
    names = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"auto_message_jobs", "auto_message_chats", "auto_message_logs", "auto_message_settings"} <= names


def test_parse_interval_and_gap():
    p = am.parse_interval_min
    assert p("2") == 120 and p("90m") == 90 and p("1.5 soat") == 90 and p("1:30") == 90 and p("1 kun") == 1440
    assert p("abc") is None and p("0") is None
    g = am.parse_gap_sec
    assert g("5") == 5 and g("1m") == 60 and g("12 soniya") == 12 and g("x") is None
    assert am.fmt_interval(120) == "2 soat" and am.fmt_interval(90) == "1 soat 30 daqiqa" and am.fmt_gap(5) == "5 soniya"


def test_parse_when():
    assert am.parse_when("18:30") > time.time() - 1
    assert am.parse_when("25.12.2099 20:00") > time.time()
    assert am.parse_when("31.12.2099", end_of_day=True) > am.parse_when("31.12.2099")
    assert am.parse_when("32.13") is None and am.parse_when("zzz") is None


def test_safety_limits():
    adb.set_setting("min_gap_sec", "2")
    assert am.validate_gap(1) and not am.validate_gap(5)
    adb.set_setting("min_interval_min", "5")
    assert am.validate_interval(3) and not am.validate_interval(120)


# ---------------------------------------------------------------- mazmun

def _msg(**kw):
    from aiogram.types import Message, Chat, User
    from datetime import datetime
    base = dict(message_id=1, date=datetime.now(), chat=Chat(id=1, type="private"),
                from_user=User(id=OWNER, is_bot=False, first_name="A"))
    base.update(kw)
    return Message(**base)


def test_capture_text_with_formatting_and_buttons():
    from aiogram.types import MessageEntity, InlineKeyboardMarkup, InlineKeyboardButton
    m = _msg(text="PUBG turnir 🔥", entities=[MessageEntity(type="bold", offset=0, length=4)],
             reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Kanal", url="https://t.me/x")]]))
    c, err = am.capture_content(m)
    assert not err and c["links"] == 1 and "🔗 Kanal" in c["text"]
    ents = am.entities_from_json(c["entities"])
    assert ents[0]["type"] == "bold"
    link = [e for e in ents if e["type"] == "text_link"][0]
    u16 = lambda s: len(s.encode("utf-16-le")) // 2
    start = link["offset"]
    raw = c["text"].encode("utf-16-le")
    assert raw[start * 2:(start + link["length"]) * 2].decode("utf-16-le") == "🔗 Kanal"


def test_capture_media_limits():
    from aiogram.types import PhotoSize
    ph = PhotoSize(file_id="F", file_unique_id="U", width=1, height=1, file_size=100)
    c, err = am.capture_content(_msg(photo=[ph], caption="izoh"))
    assert not err and c["media_type"] == "photo" and c["media_uid"] == "U"
    c, err = am.capture_content(_msg(photo=[ph], caption="x" * 1100))
    assert c is None and "1024" in err
    big = PhotoSize(file_id="F", file_unique_id="U", width=1, height=1, file_size=30 * 1024 * 1024)
    assert am.capture_content(_msg(photo=[big]))[0] is None
    assert am.capture_content(_msg(sticker=None, text=None))[0] is None


def test_telethon_entity_conversion():
    raw = [{"type": "bold", "offset": 0, "length": 2}, {"type": "spoiler", "offset": 3, "length": 1},
           {"type": "text_link", "offset": 0, "length": 1, "url": "https://a.b"},
           {"type": "expandable_blockquote", "offset": 0, "length": 1}, {"type": "custom_emoji", "offset": 0, "length": 2, "emoji": "55"}]
    names = [type(e).__name__ for e in sender._tl_entities(raw)]
    assert names == ["MessageEntityBold", "MessageEntitySpoiler", "MessageEntityTextUrl",
                     "MessageEntityBlockquote", "MessageEntityCustomEmoji"]


# ---------------------------------------------------------------- sikl

def test_full_cycle_sends_once_per_group_and_schedules_next(env):
    client, bot = env
    jid = make_job(3, interval_min=120)
    assert am.start_job(OWNER, jid) is None
    run(sender.run_cycle(bot, jid))
    assert [t for t, _ in client.sent] == [-100, -101, -102]
    j = adb.get_job(jid)
    assert j["cycle_no"] == 1 and j["cycle_active"] == 0 and j["status"] == "running"
    assert 119 * 60 <= j["next_run_ts"] - adb.now() <= 120 * 60 + 5     # interval sikl tugagandan keyin
    assert adb.cycle_stats(jid, 1) == {"ok": 3, "err": 0}
    run(sender.run_cycle(bot, jid))          # keyingi sikl hali kelmagan bo'lsa ham run_cycle 2-sikl boshlaydi
    assert len(client.sent) == 6 and adb.get_job(jid)["cycle_no"] == 2


def test_no_duplicate_after_restart_and_unknown_sending(env):
    client, bot = env
    jid = make_job(3)
    am.start_job(OWNER, jid)
    adb.update_job(jid, cycle_no=1, cycle_active=1)
    adb.reserve_send(jid, 1, -100, "Guruh 0")         # xabar ketgan-ketmaganini bilmaymiz (crash)
    adb.finish_send(adb.reserve_send(jid, 1, -101, "Guruh 1"), True, msg_id=5)
    assert adb.recover_sending() == 1
    run(sender.run_cycle(bot, jid))
    assert [t for t, _ in client.sent] == [-102]       # faqat qolgani; -100 va -101 qayta yuborilmaydi
    st = {r["chat_id"]: r["status"] for r in adb.all_logs(jid)}
    assert st[-100] == "error" and st[-101] == "ok" and st[-102] == "ok"


def test_reserve_blocks_double_send():
    jid = make_job(1)
    assert adb.reserve_send(jid, 1, -100, "x") is not None
    assert adb.reserve_send(jid, 1, -100, "x") is None


def test_once_mode_and_max_cycles_finish(env):
    client, bot = env
    jid = make_job(2, repeat=0)
    am.start_job(OWNER, jid)
    run(sender.run_cycle(bot, jid))
    assert adb.get_job(jid)["status"] == "done"
    jid2 = make_job(1, max_cycles=2)
    am.start_job(OWNER, jid2)
    run(sender.run_cycle(bot, jid2))
    assert adb.get_job(jid2)["status"] == "running"
    run(sender.run_cycle(bot, jid2))
    assert adb.get_job(jid2)["status"] == "done"


def test_end_time_stops_job(env):
    client, bot = env
    jid = make_job(2, end_ts=adb.now() - 5)
    adb.update_job(jid, status="running", next_run_ts=0)
    run(sender.run_cycle(bot, jid))
    assert client.sent == [] and adb.get_job(jid)["status"] == "done"


def test_pause_mid_cycle_and_resume(env):
    client, bot = env
    jid = make_job(3)
    am.start_job(OWNER, jid)
    client.on_send = lambda n: am.pause_job(OWNER, jid) if n == 1 else None
    run(sender.run_cycle(bot, jid))
    assert len(client.sent) == 1 and adb.get_job(jid)["status"] == "paused" and adb.get_job(jid)["cycle_active"] == 1
    client.on_send = None
    assert am.resume_job(OWNER, jid) is None
    run(sender.run_cycle(bot, jid))
    assert [t for t, _ in client.sent] == [-100, -101, -102]      # davom: takror yo'q


def test_floodwait_waits_then_continues(env):
    client, bot = env
    jid = make_job(2)
    client.plan[-100] = [errors.FloodWaitError(request=None, capture=1)]
    am.start_job(OWNER, jid)
    t = time.time()
    run(sender.run_cycle(bot, jid))
    assert time.time() - t >= 2 and [x for x, _ in client.sent] == [-100, -101]
    assert adb.cycle_stats(jid, 1) == {"ok": 2, "err": 0}          # FloodWait urinishi xato hisoblanmaydi


def test_long_floodwait_pauses_job_until_later(env):
    client, bot = env
    jid = make_job(2)
    client.plan[-100] = [errors.FloodWaitError(request=None, capture=900)]
    am.start_job(OWNER, jid)
    run(sender.run_cycle(bot, jid))
    j = adb.get_job(jid)
    assert client.sent == [] and j["status"] == "running" and j["cycle_active"] == 1
    assert j["next_run_ts"] >= adb.now() + 890


def test_permission_error_logged_and_group_disabled_after_streak(env):
    client, bot = env
    adb.set_setting("disable_after", "3")
    jid = make_job(2, repeat=1)
    client.plan[-100] = [errors.ChatWriteForbiddenError(request=None)] * 3
    am.start_job(OWNER, jid)
    for _ in range(3):
        run(sender.run_cycle(bot, jid))
    row = {r["chat_id"]: r for r in adb.job_chats(jid)}
    assert row[-100]["enabled"] == 0 and row[-101]["enabled"] == 1
    errs = adb.logs(jid, 20, 0, errors_only=True)
    assert len(errs) == 3 and "ruxsat" in errs[0]["error"]
    assert any("o'chirildi" in t for _, t in bot.out)
    run(sender.run_cycle(bot, jid))
    assert all(t != -100 for t, _ in client.sent[-1:])           # o'chirilgan guruhga yuborilmaydi


def test_account_lost_pauses_job(env, monkeypatch):
    client, bot = env
    jid = make_job(1)
    am.start_job(OWNER, jid)
    client.plan[-100] = [errors.AuthKeyUnregisteredError(request=None)]
    monkeypatch.setattr(userbot, "drop_session", lambda uid: db.clear_session(uid))
    run(sender.run_cycle(bot, jid))
    j = adb.get_job(jid)
    assert j["status"] == "paused" and "sessiya" in j["pause_reason"]
    assert adb.logs(jid, 5) == []                      # urinish hisobga olinmagan


def test_daily_limit(env):
    client, bot = env
    midnight = ui._midnight()
    adb.set_setting("daily_limit", str(adb.sent_since(midnight, OWNER) + 2))
    jid = make_job(4)
    am.start_job(OWNER, jid)
    run(sender.run_cycle(bot, jid))
    assert len(client.sent) == 2                                      # limitga yetgach to'xtaydi
    j = adb.get_job(jid)
    assert j["cycle_active"] == 1 and j["next_run_ts"] > adb.now()   # ertagacha kutadi
    adb.set_setting("daily_limit", "0")


def test_media_cache_redownload(env):
    client, bot = env
    jid = make_job(1)
    adb.update_job(jid, media_type="photo", media_file_id="FID", media_uid="UQ1")
    sender.media_file("photo", "UQ1").unlink(missing_ok=True)
    am.start_job(OWNER, jid)
    run(sender.run_cycle(bot, jid))
    kind, path, kw = client.sent[0][1]
    assert kind == "file" and path.endswith("UQ1.jpg") and kw["caption"] == "E'lon"


def test_channel_post_is_forwarded(env):
    client, bot = env
    jid = make_job(1)
    msg = NS(forward_origin=NS(type="channel", chat=NS(username="yuno", id=-1001), message_id=42),
             text=None, caption="post")
    content, err = am.capture_content(msg)
    assert not err
    am.set_content(OWNER, jid, content)
    am.start_job(OWNER, jid)
    run(sender.run_cycle(bot, jid))
    assert client.sent[0][1] == ("fwd", "yuno", 42)


def test_test_send_does_not_touch_schedule(env):
    client, bot = env
    jid = make_job(2)
    ok, err = run(sender.send_test(bot, jid, -101))
    assert ok and [t for t, _ in client.sent] == [-101]
    j = adb.get_job(jid)
    assert j["cycle_no"] == 0 and j["status"] == "draft"
    assert adb.logs(jid, 5)[0]["status"] == "test"


# ---------------------------------------------------------------- jadval

def test_scheduler_tick_only_runs_due_jobs(env, monkeypatch):
    client, bot = env
    called = []

    async def fake_run(b, jid):
        called.append(jid)

    monkeypatch.setattr(sender, "run_cycle", fake_run)
    due = make_job(1)
    later = make_job(1)
    future_start = make_job(1)
    am.start_job(OWNER, due)
    am.start_job(OWNER, later)
    adb.update_job(later, next_run_ts=adb.now() + 3600)
    am.start_job(OWNER, future_start)
    adb.update_job(future_start, start_ts=adb.now() + 3600, next_run_ts=0)

    async def go():
        await sched.tick(bot)
        await asyncio.sleep(0.05)
    run(go())
    assert due in called and later not in called and future_start not in called


def test_start_requires_message_and_groups():
    jid = adb.create_job(OWNER, "bo'sh")
    assert "xabar" in am.start_job(OWNER, jid) and "guruh" in am.start_job(OWNER, jid)
    assert adb.get_job(jid)["status"] == "draft"


def test_delete_keeps_history():
    jid = make_job(1)
    adb.finish_send(adb.reserve_send(jid, 1, -100, "G"), True)
    am.delete_job(OWNER, jid)
    assert adb.get_job(jid)["status"] == "deleted" and adb.logs_count(jid) == 1
    assert all(j["id"] != jid for j in adb.list_jobs(OWNER))


def test_permissions():
    # V8: AVTO XABAR hammaga ochiq — admin/oddiy foydalanuvchi farqi yo'q
    db.set_role(8101, "admin")
    db.set_role(8102, "user")
    adb.set_setting("perm_mode", "list")
    adb.set_setting("allowed_admins", "")
    assert adb.is_allowed(8101) and adb.is_allowed(8102)


# ---------------------------------------------------------------- tugmalar oqimi

class FakeCB:
    def __init__(self, data, uid=OWNER):
        self.data, self.from_user = data, NS(id=uid)
        self.texts, self.answers = [], []
        self.message = NS(edit_text=self._edit, answer=self._answer)

    async def _edit(self, text, reply_markup=None, **kw):
        self.texts.append(text)

    async def _answer(self, text, reply_markup=None, **kw):
        self.texts.append(text)

    async def answer(self, text=None, show_alert=False, **kw):
        self.answers.append((text, show_alert))


def fsm(uid=OWNER):
    from aiogram.fsm.context import FSMContext
    from aiogram.fsm.storage.base import StorageKey
    from aiogram.fsm.storage.memory import MemoryStorage
    return FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=uid, user_id=uid))


def tap(data, state, bot, uid=OWNER):
    cb = FakeCB(data, uid)
    run(ui.on_cb(cb, state, bot))
    return cb


def test_ui_full_flow(env, monkeypatch):
    client, bot = env
    state = fsm()
    groups = [{"id": -100 - i, "title": f"G{i}", "username": "", "kind": "guruh", "can": i != 2, "why": "cheklangan", "members": 5}
              for i in range(4)]

    async def fake_groups(uid, refresh=False):
        return groups

    monkeypatch.setattr(sender, "get_groups", fake_groups)

    for d in ("am:menu", "am:jobs:0", "am:sched", "am:stats", "am:aud", "am:tpls", "am:set"):
        cb = tap(d, state, bot)
        assert cb.texts, d

    tap("am:newdef", state, bot)
    jid = max(j["id"] for j in adb.list_jobs(OWNER))
    msg = _msg(text="Turnir 21:00 🔥")
    msg.__dict__  # real pydantic Message
    got = []

    async def answer(self, text, **kw):
        got.append(text)

    monkeypatch.setattr(type(msg), "answer", answer, raising=False)
    run(state.update_data(job=jid))
    run(ui.got_content(msg, state, bot))
    assert adb.get_job(jid)["text"] == "Turnir 21:00 🔥"

    tap(f"am:grp:{jid}:0", state, bot)
    tap(f"am:gt:{jid}:-100:0", state, bot)
    cb = tap(f"am:gt:{jid}:-102:0", state, bot)          # yozish huquqi yo'q
    assert cb.answers[-1][1] is True and -102 not in adb.chat_ids(jid)
    tap(f"am:gall:{jid}", state, bot)
    assert adb.chat_ids(jid) == {-100, -101, -103}
    tap(f"am:ce:{jid}:-101:0", state, bot)
    assert [r["enabled"] for r in adb.job_chats(jid)] == [1, 0, 1]
    tap(f"am:ce:{jid}:-101:0", state, bot)

    tap(f"am:int:{jid}:180", state, bot)
    tap(f"am:gap:{jid}:7", state, bot)
    cb = tap(f"am:gap:{jid}:1", state, bot)               # xavfsizlik chegarasidan past
    assert cb.answers[-1][1] is True
    tap(f"am:rep:{jid}", state, bot)
    tap(f"am:rep:{jid}", state, bot)
    tap(f"am:eni:{jid}:7", state, bot)
    tap(f"am:cyc:{jid}:5", state, bot)
    j = adb.get_job(jid)
    assert j["interval_min"] == 180 and j["gap_sec"] == 7 and j["repeat"] == 1 and j["max_cycles"] == 5 and j["end_ts"] > adb.now()

    tap(f"am:go:{jid}", state, bot)
    tap(f"am:goy:{jid}", state, bot)
    assert adb.get_job(jid)["status"] == "running"
    tap(f"am:pause:{jid}", state, bot)
    assert adb.get_job(jid)["status"] == "paused"
    tap(f"am:resume:{jid}", state, bot)
    tap(f"am:stopy:{jid}", state, bot)
    assert adb.get_job(jid)["status"] == "stopped"
    for d in (f"am:job:{jid}", f"am:jst:{jid}", f"am:hist:{jid}:0", f"am:hist:{jid}:0:e", f"am:sel:{jid}:0",
              f"am:sch:{jid}", f"am:schi:{jid}", f"am:schg:{jid}", f"am:schs:{jid}", f"am:sche:{jid}", f"am:schc:{jid}",
              f"am:test:{jid}", f"am:tsave:{jid}", "am:grps:0", "am:grefa"):
        assert tap(d, state, bot).texts, d
    assert any(r["action"] == "start" for r in adb.audit_list(30, jid))
    tap(f"am:csv:{jid}", state, bot)
    assert (OWNER, "doc") in bot.out


def test_ui_text_inputs(env, monkeypatch):
    client, bot = env
    state = fsm()
    jid = make_job(1)
    answers = []

    async def answer(self, text, **kw):
        answers.append(text)

    msg = _msg(text="90m")
    monkeypatch.setattr(type(msg), "answer", answer, raising=False)
    tap(f"am:intc:{jid}", state, bot)
    run(ui.got_value(msg, state))
    assert adb.get_job(jid)["interval_min"] == 90
    tap(f"am:gapc:{jid}", state, bot)
    run(ui.got_value(_msg(text="1"), state))                       # 1 s < minimum -> rad etiladi
    assert adb.get_job(jid)["gap_sec"] != 1
    tap(f"am:gapc:{jid}", state, bot)
    run(ui.got_value(_msg(text="12"), state))
    assert adb.get_job(jid)["gap_sec"] == 12
    tap(f"am:stic:{jid}", state, bot)
    run(ui.got_value(_msg(text="25.12.2099 20:00"), state))
    assert adb.get_job(jid)["start_ts"] > adb.now()
    tap("am:sv:gap_sec", state, bot)
    run(ui.got_value(_msg(text="9"), state))
    assert adb.get_int("gap_sec") == 9
    adb.set_setting("gap_sec", "5")
    import common
    monkeypatch.setattr(common, "ADMIN_IDS", [OWNER])                  # bosh admin: xavfsizlik chegarasini o'zgartira oladi
    tap("am:sv:max_groups", state, bot)
    run(ui.got_value(_msg(text="30"), state))
    assert adb.get_int("max_groups") == 30
    adb.set_setting("max_groups", "50")


def test_non_super_cannot_change_safety_and_denied_users(env):
    client, bot = env
    state = fsm()
    cb = tap("am:sv:daily_limit", state, bot)
    assert cb.answers[-1][1] is True
    # boshqa adminning vazifasini ko'ra olmaydi
    other = adb.create_job(9999, "boshqa")
    cb = tap(f"am:job:{other}", state, bot)
    assert cb.answers[-1][1] is True
    # V8: hamma foydalanuvchi uchun ochiq (bot bo'lmagan, bloklanmagan)
    f = ui.Allowed()
    assert run(f(NS(from_user=NS(id=123456, is_bot=False)))) is True


def test_template_roundtrip(env):
    client, bot = env
    state = fsm()
    jid = make_job(1)
    tap(f"am:tsaved:{jid}", state, bot)
    t = adb.list_templates()[0]
    jid2 = adb.create_job(OWNER, "")
    tap(f"am:tplu:{jid2}:{t['id']}", state, bot)
    assert adb.get_job(jid2)["text"] == "E'lon"
