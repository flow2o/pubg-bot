"""V14 testlari: slot parser, PTS, dublikat, audit, natija oqimi, Telegram handlerlari (aiogram stub), lobby OCR."""
import asyncio
import io
import random
from types import SimpleNamespace as NS

import aiogram_stub

aiogram_stub.install()
import pytest  # noqa: E402

import db  # noqa: E402
import ptscalc  # noqa: E402
import ptsdb  # noqa: E402
import result_service as S  # noqa: E402
import slotparse as sp  # noqa: E402
import v11_ptscalc_ref as v11  # noqa: E402
from test_pro_flow import Bot, CB, Msg, State, doc, make_tournament, wait_idle, FIX  # noqa: E402
from truth import PLACE_TO_SLOT  # noqa: E402

db.init()
ptsdb.init()


# ---------- slot parser ----------

@pytest.mark.parametrize("line,expected", [
    ("3️⃣ Alfa", (3, "Alfa")),
    ("1️⃣0️⃣ Alfa", (10, "Alfa")),
    ("🔟 Alfa", (10, "Alfa")),
    ("Slot 5: Alfa", (5, "Alfa")),
    ("слот 6 - Тигры", (6, "Тигры")),
    ("7) | Alfa", (7, "Alfa")),
    ("8 - 24/7 squad / tg", (8, "24/7 squad")),
    ("9. 𝐀𝐥𝐟𝐚 𝐓𝐞𝐚𝐦 🔥", (9, "Alfa Team")),
    ("10 - ꧁Alfa꧂", (10, "Alfa")),
    ("11 - 亗Alfa亗", (11, "Alfa")),
    ("12 - мега Team | mt", (12, "мега Team")),
    ("13 - 中文战队", (13, "中文战队")),
])
def test_slot_lines(line, expected):
    assert list(sp._iter_slots(line)) == [expected]


def test_reserved_empty_and_non_slot_lines_skipped():
    assert sp.parse_slots("1 - вход\n2 -\n3 - 🔥🔥\n20:00 start\nETAP 1/2\n26.12") == []


def test_duplicates_cross_script():
    d = sp.find_duplicates([(3, "Alpha"), (4, "Аlpha"), (5, "al pha"), (6, "Beta")])
    assert [s for s, _ in d[0]] == [3, 4, 5] and len(d) == 1


def test_manual_name_keeps_separators():
    assert sp.clean_manual_name("AC/DC | pro 🔥 @x") == "AC/DC | pro"
    assert sp.clean_manual_name("🔥🔥") == ""


# ---------- PTS ----------

def _random_case(seed):
    r = random.Random(seed)
    teams = [{"id": i, "slot": i, "name": f"T{i}"} for i in range(1, r.randint(3, 26))]
    results = []
    for num in range(1, r.randint(2, 7)):
        order = r.sample(teams, len(teams))
        results += [{"num": num, "team_id": t["id"], "place": p, "kills": r.randint(0, 12)}
                    for p, t in enumerate(order, 1)]
    adj = [{"team_id": r.choice(teams)["id"], "delta": r.randint(-10, 10)} for _ in range(r.randint(0, 5))]
    rules = r.choice([None, {"place": [15, 12, 10, 8, 6, 4, 2, 1], "kill": 1}, {"place": [5, 3, 1], "kill": 2}])
    return teams, results, adj, rules


def test_v11_scoring_compatibility_1000_cases():
    for seed in range(1000):
        t, res, adj, rules = _random_case(seed)
        assert ptscalc.standings(t, res, adj, rules) == v11.standings(t, res, adj, rules), seed


def test_determinism_under_input_shuffle():
    for seed in range(200):
        t, res, adj, rules = _random_case(seed)
        base = ptscalc.standings(t, res, adj, rules)
        r = random.Random(seed + 1)
        assert ptscalc.standings(r.sample(t, len(t)), r.sample(res, len(res)), r.sample(adj, len(adj)), rules) == base


def test_tie_break_is_configurable():
    teams = [{"id": 1, "slot": 1, "name": "kill"}, {"id": 2, "slot": 2, "name": "win"}]
    res = [{"num": 1, "team_id": 1, "place": 2, "kills": 10}, {"num": 1, "team_id": 2, "place": 1, "kills": 6}]
    assert ptscalc.standings(teams, res, [])[0]["name"] == "win"                       # 16=16, g'alaba
    teams[0]["slot"], teams[1]["slot"] = 1, 2
    assert ptscalc.standings(teams, res, [], {"tie_break": ["slot"]})[0]["name"] == "kill"
    assert ptscalc.tie_break({"tie_break": ["placement"]}) == ("total", "placement")


# ---------- baza ----------

def _tour(n=4, uid=1):
    tid = ptsdb.create_tournament(uid, "V14", "H")
    ids = [ptsdb.set_team(tid, s, f"Team{s}") for s in range(3, 3 + n)]
    return tid, ids


def test_save_match_rejects_bad_input_atomically():
    tid, (a, b, c, d) = _tour()
    other, (x, *_) = _tour()
    for bad in ([(a, 1, 0), (a, 2, 0)], [(a, 1, 0), (b, 1, 0)], [(x, 1, 0)], [(a, 26, 0)], [(a, 1, -1)], []):
        with pytest.raises(ValueError):
            ptsdb.save_match(tid, 1, bad)
    assert not ptsdb.matches(tid)
    mid = ptsdb.save_match(tid, 1, [(a, 1, 3), (b, 2, 1)])
    with pytest.raises(ValueError):                      # ikki marta bosish: dublikat match yo'q
        ptsdb.save_match(tid, 1, [(a, 1, 3), (b, 2, 1)])
    with pytest.raises(ValueError):                      # begona turnir matchini almashtirib bo'lmaydi
        ptsdb.save_match(other, 1, [(x, 1, 0)], replace_mid=mid)
    assert len(ptsdb.matches(tid)) == 1


def test_match_log_audit_export_and_delete():
    tid, (a, b, c, d) = _tour()
    mid = ptsdb.save_match(tid, 1, [(a, 1, 3), (b, 2, 1)], actor_id=1)
    assert ptsdb.match_log(tid)[0]["action"] == "manual"
    assert ptsdb.audit_tournament(tid) == []
    fp = ptsdb.fingerprint(tid)
    assert fp == ptsdb.fingerprint(tid)
    ex = ptsdb.export_standings(tid)
    assert ex["schema"] == 1 and ex["standings"][0]["tt"] == 13 and ex["fingerprint"] == fp
    ptsdb.set_players(tid, 1, [(3, "p", 2)])
    assert any("yig'indisi" in x for x in ptsdb.audit_tournament(tid))
    ptsdb.delete_match(mid)
    assert ptsdb.match_log(tid)[0]["action"] == "delete"
    ptsdb.delete_tournament(tid)
    assert not ptsdb.match_log(tid)


def test_delete_team_removes_its_fraggers():
    tid, (a, *_) = _tour()
    ptsdb.set_players(tid, 1, [(3, "gone", 5), (4, "stay", 1)])
    ptsdb.delete_team(a)
    assert [r["name"] for r in ptsdb.top_fraggers(tid)] == ["stay"]


def test_import_teams_checks_owner_and_is_all_or_nothing():
    tid = ptsdb.create_tournament(5, "imp", "H")
    with pytest.raises(PermissionError):
        ptsdb.import_teams(tid, 6, [(3, "A")])
    with pytest.raises(ValueError):
        ptsdb.import_teams(tid, 5, [(3, "A"), (3, "B")])
    assert not ptsdb.teams(tid) and ptsdb.import_teams(tid, 5, [(3, "A"), (4, "B")]) == 2


def test_commit_rejects_shot_reused_in_other_match():
    tid, (a, b, *_) = _tour()
    ptsdb.commit_match(tid, 1, [(a, 1, 1)], [], {}, ["s1"], sources=[{"sha": "s1", "file_id": "F", "kind": "photo"}])
    assert ptsdb.shot_sources(tid, 1)[0]["file_id"] == "F"
    with pytest.raises(ValueError):
        ptsdb.commit_match(tid, 2, [(b, 1, 1)], [], {}, ["s1"])
    assert len(ptsdb.matches(tid)) == 1


# ---------- preview xavflari ----------

def _pv(teams):
    return {"teams": teams, "warnings": [], "mnum": 2, "no_roster": False}


def _team(place, slot, kills, ok=True, n=1):
    return {"place": place, "place_ok": True, "slot": slot, "slot_cands": [], "crown": False,
            "players": [{"name": f"p{slot}{i}", "kills": kills, "ok": ok, "conf": 99} for i in range(n)]}


def test_risks_duplicate_result_guess_and_overfull():
    tid, (a, b, c, d) = _tour()
    ptsdb.save_match(tid, 1, [(a, 1, 4), (b, 2, 2)])
    ctx = S.load_ctx(tid)
    pv = S.refresh(_pv([_team(1, 3, 4), _team(2, 4, 2)]), ctx)
    assert any("Match 1" in r for r in S.risks(pv)) and S.ready(pv)
    sig = S.risk_signature(pv)
    S.set_kills(pv, ctx, 0, 0, 5)
    assert S.risk_signature(pv) != sig and not any("Match 1" in r for r in S.risks(pv))
    pv = S.refresh(_pv([_team(1, 3, 1, n=5)]), ctx)
    assert not S.ready(pv)
    pv = _pv([_team(1, 3, 1), _team(2, 4, 1), _team(3, 5, 1), _team(4, None, 1)])
    S.eliminate(pv, ctx)
    S.refresh(pv, ctx)
    assert any("taxmin" in r for r in S.risks(pv))


# ---------- Telegram handler oqimlari (stub) ----------

BLOBS = {n: (FIX / f"{n}.jpg").read_bytes() for n in ["roster1", "roster2", "res1", "res2", "res3"]}


def test_pipeline_ack_rename_reocr_and_history():
    import pro

    async def run():
        tid = make_tournament()
        log, st, bot = [], State(), Bot(BLOBS)
        await pro.pr_cb(CB(log, f"pr:start:{tid}"), st, bot)
        for n in BLOBS:
            await pro.got_image(Msg(log, document=doc(n)), bot)
        await wait_idle()
        await pro.pr_cb(CB(log, f"pr:go:{tid}"), st, bot)
        # qayta o'qish: rasmlar original file_id dan yana o'qiladi
        await pro.pr_cb(CB(log, f"pr:reocr:{tid}"), st, bot)
        assert ptsdb.load_pending(1, tid)["stage"] == "collect"
        await wait_idle()
        await pro.pr_cb(CB(log, f"pr:go:{tid}"), st, bot)
        # jamoa nomini preview ichida tuzatish
        await pro.pr_cb(CB(log, f"pr:tn:{tid}:0"), st, bot)
        await pro.got_text(Msg(log, text="Yangi/Nom"), st)
        slot = ptsdb.load_pending(1, tid)["pv"]["teams"][0]["slot"]
        assert ptsdb.team_by_slot(tid, slot)["name"] == "Yangi/Nom"
        # shubhali joy: birinchi bosishda saqlanmaydi
        p = ptsdb.load_pending(1, tid)
        p["pv"]["teams"][1]["place_ok"] = False
        ptsdb.save_pending(1, tid, p)
        await pro.pr_cb(CB(log, f"pr:ok:{tid}"), st, bot)
        assert not ptsdb.matches(tid) and any("Shubhali joylar" in t for _, t in log if isinstance(t, str))
        await pro.pr_cb(CB(log, f"pr:okf:{tid}"), st, bot)
        assert len(ptsdb.matches(tid)) == 1
        assert len(ptsdb.shot_sources(tid, 1)) == 5
        assert any("name" in r["field_path"] for r in ptsdb.correction_history(tid))
        # ikkinchi marta tasdiqlash hech narsa qo'shmaydi
        await pro.pr_cb(CB(log, f"pr:okf:{tid}"), st, bot)
        assert len(ptsdb.matches(tid)) == 1

    asyncio.run(run())


def test_manual_edit_of_match_is_audited_and_views_render():
    import pts

    async def run():
        db.upsert_user(1, "h", "H")
        tid, (a, b, *_) = _tour()
        mid = ptsdb.save_match(tid, 1, [(a, 1, 3), (b, 2, 1)])
        log, st = [], State()
        for data in (f"pt:mrow:{mid}", "pt:my:0:9", "pt:mdone", f"pt:audit:{tid}", f"pt:mshots:{mid}"):
            await pts.pt_cb(CB(log, data), st)
        assert any("team_id" in r["field_path"] for r in ptsdb.correction_history(tid))
        assert any("Audit" in t for _, t in log if isinstance(t, str))

    asyncio.run(run())


def test_post_history_reuse_and_time(monkeypatch):
    import fix
    sent, edits = [], []
    monkeypatch.setattr(fix.userbot, "schedule_send", lambda *a, **k: sent.append(a))

    async def edit_sent(*a, **k):
        return 0, 0, []
    monkeypatch.setattr(fix.userbot, "edit_sent", edit_sent)
    monkeypatch.setattr(fix, "post_kb", lambda *a, **k: None)
    monkeypatch.setattr(fix, "ibtn", lambda text, style=None, **k: NS(text=text, **k))
    monkeypatch.setattr(fix, "LinkPreviewOptions", lambda **k: None)

    class B:
        async def edit_message_text(self, *a, **k):
            edits.append(a)

    async def run():
        uid = 42
        db.upsert_user(uid, "h", "H")
        pid = db.add_post(uid, "Erangel", "1111111", card=1, html="x", start="10:00", chat_id=uid, msg_id=7)
        log, st = [], State()
        await fix.fix_callback(CB(log, f"fx:hist:0", uid), st, B())
        await fix.fix_callback(CB(log, f"fx:reuse:{pid}", uid), st, B())
        await fix.fix_reuse(Msg(log, uid, text="2222222"), st, B())
        assert db.recent_posts(uid, 1)[0]["lobby_id"] == "2222222" and sent
        await fix.fix_callback(CB(log, f"fx:time:{pid}", uid), st, B())
        await fix.fix_got_time(Msg(log, uid, text="21:05"), st, B())
        assert db.get_post(pid)["start"] == "21:05" and edits
        # begona post
        await fix.fix_callback(CB(log, f"fx:reuse:{pid}", 43), st, B())

    asyncio.run(run())


# ---------- lobby ID OCR ----------

@pytest.mark.parametrize("lobby", ["7351942", "1048576", "9900123"])
def test_lobby_id_screenshot(lobby):
    import ocr
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(str(FIX.parent.parent / "fonts" / "DejaVuSans-Bold.ttf"), 40)
    img = Image.new("RGB", (1280, 590), (25, 30, 45))
    ImageDraw.Draw(img).text((420, 80), f"Room ID: {lobby}", font=font, fill=(240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=75)
    res = ocr.read_id(buf.getvalue())
    assert res.best == lobby and 0 < res.confidence <= 1 and len(res.sha) == 64
    assert ocr.OcrResult(ok=True).uncertain


def test_dark_screenshot_uses_contrast_fallback():
    import cv2
    import numpy as np
    import result_ocr
    import result_parser
    img = cv2.imdecode(np.frombuffer(BLOBS["res1"], np.uint8), 1)
    dark = cv2.imencode(".jpg", (img * 0.5).astype(np.uint8))[1].tobytes()
    page = result_parser.page_to_dict(result_ocr.read_screenshot(dark))
    assert page["kind"] == "result" and len(page["blocks"]) == 5
    assert any("xira" in w for w in page["warnings"])


def test_legacy_v17_database_still_opens(tmp_path):
    import shutil
    import sqlite3
    import migrations
    path = tmp_path / "bot.db"
    shutil.copy(FIX / "legacy_v17.db", path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    migrations.run(conn, tmp_path / "bk")
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_add_more_screenshots_after_preview():
    """V11 xatosi: preview'dan «➕ Yana rasm qo'shish» bosilsa HISOBLASH KeyError bilan yiqilardi."""
    import pro

    async def run():
        tid = make_tournament()
        log, st, bot = [], State(), Bot(BLOBS)
        await pro.pr_cb(CB(log, f"pr:start:{tid}"), st, bot)
        for n in ["roster1", "res1"]:
            await pro.got_image(Msg(log, document=doc(n)), bot)
        await wait_idle()
        await pro.pr_cb(CB(log, f"pr:go:{tid}"), st, bot)
        await pro.pr_cb(CB(log, f"pr:more:{tid}"), st, bot)
        for n in ["roster2", "res2", "res3"]:
            await pro.got_image(Msg(log, document=doc(n)), bot)
        await wait_idle()
        await pro.pr_cb(CB(log, f"pr:go:{tid}"), st, bot)
        p = ptsdb.load_pending(1, tid)
        assert p["stage"] == "review" and len(p["pv"]["teams"]) == 11 and len(p["sources"]) == 5

    asyncio.run(run())
