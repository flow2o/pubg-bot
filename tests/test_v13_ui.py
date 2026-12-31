"""V13 tugmalari haqiqiy aiogram Dispatcher orqali bosiladi (soxta Telegram sessiyasi)."""
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

import conftest  # noqa: F401

import aiogram

if not hasattr(aiogram, "__version__"):
    pytest.skip("haqiqiy aiogram kerak (stub muhiti)", allow_module_level=True)

from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Chat, Message, Update, User

import esports
import esports_db as E
import giveaway as gw
import giveaway_ui
import referral_ui
import reg_ui

ROOT = Path(__file__).resolve().parent.parent
SENT = []


class Session(BaseSession):
    async def make_request(self, bot, method, timeout=None):
        SENT.append(method)
        name = type(method).__name__
        if name.startswith(("Send", "Edit")):
            return Message(message_id=2, date=datetime.now(timezone.utc), chat=Chat(id=1, type="private"), text="x").as_(bot)
        return True

    async def close(self):
        pass

    async def stream_content(self, *a, **k):
        yield b""


bot = Bot("123456:TEST", session=Session())
dp = Dispatcher(storage=MemoryStorage())
dp.include_router(esports.router)
dp.include_router(referral_ui.router)
dp.include_router(giveaway_ui.router)
seq = [0]


def user(uid):
    return User(id=uid, is_bot=False, first_name="U")


async def press(uid, data, chat_type="private"):
    SENT.clear()
    seq[0] += 1
    msg = Message(message_id=1, date=datetime.now(timezone.utc), chat=Chat(id=uid, type=chat_type), text="x")
    cq = CallbackQuery(id=str(seq[0]), from_user=user(uid), chat_instance="c", data=data, message=msg)
    await dp.feed_update(bot, Update(update_id=seq[0], callback_query=cq))
    return SENT[:]


async def say(uid, text):
    SENT.clear()
    seq[0] += 1
    ents = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}] if text.startswith("/") else None
    msg = Message(message_id=seq[0], date=datetime.now(timezone.utc), chat=Chat(id=uid, type="private"),
                  from_user=user(uid), text=text, entities=ents)
    await dp.feed_update(bot, Update(update_id=seq[0], message=msg))
    return SENT[:]


def buttons(calls):
    return [b.callback_data for c in calls for row in getattr(getattr(c, "reply_markup", None), "inline_keyboard", [])
            for b in row if b.callback_data]


def shown(calls):
    return " ".join(getattr(c, "text", "") or "" for c in calls)


async def test_wizard_create_tournament_and_team_via_buttons():
    owner = int(uuid.uuid4().int % 10**8) + 10**8
    home = await say(owner, "/esports")
    assert "es:new_tournament" in buttons(home)
    await press(owner, "es:new_tournament")
    await say(owner, "UI Cup")
    screen = await press(owner, "es:format:squad")
    tid = E.list_tournaments(owner)[0]["id"]
    assert f"es:status:{tid}:registration" in buttons(screen)
    await press(owner, "es:format:squad")                              # ikkinchi bosish
    assert len(E.list_tournaments(owner)) == 1
    await press(owner, f"es:sched:{tid}")
    await say(owner, "Miramar; 10.01.2099 18:00; 10.01.2099 17:00; 20")
    assert E.get_tournament(tid)["starts_at"] == "2099-01-10T18:00:00+05:00"
    await press(owner, "es:new_team")
    await say(owner, "/esports")                                        # buyruq nom bo'lib ketmaydi
    assert not E.list_teams(owner)
    await press(owner, "es:new_team")
    await say(owner, "UI Team")
    assert [t["name"] for t in E.list_teams(owner)] == ["UI Team"]


async def test_every_reachable_button_answers():
    """Ekranlardan chiqqan har bir tugma bosiladi: handler bor va callback javobsiz qolmaydi."""
    owner = int(uuid.uuid4().int % 10**8) + 2 * 10**8
    tid = E.create_tournament(owner, "Walk")
    E.transition_tournament(tid, owner, "registration")
    team = E.create_team(owner, "Walkers" + str(owner), captain_nickname=f"w{owner}a")
    for c in "bcd":
        E.add_member(team, owner, f"w{owner}{c}")
    E.register_team(tid, team, owner)
    E.transition_tournament(tid, owner, "check_in")
    E.check_in_team(tid, team, owner)
    E.transition_tournament(tid, owner, "live")
    mid = E.create_round_match(E.create_round(tid, owner, 1), owner, 1)
    E.auto_assign_slots(mid, owner)
    queue = ["es:home", f"es:tournament:{tid}", f"es:view:{tid}", f"es:match:{mid}", f"es:team:{team}",
             f"es:register:{tid}"]
    seen = set()
    destructive = re.compile(r"es:(status|rm|leave_ok|withdraw|noshow|reject):")
    while queue:
        data = queue.pop(0)
        if data in seen or destructive.match(data):
            continue
        seen.add(data)
        calls = await press(owner, data)
        assert len(data.encode()) <= 64, data
        assert any(type(c).__name__ == "AnswerCallbackQuery" for c in calls), data
        assert "eskirgan" not in shown(calls), data
        queue += buttons(calls)
    assert len({d.split(":")[1] for d in seen}) >= 30, sorted({d.split(":")[1] for d in seen})


def test_all_literal_callbacks_have_actions():
    src = (ROOT / "esports.py").read_text()
    used = set(re.findall(r'"es:([a-z_]+)', src)) | set(re.findall(r'f"es:([a-z_]+)', src))
    assert used - set(esports.ACTIONS) == set()


async def test_stale_stranger_and_group():
    stranger = 555000111
    for data in ("es:nothing", "es:team:", "es:status:abc:live", "es:team:999999", "es:history:1"):
        calls = await press(stranger, data)
        assert any(type(c).__name__ == "AnswerCallbackQuery" and c.show_alert for c in calls), data
    assert await press(stranger, "es:home", chat_type="group") == []


def test_team_deep_link_payload():
    assert reg_ui._team_code("tm_abc-_1") == "abc-_1"
    assert reg_ui._team_code("ga_5") == "" and reg_ui._team_code("tm_") == ""


async def test_giveaway_and_referral_new_buttons():
    from test_community import gdata, mk
    owner, winner = mk(), mk()
    _, _, gid = gw.create(owner, gdata())
    gw.mark_published(gid, -1, 1)
    gw.join(gid, winner, "w")
    gw.begin_finish(gid, owner)
    gw.save_winners(gid, [winner], owner)
    manage = await press(owner, f"nx:gwm:v:{gid}")
    assert f"nx:gwm:hist:{gid}" in buttons(manage)
    assert "Konkurs tarixi" in shown(await press(owner, f"nx:gwm:hist:{gid}"))
    await press(winner, f"nx:gwj:ok:{gid}")
    assert gw.winner_replies(gid) == {winner: "confirmed"}
    assert "Bonus tarixi" in shown(await press(owner, "nx:ref:ledger"))
    calls = await press(owner, "nx:ref:list")                 # buzuq callback yiqitmaydi
    assert any(type(c).__name__ == "AnswerCallbackQuery" for c in calls)


async def test_wizard_options_and_invite_flow():
    from test_community import mk
    owner, guest = mk(), mk()
    ctx = dp.fsm.get_context(bot, chat_id=owner, user_id=owner)
    await ctx.set_state(giveaway_ui.GWC.preview)
    await press(owner, "nx:gwc:wn")
    await press(owner, "nx:gwc:ref")
    assert (await ctx.get_data()) == {"winners_count": 2, "min_referrals": 1}

    team = E.create_team(owner, "Inv" + str(owner))
    code = E.create_invite(team, owner)
    SENT.clear()
    msg = Message(message_id=1, date=datetime.now(timezone.utc), chat=Chat(id=guest, type="private"), text="x").as_(bot)
    await reg_ui.open_payload(msg, bot, f"tm_{code}")
    assert buttons(SENT) == [f"es:inv:a:{code}", f"es:inv:d:{code}"]
    await press(guest, f"es:inv:a:{code}")                  # nickname so'raladi
    await say(guest, f"G{guest}")
    assert [m["user_id"] for m in E.members(team)] == [guest]
