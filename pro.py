"""PRO: o'yin rasmlaridan (slotlar ro'yxati + natija) natijani AI ko'rishi bilan avtomatik o'qish.

Oqim: «PRO» tugmasi -> rasmlar yuboriladi -> «Tayyor» -> AI o'qiydi -> bot o'yinchi ismlarini
slotlar ro'yxatiga moslaydi -> "Top1 — 7-slot (Jamoa) — 15 kill" ro'yxati -> tasdiq/tahrir (pts.confirm_view).
"""
import difflib
import json
import logging
import re
import time
from collections import defaultdict, deque

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import ai
import ptsdb
from common import HostOnly, ai_available
from pts import (B, K, PRO_NOTE, confirm_view, e, own, out, pro_allowed, pro_beta, show)

router = Router()
router.message.filter(HostOnly())
router.callback_query.filter(HostOnly())

MAX_IMAGES = 8
RATE_PER_HOUR = 20
_stamps: dict[int, deque] = defaultdict(deque)


class PRO(StatesGroup):
    collect = State()


SYSTEM = (
    "You extract data from PUBG Mobile tournament screenshots. Reply with ONE JSON object only, no prose, "
    "no markdown fences."
)

PROMPT = """The screenshots are of two kinds (some may be missing):
(A) ROSTER screen ("Remaining N Team M"): boxes with a two-digit team SLOT number (e.g. 08, 09, 10) and four player names.
(B) RESULT screens: each team box has a placement number (1, 2, 3...) and its player names with "N eliminations".
    The gold box with a crown/wing badge and NO number is placement 1. Placements 1 and 2 on the left side are
    repeated on every result screenshot: include each placement only once. Screens overlap/scroll, so merge them.

Return JSON exactly like:
{"roster":[{"slot":8,"players":["name1","name2","name3","name4"]}],
 "results":[{"place":1,"players":[{"name":"name1","kills":3},{"name":"name2","kills":0}]}]}

Rules:
- Copy player names exactly as written (keep letters, digits and symbols); do not guess or invent.
- "0 eliminations" = 0, "1 elimination" = 1, "4 eliminations" = 4.
- A team may have fewer than 4 players (even one). Skip anything unreadable.
- If there is no roster screen, return "roster": []. If there is no result screen, return "results": [].
"""


def rate_ok(uid: int) -> bool:
    q = _stamps[uid]
    now = time.time()
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= RATE_PER_HOUR:
        return False
    q.append(now)
    return True


# ---------- tahlil ----------

def norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", (s or "").lower())


def similar(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("JSON topilmadi")
    return json.loads(text[i:j + 1])


def clean_roster(raw) -> dict[int, list[str]]:
    out = {}
    for r in raw or []:
        try:
            slot = int(r.get("slot"))
        except (TypeError, ValueError):
            continue
        names = [str(x).strip() for x in r.get("players", []) if str(x).strip()]
        if 1 <= slot <= 25 and names:
            out[slot] = names
    return out


def match_slot(players: list[dict], roster: dict[int, list[str]], used: set[int]):
    """Natijadagi jamoa o'yinchilariga eng mos slotni topadi. (slot, ball) yoki (None, 0)."""
    best, best_score = None, 0.0
    for slot, names in roster.items():
        if slot in used:
            continue
        score = 0.0
        for p in players:
            sims = [similar(p["name"], n) for n in names]
            top = max(sims, default=0.0)
            if top >= 0.75:
                score += top
        if score > best_score:
            best, best_score = slot, score
    return (best, best_score) if best_score >= 0.75 else (None, 0.0)


def build_rows(tid: int, data: dict):
    """AI natijasidan: rows [[team_id|None, kills]], warn [...], players [[team_id, ism, kill]], roster."""
    roster = ptsdb.get_roster(tid)
    new_roster = clean_roster(data.get("roster"))
    roster.update(new_roster)
    teams = {t["slot"]: t for t in ptsdb.teams(tid)}
    warn: list[str] = []
    results = []
    seen_places = set()
    for r in data.get("results") or []:
        try:
            place = int(r.get("place"))
        except (TypeError, ValueError):
            continue
        if place in seen_places or not 1 <= place <= 25:
            continue
        seen_places.add(place)
        ps = []
        for p in r.get("players") or []:
            nm = str(p.get("name", "")).strip()
            try:
                k = int(p.get("kills", 0))
            except (TypeError, ValueError):
                k = 0
            if nm:
                ps.append({"name": nm, "kills": max(k, 0)})
        results.append((place, ps))
    results.sort()
    if not results:
        return None
    if not roster:
        warn.append("Slotlar ro'yxati rasmi topilmadi: jamoalarni «Tahrirlash» orqali tanlang.")

    used: set[int] = set()
    by_place: dict[int, list] = {}
    players_out = []
    for place, ps in results:
        slot, _ = match_slot(ps, roster, used) if roster else (None, 0)
        kills = sum(p["kills"] for p in ps)
        team = None
        if slot is not None:
            used.add(slot)
            team = teams.get(slot)
            if team is None:
                warn.append(f"Top{place}: {slot}-slot nomi kiritilmagan (jamoalar ro'yxatiga qo'shing).")
        elif roster:
            warn.append(f"Top{place}: jamoa slotini aniqlab bo'lmadi.")
        by_place[place] = [team["id"] if team else None, kills]
        for p in ps:
            players_out.append([team["id"] if team else None, p["name"], p["kills"]])

    last = max(by_place)
    rows = []
    for place in range(1, last + 1):
        if place in by_place:
            rows.append(by_place[place])
        else:
            rows.append([None, 0])
            warn.append(f"Top{place} rasmlarda topilmadi.")
    placed = {r[0] for r in rows if r[0] is not None}
    missing = [t for t in teams.values() if t["id"] not in placed]
    if missing and not any(r[0] is None for r in rows):
        for t in missing:  # rasmlarda ko'rinmagan jamoalar oxirgi o'rinlarga
            rows.append([t["id"], 0])
        warn.append("Rasmlarda ko'rinmagan jamoalar oxiriga 0 kill bilan qo'shildi: "
                    + ", ".join(t["name"] for t in missing))
    return rows, warn, players_out, new_roster


# ---------- bot ----------

INTRO = (
    "<b>🤖 PRO: rasmdan avtomatik o'qish</b>\n\n"
    "O'yin tugagach screenshotlarni yuboring:\n"
    "1️⃣ <b>Slotlar ro'yxati</b> rasmi (birinchi marta; keyingi o'yinlarda shart emas)\n"
    "2️⃣ <b>Natija</b> rasmlari (hammasi: 1-2, 3-5, 6-8 va h.k.)\n\n"
    "Hammasini yuborib bo'lgach «✅ Tayyor» ni bosing. Bot o'zi o'qib, "
    "<i>Top1 — 7-slot (Jamoa) — 15 kill</i> ko'rinishida ro'yxat chiqaradi, siz tasdiqlaysiz yoki tuzatasiz."
)


def collect_kb(tid: int, n: int):
    rows = []
    if n:
        rows.append([B(f"✅ Tayyor ({n} ta rasm)", "pr:go", "success")])
        rows.append([B("🗑 Rasmlarni tozalash", "pr:clear", "primary")])
    rows.append([B("❌ Bekor qilish", f"pt:open:{tid}", "danger")])
    return K(*rows)


@router.callback_query(F.data.startswith("pr:"))
async def pr_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    uid = cb.from_user.id
    parts = cb.data.split(":")
    act = parts[1]
    if act == "start":
        t = own(uid, int(parts[2]))
        if not t:
            await cb.answer("Bu tugma eskirgan.")
            return
        if not pro_allowed(uid):
            await show(cb, "🔒 PRO beta muddati tugagan (27-dekabr). Ruxsat olish uchun admin bilan bog'laning: @sayfullayev2o",
                       K([B("⬅️ Orqaga", f"pt:open:{t['id']}")]))
            await cb.answer()
            return
        if not ai_available():
            await show(cb, "⚠️ PRO uchun AI kalit ulanmagan. Admin paneldan «AI chat» ga kalit kiritilishi kerak.",
                       K([B("⬅️ Orqaga", f"pt:open:{t['id']}")]))
            await cb.answer()
            return
        if len(ptsdb.teams(t["id"])) < 2:
            await cb.answer("Avval jamoa nomlarini kiriting.", show_alert=True)
            return
        await state.clear()
        await state.set_state(PRO.collect)
        await state.update_data(tid=t["id"], imgs=[])
        text = INTRO + (PRO_NOTE if pro_beta() else "")
        await show(cb, text, collect_kb(t["id"], 0))
        await cb.answer()
        return

    d = await state.get_data()
    t = own(uid, d.get("tid", 0)) if d else None
    if not t:
        await cb.answer("Bu tugma eskirgan. PRO ni qaytadan boshlang.", show_alert=True)
        return
    if act == "clear":
        await state.update_data(imgs=[])
        await show(cb, "Rasmlar tozalandi. Qaytadan yuboring.", collect_kb(t["id"], 0))
        await cb.answer()
        return
    if act == "go":
        imgs = d.get("imgs") or []
        if not imgs:
            await cb.answer("Avval rasm yuboring.", show_alert=True)
            return
        if not rate_ok(uid):
            await cb.answer("Soatiga juda ko'p urinish. Birozdan so'ng qayta urinib ko'ring.", show_alert=True)
            return
        await cb.answer()
        await show(cb, "⏳ Rasmlar o'qilyapti… (10-30 soniya)")
        try:
            raw = []
            for fid in imgs:
                buf = await bot.download(fid)
                raw.append(buf.read())
            answer = await ai.ask_vision(raw, PROMPT, SYSTEM)
            data = parse_json(answer)
        except ai.AIError as err:
            logging.warning("PRO AI xatosi: %s", err.detail)
            await show(cb, "⚠️ " + err.user_msg, collect_kb(t["id"], len(imgs)))
            return
        except Exception:
            logging.exception("PRO tahlil xatosi")
            await show(cb, "⚠️ Rasmlarni o'qib bo'lmadi. Aniqroq screenshot yuborib qayta urinib ko'ring.",
                       collect_kb(t["id"], len(imgs)))
            return
        built = build_rows(t["id"], data)
        if not built:
            await show(cb, "⚠️ Natija rasmlari topilmadi. Natija (placement) ekranini ham yuboring.",
                       collect_kb(t["id"], len(imgs)))
            return
        rows, warn, players, new_roster = built
        if new_roster:
            ptsdb.set_roster(t["id"], new_roster)
        await state.set_state(None)
        await state.update_data(tid=t["id"], mnum=ptsdb.next_match_num(t["id"]), rows=rows, warn=warn,
                                players=players, replace=None, imgs=[])
        await show(cb, *confirm_view(await state.get_data()))
        return
    await cb.answer()


@router.message(StateFilter(PRO.collect), F.photo | (F.document & F.document.mime_type.startswith("image/")))
async def got_image(message: Message, state: FSMContext):
    d = await state.get_data()
    fid = message.photo[-1].file_id if message.photo else message.document.file_id
    imgs = list(d.get("imgs") or [])
    if len(imgs) >= MAX_IMAGES:
        await message.answer(f"Eng ko'pi bilan {MAX_IMAGES} ta rasm. «Tayyor» ni bosing.", reply_markup=collect_kb(d["tid"], len(imgs)))
        return
    imgs.append(fid)
    await state.update_data(imgs=imgs)
    await message.answer(f"📷 {len(imgs)} ta rasm qabul qilindi. Yana yuboring yoki «Tayyor» ni bosing.",
                         reply_markup=collect_kb(d["tid"], len(imgs)))
