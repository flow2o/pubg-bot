"""Natija (pts) hisoblagich: turnir ochish, jamoalar, o'yin natijalari, bonus/jarima, umumiy jadval.

Hammasi tugmalar bilan ishlaydi. Callback'lar `pt:` bilan boshlanadi.
Ranglar: yashil = tasdiqlash/saqlash/bonus, ko'k = tanlash/oldingi/keyingi, qizil = bekor/o'chirish/jarima.
"""
import asyncio
import logging
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, Message

import ptscalc
import ptsdb
import ptsrender
from common import BTN_PTS, NOT_SPECIAL, HostOnly, ibtn, is_admin
from slotparse import clean_team_name, parse_team_list

router = Router()
router.message.filter(HostOnly())
router.callback_query.filter(HostOnly())

MAX_SLOT = ptscalc.MAX_SLOT
RECOMMENDED_START = 3


class PT(StatesGroup):
    title = State()
    host = State()
    team_one = State()
    team_bulk = State()
    team_edit = State()
    match = State()
    kill_other = State()


# ---------- yordamchilar ----------

def B(text: str, data: str, style: str | None = None):
    return ibtn(text, style, callback_data=data)


def K(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def e(s) -> str:
    return escape(str(s))


async def show(cb: CallbackQuery, text: str, markup=None) -> None:
    """Xabarni tahrirlaydi, bo'lmasa (rasm xabari va h.k.) yangisini yuboradi."""
    try:
        await cb.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as err:
        if "not modified" in str(err).lower():
            return
        await cb.message.answer(text, reply_markup=markup)


async def out(ev, text: str, markup=None) -> None:
    if isinstance(ev, CallbackQuery):
        await show(ev, text, markup)
    else:
        await ev.answer(text, reply_markup=markup)


def own(uid: int, tid: int):
    t = ptsdb.get_tournament(tid)
    if t and (t["user_id"] == uid or is_admin(uid)):
        return t
    return None


def team_ctx(uid: int, team_id: int):
    team = ptsdb.get_team(team_id)
    if not team:
        return None, None
    t = own(uid, team["tid"])
    return (team, t) if t else (None, None)


def label(t, width: int = 28) -> str:
    return f"{t['slot']} · {t['name']}"[:width]


def as_dicts(rows) -> list[dict]:
    return [dict(r) for r in rows]


# ---------- yordam matnlari ----------

LEGEND = (
    "\n\n<b>Ranglar:</b>\n"
    "🟢 yashil: tasdiqlash, saqlash, bonus\n"
    "🔵 ko'k: tanlash, oldingi/keyingi, ochish\n"
    "🔴 qizil: bekor qilish, o'chirish, jarima\n"
    "⚪️ oddiy: orqaga, yordam"
)

HELP = {
    "home": (
        "<b>Natija hisoblash nima qiladi?</b>\n"
        "• <b>Yangi turnir</b>: kanal nomi va host nomini kiritib turnir ochasiz.\n"
        "• <b>Mening turnirlarim</b>: ochgan turnirlaringiz, davom ettirish yoki o'chirish." + LEGEND
    ),
    "tour": (
        "<b>Turnir menyusi</b>\n"
        "• <b>Jamoalar</b>: slotlarga jamoa nomlarini kiritish va tahrirlash.\n"
        "• <b>Yangi match</b>: o'yin natijasini (o'rin va kill) kiritish.\n"
        "• <b>Jadval</b>: umumiy natija rasmi va matni.\n"
        "• <b>Bonus/Jarima</b>: jamoaga +1...+20 yoki −1...−20 ochko.\n"
        "• <b>Matchlar</b>: kiritilgan o'yinni qayta kiritish yoki o'chirish.\n"
        "• <b>O'chirish</b>: butun turnirni o'chiradi (tasdiq so'raladi)." + LEGEND
    ),
    "teams": (
        "<b>Jamoalarni kiritish</b>\n"
        "• <b>Bittalab</b>: slot ketma-ket so'raladi, har biri tasdiqlanadi.\n"
        "• <b>Hammasini birdan</b>: ro'yxatni yuborasiz, bot nom va raqamni o'zi ajratadi.\n"
        "• <b>Oldingi/Keyingi</b>: slotlar orasida yurish.\n"
        "• Bir xil nom bo'lsa ogohlantiradi, tasdiqlansa oxiriga 2, 3 qo'shadi.\n"
        "• Odatda 1 va 2-slot bo'sh, shuning uchun 3-slotdan boshlanadi." + LEGEND
    ),
    "match": (
        "<b>O'yin natijasi</b>\n"
        "• Bot Top 1, Top 2, ... deb tartib bilan so'raydi.\n"
        "• Jamoani tugmadan tanlang yoki slot raqami/nomini yozing.\n"
        "• Keyin killar sonini tugmadan bosing (0-15), kattasi uchun «Boshqa son».\n"
        "• <b>Oldingi</b>: oxirgi kiritilganni bekor qiladi.\n"
        "• <b>Tugatish</b>: qolgan jamoalarni 0 kill bilan oxirgi o'rinlarga qo'yadi.\n"
        "• Ochko: Top1=10, Top2=6, Top3=5, Top4=4, Top5=3, Top6=2, Top7-8=1, qolgani 0. 1 kill = 1 ochko." + LEGEND
    ),
    "bonus": (
        "<b>Bonus va jarima</b>\n"
        "• Jamoani tanlang, keyin yashil (+) yoki qizil (−) tugmani bosing (1 dan 20 gacha).\n"
        "• Tezkor jarimalar: parashyut −10, samarez −10, samarez ob yurish −5.\n"
        "• <b>Oxirgisini bekor qilish</b>: eng so'nggi bonus/jarimani qaytaradi.\n"
        "• Bonus/jarima faqat jami ochkoga (TT) qo'shiladi." + LEGEND
    ),
}


# ---------- ko'rinishlar ----------

def home_view():
    text = (
        "<b>📊 Natija hisoblash</b>\n\n"
        "Turnir oching, jamoalarni kiriting, har o'yin natijasini tugmalar bilan kiriting. "
        "Ochkolarni bot o'zi hisoblaydi."
    )
    return text, K(
        [B("➕ Yangi turnir", "pt:new", "success")],
        [B("📂 Mening turnirlarim", "pt:list", "primary")],
        [B("ℹ️ Tugmalar nima qiladi?", "pt:help:home")],
    )


def list_view(uid: int):
    rows = ptsdb.list_tournaments(uid)
    if not rows:
        return "Hali turnir yo'q. «Yangi turnir» ni bosing.", K(
            [B("➕ Yangi turnir", "pt:new", "success")], [B("⬅️ Orqaga", "pt:home")]
        )
    kb = [[B(f"{r['title']} · {r['matches']} match"[:40], f"pt:open:{r['id']}", "primary")] for r in rows]
    kb.append([B("⬅️ Orqaga", "pt:home")])
    return "<b>Mening turnirlarim</b>\nOchish uchun tanlang:", K(*kb)


def tour_view(t, note: str = ""):
    n = len(ptsdb.teams(t["id"]))
    m = len(ptsdb.matches(t["id"]))
    text = (
        f"<b>{e(t['title'])}</b>\nHost: {e(t['host'])}\n\n"
        f"Jamoalar: <b>{n}</b>/{MAX_SLOT} · O'yinlar: <b>{m}</b>"
    )
    if n == 0:
        text += "\n\n👉 Avval jamoalarni kiriting."
    if note:
        text = note + "\n\n" + text
    tid = t["id"]
    return text, K(
        [B("👥 Jamoalar", f"pt:teams:{tid}", "primary"), B("▶️ Yangi match", f"pt:match:{tid}", "success")],
        [B("📊 Jadval", f"pt:table:{tid}", "primary"), B("🎁 Bonus/Jarima", f"pt:bonus:{tid}", "primary")],
        [B("✏️ Matchlar", f"pt:mlist:{tid}"), B("🗑 O'chirish", f"pt:del:{tid}", "danger")],
        [B("ℹ️ Yordam", "pt:help:tour"), B("⬅️ Orqaga", "pt:list")],
    )


def teams_view(tid: int, note: str = ""):
    teams = ptsdb.teams(tid)
    lines = "\n".join(f"{t['slot']} · {e(t['name'])}" for t in teams) or "Hali jamoa yo'q."
    text = f"<b>👥 Jamoalar</b> ({len(teams)}/{MAX_SLOT})\n\n{lines}"
    if note:
        text = note + "\n\n" + text
    return text, K(
        [B("➕ Bittalab qo'shish", f"pt:addone:{tid}", "success"),
         B("📋 Hammasini birdan", f"pt:addbulk:{tid}", "success")],
        [B("✏️ Tahrirlash", f"pt:tedit:{tid}", "primary")],
        [B("ℹ️ Yordam", "pt:help:teams"), B("⬅️ Orqaga", f"pt:open:{tid}")],
    )


def start_view(tid: int, mode: str):
    teams = ptsdb.teams(tid)
    text = (
        "<b>Qaysi slotdan boshlaymiz?</b>\n\n"
        "💡 Odatda <b>1 va 2-slot bo'sh</b> bo'ladi, shuning uchun <b>3-slotdan</b> boshlanadi. "
        "Ba'zan 1 yoki 2-slotdan boshlanishi mumkin."
    )
    row = [
        B("1", f"pt:ss:{tid}:{mode}:1", "primary"),
        B("2", f"pt:ss:{tid}:{mode}:2", "primary"),
        B("3 (tavsiya)", f"pt:ss:{tid}:{mode}:3", "success"),
    ]
    kb = [row]
    if teams:
        nxt = min(max(t["slot"] for t in teams) + 1, MAX_SLOT)
        kb.append([B(f"➡️ Davom ettirish ({nxt}-slot)", f"pt:ss:{tid}:{mode}:{nxt}", "primary")])
    kb.append([B("⬅️ Orqaga", f"pt:teams:{tid}")])
    return text, K(*kb)


# ---------- kirish ----------

@router.message(F.text == BTN_PTS)
async def open_home(message: Message, state: FSMContext):
    await state.clear()
    text, kb = home_view()
    await message.answer(text, reply_markup=kb)


# ---------- turnir ochish: nom -> tasdiq -> host -> tasdiq ----------

TITLE_PROMPT = "<b>1/2. Kanal (turnir) nomini yozing</b>\nMasalan: <code>WOXA scrims</code>"
HOST_PROMPT = "<b>2/2. Host nomini yozing</b>\nMasalan: <code>UZBEKISTAN20</code>"
CANCEL_KB = K([B("❌ Bekor qilish", "pt:home", "danger")])


@router.message(StateFilter(PT.title), NOT_SPECIAL)
async def got_title(message: Message, state: FSMContext):
    name = message.text.strip()[:60]
    if not name:
        return
    await state.update_data(pend=name)
    await message.answer(
        f"Kanal nomi: <b>{e(name)}</b>\nTo'g'rimi?",
        reply_markup=K(
            [B("✅ Tasdiqlash", "pt:okt", "success"), B("✏️ O'zgartirish", "pt:rdt", "primary")],
            [B("❌ Bekor qilish", "pt:home", "danger")],
        ),
    )


@router.message(StateFilter(PT.host), NOT_SPECIAL)
async def got_host(message: Message, state: FSMContext):
    name = message.text.strip()[:40]
    if not name:
        return
    await state.update_data(pend=name)
    await message.answer(
        f"Host nomi: <b>{e(name)}</b>\nTo'g'rimi?",
        reply_markup=K(
            [B("✅ Tasdiqlash", "pt:okh", "success"), B("✏️ O'zgartirish", "pt:rdh", "primary")],
            [B("❌ Bekor qilish", "pt:home", "danger")],
        ),
    )


# ---------- jamoa nomini bittalab kiritish ----------

def one_prompt(d: dict):
    ex = ptsdb.team_by_slot(d["tid"], d["slot"])
    text = f"<b>{d['slot']}-slot</b>: jamoa nomini yozing."
    if ex:
        text += f"\n(Hozir: {e(ex['name'])}. Yozsangiz almashtiriladi.)"
    return text, K(
        [B("⬅️ Oldingi slot", "pt:t1prev", "primary"), B("➡️ Keyingi slot", "pt:t1skip", "primary")],
        [B("🏁 Tugatish", "pt:t1done", "danger")],
    )


@router.message(StateFilter(PT.team_one), NOT_SPECIAL)
async def got_team_one(message: Message, state: FSMContext):
    d = await state.get_data()
    name = clean_team_name(message.text)
    if not name:
        await message.answer("Nom topilmadi. Jamoa nomini yozing.")
        return
    same = [t for t in ptsdb.teams(d["tid"]) if t["name"].lower() == name.lower() and t["slot"] != d["slot"]]
    await state.update_data(pend=name)
    if same:
        await message.answer(
            f"⚠️ <b>{e(name)}</b> nomli jamoa allaqachon bor ({same[0]['slot']}-slot).\n"
            "Xato yozmadingizmi? Rostdan ham ikkita bir xil nom bo'lsa, oxiriga 2 qo'shib qo'yaman.",
            reply_markup=K(
                [B("✏️ Tahrirlash", "pt:t1redo", "primary"), B("✅ Ha, ikkalasi ham bor", "pt:t1dup", "success")]
            ),
        )
        return
    await message.answer(
        f"{d['slot']}-slot: <b>{e(name)}</b>\nTo'g'rimi?",
        reply_markup=K(
            [B("✅ To'g'ri", "pt:t1ok", "success"), B("✏️ Tahrirlash", "pt:t1redo", "primary")],
            [B("⬅️ Oldingi slot", "pt:t1prev", "primary"), B("🏁 Tugatish", "pt:t1done", "danger")],
        ),
    )


# ---------- jamoalarni birdan kiritish ----------

BULK_PROMPT = (
    "📋 <b>Jamoalar ro'yxatini yuboring</b> (har qanday format).\n"
    "Raqam bo'lsa o'sha slotlar olinadi. Raqamsiz yozsangiz, {start}-slotdan tartib bilan qo'yiladi.\n"
    "@teglar va emojilar avtomatik olib tashlanadi."
)


def bulk_view(d: dict, note: str = ""):
    tid = d["tid"]
    pairs = [(int(s), n) for s, n in d["pairs"]]
    slots_new = {s for s, _ in pairs}
    others = [t for t in ptsdb.teams(tid) if t["slot"] not in slots_new]
    counts: dict[str, list[int]] = {}
    for s, n in pairs:
        counts.setdefault(n.lower(), []).append(s)
    for t in others:
        counts.setdefault(t["name"].lower(), []).append(t["slot"])
    dups = {k: v for k, v in counts.items() if len(v) > 1}
    lines = "\n".join(f"{s} · {e(n)}" for s, n in sorted(pairs))
    text = f"<b>Tekshiring: {len(pairs)} ta jamoa</b>\n\n{lines}"
    if not d.get("numbered"):
        text += f"\n\n(Raqamsiz ro'yxat: {d['start']}-slotdan tartib bilan qo'yildi.)"
    overwrite = [s for s, n in pairs if (x := ptsdb.team_by_slot(tid, s)) and x["name"] != n]
    if overwrite:
        text += "\n\n⚠️ Band slotlar almashtiriladi: " + ", ".join(str(s) for s in sorted(overwrite))
    if note:
        text = note + "\n\n" + text
    if dups and not d.get("dupok"):
        names = ", ".join(e(next(n for _, n in pairs if n.lower() == k)) for k in dups)
        text += (f"\n\n⚠️ <b>Takror nomlar:</b> {names}\nXato yozmadingizmi? Rostdan ham bir xil bo'lsa, "
                 "ikkinchisiga 2, uchinchisiga 3 qo'shaman.")
        kb = K(
            [B("✅ Ha, ikkalasi ham bor", "pt:bdup", "success"), B("✏️ Qayta yuborish", "pt:bredo", "primary")],
            [B("❌ Bekor qilish", f"pt:teams:{tid}", "danger")],
        )
    else:
        kb = K(
            [B("✅ Tasdiqlash", "pt:bok", "success"), B("✏️ Qayta yuborish", "pt:bredo", "primary")],
            [B("❌ Bekor qilish", f"pt:teams:{tid}", "danger")],
        )
    return text, kb


@router.message(StateFilter(PT.team_bulk), NOT_SPECIAL)
async def got_team_bulk(message: Message, state: FSMContext):
    d = await state.get_data()
    pairs, numbered = parse_team_list(message.text, d["start"])
    if not pairs:
        await message.answer("Jamoa nomlari topilmadi. Ro'yxatni qayta yuboring.")
        return
    bad = [s for s, _ in pairs if not 1 <= s <= MAX_SLOT]
    if bad:
        await message.answer(f"Slot raqami 1 dan {MAX_SLOT} gacha bo'lishi kerak (xato: {bad[0]}). Qayta yuboring.")
        return
    seen, twice = set(), []
    for s, _ in pairs:
        if s in seen:
            twice.append(s)
        seen.add(s)
    if twice:
        await message.answer(f"⚠️ {twice[0]}-slot ro'yxatda ikki marta uchraydi. Tuzatib qayta yuboring.")
        return
    await state.update_data(pairs=[[s, n] for s, n in pairs], numbered=numbered, dupok=False)
    text, kb = bulk_view(await state.get_data())
    await message.answer(text, reply_markup=kb)


# ---------- jamoa nomini tahrirlash ----------

@router.message(StateFilter(PT.team_edit), NOT_SPECIAL)
async def got_team_edit(message: Message, state: FSMContext):
    d = await state.get_data()
    team = ptsdb.get_team(d["team_id"])
    if not team:
        await state.clear()
        return
    name = clean_team_name(message.text)
    if not name:
        await message.answer("Nom topilmadi. Yangi nomni yozing.")
        return
    taken = {t["name"].lower() for t in ptsdb.teams(team["tid"]) if t["id"] != team["id"]}
    final = ptscalc.unique_name(name, taken)
    ptsdb.rename_team(team["id"], final)
    await state.clear()
    note = f"✅ Saqlandi: {team['slot']} · <b>{e(final)}</b>"
    if final != name:
        note += "\n(Bir xil nom bor edi, oxiriga raqam qo'shildi.)"
    text, kb = teams_view(team["tid"], note)
    await message.answer(text, reply_markup=kb)


# ---------- o'yin natijasi ----------

def pick_view(d: dict, note: str = ""):
    teams = ptsdb.teams(d["tid"])
    by = {t["id"]: t for t in teams}
    order = d["order"]
    remaining = [t for t in teams if t["id"] not in order]
    place = len(order) + 1
    text = (
        f"<b>Match {d['mnum']} · Top {place}</b> ({ptscalc.place_points(place)} ochko)\n"
        "Qaysi jamoa? Tugmani bosing yoki slot raqami / nomini yozing."
    )
    if order:
        recent = order[-6:]
        start = len(order) - len(recent) + 1
        text += "\n\n" + "\n".join(
            f"{start + i}. {e(by[tid_]['name'])} · {d['kills'].get(str(tid_), 0)} kill"
            for i, tid_ in enumerate(recent) if tid_ in by
        )
    if note:
        text = note + "\n\n" + text
    kb = []
    for i in range(0, len(remaining), 2):
        kb.append([B(label(t, 22), f"pt:mt:{t['id']}", "primary") for t in remaining[i:i + 2]])
    nav = []
    if order:
        nav.append(B("⬅️ Oldingi", "pt:mprev", "primary"))
    nav.append(B("🏁 Tugatish", "pt:mfin", "success"))
    kb.append(nav)
    kb.append([B("ℹ️ Yordam", "pt:help:match"), B("❌ Bekor qilish", "pt:mcancel", "danger")])
    return text, K(*kb)


def kill_view(d: dict, team):
    place = len(d["order"]) + 1
    text = (
        f"<b>Match {d['mnum']} · Top {place}</b>\n"
        f"{e(label(team, 40))}\n\nNechta kill qildi?"
    )
    nums = [B(str(n), f"pt:mk:{n}") for n in range(0, 16)]
    return text, K(
        nums[0:5], nums[5:10], nums[10:15],
        [nums[15], B("🔢 Boshqa son", "pt:mko", "primary")],
        [B("✏️ Jamoani o'zgartirish", "pt:mback", "primary")],
    )


async def finish_match(ev, state: FSMContext, d: dict):
    tid = d["tid"]
    entries = [(tid_, i + 1, int(d["kills"].get(str(tid_), 0))) for i, tid_ in enumerate(d["order"])]
    ptsdb.save_match(tid, d["mnum"], entries, d.get("replace"))
    await state.clear()
    teams = as_dicts(ptsdb.teams(tid))
    rows = ptscalc.match_rows(teams, [{"team_id": t, "place": p, "kills": k} for t, p, k in entries])
    lines = "\n".join(f"{r['place']:>2}. {r['name'][:18]:<18} {r['kills']:>2}k  {r['pts']:>2} pts" for r in rows)
    text = f"✅ <b>Match {d['mnum']} saqlandi</b>\n\n<pre>{escape(lines)}</pre>"
    await out(ev, text, K(
        [B("📊 Umumiy jadval", f"pt:table:{tid}", "success"), B("▶️ Keyingi match", f"pt:match:{tid}", "primary")],
        [B("⬅️ Turnir menyusi", f"pt:open:{tid}")],
    ))


async def record_kill(ev, state: FSMContext, n: int):
    d = await state.get_data()
    cur = d.get("cur")
    if cur is None or cur in d["order"]:
        await out(ev, "Jamoa tanlanmagan. Qaytadan tanlang.", K([B("⬅️ Tanlash", "pt:mback", "primary")]))
        return
    kills = dict(d["kills"])
    kills[str(cur)] = n
    await state.update_data(order=d["order"] + [cur], kills=kills, cur=None)
    d = await state.get_data()
    remaining = [t for t in ptsdb.teams(d["tid"]) if t["id"] not in d["order"]]
    if not remaining:
        await finish_match(ev, state, d)
        return
    text, kb = pick_view(d)
    await out(ev, text, kb)


@router.message(StateFilter(PT.kill_other), NOT_SPECIAL)
async def got_kill_text(message: Message, state: FSMContext):
    t = (message.text or "").strip()
    if not t.isdigit() or int(t) > 60:
        await message.answer("Faqat son yozing (0 dan 60 gacha).")
        return
    await state.set_state(PT.match)
    await record_kill(message, state, int(t))


@router.message(StateFilter(PT.match), NOT_SPECIAL)
async def got_team_search(message: Message, state: FSMContext):
    d = await state.get_data()
    q = (message.text or "").strip().lower()
    remaining = [t for t in ptsdb.teams(d["tid"]) if t["id"] not in d["order"]]
    if q.isdigit():
        found = [t for t in remaining if t["slot"] == int(q)]
    else:
        found = [t for t in remaining if q in t["name"].lower()]
    if not found:
        await message.answer("Topilmadi (yoki bu jamoa allaqachon kiritilgan). Boshqacha yozing yoki tugmadan tanlang.")
        return
    if len(found) == 1:
        await state.update_data(cur=found[0]["id"])
        text, kb = kill_view(await state.get_data(), found[0])
        await message.answer(text, reply_markup=kb)
        return
    await message.answer(
        "Bir nechta mos keldi, tanlang:",
        reply_markup=K(*[[B(label(t, 34), f"pt:mt:{t['id']}", "primary")] for t in found[:12]]),
    )


# ---------- bonus / jarima ----------

def bonus_teams_view(tid: int):
    teams = ptsdb.teams(tid)
    if not teams:
        return "Avval jamoalarni kiriting.", K([B("⬅️ Orqaga", f"pt:open:{tid}")])
    kb = []
    for i in range(0, len(teams), 2):
        row = []
        for t in teams[i:i + 2]:
            b = ptsdb.team_bonus(t["id"])
            row.append(B(label(t, 20) + (f" ({b:+d})" if b else ""), f"pt:bt:{t['id']}", "primary"))
        kb.append(row)
    kb.append([B("📜 Jurnal", f"pt:bl:{tid}"), B("ℹ️ Yordam", "pt:help:bonus")])
    kb.append([B("⬅️ Orqaga", f"pt:open:{tid}")])
    return "<b>🎁 Bonus / Jarima</b>\nQaysi jamoa uchun?", K(*kb)


def bonus_view(team):
    cur = ptsdb.team_bonus(team["id"])
    tid_ = team["id"]
    text = (
        f"<b>{e(label(team, 40))}</b>\n"
        f"Hozirgi bonus/jarima: <b>{cur:+d}</b>\n\n"
        "🟢 yashil = bonus (+), 🔴 qizil = jarima (−). Tugma bosilishi bilan saqlanadi."
    )
    plus = [B(f"+{n}", f"pt:ba:{tid_}:{n}", "success") for n in range(1, 21)]
    minus = [B(f"−{n}", f"pt:ba:{tid_}:-{n}", "danger") for n in range(1, 21)]
    kb = [plus[i:i + 5] for i in range(0, 20, 5)] + [minus[i:i + 5] for i in range(0, 20, 5)]
    kb += [
        [B("Parashyut −10", f"pt:bq:{tid_}:p", "danger")],
        [B("Samarez −10", f"pt:bq:{tid_}:s", "danger")],
        [B("Samarez ob yurish −5", f"pt:bq:{tid_}:o", "danger")],
        [B("↩️ Oxirgisini bekor qilish", f"pt:bu:{tid_}", "primary")],
        [B("⬅️ Jamoalar", f"pt:bonus:{team['tid']}")],
    ]
    return text, K(*kb)


QUICK = {"p": (-10, "parashyut"), "s": (-10, "samarez"), "o": (-5, "samarez ob yurish")}


# ---------- jadval ----------

def build_rows(tid: int):
    return ptscalc.standings(
        as_dicts(ptsdb.teams(tid)), as_dicts(ptsdb.all_results(tid)), as_dicts(ptsdb.adjusts(tid))
    )


def table_kb(tid: int):
    return K(
        [B("📄 Matn ko'rinishi", f"pt:text:{tid}", "primary"), B("🔄 Yangilash", f"pt:table:{tid}", "success")],
        [B("⬅️ Turnir menyusi", f"pt:open:{tid}")],
    )


# ---------- asosiy tugmalar ishlovchisi ----------

STALE = "Bu tugma eskirgan. Menyudan qaytadan boshlang."


@router.callback_query(F.data.startswith("pt:"))
async def pt_cb(cb: CallbackQuery, state: FSMContext):
    uid = cb.from_user.id
    parts = cb.data.split(":")
    act, a = parts[1], parts[2:]
    toast = None
    try:
        toast = await dispatch(cb, state, uid, act, a)
    except (ValueError, IndexError, KeyError):
        logging.exception("pts: noto'g'ri tugma ma'lumoti")
        toast = STALE
    await cb.answer(toast)


async def need(state: FSMContext, *keys):
    d = await state.get_data()
    return d if all(k in d for k in keys) else None


async def dispatch(cb: CallbackQuery, state: FSMContext, uid: int, act: str, a: list[str]):
    # ----- umumiy -----
    if act == "home":
        await state.clear()
        await show(cb, *home_view())
        return
    if act == "help":
        await cb.message.answer(HELP.get(a[0], HELP["home"]))
        return
    if act == "list":
        await state.clear()
        await show(cb, *list_view(uid))
        return

    # ----- turnir ochish -----
    if act == "new":
        await state.clear()
        await state.set_state(PT.title)
        await show(cb, TITLE_PROMPT, CANCEL_KB)
        return
    if act == "rdt":
        await state.set_state(PT.title)
        await show(cb, TITLE_PROMPT, CANCEL_KB)
        return
    if act == "okt":
        d = await need(state, "pend")
        if not d or not d["pend"]:
            return STALE
        await state.update_data(title=d["pend"], pend=None)
        await state.set_state(PT.host)
        await show(cb, f"✅ Kanal nomi: <b>{e(d['pend'])}</b>\n\n{HOST_PROMPT}", CANCEL_KB)
        return
    if act == "rdh":
        await state.set_state(PT.host)
        await show(cb, HOST_PROMPT, CANCEL_KB)
        return
    if act == "okh":
        d = await need(state, "pend", "title")
        if not d or not d["pend"]:
            return STALE
        tid = ptsdb.create_tournament(uid, d["title"], d["pend"])
        await state.clear()
        await show(cb, *tour_view(ptsdb.get_tournament(tid), "✅ Turnir ochildi! Endi jamoalarni kiriting."))
        return

    # ----- turnir -----
    if act == "open":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        await state.clear()
        await show(cb, *tour_view(t))
        return
    if act == "del":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        await show(cb, f"<b>{e(t['title'])}</b> turniri butunlay o'chirilsinmi? Qaytarib bo'lmaydi.",
                   K([B("✅ Ha, o'chirish", f"pt:delok:{t['id']}", "danger"), B("❌ Yo'q", f"pt:open:{t['id']}", "primary")]))
        return
    if act == "delok":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        ptsdb.delete_tournament(t["id"])
        await state.clear()
        await show(cb, *list_view(uid))
        return "O'chirildi"

    # ----- jamoalar -----
    if act in ("teams", "addone", "addbulk", "ss", "tedit", "te", "ten", "ted", "tedok"):
        return await teams_actions(cb, state, uid, act, a)
    if act in ("t1ok", "t1dup", "t1redo", "t1prev", "t1skip", "t1done", "bok", "bdup", "bredo"):
        return await team_flow_actions(cb, state, uid, act)

    # ----- o'yinlar -----
    if act in ("match", "mt", "mk", "mko", "mback", "mprev", "mfin", "mfinok", "mcancel",
               "mlist", "mo", "mre", "mdel", "mdelok"):
        return await match_actions(cb, state, uid, act, a)

    # ----- jadval -----
    if act == "table":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        rows = build_rows(t["id"])
        if not rows:
            return "Avval jamoalarni kiriting."
        m = len(ptsdb.matches(t["id"]))
        png = await asyncio.to_thread(ptsrender.render_image, t["title"], t["host"], rows)
        if png:
            await cb.message.answer_photo(
                BufferedInputFile(png, filename="standings.png"),
                caption=f"{e(t['title'])} · {m} ta o'yindan keyin",
                reply_markup=table_kb(t["id"]),
            )
        else:
            txt = ptscalc.text_table(t["title"], t["host"], rows)
            await cb.message.answer(f"<b>{e(t['title'])}</b>\n<pre>{escape(txt)}</pre>", reply_markup=table_kb(t["id"]))
        return
    if act == "text":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        txt = ptscalc.text_table(t["title"], t["host"], build_rows(t["id"]))
        await cb.message.answer(f"<b>{e(t['title'])}</b> · {e(t['host'])}\n<pre>{escape(txt)}</pre>")
        return

    # ----- bonus / jarima -----
    if act == "bonus":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        await state.clear()
        await show(cb, *bonus_teams_view(t["id"]))
        return
    if act == "bt":
        team, t = team_ctx(uid, int(a[0]))
        if not team:
            return STALE
        await show(cb, *bonus_view(team))
        return
    if act in ("ba", "bq"):
        team, t = team_ctx(uid, int(a[0]))
        if not team:
            return STALE
        if act == "ba":
            delta = int(a[1])
            if delta == 0 or abs(delta) > 20:
                return STALE
            note = "bonus" if delta > 0 else "jarima"
        else:
            delta, note = QUICK[a[1]]
        ptsdb.add_adjust(t["id"], team["id"], delta, note)
        await show(cb, *bonus_view(team))
        return f"Saqlandi: {delta:+d}"
    if act == "bu":
        team, t = team_ctx(uid, int(a[0]))
        if not team:
            return STALE
        last = ptsdb.last_adjust(team["id"])
        if not last:
            return "Bekor qilinadigan narsa yo'q."
        ptsdb.delete_adjust(last["id"])
        await show(cb, *bonus_view(team))
        return f"Bekor qilindi: {last['delta']:+d}"
    if act == "bl":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        rows = ptsdb.recent_adjusts(t["id"])
        lines = "\n".join(
            f"{r['delta']:+d} · {e(label(r, 30))}" + (f" · {e(r['note'])}" if r["note"] else "") for r in rows
        ) or "Hali bonus/jarima yo'q."
        await show(cb, f"<b>📜 Bonus/Jarima jurnali</b> (oxirgi 15 ta)\n\n{lines}",
                   K([B("⬅️ Orqaga", f"pt:bonus:{t['id']}")]))
        return

    return STALE


# ---------- jamoalar: tugmalar ----------

async def teams_actions(cb, state, uid, act, a):
    if act == "teams":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        await state.clear()
        await show(cb, *teams_view(t["id"]))
        return
    if act in ("addone", "addbulk"):
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        await state.clear()
        await show(cb, *start_view(t["id"], "o" if act == "addone" else "b"))
        return
    if act == "ss":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        mode, slot = a[1], int(a[2])
        if not 1 <= slot <= MAX_SLOT:
            return STALE
        if mode == "o":
            await state.set_state(PT.team_one)
            await state.update_data(tid=t["id"], slot=slot, pend=None)
            await show(cb, *one_prompt(await state.get_data()))
        else:
            await state.set_state(PT.team_bulk)
            await state.update_data(tid=t["id"], start=slot, pairs=None, dupok=False)
            await show(cb, BULK_PROMPT.format(start=slot), K([B("⬅️ Orqaga", f"pt:teams:{t['id']}")]))
        return
    if act == "tedit":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        teams = ptsdb.teams(t["id"])
        if not teams:
            return "Hali jamoa yo'q."
        kb = [[B(label(x, 22), f"pt:te:{x['id']}", "primary") for x in teams[i:i + 2]] for i in range(0, len(teams), 2)]
        kb.append([B("⬅️ Orqaga", f"pt:teams:{t['id']}")])
        await show(cb, "<b>✏️ Qaysi jamoani tahrirlaymiz?</b>", K(*kb))
        return
    team, t = team_ctx(uid, int(a[0]))
    if not team:
        return STALE
    if act == "te":
        await show(cb, f"<b>{e(label(team, 40))}</b>", K(
            [B("✏️ Nomini o'zgartirish", f"pt:ten:{team['id']}", "primary")],
            [B("🗑 Jamoani o'chirish", f"pt:ted:{team['id']}", "danger")],
            [B("⬅️ Orqaga", f"pt:tedit:{t['id']}")],
        ))
        return
    if act == "ten":
        await state.set_state(PT.team_edit)
        await state.update_data(team_id=team["id"])
        await show(cb, f"<b>{team['slot']}-slot</b>: yangi nomni yozing.\n(Hozir: {e(team['name'])})",
                   K([B("❌ Bekor qilish", f"pt:te:{team['id']}", "danger")]))
        return
    if act == "ted":
        await show(cb, f"<b>{e(label(team, 40))}</b> o'chirilsinmi? Uning o'yin natijalari va bonuslari ham o'chadi.",
                   K([B("✅ Ha, o'chirish", f"pt:tedok:{team['id']}", "danger"),
                      B("❌ Yo'q", f"pt:te:{team['id']}", "primary")]))
        return
    if act == "tedok":
        ptsdb.delete_team(team["id"])
        await show(cb, *teams_view(t["id"], "🗑 O'chirildi."))
        return


async def team_flow_actions(cb, state, uid, act):
    d = await state.get_data()
    if act.startswith("t1"):
        if "tid" not in d or "slot" not in d or not own(uid, d["tid"]):
            return STALE
        tid, slot = d["tid"], d["slot"]

        async def save(name: str):
            ptsdb.set_team(tid, slot, name)
            await state.update_data(slot=slot + 1, pend=None)
            await show(cb, f"✅ {slot}-slot: <b>{e(name)}</b> saqlandi")
            nd = await state.get_data()
            if nd["slot"] > MAX_SLOT:
                await state.clear()
                text, kb = teams_view(tid, f"🏁 {MAX_SLOT} ta slot to'ldi.")
                await cb.message.answer(text, reply_markup=kb)
            else:
                text, kb = one_prompt(nd)
                await cb.message.answer(text, reply_markup=kb)

        if act == "t1ok":
            if not d.get("pend"):
                return STALE
            await save(d["pend"])
        elif act == "t1dup":
            if not d.get("pend"):
                return STALE
            taken = {t["name"].lower() for t in ptsdb.teams(tid) if t["slot"] != slot}
            await save(ptscalc.unique_name(d["pend"], taken))
        elif act == "t1redo":
            await state.update_data(pend=None)
            await show(cb, *one_prompt(d))
        elif act in ("t1prev", "t1skip"):
            new = max(1, slot - 1) if act == "t1prev" else min(MAX_SLOT, slot + 1)
            await state.update_data(slot=new, pend=None)
            await show(cb, *one_prompt(await state.get_data()))
        elif act == "t1done":
            await state.clear()
            await show(cb, *teams_view(tid))
        return

    # birdan kiritish
    if "tid" not in d or not own(uid, d["tid"]):
        return STALE
    if act == "bredo":
        await state.set_state(PT.team_bulk)
        await show(cb, BULK_PROMPT.format(start=d.get("start", RECOMMENDED_START)),
                   K([B("⬅️ Orqaga", f"pt:teams:{d['tid']}")]))
        return
    if not d.get("pairs"):
        return STALE
    if act == "bdup":
        pairs = [(int(s), n) for s, n in d["pairs"]]
        slots_new = {s for s, _ in pairs}
        taken = {t["name"].lower() for t in ptsdb.teams(d["tid"]) if t["slot"] not in slots_new}
        fixed = []
        for s, n in sorted(pairs):
            u = ptscalc.unique_name(n, taken)
            taken.add(u.lower())
            fixed.append([s, u])
        await state.update_data(pairs=fixed, dupok=True)
        await show(cb, *bulk_view(await state.get_data(), "Takror nomlarga raqam qo'shildi."))
        return
    if act == "bok":
        for s, n in d["pairs"]:
            ptsdb.set_team(d["tid"], int(s), n)
        count = len(d["pairs"])
        await state.clear()
        await show(cb, *teams_view(d["tid"], f"✅ {count} ta jamoa saqlandi."))
        return


# ---------- o'yinlar: tugmalar ----------

async def match_actions(cb, state, uid, act, a):
    if act == "match":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        teams = ptsdb.teams(t["id"])
        if len(teams) < 2:
            return "Avval kamida 2 ta jamoa kiriting."
        await state.clear()
        await state.set_state(PT.match)
        await state.update_data(tid=t["id"], mnum=ptsdb.next_match_num(t["id"]), order=[], kills={},
                                cur=None, replace=None)
        await show(cb, *pick_view(await state.get_data()))
        return
    if act == "mre":
        m = ptsdb.get_match(int(a[0]))
        t = own(uid, m["tid"]) if m else None
        if not t:
            return STALE
        await state.clear()
        await state.set_state(PT.match)
        await state.update_data(tid=t["id"], mnum=m["num"], order=[], kills={}, cur=None, replace=m["id"])
        await show(cb, *pick_view(await state.get_data(), "🔁 Bu o'yin natijasi qaytadan kiritiladi."))
        return
    if act == "mlist":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        ms = ptsdb.matches(t["id"])
        if not ms:
            return "Hali o'yin kiritilmagan."
        kb = [[B(f"Match {m['num']}", f"pt:mo:{m['id']}", "primary") for m in ms[i:i + 3]] for i in range(0, len(ms), 3)]
        kb.append([B("⬅️ Orqaga", f"pt:open:{t['id']}")])
        await show(cb, "<b>✏️ Qaysi o'yinni ko'ramiz?</b>", K(*kb))
        return
    if act in ("mo", "mdel", "mdelok"):
        m = ptsdb.get_match(int(a[0]))
        t = own(uid, m["tid"]) if m else None
        if not t:
            return STALE
        if act == "mo":
            teams = as_dicts(ptsdb.teams(t["id"]))
            rows = ptscalc.match_rows(teams, as_dicts(ptsdb.match_results(m["id"])))
            lines = "\n".join(f"{r['place']:>2}. {r['name'][:18]:<18} {r['kills']:>2}k  {r['pts']:>2} pts" for r in rows)
            await show(cb, f"<b>Match {m['num']}</b>\n\n<pre>{escape(lines)}</pre>", K(
                [B("🔁 Qayta kiritish", f"pt:mre:{m['id']}", "primary"),
                 B("🗑 O'chirish", f"pt:mdel:{m['id']}", "danger")],
                [B("⬅️ Orqaga", f"pt:mlist:{t['id']}")],
            ))
        elif act == "mdel":
            await show(cb, f"<b>Match {m['num']}</b> o'chirilsinmi?", K(
                [B("✅ Ha, o'chirish", f"pt:mdelok:{m['id']}", "danger"), B("❌ Yo'q", f"pt:mo:{m['id']}", "primary")]))
        else:
            ptsdb.delete_match(m["id"])
            await show(cb, *tour_view(t, f"🗑 Match {m['num']} o'chirildi."))
        return

    # quyidagilar kiritish jarayonida
    d = await need(state, "tid", "order", "kills", "mnum")
    if not d or not own(uid, d["tid"]):
        return STALE
    if act == "mcancel":
        t = own(uid, d["tid"])
        await state.clear()
        await show(cb, *tour_view(t, "❌ O'yin kiritish bekor qilindi."))
        return
    if act == "mt":
        team_id = int(a[0])
        team = ptsdb.get_team(team_id)
        if not team or team["tid"] != d["tid"]:
            return STALE
        if team_id in d["order"]:
            return "Bu jamoa allaqachon kiritilgan."
        await state.set_state(PT.match)
        await state.update_data(cur=team_id)
        await show(cb, *kill_view(await state.get_data(), team))
        return
    if act == "mk":
        await record_kill(cb, state, int(a[0]))
        return
    if act == "mko":
        if d.get("cur") is None:
            return STALE
        await state.set_state(PT.kill_other)
        await show(cb, "Killar sonini yozing (0 dan 60 gacha):",
                   K([B("⬅️ Orqaga", "pt:mback", "primary")]))
        return
    if act == "mback":
        await state.set_state(PT.match)
        await state.update_data(cur=None)
        await show(cb, *pick_view(await state.get_data()))
        return
    if act == "mprev":
        if not d["order"]:
            return "Bekor qilinadigan narsa yo'q."
        last = d["order"][-1]
        kills = dict(d["kills"])
        kills.pop(str(last), None)
        await state.set_state(PT.match)
        await state.update_data(order=d["order"][:-1], kills=kills, cur=None)
        await show(cb, *pick_view(await state.get_data(), "↩️ Oxirgi kiritilgan bekor qilindi."))
        return
    if act == "mfin":
        remaining = [t for t in ptsdb.teams(d["tid"]) if t["id"] not in d["order"]]
        if not remaining:
            await finish_match(cb, state, d)
            return
        await show(cb, f"Qolgan <b>{len(remaining)}</b> ta jamoa 0 kill bilan oxirgi o'rinlarga "
                       "(slot tartibida) qo'yiladi. Davom etasizmi?",
                   K([B("✅ Ha, tugatish", "pt:mfinok", "success"), B("⬅️ Orqaga", "pt:mback", "primary")]))
        return
    if act == "mfinok":
        remaining = [t for t in ptsdb.teams(d["tid"]) if t["id"] not in d["order"]]
        kills = dict(d["kills"])
        order = list(d["order"])
        for t in remaining:
            order.append(t["id"])
            kills[str(t["id"])] = 0
        await state.update_data(order=order, kills=kills, cur=None)
        await finish_match(cb, state, await state.get_data())
        return
    return STALE
