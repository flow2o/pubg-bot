"""AI (Gemini) qatlami: haqiqiy API chaqirilmaydi — javoblar soxta (truth.py asosida)."""
import asyncio
import hashlib
from pathlib import Path
from types import SimpleNamespace as NS

import aiogram_stub

aiogram_stub.install()
import ai_vision  # noqa: E402
import ptsdb  # noqa: E402
import pro  # noqa: E402
import result_service as S  # noqa: E402
from test_pro_flow import Bot, CB, Msg, State, doc, make_tournament  # noqa: E402
from truth import PLACE_TO_SLOT, RESULT, ROSTER_PAGES  # noqa: E402

FIX = Path(__file__).parent / "fixtures"


def fake_json(name):
    if name in RESULT:
        teams = [{"number": n, "crown": n == 1, "partial": n is None,
                  "players": [{"name": a, "kills": b, "unsure": False} for a, b in ps]} for n, ps in RESULT[name]]
        return {"kind": "result", "teams": teams}
    teams = [{"number": s, "crown": False, "partial": False,
              "players": [{"name": a, "kills": None, "unsure": False} for a in ps]} for s, ps in ROSTER_PAGES[name].items()]
    return {"kind": "roster", "teams": teams}


def test_to_page_and_merge():
    import result_parser as P
    pages = []
    for n in ["roster1", "roster2", "res1", "res2", "res3"]:
        pg = ai_vision._to_page(fake_json(n), n, 2000, 900, 1.0)
        pages.append(P.page_to_dict(pg))
    tid = make_tournament()
    ctx = S.load_ctx(tid)
    pv = S.build_preview(pages, ctx)
    got = {t["place"]: t["slot"] for t in pv["teams"]}
    assert all(got[pl] == sl for pl, sl in PLACE_TO_SLOT.items())
    assert S.ready(pv)


def test_other_kind_and_bad_values():
    assert ai_vision._to_page({"kind": "other"}, "x", 1, 1, 0).kind == "unknown"
    pg = ai_vision._to_page({"kind": "result", "teams": [{"number": 3, "players": [
        {"name": "A", "kills": "x"}, {"name": "B", "kills": 99}, {"name": "C", "kills": 2, "unsure": True}]}]}, "x", 1, 1, 0)
    ks = [(r.kills, r.kills_ok) for r in pg.blocks[0].rows]
    assert ks == [(None, False), (None, False), (2, False)]           # noaniq kill hech qachon 0 emas


def test_model_fallback(monkeypatch):
    calls = []

    async def fake_call(session, model, jpeg):
        calls.append(model)
        if model == ai_vision.models()[0]:
            raise ai_vision.AIError(f"{model}: HTTP 429: limit")
        return fake_json("res1")

    monkeypatch.setattr(ai_vision, "_call", fake_call)
    real_sleep = asyncio.sleep

    async def fast_sleep(*_):
        await real_sleep(0)

    monkeypatch.setattr(ai_vision.asyncio, "sleep", fast_sleep)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    out = asyncio.run(ai_vision._ask(b"x"))
    assert out["kind"] == "result" and calls[-1] == ai_vision.models()[1]


def test_ai_needs_admin_permission_even_with_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    ai_vision.set_admin_enabled(False)
    assert not ai_vision.available() and ai_vision.status() == "admin yoqmagan"
    ai_vision.set_admin_enabled(True)
    try:
        assert ai_vision.available()
    finally:
        ai_vision.set_admin_enabled(False)


def test_pro_flow_with_ai_parallel(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    ai_vision.set_admin_enabled(True)
    monkeypatch.setattr(ai_vision, "admin_enabled", lambda: True)
    names = ["roster1", "roster2", "res1", "res2", "res3"]
    blobs = {n: (FIX / f"{n}.jpg").read_bytes() for n in names}
    by_sha = {hashlib.sha256(b).hexdigest(): n for n, b in blobs.items()}
    active, peak = [0], [0]

    async def fake_read(raw):
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        await asyncio.sleep(0.05)
        active[0] -= 1
        sha = hashlib.sha256(raw).hexdigest()
        return ai_vision._to_page(fake_json(by_sha[sha]), sha, 2400, 1080, 0.1)

    monkeypatch.setattr(ai_vision, "read_page", fake_read)

    async def run():
        tid = make_tournament()
        log, st, bot = [], State(), Bot(blobs)
        await pro.pr_cb(CB(log, f"pr:start:{tid}"), st, bot)
        for n in names:
            await pro.got_image(Msg(log, document=doc(n)), bot)
        for _ in range(100):
            if not pro._workers:
                break
            await asyncio.sleep(0.05)
        p = ptsdb.load_pending(1, tid)
        assert pro._counts(p)["ok"] == 5
        await pro.pr_cb(CB(log, f"pr:go:{tid}"), st, bot)
        assert ptsdb.load_pending(1, tid)["stage"] == "review"
        assert peak[0] > 1                                  # rasmlar parallel o'qildi

    asyncio.run(run())
