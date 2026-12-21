"""12 ta qabul testi (spetsifikatsiya 20-bo'lim). Haqiqiy screenshotlar: tests/fixtures/."""
import py_compile
from pathlib import Path

import pytest

import ptscalc
import ptsdb
import result_ocr
import result_parser
import result_service as S
from truth import PLACE_TO_SLOT, TEAM_KILLS

FIX = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).resolve().parent.parent
ALL = ["roster1", "roster2", "res1", "res2", "res3"]


@pytest.fixture(scope="module")
def pages():
    out = {}
    for n in ALL:
        out[n] = result_parser.page_to_dict(result_ocr.read_screenshot((FIX / f"{n}.jpg").read_bytes()))
    return out


def new_tournament(name="T"):
    tid = ptsdb.create_tournament(1, name, "HOST")
    for s in PLACE_TO_SLOT.values():
        ptsdb.set_team(tid, s, f"Team{s}")
    return tid


def preview(tid, pages, names=ALL, replace_mid=None):
    ctx = S.load_ctx(tid, replace_mid=replace_mid)
    pv = S.build_preview([pages[n] for n in names], ctx, replace_mid)
    return pv, ctx


def commit(tid, pv, ctx, shas=(), replace_mid=None):
    cd = S.commit_data(pv, ctx)
    return ptsdb.commit_match(tid, ctx["mnum"], cd["entries"], cd["players"], cd["roster"], list(shas), replace_mid)


def test01_roster_and_results_merge(pages):
    tid = new_tournament()
    pv, ctx = preview(tid, pages)
    assert len(pv["teams"]) == 11
    assert sum(len(t["players"]) for t in pv["teams"]) == 40
    got = {t["place"]: (t["slot"], S.team_kills(t)) for t in pv["teams"]}
    for place, slot in PLACE_TO_SLOT.items():
        assert got[place] == (slot, TEAM_KILLS[slot])
    assert S.ready(pv)


def test02_same_screenshot_twice(pages):
    tid = new_tournament()
    a, _ = preview(tid, pages)
    b, _ = preview(tid, pages, ALL + ["res1", "res2", "roster1"])
    assert [S.team_kills(t) for t in a["teams"]] == [S.team_kills(t) for t in b["teams"]]
    assert len(b["teams"]) == 11


def test03_zero_kills_saved(pages):
    tid = new_tournament()
    pv, ctx = preview(tid, pages)
    commit(tid, pv, ctx)
    rows = [r for r in ptsdb.all_results(tid) if r["kills"] == 0]
    assert len(rows) == 2            # 14-slot va 10-slot: 0 kill
    assert any(r[2] == 0 for r in S.player_rows(pv))


def test04_two_digit_kills(pages):
    tid = new_tournament()
    pv, ctx = preview(tid, pages)
    S.set_kills(pv, ctx, 0, 0, 12)
    assert S.team_kills(pv["teams"][0]) >= 12
    assert S.ready(pv)


def test05_unicode_poster():
    import ptsrender
    rows = [{"pos": 1, "id": 1, "slot": 1, "name": "ТИГРЫ Москва", "mp": 1, "cd": 1, "pp": 10, "kp": 5, "bonus": 0, "tt": 15, "last": 1},
            {"pos": 2, "id": 2, "slot": 2, "name": "中文战队", "mp": 1, "cd": 0, "pp": 6, "kp": 3, "bonus": 0, "tt": 9, "last": 2},
            {"pos": 3, "id": 3, "slot": 3, "name": "Équipe Français", "mp": 1, "cd": 0, "pp": 5, "kp": 1, "bonus": 0, "tt": 6, "last": 3}]
    assert ptsrender.render_overall_poster("T", "H", rows, 1, 2)[:4] == b"\x89PNG"
    fr = [{"name": "Игрок", "kills": 9}, {"name": "玩家", "kills": 8}, {"name": "Élan", "kills": 7}]
    b = ptsrender.render_fraggers_poster("T", "H", fr + fr[:2], 1, 2, "2/4")
    assert b[:2] == b"\xff\xd8"                       # qolip ustidagi dizayn (JPEG)
    assert ptsrender.render_fraggers_poster("T", "H", fr, 1, 2, style="navy")[:4] == b"\x89PNG"


def test06_fragger_tiebreak_by_team_position():
    pl = [(5, "A", 4), (9, "B", 4), (5, "C", 6)]
    r = ptscalc.rank_fraggers(pl, {9: 1, 5: 2}, 5)
    assert [x["name"] for x in r] == ["C", "B", "A"]
    # bir xil nik boshqa slotda = boshqa o'yinchi
    r = ptscalc.rank_fraggers([(1, "X", 2), (2, "X", 2)], {}, 5)
    assert len(r) == 2


def test07_multi_match_accumulation(pages):
    tid = new_tournament()
    pv, ctx = preview(tid, pages)
    commit(tid, pv, ctx, ["a"])
    pv2, ctx2 = preview(tid, pages)
    assert ctx2["mnum"] == 2
    commit(tid, pv2, ctx2, ["b"])
    st = {r["slot"]: r for r in ptsdb.standings_of(tid)}
    assert st[9]["mp"] == 2 and st[9]["kp"] == 18
    top = ptsdb.top_fraggers(tid, 5)
    assert top[0]["kills"] % 2 == 0


def test08_edit_propagates(pages):
    tid = new_tournament()
    pv, ctx = preview(tid, pages)
    ti = next(i for i, t in enumerate(pv["teams"]) if t["slot"] == 9)
    before = S.team_kills(pv["teams"][ti])
    S.set_kills(pv, ctx, ti, 0, pv["teams"][ti]["players"][0]["kills"] + 5)
    assert S.team_kills(pv["teams"][ti]) == before + 5
    stand, frag = S.projected(pv, ctx)
    assert frag[0]["kills"] == 8


def test09_cancel_writes_nothing(pages):
    tid = new_tournament()
    pv, ctx = preview(tid, pages)
    ptsdb.save_pending(1, tid, {"stage": "review", "pv": pv})
    assert ptsdb.load_pending(1, tid)["stage"] == "review"      # restartdan keyin tiklanadi
    ptsdb.drop_pending(1, tid)
    assert ptsdb.load_pending(1, tid) is None
    assert not ptsdb.matches(tid)
    assert not ptsdb.all_results(tid)


def test10_replace_confirmed_match(pages):
    tid = new_tournament()
    pv, ctx = preview(tid, pages)
    mid = commit(tid, pv, ctx, ["a"])
    pv2, ctx2 = preview(tid, pages, replace_mid=mid)
    S.set_kills(pv2, ctx2, 0, 0, pv2["teams"][0]["players"][0]["kills"] + 1)
    commit(tid, pv2, ctx2, ["a"], replace_mid=mid)
    assert len(ptsdb.matches(tid)) == 1
    assert ptsdb.shot_match(tid, "a") == 1
    total = ptsdb.conn.execute("SELECT SUM(kills) FROM t_players WHERE tid=?", (tid,)).fetchone()[0]
    assert total == sum(TEAM_KILLS.values()) + 1
    with pytest.raises(ValueError):                 # shu match raqami ikki marta tasdiqlanmaydi
        ptsdb.commit_match(tid, 1, S.entries(pv, ctx), S.player_rows(pv), {}, [])


def test11_unreadable_nick_manual_slot(pages):
    tid = new_tournament()
    pv, ctx = preview(tid, pages, names=["res1", "res2", "res3"])    # roster yo'q
    assert any(t["slot"] is None for t in pv["teams"])
    assert not S.ready(pv)
    for i, t in enumerate(pv["teams"]):
        if t["slot"] is None:
            S.set_slot(pv, ctx, i, [s for s in PLACE_TO_SLOT.values() if s not in {x["slot"] for x in pv["teams"]}][0])
    assert S.ready(pv)


def test12_everything_compiles():
    for f in ROOT.glob("*.py"):
        py_compile.compile(str(f), doraise=True)
