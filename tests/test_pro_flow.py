"""Telegram qatlami (pro.py) oqimi: rasm -> fon OCR -> HISOBLASH -> tahrir -> TASDIQLASH.
Haqiqiy aiogram bo'lmasa tests/aiogram_stub.py ishlatiladi (faqat sandbox uchun)."""
import asyncio
import io
import os
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

import aiogram_stub

aiogram_stub.install()
import cv2  # noqa: E402

import db  # noqa: E402
import ptsdb  # noqa: E402
import pro  # noqa: E402
from truth import PLACE_TO_SLOT  # noqa: E402

FIX = Path(__file__).parent / "fixtures"


class Msg:
    def __init__(self, log, uid=1, photo=None, document=None, text=None):
        self.log, self.from_user = log, NS(id=uid)
        self.photo, self.document, self.text = photo, document, text
        self.chat, self.message_id = NS(id=uid), len(log) + 1000

    async def answer(self, text="", reply_markup=None, **k):
        self.log.append(("answer", text))
        return Msg(self.log)

    async def edit_text(self, text, reply_markup=None, **k):
        self.log.append(("edit", text))

    async def answer_media_group(self, media):
        self.log.append(("album", len(media)))

    async def answer_photo(self, *a, **k):
        self.log.append(("photo", 1))


class CB:
    def __init__(self, log, data, uid=1):
        self.log, self.data, self.from_user = log, data, NS(id=uid)
        self.message = Msg(log, uid)
        self.alerts = []

    async def answer(self, text="", show_alert=False, **k):
        self.alerts.append(text)


class State:
    def __init__(self):
        self.d, self.s = {}, None

    async def clear(self):
        self.d, self.s = {}, None

    async def set_state(self, s):
        self.s = s

    async def update_data(self, **k):
        self.d.update(k)

    async def get_data(self):
        return dict(self.d)


class Bot:
    def __init__(self, blobs):
        self.blobs, self.edits = blobs, []

    async def download(self, fid):
        return io.BytesIO(self.blobs[fid])

    async def edit_message_text(self, text, chat_id=None, message_id=None, reply_markup=None):
        self.edits.append(text)


def doc(uq):
    return NS(file_id=uq, file_unique_id=uq, mime_type="image/jpeg")


async def wait_idle():
    for _ in range(600):
        if not pro._workers:
            return
        await asyncio.sleep(0.1)
    raise AssertionError("worker tugamadi")


def make_tournament():
    tid = ptsdb.create_tournament(1, "FLOW", "HOST")
    for s in PLACE_TO_SLOT.values():
        ptsdb.set_team(tid, s, f"Team{s}")
    ptsdb.set_total(tid, 4)
    return tid


def test_full_flow():
    async def run():
        tid = make_tournament()
        log, st = [], State()
        blobs = {n: (FIX / f"{n}.jpg").read_bytes() for n in ["roster1", "roster2", "res1", "res2", "res3"]}
        blobs["dup"] = blobs["res1"]                      # bir xil rasm boshqa fayl nomi bilan
        noise = np.random.RandomState(0).randint(0, 255, (400, 700, 3), np.uint8)
        blobs["junk"] = cv2.imencode(".jpg", noise)[1].tobytes()
        bot = Bot(blobs)
        await pro.pr_cb(CB(log, f"pr:start:{tid}"), st, bot)
        assert any("SCREENSHOT" in t for k, t in log)
        for n in ["roster1", "roster2", "res1", "dup", "res2", "res3", "junk"]:
            await pro.got_image(Msg(log, document=doc(n)), bot)
        await wait_idle()
        p = ptsdb.load_pending(1, tid)
        c = pro._counts(p)
        assert (c["ok"], c["dup"], c["err"], c["wait"]) == (5, 1, 1, 0)
        assert "5/7" in bot.edits[-1] and "qabul qilinmadi" in bot.edits[-1]
        # xato rasm qayta yuborilsa qayta urinadi, ikki marta qo'shilmaydi
        await pro.got_image(Msg(log, document=doc("res3")), bot)
        assert len(ptsdb.load_pending(1, tid)["files"]) == 7
        # HISOBLASH
        cb = CB(log, f"pr:go:{tid}")
        await pro.pr_cb(cb, st, bot)
        p = ptsdb.load_pending(1, tid)
        assert p["stage"] == "review" and len(p["pv"]["teams"]) == 11
        assert any("MATCH 1/4" in t for k, t in log)
        # Week/Day: erkin format + menyu tugmasi yutilmaydi
        await pro.pr_cb(CB(log, f"pr:wd:{tid}"), st, bot)
        await pro.got_text(Msg(log, text="Week 1, Day 3"), st)
        assert db.get_text(f"pts_wd_{tid}", "") == "1|3"
        await pro.pr_cb(CB(log, f"pr:wd:{tid}"), st, bot)
        with pytest.raises(aiogram_stub.sys.modules["aiogram.dispatcher.event.bases"].SkipHandler):
            await pro.got_text(Msg(log, text="📥 REZNI YUKLAB OLISH"), st)
        assert st.s is None
        # qo'lda tahrir: kill
        await pro.pr_cb(CB(log, f"pr:pks:{tid}:0:0:5"), st, bot)
        assert ptsdb.load_pending(1, tid)["pv"]["teams"][0]["players"][0]["kills"] == 5
        # TASDIQLASH
        cb = CB(log, f"pr:ok:{tid}")
        await pro.pr_cb(cb, st, bot)
        assert ptsdb.load_pending(1, tid) is None
        assert len(ptsdb.matches(tid)) == 1
        assert ("album", 2) in log                       # ikkala poster birga
    asyncio.run(run())


def test_photo_without_collect_is_skipped():
    async def run():
        with pytest.raises(aiogram_stub.sys.modules["aiogram.dispatcher.event.bases"].SkipHandler):
            await pro.got_image(Msg([], uid=999, photo=[NS(file_id="x", file_unique_id="x", width=900)]), Bot({}))
    asyncio.run(run())
