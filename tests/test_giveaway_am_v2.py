"""Giveaway (qisqa post, deep-link, arxiv, qayta tanlash, topshirish) va AVTO XABAR (akkaunt kartasi, menyu, 3 qadam)."""
import asyncio
from types import SimpleNamespace as NS

import conftest  # noqa: F401
import auto_message as am
import auto_message_db as adb
import botinfo
import db
import giveaway as gw
import giveaway_ui as gu
import reg_ui
import userbot
from test_community import mk, published


def _finish(owner, gid, n_users=6, winners=2):
    users = [mk() for _ in range(n_users)]
    for u in users:
        gw.join(gid, u, f"p{u}")
    assert gw.begin_finish(gid, owner)
    order = gw.draw_order(gid)
    assert gw.save_winners(gid, order[:winners], owner)
    return users


# ---------------- giveaway ----------------

def test_payload_new_and_old_prefix_and_link():
    assert gw.parse_payload("ga_12") == 12 and gw.parse_payload("gw_7") == 7        # eski postlar ham ishlaydi
    assert gw.parse_payload("ga_x") is None and gw.parse_payload("ref_5") is None and gw.parse_payload("") is None
    assert gw.deep_link("MyBot", 5) == "https://t.me/MyBot?start=ga_5"
    assert reg_ui._gw_id("ga_9") == 9


def test_publish_uses_url_button_that_survives_forward():
    owner, gid = published()
    botinfo.username = "FlowBot"
    sent = {}

    class B:
        async def send_message(self, chat, text, reply_markup=None, **kw):
            sent.update(chat=chat, text=text, kb=reply_markup)
            return NS(chat=NS(id=chat), message_id=11)

    assert asyncio.run(gu.publish(B(), gid)) is None
    btn = sent["kb"].inline_keyboard[0][0]
    assert getattr(btn, "url", None) == f"https://t.me/FlowBot?start=ga_{gid}" and not getattr(btn, "callback_data", None)
    assert "Tashkilotchi" not in sent["text"] and "G'oliblar soni" not in sent["text"] and "javobgar" not in sent["text"]
    assert "Qatnashmoqda" in sent["text"]


def test_archive_lists_and_reroll_and_delivered():
    owner, gid = published(winners_count=2)
    other_owner, other_gid = published()
    assert [g["id"] for g in gw.list_owner_status(owner, gw.ACTIVE_STATUSES)[0]] == [gid]
    users = _finish(owner, gid, 6, 2)
    assert gw.list_owner_status(owner, gw.ACTIVE_STATUSES)[0] == []
    assert [g["id"] for g in gw.list_owner_status(owner, gw.ARCHIVE_STATUSES)[0]] == [gid]
    ws = gw.winners_of(gid)
    assert len(ws) == 2
    # topshirish tasdig'i: faqat egasi, faqat faol g'olib, ikki marta emas
    stranger = mk()
    assert gw.mark_delivered(gid, ws[0]["user_id"], stranger)[0] is False
    assert gw.mark_delivered(gid, ws[0]["user_id"], owner)[0] is True
    assert gw.mark_delivered(gid, ws[0]["user_id"], owner)[0] is False
    assert gw.delivered_ids(gid) == {ws[0]["user_id"]}
    # qayta tanlash: yangi g'olib avvalgilardan farq qiladi, eski 'replaced' bo'ladi
    cands = gw.reroll_candidates(gid)
    assert cands and not ({w["user_id"] for w in ws} & set(cands))
    ok, msg = gw.replace_winner(gid, ws[1]["user_id"], cands[0], owner, "javob bermadi", by_owner=True)
    assert ok, msg
    now = {w["user_id"] for w in gw.winners_of(gid)}
    assert cands[0] in now and ws[1]["user_id"] not in now and len(now) == 2
    assert gw.replace_winner(gid, cands[0], mk(), stranger, "x", by_owner=True)[0] is False   # begona egasi emas


def test_manage_view_for_finished_has_archive_actions():
    owner, gid = published(winners_count=1)
    _finish(owner, gid, 4, 1)
    text, kb = gu.manage_view(gw.get(gid))
    labels = [b.text for r in kb.inline_keyboard for b in r]
    assert "🔁 Qayta tanlash" in labels and "📦 Topshirildi" in labels and "Topshirilgan: 0/1" in text


def test_giveaway_menu_is_simple():
    text, kb = gu.menu_view(mk())
    labels = [b.text for r in kb.inline_keyboard for b in r]
    assert labels[:3] == ["➕ Yangi konkurs", "🟢 Faollar", "🗄 Arxiv"] and "🏠 Asosiy menyu" in labels


def test_refresh_is_debounced_to_one_task():
    async def run():
        class B:
            async def edit_message_text(self, *a, **k): pass
            async def edit_message_caption(self, *a, **k): pass
        owner, gid = published()
        gu.schedule_refresh(B(), gid, min_gap=0)
        gu.schedule_refresh(B(), gid, min_gap=0)
        assert len([t for t in gu._refresh_tasks if getattr(t, "_gid", None) == gid]) == 1
        await asyncio.sleep(0.05)
    asyncio.run(run())


# ---------------- AVTO XABAR ----------------

def test_account_state_transitions_and_masking():
    adb.init()
    u = mk()
    assert adb.mask_phone("998901234567") == "+998*****4567"
    assert adb.account_state(u, False) == ("none", "Ulanmagan")
    adb.account_save(u, 555, "nick", "Ali", "998901234567")
    assert adb.account_state(u, True) == ("connected", "Ulangan")
    adb.account_mark(u, flood_until=adb.now() + 90)
    code, label = adb.account_state(u, True)
    assert code == "flood" and label.startswith("FloodWait ")
    adb.account_mark(u, ok=True)
    assert adb.account_state(u, True)[0] == "connected" and adb.account_get(u)["last_ok_ts"] > 0
    adb.account_mark(u, state="expired")
    assert adb.account_state(u, True) == ("expired", "Sessiya eskirgan")
    assert adb.account_state(u, False) == ("expired", "Sessiya eskirgan")
    adb.account_forget(u)
    assert adb.account_state(u, False) == ("none", "Ulanmagan")


def test_group_and_channel_counted_separately():
    adb.init()
    u = mk()
    j = adb.create_job(u, "J")
    adb.add_chat(j, -1001, "G1", "", "guruh")
    adb.add_chat(j, -1002, "K1", "", "kanal")
    adb.add_chat(j, -1003, "Eski", "")                       # eski yozuv: turi yo'q = guruh
    assert adb.kind_counts(u) == (2, 1)


def test_main_menu_has_four_status_lines_and_at_most_six_buttons():
    import auto_message_ui as ui
    adb.init()
    u = mk()
    text, kb = ui.v_menu(u)
    assert len([ln for ln in text.split("\n") if ln.strip()]) == 5          # sarlavha + 4 qator holat
    content = [b for r in kb.inline_keyboard for b in r if b.callback_data not in ("nx:ap", "nx:home")]
    assert len(content) <= 6, [b.text for b in content]
    assert "am:acc" in [b.callback_data for b in content]
    j = adb.create_job(u, "J")
    adb.update_job(j, status=adb.RUNNING)
    text, kb = ui.v_menu(u)
    assert "am:panic" in [b.callback_data for r in kb.inline_keyboard for b in r]       # favqulodda pauza saqlangan


def test_account_card_actions_follow_state():
    import auto_message_ui as ui
    adb.init()
    u = mk()
    _, kb = ui.v_account(u)
    assert [b.callback_data for r in kb.inline_keyboard for b in r][0] == "ub:connect"      # ulanmagan: to'g'ridan-to'g'ri ulash
    db.set_session(u, "enc")
    adb.account_save(u, 1, "nick", "Ali", "998901234567")
    text, kb = ui.v_account(u)
    cbs = [b.callback_data for r in kb.inline_keyboard for b in r]
    assert {"am:acck", "am:accsw", "am:accoff"} <= set(cbs) and "@nick" in text and "+998*****4567" in text
    db.clear_session(u)


def test_start_blocked_without_account_and_logout_cleans_everything():
    adb.init()
    u = mk()
    j = adb.create_job(u, "J")
    adb.update_job(j, text="salom")
    adb.add_chat(j, -1005, "G", "", "guruh")
    assert "akkaunt ulanmagan" in am.job_problems(adb.get_job(j))
    assert am.start_job(u, j).startswith("Ishga tushirib bo'lmaydi")
    db.set_session(u, "enc")
    adb.account_save(u, 1, "nick", "Ali", "998901234567")
    assert am.start_job(u, j) is None
    asyncio.run(userbot.logout(u))
    assert db.get_session(u) == "" and adb.account_get(u) is None
    assert am.emergency_pause(u, u) == 1 and adb.get_job(j)["status"] == adb.PAUSED


def test_new_draft_hub_guides_three_steps():
    import auto_message_ui as ui
    adb.init()
    u = mk()
    j = adb.create_job(u, "")
    text, kb = ui.v_hub(adb.get_job(j))
    assert "1/3" in text
    adb.update_job(j, text="salom")
    assert "2/3" in ui.v_hub(adb.get_job(j))[0]
    adb.add_chat(j, -1009, "G", "", "guruh")
    text, kb = ui.v_hub(adb.get_job(j))
    cbs = [b.callback_data for r in kb.inline_keyboard for b in r]
    assert "3/3" in text and f"am:go:{j}" in cbs and f"am:wiv:{j}:60" in cbs
