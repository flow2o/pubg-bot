"""📸 Screenshot orqali rez va fraggers (Telegram qatlami).

Faqat Telegram bilan ishlaydi. Hamma og'ir ish boshqa modullarda:
  result_ocr.py     - rasmdan lokal OCR (Tesseract + OpenCV). AI/Vision API ISHLATILMAYDI.
  result_parser.py  - sahifalarni bitta matchga birlashtirish
  result_matcher.py - nik bo'yicha jamoa/slotni moslash
  result_service.py - preview, tekshiruv, tahrirlash, hisobot matni
  ptsdb.py          - pending (restartdan keyin tiklanadi) va atomik commit_match

Oqim: tugma -> rasmlar yuboriladi (har biri DARHOL fonda o'qiladi, hammasi uchun BITTA yangilanuvchi holat
xabari: «5/6 o'qildi») -> 📊 HISOBLASH (tezkor, qayta OCR yo'q) -> preview -> (tahrir) ->
✅ TASDIQLASH -> faqat shundan keyin bazaga yoziladi va 2 ta poster birga chiqadi.
"""
import asyncio
import hashlib
import logging
import os
import re
import time
import unicodedata
from collections import defaultdict, deque

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, InputMediaPhoto, Message

import db
import ptsdb
import ptsrender
import activity
import ai_vision
import result_ocr
import result_parser
import result_service as S
from common import HostOnly
from ptscalc import unique_name
from slotparse import clean_manual_name
from pts import B, K, PRO_NOTE, e, own, pro_allowed, pro_beta, show

router = Router()
router.message.filter(HostOnly())
router.callback_query.filter(HostOnly())

MAX_IMAGES = 30
RATE_PER_HOUR = 150           # soatiga rasm soni
LOW_RES_WIDTH = 1800          # shundan kichik rasmda matn xira: OCR ishonchsiz
TEXT_TTL = 180                # matn kutish holati shuncha soniyadan keyin o'zi tugaydi
_stamps: dict[int, deque] = defaultdict(deque)
_busy: set[int] = set()
_workers: set[tuple] = set()
_locks: dict[tuple, asyncio.Lock] = defaultdict(asyncio.Lock)
_last_edit: dict[tuple, float] = {}
_ocr_sem = asyncio.Semaphore(max(1, min(3, os.cpu_count() or 1)))   # ko'p yadroli hostda rasmlar parallel
_timing: list[float] = []     # sahifa boshiga OCR vaqti (o'rtacha / maksimal log qilinadi)


class PRO(StatesGroup):
    text = State()


INTRO = (
    "📸 <b>SCREENSHOT NATIJALARINI HISOBLASH</b>\n\n"
    "Turnir: <b>{title}</b>\nMatch: <b>{mlab}</b>{rep}\n\n"
    "O'yin rasmlarini yuboring: jamoalar ro'yxati (ROSTER) ham, natija (RESULT) sahifalari ham — "
    "hammasi bir match. Tartibi muhim emas.\n"
    "Har rasm yuborilishi bilan o'qib boriladi, holat <b>bitta xabarda</b> yangilanadi (masalan 5/6).\n\n"
    "⚠️ Rasmni <b>«Fayl» (Document) sifatida</b> yuborsangiz aniqroq: oddiy rasm Telegram'da siqiladi.\n\n"
    "Hammasi tayyor bo'lgach «📊 HISOBLASH» ni bosing."
)


def rate_ok(uid: int) -> bool:
    now = time.time()
    q = _stamps[uid]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= RATE_PER_HOUR:
        return False
    q.append(now)
    return True


# ---------------------------------------------------------------------------------------------
# pending (hamma ish ma'lumoti bazada: restartdan keyin ham tiklanadi)
# ---------------------------------------------------------------------------------------------

def _pend(uid: int, tid: int) -> dict | None:
    return ptsdb.load_pending(uid, tid)


def _save(uid: int, tid: int, p: dict) -> None:
    ptsdb.save_pending(uid, tid, p)


def _ctx(tid: int, p: dict) -> dict:
    return S.load_ctx(tid, replace_mid=p.get("replace_mid"))


def _total(tid: int) -> int | None:
    t = ptsdb.get_tournament(tid)
    try:
        return int(t["total"]) if t and t["total"] else None
    except (KeyError, TypeError, ValueError):
        return None


def _mlab(tid: int, n: int) -> str:
    tot = _total(tid)
    return f"{n}/{tot}" if tot and n <= tot else f"{n:02d}"


def _wd(tid: int):
    raw = db.get_text(f"pts_wd_{tid}", "")
    w, _, d = raw.partition("|")
    return (int(w) if w.isdigit() else 0), (int(d) if d.isdigit() else 0)      # standart: Week 00 · Day 00


def _looks_menu(txt: str) -> bool:
    """Asosiy menyu tugmalari emoji bilan boshlanadi; buyruqlar «/» bilan."""
    if not txt:
        return False
    return txt.startswith("/") or unicodedata.category(txt[0]) in ("So", "Sk")


# ---------------------------------------------------------------------------------------------
# klaviaturalar
# ---------------------------------------------------------------------------------------------

def collect_kb(tid: int, ok: int, total: int = 0, waiting: int = 0):
    rows = []
    if total:
        lab = f"📊 HISOBLASH ({ok}/{total})" if not waiting else f"⏳ O'qilyapti… ({ok}/{total})"
        rows.append([B(lab, f"pr:go:{tid}", "success")])
        rows.append([B("🗑 RASMLARNI TOZALASH", f"pr:clear:{tid}", "primary")])
    rows.append([B("❌ BEKOR QILISH", f"pr:x:{tid}", "danger")])
    return K(*rows)


def review_kb(pv: dict, tid: int):
    rows = []
    if S.ready(pv):
        rows.append([B("✅ TASDIQLASH VA NATIJANI CHIQARISH", f"pr:ok:{tid}", "success")])
    else:
        rows.append([B("⛔ Xatolarni tuzating (✏️ Tahrirlash)", f"pr:ed:{tid}", "danger")])
    rows.append([B("✏️ TAHRIRLASH", f"pr:ed:{tid}", "primary"), B("🔄 QAYTA HISOBLASH", f"pr:re:{tid}", "primary")])
    rows.append([B("🔁 Rasmlarni qayta o'qish", f"pr:reocr:{tid}")])
    rows.append([B("👥 O'yinchilar", f"pr:sec:{tid}:players"), B("🏆 Overall", f"pr:sec:{tid}:overall")])
    rows.append([B("➕ Yana rasm qo'shish", f"pr:more:{tid}")])
    rows.append([B("❌ BEKOR QILISH", f"pr:x:{tid}", "danger")])
    return K(*rows)


def _team_label(t: dict) -> str:
    k = S.team_kills(t)
    return f"{'#' + str(t['place']) if t['place'] else '#?'} · slot {t['slot'] if t['slot'] else '??'} · {'?' if k is None else k}k"


def edit_kb(pv: dict, tid: int):
    rows, row = [], []
    for i, t in enumerate(pv["teams"]):
        row.append(B(("❓ " if t["slot"] is None else "") + _team_label(t), f"pr:t:{tid}:{i}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([B("➕ Jamoa (qo'lda)", f"pr:mt:{tid}"), B("📅 Week / Day", f"pr:wd:{tid}")])
    rows.append([B("⬅️ Previewga qaytish", f"pr:rv:{tid}")])
    return K(*rows)


def _grid(prefix: str, values, per=6):
    rows, row = [], []
    for v in values:
        row.append(B(str(v), f"{prefix}:{v}"))
        if len(row) == per:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------------------------
# preview ko'rsatish
# ---------------------------------------------------------------------------------------------

def _track_edit(p: dict, path: str, old, new) -> None:
    edits = p.setdefault("field_edits", [])
    edits.append({"path": str(path)[:120], "old": old, "new": new})


async def send_report(target: Message, tid: int, p: dict, section: str = "main") -> None:
    ctx = _ctx(tid, p)
    pv = p["pv"]
    S.refresh(pv, ctx)
    msgs = S.format_report(pv, ctx, section, total=_total(tid))
    if section == "main" and msgs:
        import pts_quality
        score = pts_quality.confidence(pv, p.get("pages", []))
        msgs[0] = f"🧭 <b>OCR sifat bahosi: {score:.1f}/100</b> (avtomatik baho, yakuniy tekshiruv host zimmasida)\n\n" + msgs[0]
    for i, m in enumerate(msgs):
        last = i == len(msgs) - 1
        await target.answer(m, reply_markup=review_kb(pv, tid) if last else None)


# ---------------------------------------------------------------------------------------------
# rasm yig'ish: har rasm darhol fonda o'qiladi, bitta holat xabari yangilanadi
# ---------------------------------------------------------------------------------------------

def _counts(p: dict) -> dict:
    fs = p.get("files", [])
    return {"all": len(fs), "ok": sum(f["st"] == "ok" for f in fs), "wait": sum(f["st"] == "wait" for f in fs),
            "err": sum(f["st"] == "err" for f in fs), "dup": sum(f["st"] in ("dup", "used") for f in fs)}


def _status_text(p: dict, tid: int) -> str:
    c = _counts(p)
    mnum = ptsdb.get_match(p["replace_mid"])["num"] if p.get("replace_mid") else ptsdb.next_match_num(tid)
    t = f"📸 <b>Match {_mlab(tid, mnum)}</b> — rasmlar\n\n"
    t += f"✅ O'qildi: <b>{c['ok']}/{c['all']}</b>"
    if c["wait"]:
        t += f" · ⏳ navbatda/o'qilmoqda: {c['wait']}"
    if c["dup"]:
        t += f" · ♻️ takror: {c['dup']}"
    if c["err"]:
        t += f" · ❌ qabul qilinmadi: {c['err']}"
    t += "\n"
    for n, f in enumerate(p.get("files", []), 1):
        if f["st"] in ("err", "dup", "used"):
            t += f"{'❌' if f['st'] == 'err' else '♻️'} {n}-rasm: {e(f.get('note', ''))}\n"
    if not c["wait"] and c["ok"]:
        try:
            ctx = _ctx(tid, p)
            pv = S.build_preview([f["page"] for f in p["files"] if f["st"] == "ok"], ctx, p.get("replace_mid"))
            teams = pv["teams"]
            if teams:
                un = [x for x in teams if x["slot"] is None]
                t += (f"\n👥 Natijada jamoa: <b>{len(teams)}</b> · lobby rasmidan slot o'qildi: "
                      f"<b>{len(pv.get('roster_new', {}))}</b> · slot aniq: <b>{len(teams) - len(un)}</b>")
                if un:
                    t += "\n⚠️ Slotsiz: " + ", ".join(f"Top {x['place'] or '?'}" for x in un[:12])
                    miss = S.free_slots(pv, ctx)
                    if miss:
                        t += "\n📭 Lobby rasmida ko'rinmagan slotlar: " + ", ".join(str(x["slot"]) for x in miss[:30])
                    t += "\n<i>Shu jamoalar turgan lobby (jamoalar ro'yxati) rasmini ham yuboring — slot shu match rasmidan aniqlanadi.</i>"
            else:
                t += "\n<i>Natija (placement) sahifasi hali topilmadi.</i>"
        except Exception:
            logging.exception("PRO holat xulosasi")
    t += "\n\nYetishmayotgan rasmni yana yuboring yoki «📊 HISOBLASH» ni bosing."
    return t


async def _refresh_status(bot: Bot, uid: int, tid: int, force: bool = False) -> None:
    p = _pend(uid, tid)
    if not p or p.get("stage") != "collect" or not p.get("status"):
        return
    key = (uid, tid)
    now = time.time()
    if not force and now - _last_edit.get(key, 0) < 1.5:
        return
    _last_edit[key] = now
    c = _counts(p)
    try:
        await bot.edit_message_text(_status_text(p, tid), chat_id=p["status"]["chat"], message_id=p["status"]["mid"],
                                    reply_markup=collect_kb(tid, c["ok"], c["all"], c["wait"]))
    except TelegramBadRequest as err:
        if "not modified" not in str(err).lower():
            logging.warning("PRO status: %s", err)
    except Exception:
        logging.exception("PRO status xatosi")


async def _process_one(bot: Bot, tid: int, mnum: int, replace: bool, f: dict, seen: set):
    """Bitta rasmni yuklab, o'qiydi. Qaytaradi (st, note, page)."""
    try:
        buf = await bot.download(f["fid"])
        raw = buf.read()
    except Exception:
        logging.exception("PRO: rasm yuklab bo'lmadi")
        return "err", "yuklab olinmadi (qayta yuboring)", None
    sha = hashlib.sha256(raw).hexdigest()
    if sha in seen:
        return "dup", "boshqa rasm bilan bir xil — bir marta hisoblanadi", None
    seen.add(sha)                       # parallel ishlaganda bir xil rasmlar ikki marta o'qilmasin
    used = ptsdb.shot_match(tid, sha)
    if used and used != mnum:
        return "used", f"Match {used:02d} da allaqachon ishlatilgan (ikki marta hisoblanmaydi)", None
    t0 = time.time()
    page, ai_note = None, ""
    used_ai = False
    if ai_vision.available():
        try:
            page = await ai_vision.read_page(raw)
            used_ai = True
        except result_ocr.OcrError as err:
            return "err", str(err), None
        except Exception as err:
            logging.warning("AI ishlamadi, lokal OCR'ga o'tildi: %s", err)
            ai_note = "AI ishlamadi, lokal OCR ishlatildi (nik aniqligi pastroq)"
    if page is None:
        try:
            async with _ocr_sem:
                page = await asyncio.to_thread(result_ocr.read_screenshot, raw)
        except result_ocr.OcrError as err:
            return "err", str(err), None
        except Exception:
            logging.exception("PRO OCR xatosi")
            return "err", "o'qib bo'lmadi (aniqroq, «Fayl» sifatida yuboring)", None
    _timing.append(page.seconds)
    logging.info("PRO OCR: %.2fs (o'rtacha %.2fs, maksimal %.2fs, jami %.2fs)", page.seconds,
                 sum(_timing) / len(_timing), max(_timing), time.time() - t0)
    if page.kind == "unknown" or not page.blocks:
        return "err", "bu rasmda jamoa ro'yxati yoki natija topilmadi", None
    d = result_parser.page_to_dict(page)
    d["source"] = "ai" if used_ai else "local"
    note = ai_note
    if page.width and page.width < LOW_RES_WIDTH and not ai_note and not ai_vision.available():
        note = f"past o'lcham ({page.width} px): «Fayl» sifatida yuborgan ma'qul"
    return "ok", note, d


async def _worker(bot: Bot, uid: int, tid: int) -> None:
    key = (uid, tid)
    try:
        while True:
            p = _pend(uid, tid)
            if not p or p.get("stage") != "collect":
                return
            batch = [x for x in p["files"] if x["st"] == "wait"][: (6 if ai_vision.available() else 1)]
            if not batch:
                break
            seen = {x["page"]["sha"] for x in p["files"] if x["st"] == "ok" and x.get("page")}
            mnum = ptsdb.get_match(p["replace_mid"])["num"] if p.get("replace_mid") else ptsdb.next_match_num(tid)

            async def one(f):
                if not rate_ok(uid):
                    return ("err", "soatlik limit tugadi, birozdan keyin qayta yuboring", None)
                return await _process_one(bot, tid, mnum, bool(p.get("replace_mid")), f, seen)

            results = await asyncio.gather(*[one(f) for f in batch], return_exceptions=True)
            p = _pend(uid, tid)                       # qayta yuklaymiz: kutish paytida o'zgargan bo'lishi mumkin
            if not p or p.get("stage") != "collect":
                return
            for f, res in zip(batch, results):
                if isinstance(res, Exception):
                    logging.error("PRO rasm xatosi", exc_info=res)
                    res = ("err", "o'qib bo'lmadi", None)
                for x in p["files"]:
                    if x["uq"] == f["uq"] and x["st"] == "wait":
                        x["st"], x["note"], x["page"] = res
            _save(uid, tid, p)
            await _refresh_status(bot, uid, tid)
    finally:
        _workers.discard(key)
    await _refresh_status(bot, uid, tid, force=True)


def _kick(bot: Bot, uid: int, tid: int) -> None:
    key = (uid, tid)
    if key not in _workers:
        _workers.add(key)
        asyncio.create_task(_worker(bot, uid, tid))


@router.message(F.photo | (F.document & F.document.mime_type.startswith("image/")))
async def got_image(message: Message, bot: Bot):
    uid = message.from_user.id
    found = ptsdb.find_collect(uid)
    if not found:
        raise SkipHandler            # PRO rasm yig'ish bosqichida emas: boshqa funksiyalar (lobby ID OCR) oladi
    tid, _ = found
    if not own(uid, tid):
        raise SkipHandler
    if message.photo:
        ph = message.photo[-1]
        fid, uq, width, compressed = ph.file_id, ph.file_unique_id, ph.width, True
    else:
        if (getattr(message.document, "file_size", 0) or 0) > 20 * 1024 * 1024:   # Bot API chegarasi; xotirani himoyalaydi
            await message.answer("Fayl juda katta (20 MB dan oshmasin).")
            return
        fid, uq, width, compressed = message.document.file_id, message.document.file_unique_id, None, False
    async with _locks[(uid, tid)]:
        p = _pend(uid, tid)
        if not p or p.get("stage") != "collect":
            raise SkipHandler
        files = p["files"]
        ex = next((x for x in files if x["uq"] == uq), None)
        if ex and ex["st"] != "err":
            return                                              # bir xil rasm qayta qo'shilmaydi (jim)
        if ex:
            files.remove(ex)                                    # xato bo'lgan rasm qayta yuborilsa — qayta urinamiz
        if len(files) >= MAX_IMAGES:
            await message.answer(f"Eng ko'pi bilan {MAX_IMAGES} ta rasm. «📊 HISOBLASH» ni bosing.")
            return
        files.append({"fid": fid, "uq": uq, "st": "wait", "note": "", "page": None,
                      "kind": "photo" if compressed else "document"})
        if compressed and width and width < LOW_RES_WIDTH and not p.get("warned_c"):
            p["warned_c"] = True
            await message.answer("⚠️ Rasm Telegram tomonidan siqilgan (" + str(width) + " px) — shunda yozuvlar xira bo'ladi. "
                                 "Aniq o'qish uchun rasmlarni <b>«Fayl» (Document)</b> sifatida yuboring.")
        if not p.get("status"):
            c = _counts(p)
            sm = await message.answer(_status_text(p, tid), reply_markup=collect_kb(tid, c["ok"], c["all"], c["wait"]))
            p["status"] = {"chat": sm.chat.id, "mid": sm.message_id}
        _save(uid, tid, p)
    _kick(bot, uid, tid)
    await _refresh_status(bot, uid, tid)


# ---------------------------------------------------------------------------------------------
# callback'lar
# ---------------------------------------------------------------------------------------------

def _stale(cb):
    return cb.answer("Bu tugma eskirgan. Qaytadan boshlang.", show_alert=True)


async def begin(msg, state: FSMContext, bot: Bot, uid: int, tid: int, act: str = "start", rep: int | None = None,
                direct: bool = False) -> None:
    """Rasm yig'ishni boshlaydi (tugmadan ham, /screenshot buyrug'idan ham). msg - javob yuboriladigan xabar."""
    t = own(uid, tid)
    back = K([B("⬅️ Orqaga", f"pt:open:{tid}")])
    await state.clear()
    if not t:
        await msg.answer("Turnir topilmadi.")
        return
    if not pro_allowed(uid):
        await msg.answer("🔒 Screenshot orqali rez bo'limi hozircha yopiq. Ruxsat uchun admin bilan bog'laning: @sayfullayev2o",
                         reply_markup=back)
        return
    if len(ptsdb.teams(tid)) < 2:
        await msg.answer("Avval jamoa nomlarini kiriting (turnir menyusi → 👥 Jamoalar).", reply_markup=back)
        return
    old = _pend(uid, tid)
    if act == "start" and old and old.get("stage") == "review":
        await msg.answer("📸 Tugallanmagan hisob topildi (preview tayyor).",
                         reply_markup=K([B("▶️ Davom ettirish", f"pr:rv:{tid}", "success")],
                                        [B("🆕 Yangidan boshlash", f"pr:new:{tid}", "danger")],
                                        [B("⬅️ Orqaga", f"pt:open:{tid}")]))
        return
    if act == "start" and not direct and not (old and old.get("stage") == "collect"):
        ms = ptsdb.matches(tid)
        if ms:   # tasdiqlangan matchni qayta hisoblash imkoni
            rows = [[B("🆕 Yangi match", f"pr:new:{tid}", "success")]]
            for m in ms[-6:]:
                rows.append([B(f"♻️ Match {m['num']:02d} ni almashtirish", f"pr:rep:{tid}:{m['id']}")])
            rows.append([B("⬅️ Orqaga", f"pt:open:{tid}")])
            await msg.answer("Nima qilamiz?\n\n<i>Almashtirishda eski natija, kill va rasm hashlari to'liq o'rniga yangisi yoziladi "
                             "(kill ustiga kill qo'shilmaydi).</i>", reply_markup=K(*rows))
            return
    if rep:
        m = ptsdb.get_match(rep)
        if not m or m["tid"] != tid:
            await msg.answer("Match topilmadi.")
            return
    if act == "start" and old and old.get("stage") == "collect":
        p = old                                             # yig'ish davom etadi
    else:
        p = {"stage": "collect", "files": [], "replace_mid": rep}
    p.pop("status", None)
    _save(uid, tid, p)
    mnum = ptsdb.get_match(rep)["num"] if rep else ptsdb.next_match_num(tid)
    text = INTRO.format(title=e(t["title"]), mlab=_mlab(tid, mnum),
                        rep=" (<i>mavjud natijani almashtirish</i>)" if rep else "") + (PRO_NOTE if pro_beta() else "")
    text += ("\n\n⚡ <b>AI rejimi yoqilgan</b>: rasmlar parallel va aniq o'qiladi." if ai_vision.available()
             else "\n\nLokal OCR ishlayapti (AI o'qish o'chiq). Rasmlarni <b>fayl (Document)</b> qilib yuborsangiz aniqroq o'qiladi.")
    sm = await msg.answer(text, reply_markup=collect_kb(tid, 0))
    p["status"] = {"chat": sm.chat.id, "mid": sm.message_id}
    _save(uid, tid, p)
    if any(f["st"] == "wait" for f in p["files"]):
        _kick(bot, uid, tid)


@router.callback_query(F.data.startswith("pr:"))
async def pr_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    uid = cb.from_user.id
    parts = cb.data.split(":")
    act = parts[1]
    try:
        tid = int(parts[2])
    except (IndexError, ValueError):
        await cb.answer()
        return
    t = own(uid, tid)
    if not t:
        await _stale(cb)
        return
    back = K([B("⬅️ Orqaga", f"pt:open:{tid}")])

    # ---- boshlash ----------------------------------------------------------------------
    if act in ("start", "rep", "new"):
        rep = int(parts[3]) if act == "rep" and len(parts) > 3 else None
        await begin(cb.message, state, bot, uid, tid, act, rep)
        await cb.answer()
        return

    p = _pend(uid, tid)
    if not p:
        await _stale(cb)
        return

    # ---- bekor / tozalash --------------------------------------------------------------
    if act == "x":
        ptsdb.drop_pending(uid, tid)
        await state.clear()
        await show(cb, "❌ Bekor qilindi. Bazaga hech narsa yozilmadi.", back)
        await cb.answer()
        return
    if act == "clear":
        if p.get("stage") != "collect":
            await _stale(cb)
            return
        p["files"] = []
        _save(uid, tid, p)
        await show(cb, "🗑 Rasmlar tozalandi. Qaytadan yuboring.", collect_kb(tid, 0))
        await cb.answer()
        return
    if act == "more":                       # previewdan rasm qo'shishga qaytish
        if p.get("stage") != "review":
            await _stale(cb)
            return
        p["stage"] = "collect"
        p["field_edits"] = []
        pages = iter(p.get("pages", []))             # o'qilgan sahifalar fayllarga qaytariladi (qayta OCR yo'q)
        for f in p["files"]:
            if f["st"] == "ok":
                f["page"] = next(pages, None)
                if f["page"] is None:
                    f["st"] = "wait"
            f.setdefault("note", "")
            f.setdefault("page", None)
        p.pop("pv", None)
        p.pop("status", None)
        _save(uid, tid, p)
        _kick(bot, uid, tid)
        await state.clear()
        sm = await cb.message.answer("➕ Yetishmayotgan rasmlarni yuboring. Qo'lda qilingan tahrirlar yangi hisobda qayta tiklanmaydi.",
                                     reply_markup=collect_kb(tid, 0))
        p["status"] = {"chat": sm.chat.id, "mid": sm.message_id}
        _save(uid, tid, p)
        await _refresh_status(bot, uid, tid, force=True)
        await cb.answer()
        return

    # ---- rasmlarni noldan qayta o'qish -------------------------------------------------
    if act == "reocr":
        if p.get("stage") != "review" or not p.get("files"):
            await _stale(cb)
            return
        files = [{"fid": f["fid"], "uq": f["uq"], "kind": f.get("kind", "document"), "st": "wait", "note": "",
                  "page": None} for f in p["files"]]
        p = {"stage": "collect", "files": files, "replace_mid": p.get("replace_mid"), "field_edits": []}
        await state.clear()
        sm = await cb.message.answer("🔁 Rasmlar qayta o'qilmoqda. Qo'lda qilingan tahrirlar bekor qilindi.",
                                     reply_markup=collect_kb(tid, 0, len(files), len(files)))
        p["status"] = {"chat": sm.chat.id, "mid": sm.message_id}
        _save(uid, tid, p)
        _kick(bot, uid, tid)
        await cb.answer()
        return

    # ---- hisoblash (OCR allaqachon bajarilgan: tezkor) ----------------------------------
    if act == "go":
        await _go(cb, state, uid, tid, p)
        return
    if act == "re":
        if not p.get("pages"):
            await _stale(cb)
            return
        ctx = _ctx(tid, p)
        pv = S.build_preview(p["pages"], ctx, p.get("replace_mid"))
        S.refresh(pv, ctx)
        p["pv"] = pv
        p["field_edits"] = []
        p.pop("risk_sig", None)
        _save(uid, tid, p)
        await cb.answer("Qayta hisoblandi (qo'lda tahrirlar bekor).")
        await send_report(cb.message, tid, p)
        return

    if p.get("stage") != "review":
        await _stale(cb)
        return
    pv = p["pv"]
    ctx = _ctx(tid, p)

    if act == "rv":
        await state.clear()
        await cb.answer()
        await send_report(cb.message, tid, p)
        return
    if act == "sec":
        await cb.answer()
        await send_report(cb.message, tid, p, parts[3] if len(parts) > 3 else "main")
        return
    if act in ("ok", "okf"):
        await _confirm(cb, state, uid, tid, t, p, pv, ctx, forced=act == "okf")
        return
    if act == "ed":
        await state.clear()
        await show(cb, "✏️ <b>Tahrirlash</b>\nJamoani tanlang (Top · slot · kill). ❓ — slot aniqlanmagan:", edit_kb(pv, tid))
        await cb.answer()
        return
    if act == "wd":
        await _ask(state, cb, tid, "wd", "📅 Week va Day ni yuboring, masalan: <code>1 3</code> yoki <code>Week 1, Day 3</code>. "
                   "Standart: <code>0 0</code> (Week 00 · Day 00).", f"pr:ed:{tid}")
        return
    if act == "mt":
        await _ask(state, cb, tid, "mt", "➕ Rasmdan o'qilmagan jamoani qo'lda kiriting: <code>Slot O'rin Kill</code>\n"
                   "Masalan: <code>5 7 12</code> (5-slot, Top 7, jami 12 kill).", f"pr:ed:{tid}")
        return

    # ---- jamoa / o'yinchi tahriri -------------------------------------------------------
    try:
        ti = int(parts[3])
        t_ = pv["teams"][ti]
    except (IndexError, ValueError):
        await _stale(cb)
        return
    ed_back = B("⬅️ Orqaga", f"pr:t:{tid}:{ti}")

    async def changed(note=""):
        _save(uid, tid, p)
        await cb.answer(note or "Saqlandi")
        await show(cb, f"✏️ <b>Jamoa:</b> {_team_label(pv['teams'][ti])}\n" + _team_text(pv, ctx, ti), team_kb(pv, tid, ti))

    if act == "t":
        await state.clear()
        await show(cb, f"✏️ <b>Jamoa:</b> {_team_label(t_)}\n" + _team_text(pv, ctx, ti), team_kb(pv, tid, ti))
        await cb.answer()
        return
    if act == "sl":                                  # slot tanlash: faqat bo'sh slotlar (+ joriy)
        cands = [c[0] for c in t_.get("slot_cands", [])][:4]
        free = {x["slot"] for x in S.free_slots(pv, ctx)} | ({t_["slot"]} if t_["slot"] else set())
        teams = [x for x in sorted(ctx["teams"], key=lambda x: x["slot"]) if x["slot"] in free]
        rows = []
        if cands:
            rows.append([B(f"⭐ {s}-slot", f"pr:ss:{tid}:{ti}:{s}", "success") for s in cands if s in free])
        row = []
        for x in teams:
            row.append(B(f"{x['slot']} · {x['name'][:14]}", f"pr:ss:{tid}:{ti}:{x['slot']}"))
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows = [r for r in rows if r]
        rows.append([B("❓ Aniqlanmadi", f"pr:ss:{tid}:{ti}:0")])
        rows.append([ed_back])
        await show(cb, "🔢 <b>Slotni tanlang</b> (faqat bo'sh slotlar; ⭐ — bot taklifi):", K(*rows))
        await cb.answer()
        return
    if act == "ss":
        s = int(parts[4])
        _track_edit(p, f"teams[{ti}].slot", t_["slot"], s or None)
        S.set_slot(pv, ctx, ti, s or None)
        await changed()
        return
    if act == "pl":                                  # o'rin tanlash
        n = min(30, max(len(ctx["teams"]), len(pv["teams"])))
        rows = _grid(f"pr:ps:{tid}:{ti}", range(1, n + 1))
        rows.append([ed_back])
        await show(cb, "🏁 <b>O'rinni tanlang</b> (band o'rin bilan almashtiriladi):", K(*rows))
        await cb.answer()
        return
    if act == "ps":
        _track_edit(p, f"teams[{ti}].place", t_["place"], int(parts[4]))
        S.set_place(pv, ctx, ti, int(parts[4]))
        await changed()
        return
    if act == "rm":
        S.remove_team(pv, ctx, ti)
        _save(uid, tid, p)
        await cb.answer("Jamoa olib tashlandi")
        await show(cb, "✏️ <b>Tahrirlash</b>\nJamoani tanlang:", edit_kb(pv, tid))
        return
    if act == "tn":                                  # jamoa nomini tuzatish
        team = ctx["by_slot"].get(t_["slot"]) if t_["slot"] else None
        if not team:
            await cb.answer("Avval slotni tanlang.", show_alert=True)
            return
        await _ask(state, cb, tid, f"tn:{ti}", f"🏷 {team['slot']}-slot nomi: <b>{e(team['name'])}</b>\n"
                   "To'g'ri nomni yuboring (turnirda ham o'zgaradi).", f"pr:t:{tid}:{ti}")
        return
    if act == "pa":                                  # o'yinchi qo'shish
        await _ask(state, cb, tid, f"pa:{ti}", "➕ Yangi o'yinchini yuboring: <code>Nik Kill</code> (masalan <code>FLUX 4</code>).",
                   f"pr:t:{tid}:{ti}")
        return

    # o'yinchi darajasi: pr:<act>:tid:ti:pi[:v]
    try:
        pi = int(parts[4])
        pl = t_["players"][pi]
    except (IndexError, ValueError):
        await _stale(cb)
        return
    p_back = B("⬅️ Orqaga", f"pr:p:{tid}:{ti}:{pi}")
    if act == "p":
        await state.clear()
        await show(cb, f"👤 <b>{e(pl['name'])}</b> — {'❓' if pl['kills'] is None else pl['kills']} kill",
                   K([B("✏️ Nik", f"pr:pn:{tid}:{ti}:{pi}"), B("🔫 Kill", f"pr:pk:{tid}:{ti}:{pi}")],
                     [B("🗑 O'yinchini o'chirish", f"pr:pd:{tid}:{ti}:{pi}", "danger")],
                     [B("⬅️ Jamoaga", f"pr:t:{tid}:{ti}")]))
        await cb.answer()
        return
    if act == "pn":
        await _ask(state, cb, tid, f"pn:{ti}:{pi}", f"✏️ <b>{e(pl['name'])}</b> uchun to'g'ri nikni yuboring:", f"pr:p:{tid}:{ti}:{pi}")
        return
    if act == "pk":
        rows = _grid(f"pr:pks:{tid}:{ti}:{pi}", range(0, 16), per=8)
        rows.append([B("✍️ Boshqa son", f"pr:pkt:{tid}:{ti}:{pi}")])
        rows.append([p_back])
        await show(cb, f"🔫 <b>{e(pl['name'])}</b> nechta kill qilgan?", K(*rows))
        await cb.answer()
        return
    if act == "pks":
        _track_edit(p, f"teams[{ti}].players[{pi}].kills", pl["kills"], int(parts[5]))
        S.set_kills(pv, ctx, ti, pi, int(parts[5]))
        await changed()
        return
    if act == "pkt":
        await _ask(state, cb, tid, f"pk:{ti}:{pi}", "🔫 Kill sonini yuboring (0 dan 60 gacha):", f"pr:p:{tid}:{ti}:{pi}")
        return
    if act == "pd":
        _track_edit(p, f"teams[{ti}].players[{pi}]", pl.get("name"), None)
        S.remove_player(pv, ctx, ti, pi)
        await changed("O'chirildi")
        return
    await cb.answer()


async def _ask(state: FSMContext, cb: CallbackQuery, tid: int, ask: str, prompt: str, back_data: str) -> None:
    await state.set_state(PRO.text)
    await state.update_data(tid=tid, ask=ask, ts=time.time(), back=back_data)
    await show(cb, prompt, K([B("⬅️ Orqaga", back_data)]))
    await cb.answer()


def _team_text(pv: dict, ctx: dict, ti: int) -> str:
    t = pv["teams"][ti]
    team = ctx["by_slot"].get(t["slot"]) if t["slot"] else None
    lines = [f"Jamoa: <b>{e(team['name']) if team else '❓ aniqlanmadi'}</b>", ""]
    for p in t["players"]:
        k = "❓" if p["kills"] is None else p["kills"]
        lines.append(f"• {e(p['name'])} — {k}")
    for it in pv.get("issues", []):
        if it.get("team") == ti:
            lines.append(("🔴 " if it["sev"] == "err" else "🟡 ") + e(it["msg"]))
    return "\n".join(lines)


def team_kb(pv: dict, tid: int, ti: int):
    rows = [[B("🔢 Slot", f"pr:sl:{tid}:{ti}"), B("🏁 O'rin", f"pr:pl:{tid}:{ti}")],
            [B("🏷 Jamoa nomi", f"pr:tn:{tid}:{ti}")]]
    prow = []
    for i, pl in enumerate(pv["teams"][ti]["players"]):
        if pl.get("manual"):
            continue
        prow.append(B(f"👤 {pl['name'][:12]}", f"pr:p:{tid}:{ti}:{i}"))
        if len(prow) == 2:
            rows.append(prow)
            prow = []
    if prow:
        rows.append(prow)
    rows.append([B("➕ O'yinchi", f"pr:pa:{tid}:{ti}"), B("🗑 Jamoani olib tashlash", f"pr:rm:{tid}:{ti}", "danger")])
    rows.append([B("⬅️ Jamoalar", f"pr:ed:{tid}")])
    return K(*rows)


# ---------------------------------------------------------------------------------------------
# HISOBLASH (OCR allaqachon yuklash paytida bajarilgan)
# ---------------------------------------------------------------------------------------------

async def _go(cb: CallbackQuery, state: FSMContext, uid: int, tid: int, p: dict) -> None:
    if p.get("stage") != "collect":
        await _stale(cb)
        return
    c = _counts(p)
    if c["wait"]:
        await cb.answer(f"Hali {c['wait']} ta rasm o'qilyapti. Bir oz kuting.", show_alert=True)
        return
    if not c["ok"]:
        await cb.answer("O'qilgan rasm yo'q. Avval rasm yuboring.", show_alert=True)
        return
    if uid in _busy:
        await cb.answer("Hisoblash davom etyapti…", show_alert=True)
        return
    _busy.add(uid)
    try:
        await cb.answer()
        ctx = _ctx(tid, p)
        pages = [f["page"] for f in p["files"] if f["st"] == "ok"]
        pv = S.build_preview(pages, ctx, p.get("replace_mid"))
        notes = [f"{n}-rasm: {f['note']}" for n, f in enumerate(p["files"], 1) if f["st"] == "ok" and f.get("note")]
        pv["warnings"] += notes
        S.refresh(pv, ctx)
        db.log_activity(uid, "pro")
        newp = {"stage": "review", "files": [{"fid": f["fid"], "uq": f["uq"], "st": f["st"],
                                             "kind": f.get("kind", "document")} for f in p["files"]],
                "pages": pages, "pv": pv, "shas": [pg["sha"] for pg in pages], "replace_mid": p.get("replace_mid"),
                "field_edits": p.get("field_edits", []),
                "sources": [{"sha": f["page"]["sha"], "file_id": f["fid"], "kind": f.get("kind", "document")}
                            for f in p["files"] if f["st"] == "ok"]}
        _save(uid, tid, newp)
        await state.clear()
        await show(cb, f"✅ Hisoblandi ({c['ok']}/{c['all']} rasm). Quyida preview.")
        await send_report(cb.message, tid, newp)
    except Exception:
        db.log_activity(uid, "pro_fail")
        logging.exception("PRO hisoblash xatosi")
        await show(cb, "⚠️ Hisoblashda xato. Qayta urinib ko'ring.", collect_kb(tid, c["ok"], c["all"]))
    finally:
        _busy.discard(uid)


# ---------------------------------------------------------------------------------------------
# matn kiritish (nik, kill, o'yinchi qo'shish, jamoa qo'shish, week/day)
# ---------------------------------------------------------------------------------------------

@router.message(StateFilter(PRO.text), F.text)
async def got_text(message: Message, state: FSMContext):
    uid = message.from_user.id
    d = await state.get_data()
    tid, ask = d.get("tid"), d.get("ask", "")
    txt = (message.text or "").strip()
    # Asosiy menyu tugmalari, buyruqlar va eskirgan holat HECH QACHON yutilmaydi
    if time.time() - float(d.get("ts", 0)) > TEXT_TTL or _looks_menu(txt):
        await state.clear()
        raise SkipHandler
    p = _pend(uid, tid) if tid else None
    if ask == "wd" and tid and own(uid, tid) and not (p and p.get("stage") == "review"):
        nums = [int(x) for x in re.findall(r"\d+", txt)]
        if not 1 <= len(nums) <= 2 or any(x > 99 for x in nums):
            await message.answer("⚠️ Format: <code>1 3</code> yoki <code>Week 1, Day 3</code>. Standart: <code>0 0</code>.")
            return
        db.set_text(f"pts_wd_{tid}", f"{nums[0]}|{nums[1] if len(nums) > 1 else 0}")
        await state.clear()
        await message.answer(f"📅 Saqlandi: Week {nums[0]:02d} · Day {(nums[1] if len(nums) > 1 else 0):02d}")
        return
    if not p or p.get("stage") != "review" or not own(uid, tid):
        await state.clear()
        raise SkipHandler
    pv, ctx = p["pv"], _ctx(tid, p)
    if txt.casefold() in ("orqaga", "bekor", "cancel", "back", "bekor qilish"):
        await state.clear()
        await message.answer("✏️ Tahrirlash", reply_markup=edit_kb(pv, tid))
        return
    kind, *a = ask.split(":")
    try:
        if kind == "wd":
            if txt == "-":
                db.set_text(f"pts_wd_{tid}", "0|0")
            else:
                nums = [int(x) for x in re.findall(r"\d+", txt)]
                if not 1 <= len(nums) <= 2 or any(x > 99 for x in nums):
                    raise ValueError
                w, dd = nums[0], (nums[1] if len(nums) > 1 else 0)
                db.set_text(f"pts_wd_{tid}", f"{w}|{dd}")
            await state.clear()
            await message.answer("📅 Saqlandi.", reply_markup=edit_kb(pv, tid))
            return
        if kind == "mt":
            slot, place, kills = [int(x) for x in re.findall(r"\d+", txt)][:3]
            if slot not in ctx["by_slot"] or not 1 <= place <= 25 or not 0 <= kills <= 99:
                raise ValueError
            S.add_manual_team(pv, ctx, slot, place, kills)
            _track_edit(p, "teams.manual_add", None, {"slot": slot, "place": place, "kills": kills})
            _save(uid, tid, p)
            await state.clear()
            await message.answer("✅ Jamoa qo'shildi.", reply_markup=edit_kb(pv, tid))
            return
        ti = int(a[0])
        if kind == "tn":
            team = ctx["by_slot"].get(pv["teams"][ti]["slot"])
            name = clean_manual_name(txt)
            if not team or not name:
                raise ValueError
            name = unique_name(name, {t["name"].lower() for t in ctx["teams"] if t["id"] != team["id"]})
            ptsdb.record_name_fix(tid, uid, team["slot"], team["name"], name)
            ptsdb.rename_team(team["id"], name)
            ctx = _ctx(tid, p)
            S.refresh(pv, ctx)
        elif kind == "pn":
            if not 1 <= len(txt) <= 32:
                raise ValueError
            pi = int(a[1]); old = pv["teams"][ti]["players"][pi]["name"]
            _track_edit(p, f"teams[{ti}].players[{pi}].nickname", old, txt)
            S.set_nick(pv, ctx, ti, pi, txt)
        elif kind == "pk":
            k = int(txt)
            if not 0 <= k <= 60:
                raise ValueError
            pi = int(a[1]); old = pv["teams"][ti]["players"][pi]["kills"]
            _track_edit(p, f"teams[{ti}].players[{pi}].kills", old, k)
            S.set_kills(pv, ctx, ti, pi, k)
        elif kind == "pa":
            name, _, k = txt.rpartition(" ")
            if not name.strip() or not 0 <= int(k) <= 60:
                raise ValueError
            S.add_player(pv, ctx, ti, name.strip(), int(k))
            _track_edit(p, f"teams[{ti}].players.add", None, {"name": name.strip(), "kills": int(k)})
        else:
            raise ValueError
    except (ValueError, IndexError, TypeError):
        await message.answer("⚠️ Format noto'g'ri. Qaytadan yuboring yoki «Orqaga» deb yozing (menyu tugmalari ham ishlaydi).",
                             reply_markup=K([B("⬅️ Orqaga", d.get("back") or f"pr:ed:{tid}")]))
        return
    _save(uid, tid, p)
    await state.clear()
    await message.answer(f"✏️ <b>Jamoa:</b> {_team_label(pv['teams'][ti])}\n" + _team_text(pv, ctx, ti),
                         reply_markup=team_kb(pv, tid, ti))


# ---------------------------------------------------------------------------------------------
# TASDIQLASH
# ---------------------------------------------------------------------------------------------

async def _confirm(cb, state, uid, tid, t, p, pv, ctx, forced: bool = False) -> None:
    if uid in _busy:
        await cb.answer("Davom etyapti…", show_alert=True)
        return
    S.refresh(pv, ctx)
    if not S.ready(pv):
        await cb.answer("Avval xatolarni tuzating (✏️ Tahrirlash).", show_alert=True)
        return
    risky, sig = S.risks(pv), S.risk_signature(pv)
    if risky and not (forced and p.get("risk_sig") == sig):
        p["risk_sig"] = sig
        _save(uid, tid, p)
        lines = "\n".join("• " + e(x) for x in risky[:15])
        if len(risky) > 15:
            lines += f"\n… yana {len(risky) - 15} ta"
        await cb.message.answer(f"⚠️ <b>Shubhali joylar bor. Tekshirdingizmi?</b>\n\n{lines}",
                                reply_markup=K([B("✅ Ha, tekshirdim — tasdiqlayman", f"pr:okf:{tid}", "success")],
                                               [B("✏️ Tahrirlash", f"pr:ed:{tid}", "primary")]))
        await cb.answer()
        return
    _busy.add(uid)
    try:
        cd = S.commit_data(pv, ctx)
        try:
            mid = ptsdb.commit_match(tid, ctx["mnum"], cd["entries"], cd["players"], cd["roster"],
                                     p.get("shas", []), p.get("replace_mid"), actor_id=uid,
                                     sources=p.get("sources"))
            # OCR natijasi faqat host tasdiqlagandan keyin auditga yoziladi.
            try:
                import pts_quality
                page_sources = {pg.get("source", "local") for pg in p.get("pages", [])}
                audit_source = "mixed" if len(page_sources) > 1 else (next(iter(page_sources)) if page_sources else "local")
                rid, score = pts_quality.audit_preview(ptsdb, tid, ctx["mnum"], uid, pv, p.get("pages", []),
                                                       source=audit_source, match_id=mid, edits=p.get("field_edits", []))
                logging.info("PTS confirmed request_id=%s tournament_id=%s match_id=%s confidence=%s",
                             rid, tid, mid, score)
            except Exception:
                logging.exception("PTS audit yozilmadi (match saqlandi): tournament_id=%s match_id=%s", tid, mid)
        except ValueError as err:
            await cb.answer(f"Saqlanmadi: {err}", show_alert=True)
            return
        except Exception:
            logging.exception("PRO commit xatosi")
            await cb.answer("Saqlashda xato. Hech narsa yozilmadi, qayta urinib ko'ring.", show_alert=True)
            return
        ptsdb.drop_pending(uid, tid)
        activity.log(uid, "rez", f"{t['title']} · match {_mlab(tid, ctx['mnum'])}", str(tid))
        await state.clear()
        await cb.answer("✅ Tasdiqlandi")
        await show(cb, f"✅ <b>Match {_mlab(tid, ctx['mnum'])}</b> tasdiqlandi va saqlandi. Postlar tayyorlanyapti…",
                   K([B("🏆 Turnirga qaytish", f"pt:open:{tid}", "primary")]))
        await _posters(cb.message, tid, t, ctx["mnum"])
    finally:
        _busy.discard(uid)


async def _posters(message: Message, tid: int, t, mnum: int) -> None:
    """Overall Standings + Top 5 Fraggers: ikkalasi BIR VAQTDA (albom), «3/5» yozuvi bilan."""
    week, day = _wd(tid)
    ml = _mlab(tid, mnum)
    stand = ptsdb.standings_of(tid)
    frag = ptsdb.top_fraggers(tid, 5)
    try:
        img1 = await asyncio.to_thread(ptsrender.render_overall_poster, t["title"], t["host"], stand, week, day, 25, ml)
        img2 = await asyncio.to_thread(ptsrender.render_fraggers_poster, t["title"], t["host"], frag, week, day, ml)
    except Exception:
        logging.exception("PRO poster xatosi")
        img1 = img2 = None
    if img1 and img2:
        try:
            await message.answer_media_group([
                InputMediaPhoto(media=BufferedInputFile(img1, "overall_standings.png"), caption=f"🏆 Overall Standings · {ml}"),
                InputMediaPhoto(media=BufferedInputFile(img2, "top5_fraggers.jpg"), caption=f"🔫 Top 5 Fraggers · {ml}"),
            ])
        except Exception:
            logging.exception("PRO albom yuborilmadi, alohida yuboriladi")
            await message.answer_photo(BufferedInputFile(img1, "overall_standings.png"), caption="🏆 Overall Standings")
            await message.answer_photo(BufferedInputFile(img2, "top5_fraggers.jpg"), caption="🔫 Top 5 Fraggers")
    else:
        lines = ["🏆 <b>OVERALL STANDINGS</b>"] + [f"{r['pos']}. {e(r['name'])} — {r['tt']}" for r in stand]
        lines += ["", "🔫 <b>TOP 5 FRAGGERS</b>"] + [f"{i}. {e(r['name'])} — {r['kills']}" for i, r in enumerate(frag, 1)]
        await message.answer("\n".join(lines))
    await message.answer("Postlar tayyor. Kerak bo'lsa nik/killni «♻️ Match almashtirish» orqali to'g'rilash mumkin.",
                         reply_markup=K([B("🏆 Turnirga qaytish", f"pt:open:{tid}", "primary")]))
