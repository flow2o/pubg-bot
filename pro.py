"""📸 Screenshot orqali rez va fraggers (Telegram qatlami).

Faqat Telegram bilan ishlaydi. Hamma og'ir ish boshqa modullarda:
  result_ocr.py     - rasmdan lokal OCR (Tesseract + OpenCV). AI/Vision API ISHLATILMAYDI.
  result_parser.py  - sahifalarni bitta matchga birlashtirish
  result_matcher.py - nik bo'yicha jamoa/slotni moslash
  result_service.py - preview, tekshiruv, tahrirlash, hisobot matni
  ptsdb.py          - pending (restartdan keyin tiklanadi) va atomik commit_match

Oqim: tugma -> rasmlar (roster + natija sahifalari) -> 📊 HISOBLASH -> preview -> (tahrir) ->
✅ TASDIQLASH -> faqat shundan keyin bazaga yoziladi va 2 ta poster chiqadi.
"""
import asyncio
import hashlib
import logging
import time
from collections import defaultdict, deque

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

import db
import ptsdb
import ptsrender
import result_ocr
import result_service as S
from common import HostOnly
from pts import B, K, PRO_NOTE, e, own, pro_allowed, pro_beta, show

router = Router()
router.message.filter(HostOnly())
router.callback_query.filter(HostOnly())

MAX_IMAGES = 25
RATE_PER_HOUR = 30
LOW_RES_WIDTH = 1800          # shundan kichik rasmda matn xira: OCR ishonchsiz
_stamps: dict[int, deque] = defaultdict(deque)
_busy: set[int] = set()
_ocr_sem = asyncio.Semaphore(2)
_timing: list[float] = []     # sahifa boshiga OCR vaqti (o'rtacha / maksimal log qilinadi)


class PRO(StatesGroup):
    collect = State()
    text = State()


INTRO = (
    "📸 <b>SCREENSHOT NATIJALARINI HISOBLASH</b>\n\n"
    "Turnir: <b>{title}</b>\nMatch: <b>{mnum:02d}</b>{rep}\n\n"
    "O'yin rasmlarini yuboring: jamoalar ro'yxati (ROSTER) ham, natija (RESULT) sahifalari ham — "
    "hammasi bir match. Tartibi muhim emas, bot o'zi birlashtiradi.\n\n"
    "⚠️ Rasmni <b>«Fayl» (Document) sifatida</b> yuborsangiz natija aniqroq: oddiy rasm Telegram'da siqiladi "
    "va mayda yozuvlar xiralashadi.\n\n"
    "Tayyor bo'lgach «📊 HISOBLASH» ni bosing."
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


def _wd(tid: int):
    raw = db.get_text(f"pts_wd_{tid}", "")
    w, _, d = raw.partition("|")
    return (int(w) if w.isdigit() else None), (int(d) if d.isdigit() else None)


# ---------------------------------------------------------------------------------------------
# klaviaturalar
# ---------------------------------------------------------------------------------------------

def collect_kb(tid: int, n: int):
    rows = []
    if n:
        rows.append([B(f"📊 HISOBLASH ({n} ta rasm)", f"pr:go:{tid}", "success")])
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
    rows.append([B("❌ BEKOR QILISH", f"pr:x:{tid}", "danger")])
    return K(*rows)


def _team_label(t: dict) -> str:
    k = S.team_kills(t)
    return f"{'#' + str(t['place']) if t['place'] else '#?'} · slot {t['slot'] if t['slot'] else '??'} · {'?' if k is None else k}k"


def edit_kb(pv: dict, tid: int):
    rows, row = [], []
    for i, t in enumerate(pv["teams"]):
        row.append(B(_team_label(t), f"pr:t:{tid}:{i}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([B("📅 Week / Day", f"pr:wd:{tid}")])
    rows.append([B("⬅️ Previewga qaytish", f"pr:rv:{tid}")])
    return K(*rows)


def _grid(prefix: str, values, per=6, labels=None):
    rows, row = [], []
    for v in values:
        row.append(B(str(labels[v] if labels else v), f"{prefix}:{v}"))
        if len(row) == per:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------------------------
# preview ko'rsatish
# ---------------------------------------------------------------------------------------------

async def send_report(target: Message, uid: int, tid: int, p: dict) -> None:
    ctx = _ctx(tid, p)
    pv = p["pv"]
    S.refresh(pv, ctx)
    msgs = S.format_report(pv, ctx)
    for i, m in enumerate(msgs):
        last = i == len(msgs) - 1
        await target.answer(m, reply_markup=review_kb(pv, tid) if last else None)


async def _edit_screen(cb: CallbackQuery, text: str, markup) -> None:
    await show(cb, text, markup)


# ---------------------------------------------------------------------------------------------
# callback'lar
# ---------------------------------------------------------------------------------------------

def _stale(cb):
    return cb.answer("Bu tugma eskirgan. Qaytadan boshlang.", show_alert=True)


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
        if not pro_allowed(uid):
            await show(cb, "🔒 Bu bo'lim beta muddati tugagan (27-dekabr). Ruxsat uchun admin bilan bog'laning: @sayfullayev2o", back)
            await cb.answer()
            return
        if len(ptsdb.teams(tid)) < 2:
            await cb.answer("Avval jamoa nomlarini kiriting.", show_alert=True)
            return
        old = _pend(uid, tid)
        if act == "start" and old and old.get("stage") == "review":
            await show(cb, "📸 Tugallanmagan hisob topildi (preview tayyor).",
                       K([B("▶️ Davom ettirish", f"pr:rv:{tid}", "success")],
                         [B("🆕 Yangidan boshlash", f"pr:new:{tid}", "danger")],
                         [B("⬅️ Orqaga", f"pt:open:{tid}")]))
            await cb.answer()
            return
        if act == "start" and not old:
            ms = ptsdb.matches(tid)
            if ms:   # tasdiqlangan matchni qayta hisoblash imkoni
                rows = [[B("🆕 Yangi match", f"pr:new:{tid}", "success")]]
                for m in ms[-6:]:
                    rows.append([B(f"♻️ Match {m['num']:02d} ni almashtirish", f"pr:rep:{tid}:{m['id']}")])
                rows.append([B("⬅️ Orqaga", f"pt:open:{tid}")])
                await show(cb, "Nima qilamiz?\n\n<i>Almashtirishda eski natija, kill va rasm hashlari to'liq o'rniga yangisi yoziladi "
                           "(kill ustiga kill qo'shilmaydi).</i>", K(*rows))
                await cb.answer()
                return
        rep = int(parts[3]) if act == "rep" and len(parts) > 3 else None
        if rep:
            m = ptsdb.get_match(rep)
            if not m or m["tid"] != tid:
                await _stale(cb)
                return
        p = {"stage": "collect", "files": [], "replace_mid": rep}
        _save(uid, tid, p)
        await state.clear()
        await state.set_state(PRO.collect)
        await state.update_data(tid=tid)
        mnum = ptsdb.get_match(rep)["num"] if rep else ptsdb.next_match_num(tid)
        text = INTRO.format(title=e(t["title"]), mnum=mnum,
                            rep=" (<i>mavjud natijani almashtirish</i>)" if rep else "") + (PRO_NOTE if pro_beta() else "")
        await show(cb, text, collect_kb(tid, 0))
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
        p["files"] = []
        _save(uid, tid, p)
        await state.set_state(PRO.collect)
        await state.update_data(tid=tid)
        await show(cb, "🗑 Rasmlar tozalandi. Qaytadan yuboring.", collect_kb(tid, 0))
        await cb.answer()
        return

    # ---- hisoblash ---------------------------------------------------------------------
    if act == "go":
        await _go(cb, state, bot, uid, tid, p)
        return
    if act == "re":
        if not p.get("pages"):
            await _stale(cb)
            return
        ctx = _ctx(tid, p)
        old_warn = p.get("extra_warn", [])
        pv = S.build_preview(p["pages"], ctx, p.get("replace_mid"))
        pv["warnings"] += old_warn
        S.refresh(pv, ctx)
        p["pv"] = pv
        _save(uid, tid, p)
        await cb.answer("Qayta hisoblandi (qo'lda tahrirlar bekor).")
        await send_report(cb.message, uid, tid, p)
        return

    if p.get("stage") != "review":
        await _stale(cb)
        return
    pv = p["pv"]
    ctx = _ctx(tid, p)

    if act == "rv":
        await state.clear()
        await cb.answer()
        await send_report(cb.message, uid, tid, p)
        return
    if act == "ok":
        await _confirm(cb, state, uid, tid, t, p, pv, ctx)
        return
    if act == "ed":
        await state.clear()
        await show(cb, "✏️ <b>Tahrirlash</b>\nJamoani tanlang (Top · slot · kill):", edit_kb(pv, tid))
        await cb.answer()
        return
    if act == "wd":
        await state.set_state(PRO.text)
        await state.update_data(tid=tid, ask="wd")
        await show(cb, "📅 Week va Day ni yuboring, masalan: <code>1 3</code> (Week 1, Day 3). "
                   "O'chirish uchun <code>-</code>.", K([B("⬅️ Orqaga", f"pr:ed:{tid}")]))
        await cb.answer()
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
    if act == "sl":                                  # slot tanlash
        cands = [c[0] for c in t_.get("slot_cands", [])][:4]
        teams = sorted(ctx["teams"], key=lambda x: x["slot"])
        rows = []
        if cands:
            rows.append([B(f"⭐ {s}-slot", f"pr:ss:{tid}:{ti}:{s}", "success") for s in cands])
        row = []
        for x in teams:
            row.append(B(f"{x['slot']} · {x['name'][:14]}", f"pr:ss:{tid}:{ti}:{x['slot']}"))
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([B("❓ Aniqlanmadi", f"pr:ss:{tid}:{ti}:0")])
        rows.append([ed_back])
        await show(cb, "🔢 <b>Slotni tanlang</b> (⭐ — bot taklifi):", K(*rows))
        await cb.answer()
        return
    if act == "ss":
        s = int(parts[4])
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
        S.set_place(pv, ctx, ti, int(parts[4]))
        await changed()
        return
    if act == "rm":
        S.remove_team(pv, ctx, ti)
        _save(uid, tid, p)
        await cb.answer("Jamoa olib tashlandi")
        await show(cb, "✏️ <b>Tahrirlash</b>\nJamoani tanlang:", edit_kb(pv, tid))
        return
    if act == "pa":                                  # o'yinchi qo'shish
        await state.set_state(PRO.text)
        await state.update_data(tid=tid, ask=f"pa:{ti}")
        await show(cb, "➕ Yangi o'yinchini yuboring: <code>Nik Kill</code> (masalan <code>FLUX 4</code>).",
                   K([ed_back]))
        await cb.answer()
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
        await state.set_state(PRO.text)
        await state.update_data(tid=tid, ask=f"pn:{ti}:{pi}")
        await show(cb, f"✏️ <b>{e(pl['name'])}</b> uchun to'g'ri nikni yuboring:", K([p_back]))
        await cb.answer()
        return
    if act == "pk":
        rows = _grid(f"pr:pks:{tid}:{ti}:{pi}", range(0, 16), per=8)
        rows.append([B("✍️ Boshqa son", f"pr:pkt:{tid}:{ti}:{pi}")])
        rows.append([p_back])
        await show(cb, f"🔫 <b>{e(pl['name'])}</b> nechta kill qilgan?", K(*rows))
        await cb.answer()
        return
    if act == "pks":
        S.set_kills(pv, ctx, ti, pi, int(parts[5]))
        await changed()
        return
    if act == "pkt":
        await state.set_state(PRO.text)
        await state.update_data(tid=tid, ask=f"pk:{ti}:{pi}")
        await show(cb, "🔫 Kill sonini yuboring (0 dan 60 gacha):", K([p_back]))
        await cb.answer()
        return
    if act == "pd":
        S.remove_player(pv, ctx, ti, pi)
        await changed("O'chirildi")
        return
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
    rows = [[B("🔢 Slot", f"pr:sl:{tid}:{ti}"), B("🏁 O'rin", f"pr:pl:{tid}:{ti}")]]
    prow = []
    for i, pl in enumerate(pv["teams"][ti]["players"]):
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
# rasm qabul qilish
# ---------------------------------------------------------------------------------------------

@router.message(StateFilter(PRO.collect), F.photo | (F.document & F.document.mime_type.startswith("image/")))
async def got_image(message: Message, state: FSMContext):
    uid = message.from_user.id
    d = await state.get_data()
    tid = d.get("tid")
    p = _pend(uid, tid) if tid else None
    if not p or p.get("stage") != "collect" or not own(uid, tid):
        await message.answer("Bu seans eskirgan. Turnirdan qaytadan boshlang.")
        return
    if message.photo:
        ph = message.photo[-1]
        fid, uq, width = ph.file_id, ph.file_unique_id, ph.width
        compressed = True
    else:
        fid, uq, width = message.document.file_id, message.document.file_unique_id, None
        compressed = False
    files = p["files"]
    if any(f["uq"] == uq for f in files):
        await message.answer("♻️ Bu rasm allaqachon qo'shilgan — qayta hisoblanmaydi.", reply_markup=collect_kb(tid, len(files)))
        return
    if len(files) >= MAX_IMAGES:
        await message.answer(f"Eng ko'pi bilan {MAX_IMAGES} ta rasm. «📊 HISOBLASH» ni bosing.", reply_markup=collect_kb(tid, len(files)))
        return
    files.append({"fid": fid, "uq": uq, "c": compressed})
    _save(uid, tid, p)
    note = ""
    if compressed and width and width < LOW_RES_WIDTH:
        note = ("\n⚠️ Rasm Telegram tomonidan siqilgan (" + str(width) + " px). Aniq o'qish uchun uni "
                "<b>«Fayl» sifatida</b> yuborish tavsiya etiladi.")
    await message.answer(f"📷 {len(files)} ta rasm qabul qilindi.{note}", reply_markup=collect_kb(tid, len(files)))


@router.message(StateFilter(PRO.collect))
async def collect_other(message: Message, state: FSMContext):
    d = await state.get_data()
    await message.answer("Iltimos, screenshot (rasm yoki fayl) yuboring, yoki tugmalardan foydalaning.",
                         reply_markup=collect_kb(d.get("tid", 0), 0))


# ---------------------------------------------------------------------------------------------
# HISOBLASH
# ---------------------------------------------------------------------------------------------

async def _go(cb: CallbackQuery, state: FSMContext, bot: Bot, uid: int, tid: int, p: dict) -> None:
    files = p.get("files") or []
    if not files:
        await cb.answer("Avval rasm yuboring.", show_alert=True)
        return
    if uid in _busy:
        await cb.answer("Hisoblash davom etyapti…", show_alert=True)
        return
    if not rate_ok(uid):
        await cb.answer("Soatiga juda ko'p urinish. Birozdan so'ng qayta urinib ko'ring.", show_alert=True)
        return
    _busy.add(uid)
    try:
        await cb.answer()
        await show(cb, f"⏳ {len(files)} ta rasm o'qilyapti… (har biri taxminan 2–6 soniya)")
        datas, extra = [], []
        seen_sha: set[str] = set()
        ctx0 = _ctx(tid, p)
        for n, f in enumerate(files, 1):
            try:
                buf = await bot.download(f["fid"])
                raw = buf.read()
            except Exception:
                logging.exception("PRO: rasm yuklab bo'lmadi")
                extra.append(f"{n}-rasm yuklab olinmadi, o'tkazib yuborildi.")
                continue
            sha = hashlib.sha256(raw).hexdigest()
            if sha in seen_sha:
                extra.append(f"{n}-rasm boshqa rasm bilan bir xil — bir marta hisoblandi.")
                continue
            used = ptsdb.shot_match(tid, sha)
            if used and used != ctx0["mnum"]:
                extra.append(f"{n}-rasm allaqachon Match {used:02d} da ishlatilgan — o'tkazib yuborildi (ikki marta hisoblanmaydi).")
                continue
            seen_sha.add(sha)
            datas.append(raw)
        if not datas:
            await show(cb, "⚠️ Hisoblash uchun yangi rasm qolmadi.\n" + "\n".join(extra), collect_kb(tid, len(files)))
            return
        t0 = time.time()
        async with _ocr_sem:
            pages = await asyncio.to_thread(result_ocr.read_many, datas)
        total = time.time() - t0
        ok_pages = []
        import result_parser
        for n, pg in enumerate(pages, 1):
            if isinstance(pg, result_ocr.OcrError):
                extra.append(f"{n}-rasm o'qilmadi: {pg}")
                continue
            _timing.append(pg.seconds)
            if pg.width and pg.width < LOW_RES_WIDTH:
                extra.append(f"{n}-rasm past o'lchamli ({pg.width} px): nik/kill xato bo'lishi mumkin — «Fayl» sifatida yuboring.")
            ok_pages.append(result_parser.page_to_dict(pg))
        logging.info("PRO OCR: %d rasm, jami %.1fs; sahifa o'rtacha %.2fs, maksimal %.2fs",
                     len(datas), total, sum(_timing) / max(len(_timing), 1), max(_timing or [0]))
        db.log_activity(uid, "pro")
        if not ok_pages:
            await show(cb, "⚠️ Rasmlarni o'qib bo'lmadi.\n" + "\n".join(extra), collect_kb(tid, len(files)))
            return
        pv = S.build_preview(ok_pages, ctx0, p.get("replace_mid"))
        pv["warnings"] += extra
        S.refresh(pv, ctx0)
        shas = [pg["sha"] for pg in ok_pages]
        newp = {"stage": "review", "files": files, "pages": ok_pages, "pv": pv, "shas": shas,
                "replace_mid": p.get("replace_mid"), "extra_warn": extra}
        _save(uid, tid, newp)
        await state.clear()
        await show(cb, f"✅ O'qildi ({total:.0f} soniya). Quyida preview.")
        await send_report(cb.message, uid, tid, newp)
    except Exception:
        db.log_activity(uid, "pro_fail")
        logging.exception("PRO hisoblash xatosi")
        await show(cb, "⚠️ Rasmlarni tahlil qilishda xato. Aniqroq screenshot bilan qayta urinib ko'ring.",
                   collect_kb(tid, len(files)))
    finally:
        _busy.discard(uid)


# ---------------------------------------------------------------------------------------------
# matn kiritish (nik, kill, o'yinchi qo'shish, week/day)
# ---------------------------------------------------------------------------------------------

@router.message(StateFilter(PRO.text), F.text)
async def got_text(message: Message, state: FSMContext):
    uid = message.from_user.id
    d = await state.get_data()
    tid, ask = d.get("tid"), d.get("ask", "")
    p = _pend(uid, tid) if tid else None
    if not p or p.get("stage") != "review" or not own(uid, tid):
        await state.clear()
        await message.answer("Bu seans eskirgan.")
        return
    pv, ctx = p["pv"], _ctx(tid, p)
    txt = (message.text or "").strip()
    kind, *a = ask.split(":")
    try:
        if kind == "wd":
            if txt == "-":
                db.set_text(f"pts_wd_{tid}", "")
            else:
                nums = [int(x) for x in txt.replace(",", " ").split()]
                if not 1 <= len(nums) <= 2 or any(not 0 < x < 100 for x in nums):
                    raise ValueError
                db.set_text(f"pts_wd_{tid}", f"{nums[0]}|{nums[1] if len(nums) > 1 else ''}")
            await state.clear()
            await message.answer("📅 Saqlandi.", reply_markup=edit_kb(pv, tid))
            return
        ti = int(a[0])
        if kind == "pn":
            if not 1 <= len(txt) <= 32:
                raise ValueError
            S.set_nick(pv, ctx, ti, int(a[1]), txt)
        elif kind == "pk":
            k = int(txt)
            if not 0 <= k <= 60:
                raise ValueError
            S.set_kills(pv, ctx, ti, int(a[1]), k)
        elif kind == "pa":
            name, _, k = txt.rpartition(" ")
            if not name.strip() or not 0 <= int(k) <= 60:
                raise ValueError
            S.add_player(pv, ctx, ti, name.strip(), int(k))
        else:
            raise ValueError
    except (ValueError, IndexError):
        await message.answer("⚠️ Format noto'g'ri. Qaytadan yuboring yoki ⬅️ Orqaga ni bosing.")
        return
    _save(uid, tid, p)
    await state.clear()
    await message.answer(f"✏️ <b>Jamoa:</b> {_team_label(pv['teams'][ti])}\n" + _team_text(pv, ctx, ti),
                         reply_markup=team_kb(pv, tid, ti))


# ---------------------------------------------------------------------------------------------
# TASDIQLASH
# ---------------------------------------------------------------------------------------------

async def _confirm(cb, state, uid, tid, t, p, pv, ctx) -> None:
    if uid in _busy:
        await cb.answer("Davom etyapti…", show_alert=True)
        return
    S.refresh(pv, ctx)
    if not S.ready(pv):
        await cb.answer("Avval xatolarni tuzating (✏️ Tahrirlash).", show_alert=True)
        return
    _busy.add(uid)
    try:
        cd = S.commit_data(pv, ctx)
        try:
            ptsdb.commit_match(tid, ctx["mnum"], cd["entries"], cd["players"], cd["roster"],
                               p.get("shas", []), p.get("replace_mid"))
        except ValueError as err:
            await cb.answer(f"Saqlanmadi: {err}", show_alert=True)
            return
        except Exception:
            logging.exception("PRO commit xatosi")
            await cb.answer("Saqlashda xato. Hech narsa yozilmadi, qayta urinib ko'ring.", show_alert=True)
            return
        ptsdb.drop_pending(uid, tid)
        await state.clear()
        await cb.answer("✅ Tasdiqlandi")
        await show(cb, f"✅ <b>Match {ctx['mnum']:02d}</b> tasdiqlandi va saqlandi. Postlar tayyorlanyapti…",
                   K([B("🏆 Turnirga qaytish", f"pt:open:{tid}", "primary")]))
        await _posters(cb.message, tid, t)
    finally:
        _busy.discard(uid)


async def _posters(message: Message, tid: int, t) -> None:
    """Overall Standings + Top 5 Fraggers postlari (matnli zaxira bilan)."""
    week, day = _wd(tid)
    stand = ptsdb.standings_of(tid)
    frag = ptsdb.top_fraggers(tid, 5)
    try:
        img1 = await asyncio.to_thread(ptsrender.render_overall_poster, t["title"], t["host"], stand, week, day)
        img2 = await asyncio.to_thread(ptsrender.render_fraggers_poster, t["title"], t["host"], frag, week, day)
    except Exception:
        logging.exception("PRO poster xatosi")
        img1 = img2 = None
    if img1:
        await message.answer_photo(BufferedInputFile(img1, "overall_standings.png"), caption="🏆 Overall Standings")
    else:
        lines = ["🏆 <b>OVERALL STANDINGS</b>"] + [f"{r['pos']}. {e(r['name'])} — {r['tt']}" for r in stand]
        await message.answer("\n".join(lines))
    if img2:
        await message.answer_photo(BufferedInputFile(img2, "top5_fraggers.png"), caption="🔫 Top 5 Fraggers")
    else:
        lines = ["🔫 <b>TOP 5 FRAGGERS</b>"] + [f"{i}. {e(r['name'])} — {r['kills']}" for i, r in enumerate(frag, 1)]
        await message.answer("\n".join(lines))
    await message.answer("Postlar tayyor. Kerak bo'lsa nik/killni «♻️ Match almashtirish» orqali to'g'rilash mumkin.",
                         reply_markup=K([B("🏆 Turnirga qaytish", f"pt:open:{tid}", "primary")]))
