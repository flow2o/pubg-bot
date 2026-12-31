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
from aiogram.types import (BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, KeyboardButton,
                           Message, ReplyKeyboardMarkup)

import db
import ptscalc
import activity
import ptsdb
import ptsrender
from common import (BTN_BACK, BTN_PTS, BTN_PTS_CALC, BTN_PTS_DESIGN, BTN_PTS_DL, BTN_PTS_REG, BTN_PTS_TOP, NOT_SPECIAL, REGLAMENT_URL,
                    HostOnly, ibtn, is_admin, rbtn)
from slotparse import clean_manual_name, clean_team_name, parse_team_list, team_key

router = Router()
router.message.filter(HostOnly())
router.callback_query.filter(HostOnly())

from datetime import date

from common import TZ
from datetime import datetime

PRO_NOTE = ("\n\n🎁 <b>PRO:</b> hozircha screenshot orqali rez (rasmdan avtomatik o'qish) "
            "hamma hostlar uchun <b>ochiq va bepul</b>.")


def pro_beta() -> bool:
    """Screenshot orqali rez bo'limi hamma hostlar uchun ochiqmi (admin paneldan yoqiladi/o'chiriladi). Standart: ochiq."""
    import botcfg
    return botcfg.cfg("pro_open", "1") == "1"


def set_pro_open(on: bool, admin_id: int | None = None) -> None:
    import botcfg
    botcfg.set_raw("cfg:pro_open", "1" if on else "0", admin_id)


def pro_allowed(uid: int) -> bool:
    return pro_beta() or is_admin(uid) or str(uid) in db.get_text("pro_users", "").split(",")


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
    fragger = State()
    reg = State()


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
        "• Keyin killar sonini tugmadan bosing (0-30), kattasi uchun «Boshqa son».\n"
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
    nxt = ptsdb.next_match_num(tid)
    return text, K(
        [B(f"▶️ Match {nxt}", f"pt:match:{tid}", "success")],
        [B("📸 Screenshot orqali rez va fraggers", f"pr:start:{tid}", "primary")],
        [B("👥 Jamoalar", f"pt:teams:{tid}", "primary"), B("📊 Jadval", f"pt:table:{tid}", "primary")],
        [B("🎁 Bonus/Jarima", f"pt:bonus:{tid}", "primary"), B("✏️ Matchlar", f"pt:mlist:{tid}", "primary")],
        [B("📜 Reglament", f"pt:reg:{tid}", "primary"), B(f"🎮 O'yinlar soni: {t['total']}", f"pt:total:{tid}")],
        [B("🔍 Audit va tarix", f"pt:audit:{tid}")],
        [B("🗑 O'chirish", f"pt:del:{tid}", "danger")],
        [B("⬅️ Orqaga", "pt:list")],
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
        [B("⬅️ Orqaga", f"pt:open:{tid}")],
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

def pts_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [rbtn(BTN_PTS_CALC, "success")],
            [rbtn(BTN_PTS_DL, "primary"), rbtn(BTN_PTS_TOP, "primary")],
            [rbtn(BTN_PTS_DESIGN, "primary"), rbtn(BTN_PTS_REG, "primary")],
            [KeyboardButton(text=BTN_BACK)],
        ],
        resize_keyboard=True,
    )


def beta_note() -> str:
    return PRO_NOTE if pro_beta() else ""


@router.message(F.text == BTN_PTS)
async def open_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "<b>📊 Natija hisoblash</b>\nPastdagi tugmalardan birini tanlang." + beta_note(), reply_markup=pts_kb())


@router.message(F.text == BTN_PTS_CALC)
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
        [B("🏁 Yakunlash", "pt:t1done", "success")],
    )


@router.message(StateFilter(PT.team_one), NOT_SPECIAL)
async def got_team_one(message: Message, state: FSMContext):
    d = await state.get_data()
    name = clean_team_name(message.text)
    if not name:
        await message.answer("Nom topilmadi. Jamoa nomini yozing.")
        return
    same = [t for t in ptsdb.teams(d["tid"]) if team_key(t["name"]) == team_key(name) and t["slot"] != d["slot"]]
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
    # tasdiqsiz: darrov saqlanadi, keyingi slot so'raladi
    tid, slot = d["tid"], d["slot"]
    ptsdb.set_team(tid, slot, name)
    await state.update_data(slot=slot + 1, pend=None)
    nd = await state.get_data()
    if nd["slot"] > MAX_SLOT:
        await state.clear()
        text, kb = teams_view(tid, f"✅ {slot}-slot: <b>{e(name)}</b>\n🏁 {MAX_SLOT} ta slot to'ldi.")
        await message.answer(text, reply_markup=kb)
        return
    text, kb = one_prompt(nd)
    await message.answer(f"✅ {slot}-slot: <b>{e(name)}</b>\n\n{text}", reply_markup=kb)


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
        counts.setdefault(team_key(n), []).append(s)
    for t in others:
        counts.setdefault(team_key(t["name"]), []).append(t["slot"])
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
        names = ", ".join(e(next(n for _, n in pairs if team_key(n) == k)) for k in dups
                          if any(team_key(n) == k for _, n in pairs))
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
    if "Takror nomlar" not in text:  # takror yo'q: tasdiqsiz saqlaymiz
        for s_, n_ in pairs:
            ptsdb.set_team(d["tid"], int(s_), n_)
        await state.clear()
        lines = "\n".join(f"{s_} · {e(n_)}" for s_, n_ in sorted(pairs))
        t2, kb2 = teams_view(d["tid"], f"✅ {len(pairs)} ta jamoa saqlandi:\n{lines}")
        await message.answer(t2, reply_markup=kb2)
        return
    await message.answer(text, reply_markup=kb)


# ---------- jamoa nomini tahrirlash ----------

@router.message(StateFilter(PT.team_edit), NOT_SPECIAL)
async def got_team_edit(message: Message, state: FSMContext):
    d = await state.get_data()
    team = ptsdb.get_team(d["team_id"])
    if not team:
        await state.clear()
        return
    name = clean_manual_name(message.text)
    if not name:
        await message.answer("Nom topilmadi. Yangi nomni yozing.")
        return
    taken = {t["name"].lower() for t in ptsdb.teams(team["tid"]) if t["id"] != team["id"]}
    final = ptscalc.unique_name(name, taken)
    ptsdb.record_name_fix(team["tid"], message.from_user.id, team["slot"], team["name"], final)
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
        f"<b>Match {d['mnum']} · Top {place}</b> ({ptscalc.place_points(place, rules_of(d['tid']))} ochko)\n"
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
    kb.append([B("❌ Bekor qilish", "pt:mcancel", "danger")])
    return text, K(*kb)


def kill_grid(prefix: str):
    """0 dan 30 gacha son tugmalari (6 tadan qator)."""
    nums = [B(str(n), f"{prefix}{n}") for n in range(0, 31)]
    return [nums[i:i + 6] for i in range(0, 31, 6)]


def kill_view(d: dict, team):
    place = len(d["order"]) + 1
    text = (
        f"<b>Match {d['mnum']} · Top {place}</b>\n"
        f"{e(label(team, 40))}\n\nNechta kill qildi?"
    )
    return text, K(*kill_grid("pt:mk:"), [B("🔢 Boshqa son", "pt:mko", "primary")],
                   [B("✏️ Jamoani o'zgartirish", "pt:mback", "primary")])


def rows_from(d: dict) -> list:
    """Qo'lda kiritilgan order/kills dan [[team_id, kills], ...] (qolgan jamoalar 0 kill bilan oxirga)."""
    order = list(d["order"])
    kills = dict(d["kills"])
    for t in ptsdb.teams(d["tid"]):
        if t["id"] not in order:
            order.append(t["id"])
            kills[str(t["id"])] = 0
    return [[tid_, int(kills.get(str(tid_), 0))] for tid_ in order]


def confirm_view(d: dict, note: str = ""):
    teams = {t["id"]: t for t in ptsdb.teams(d["tid"])}
    rows = d["rows"]
    lines, bad = [], False
    for i, (team_id, k) in enumerate(rows, 1):
        t = teams.get(team_id) if team_id is not None else None
        if t is None:
            bad = True
            lines.append(f"Top{i} — ❓ aniqlanmadi — {k} kill")
        else:
            lines.append(f"Top{i} — {t['slot']}-slot ({e(t['name'])}) — {k} kill")
    text = f"<b>Match {d['mnum']} natijasi</b>\n\n" + "\n".join(lines)
    if d.get("warn"):
        text += "\n\n⚠️ " + "\n⚠️ ".join(e(w) for w in d["warn"])
    if bad:
        text += "\n\n❗ Aniqlanmagan qatorlarni «Tahrirlash» orqali to'ldiring."
    else:
        text += "\n\nTo'g'rimi? Tasdiqlasangiz natija hisoblanib, rasm yuboriladi."
    if note:
        text = note + "\n\n" + text
    kb = []
    if not bad:
        kb.append([B("✅ Tasdiqlash va yuborish", "pt:mdone", "success")])
    kb.append([B("✏️ Tahrirlash", "pt:medit", "primary"), B("❌ Bekor qilish", "pt:mcancel", "danger")])
    return text, K(*kb)


def rules_of(tid: int) -> dict | None:
    import json
    raw = db.get_text(f"reg_{tid}", "")
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def reg_view(t):
    r = rules_of(t["id"]) or {}
    places = r.get("place") or list(ptscalc.PLACE_POINTS)
    kill = ptscalc.kill_point(r)
    lines = ", ".join(f"Top{i}={p}" for i, p in enumerate(places, 1))
    text = (f"<b>📜 Reglament · {e(t['title'])}</b>\n\n"
            f"O'rin ochkolari: {lines}, qolganlari 0\n1 kill = <b>{kill}</b> pts\n"
            f"Tie-break: {' > '.join(ptscalc.tie_break(r))}\n"
            f"{'(standart reglament)' if not r else '(o`zgartirilgan)'}\n\n"
            "Reglamentlar kanalida: @tournament_reglament")
    tid = t["id"]
    return text, K(
        [B("✏️ Ochkolarni o'zgartirish", f"pt:regedit:{tid}", "primary")],
        [B("↩️ Standart reglament", f"pt:regreset:{tid}", "success")],
        [ibtn("📢 Reglamentlar kanali", "primary", url=REGLAMENT_URL)],
        [B("⬅️ Orqaga", f"pt:open:{tid}")],
    )


def adjust_notes(tid: int) -> list[str]:
    """Jadval tagiga: «Jarima: TEAM −10 parashyut», «Bonus: TEAM +5»."""
    pen, bon = [], []
    for r in reversed(ptsdb.recent_adjusts(tid, 40)):
        who = (r["name"] or "")[:16]
        why = r["note"] if r["note"] not in ("bonus", "jarima", "") else ""
        item = f"{who} {r['delta']:+d}" + (f" {why}" if why else "")
        (pen if r["delta"] < 0 else bon).append(item)
    out = []
    if pen:
        out.append("Jarima: " + "; ".join(pen))
    if bon:
        out.append("Bonus: " + "; ".join(bon))
    return out


def design_of(uid: int) -> int:
    try:
        return int(db.get_text(f"pts_design_{uid}", "1"))
    except ValueError:
        return 1


def table_rows(tid: int, upto: int | None = None, only: int | None = None):
    teams = as_dicts(ptsdb.teams(tid))
    res = as_dicts(ptsdb.all_results(tid))
    if only is not None:
        return ptscalc.standings(teams, [r for r in res if r["num"] == only], [], rules_of(tid))
    if upto is not None:
        res = [r for r in res if r["num"] <= upto]
    return ptscalc.standings(teams, res, as_dicts(ptsdb.adjusts(tid)), rules_of(tid))


async def send_table(target, uid: int, t, upto: int | None = None, only: int | None = None, kb=None,
                     caption_extra: str = "") -> bool:
    """Jadval rasmini (yoki matnini) yuboradi. only=k: faqat shu o'yin; upto=k: 1..k umumiy."""
    rows = table_rows(t["id"], upto, only)
    if not rows:
        return False
    notes = [] if only is not None else adjust_notes(t["id"])
    if only is not None:
        label_ = f"MATCH {only}"
        shown = only
    else:
        shown = upto or len(ptsdb.matches(t["id"]))
        label_ = "OVERALL STANDINGS" if shown <= 1 else f"OVERALL · MATCH 1-{shown}"
    cap = f"{e(t['title'])} · {shown}/{t['total']}" if shown <= t["total"] else f"{e(t['title'])} · {shown}"
    if caption_extra:
        cap += "\n" + caption_extra
    file_row = [B("📎 Fayl sifatida (asl sifat)", f"pt:file:{t['id']}:{upto or 0}:{only or 0}", "primary")]
    if kb is None:
        kb = K(file_row)
    else:
        kb.inline_keyboard.insert(0, [btn for btn in file_row])
    png = await asyncio.to_thread(ptsrender.render_image, t["title"], t["host"], rows, label_, design_of(uid),
                                  notes)
    if png:
        await target.answer_photo(BufferedInputFile(png, filename="standings.png"), caption=cap, reply_markup=kb)
    else:
        txt = ptscalc.text_table(t["title"], t["host"], rows)
        await target.answer(f"<b>{cap}</b>\n<pre>{escape(txt)}</pre>", reply_markup=kb)
    return True


async def to_confirm(ev, state: FSMContext, d: dict):
    await state.update_data(rows=rows_from(d), warn=None)
    await out(ev, *confirm_view(await state.get_data()))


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
        await to_confirm(ev, state, d)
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
    kb.append([B("📜 Jurnal", f"pt:bl:{tid}")])
    kb.append([B("⬅️ Orqaga", f"pt:open:{tid}")])
    return "<b>🎁 Bonus / Jarima</b>\nQaysi jamoa uchun?", K(*kb)


def bonus_view(team, full: bool = False):
    cur = ptsdb.team_bonus(team["id"])
    tid_ = team["id"]
    text = (
        f"<b>{e(label(team, 40))}</b>\n"
        f"Hozirgi bonus/jarima: <b>{cur:+d}</b>\n\n"
        "🟢 yashil = bonus (+), 🔴 qizil = jarima (−). Tugma bosilishi bilan saqlanadi."
    )
    nums = (range(1, 21) if full else (1, 2, 5, 8, 10))
    plus = [B(f"+{n}", f"pt:ba:{tid_}:{n}", "success") for n in nums]
    minus = [B(f"−{n}", f"pt:ba:{tid_}:-{n}", "danger") for n in nums]
    step = 5
    kb = [plus[i:i + step] for i in range(0, len(plus), step)] + [minus[i:i + step] for i in range(0, len(minus), step)]
    kb += [
        [B("Parashyut −10", f"pt:bq:{tid_}:p", "danger")],
        [B("Samarez −10", f"pt:bq:{tid_}:s", "danger")],
        [B("Samarez ob yurish −5", f"pt:bq:{tid_}:o", "danger")],
    ]
    if not full:
        kb.append([B("➕ Boshqa son (1–20)", f"pt:bm:{tid_}", "primary")])
    kb += [
        [B("↩️ Oxirgisini bekor qilish", f"pt:bu:{tid_}", "primary")],
        [B("⬅️ Jamoalar", f"pt:bonus:{team['tid']}")],
    ]
    return text, K(*kb)


QUICK = {"p": (-10, "parashyut"), "s": (-10, "samarez"), "o": (-5, "samarez ob yurish")}


# ---------- jadval ----------

def build_rows(tid: int):
    return ptscalc.standings(
        as_dicts(ptsdb.teams(tid)), as_dicts(ptsdb.all_results(tid)), as_dicts(ptsdb.adjusts(tid)), rules_of(tid)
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
        activity.log(uid, "tournament", d["title"], str(tid))
        await state.clear()
        await show(cb, "✅ Turnir ochildi!\n\n<b>Bu qanday turnir?</b>\nNechta o'yin (carta) bo'ladi? "
                   "Rasm tagida «1/4» ko'rinishida yoziladi, «Rezni yuklab olish» ham shunga qarab chiqadi.",
                   K([B("3 carta", f"pt:tot:{tid}:3", "primary"), B("4 carta", f"pt:tot:{tid}:4", "primary")],
                     [B("5 carta (final)", f"pt:tot:{tid}:5", "success"), B("Boshqa son", f"pt:total:{tid}")]))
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

    if act == "audit":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        await show(cb, *audit_view(t))
        return

    # ----- jamoalar -----
    if act in ("teams", "addone", "addbulk", "ss", "tedit", "te", "ten", "ted", "tedok"):
        return await teams_actions(cb, state, uid, act, a)
    if act in ("t1ok", "t1dup", "t1redo", "t1prev", "t1skip", "t1done", "bok", "bdup", "bredo"):
        return await team_flow_actions(cb, state, uid, act)

    # ----- o'yinlar -----
    if act in ("match", "mt", "mk", "mko", "mback", "mprev", "mfin", "mfinok", "mcancel",
               "mlist", "mo", "mshots", "mre", "mdel", "mdelok", "mrow", "mconf", "medit", "me", "mx", "my", "mdone"):
        return await match_actions(cb, state, uid, act, a)
    if act in ("dl", "dlm", "dlg", "file", "reg", "regedit", "regreset", "top", "tf", "tfm", "dz", "dzs", "total", "tot", "tp"):
        return await extra_actions(cb, state, uid, act, a)

    # ----- jadval -----
    if act == "table":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        if not await send_table(cb.message, uid, t, kb=table_kb(t["id"])):
            return "Avval jamoalarni kiriting."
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
    if act == "bm":
        team, t = team_ctx(uid, int(a[0]))
        if not team:
            return STALE
        await show(cb, *bonus_view(team, True))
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
    if act in ("mo", "mshots", "mdel", "mdelok", "mrow"):
        m = ptsdb.get_match(int(a[0]))
        t = own(uid, m["tid"]) if m else None
        if not t:
            return STALE
        if act == "mshots":
            srcs = ptsdb.shot_sources(t["id"], m["num"])
            if not srcs:
                return "Bu matchning original rasmlari saqlanmagan."
            for n, s in enumerate(srcs, 1):
                send = cb.message.answer_photo if s["kind"] == "photo" else cb.message.answer_document
                try:
                    await send(s["file_id"], caption=f"Match {m['num']} · original {n}/{len(srcs)}")
                except TelegramBadRequest:
                    await cb.message.answer(f"{n}-rasmni Telegram'dan olib bo'lmadi.")
            return
        if act == "mo":
            teams = as_dicts(ptsdb.teams(t["id"]))
            rows = ptscalc.match_rows(teams, as_dicts(ptsdb.match_results(m["id"])), rules_of(t["id"]))
            lines = "\n".join(f"{r['place']:>2}. {r['name'][:18]:<18} {r['kills']:>2}k  {r['pts']:>2} pts" for r in rows)
            await show(cb, f"<b>Match {m['num']}</b>\n\n<pre>{escape(lines)}</pre>", K(
                [B("✏️ Qatorni tahrirlash", f"pt:mrow:{m['id']}", "success")],
                [B("🖼 Original rasmlar", f"pt:mshots:{m['id']}")],
                [B("🔁 Qayta kiritish", f"pt:mre:{m['id']}", "primary"),
                 B("🗑 O'chirish", f"pt:mdel:{m['id']}", "danger")],
                [B("⬅️ Orqaga", f"pt:mlist:{t['id']}")],
            ))
        elif act == "mrow":
            await state.clear()
            await state.update_data(
                tid=t["id"], mnum=m["num"], order=[], kills={}, replace=m["id"], players=None, warn=None,
                rows=[[r["team_id"], r["kills"]] for r in ptsdb.match_results(m["id"])])
            await show(cb, *confirm_view(await state.get_data(),
                                         "✏️ Tuzatmoqchi bo'lgan o'rinni «Tahrirlash» orqali tanlang."))
        elif act == "mdel":
            await show(cb, f"<b>Match {m['num']}</b> o'chirilsinmi?", K(
                [B("✅ Ha, o'chirish", f"pt:mdelok:{m['id']}", "danger"), B("❌ Yo'q", f"pt:mo:{m['id']}", "primary")]))
        else:
            ptsdb.delete_match(m["id"])
            await show(cb, *tour_view(t, f"🗑 Match {m['num']} o'chirildi."))
        return

    if act in ("mconf", "medit", "me", "mx", "my", "mdone"):
        return await confirm_actions(cb, state, uid, act, a)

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
        await to_confirm(cb, state, d)
        return
    return STALE


# ---------- natijani tasdiqlash va tahrirlash (qo'lda ham, PRO ham) ----------

async def confirm_actions(cb, state, uid, act, a):
    d = await need(state, "tid", "rows", "mnum")
    t = own(uid, d["tid"]) if d else None
    if not t:
        return STALE
    rows = [list(r) for r in d["rows"]]
    if act == "mconf":
        await show(cb, *confirm_view(d))
        return
    if act == "medit":
        btns = [B(f"Top{i}", f"pt:me:{i - 1}", "primary" if r[0] is not None else "danger")
                for i, r in enumerate(rows, 1)]
        kb = [btns[i:i + 5] for i in range(0, len(btns), 5)] + [[B("⬅️ Orqaga", "pt:mconf")]]
        await show(cb, "<b>✏️ Qaysi o'rinni tuzatamiz?</b>\n🔴 qizil = aniqlanmagan", K(*kb))
        return
    if act == "me":
        i = int(a[0])
        teams = ptsdb.teams(t["id"])
        cur = rows[i][0]
        kb = []
        for k in range(0, len(teams), 2):
            kb.append([B(("✅ " if x["id"] == cur else "") + label(x, 22), f"pt:mx:{i}:{x['id']}", "primary")
                       for x in teams[k:k + 2]])
        kb.append([B("⬅️ Orqaga", "pt:medit")])
        await show(cb, f"<b>Top{i + 1}</b> qaysi jamoa?", K(*kb))
        return
    if act == "mx":
        i, team_id = int(a[0]), int(a[1])
        team = ptsdb.get_team(team_id)
        if not team or team["tid"] != t["id"]:
            return STALE
        old = rows[i][0]
        for r in rows:  # bu jamoa boshqa o'rinda bo'lsa, o'rinlarni almashtiramiz
            if r[0] == team_id and r is not rows[i]:
                r[0] = old
        rows[i][0] = team_id
        await state.update_data(rows=rows)
        await show(cb, f"<b>Top{i + 1}</b> · {e(label(team, 40))}\n\nNechta kill qildi? (hozir: {rows[i][1]})",
                   K(*kill_grid(f"pt:my:{i}:"), [B("⬅️ Kill o'zgarmasin", "pt:mconf", "primary")]))
        return
    if act == "my":
        i, n = int(a[0]), int(a[1])
        rows[i][1] = n
        await state.update_data(rows=rows)
        await show(cb, *confirm_view(await state.get_data(), "✏️ O'zgartirildi."))
        return
    if act == "mdone":
        ids = [r[0] for r in rows]
        if None in ids or len(set(ids)) != len(ids):
            return "Aniqlanmagan yoki takror jamoa bor. Tahrirlang."
        entries = [(r[0], i + 1, int(r[1])) for i, r in enumerate(rows)]
        old = ({r["team_id"]: (r["place"], r["kills"]) for r in ptsdb.match_results(d["replace"])}
               if d.get("replace") else {})
        try:
            mid = ptsdb.save_match(t["id"], d["mnum"], entries, d.get("replace"), actor_id=uid)
        except ValueError as err:
            return f"Saqlanmadi: {err}"
        if old:
            _audit_manual(t["id"], mid, uid, old, entries)
        activity.log(t["user_id"], "pts", f"{t['title']} · match {d['mnum']}", str(t["id"]))
        if d.get("players"):
            by = {x["id"]: x["slot"] for x in ptsdb.teams(t["id"])}
            ptsdb.set_players(t["id"], d["mnum"], [
                (by.get(p[0], 0), p[1], int(p[2])) for p in d["players"] if p[2] is not None])
        await state.clear()
        t = ptsdb.get_tournament(t["id"])
        await show(cb, f"✅ <b>Match {d['mnum']} saqlandi.</b> Rasm yuborilmoqda…")
        await send_table(cb.message, uid, t, upto=d["mnum"], kb=None)
        await cb.message.answer(
            f"Match {d['mnum']} natijasi hisobga qo'shildi.",
            reply_markup=K(
                [B(f"▶️ Match {ptsdb.next_match_num(t['id'])}", f"pt:match:{t['id']}", "success")],
                [B("📥 Yuklab olish", f"pt:dl:{t['id']}", "primary"), B("⬅️ Turnir menyusi", f"pt:open:{t['id']}")],
            ))
        return
    return STALE


def _audit_manual(tid: int, mid: int, uid: int, old: dict, entries) -> None:
    """Tasdiqlangan matchni qo'lda o'zgartirish tarixi (eski -> yangi)."""
    try:
        from esports_db import record_result_edit
        for team_id, place, kills in entries:
            before = old.get(team_id, (None, None))
            for field, a, b in (("place", before[0], place), ("kills", before[1], kills)):
                if a != b:
                    record_result_edit(tid, mid, uid, f"team_id={team_id}.{field}", a, b, "manual")
    except Exception:
        logging.exception("qo'lda tahrir tarixi yozilmadi: tid=%s", tid)


def audit_view(t):
    problems = ptsdb.audit_tournament(t["id"])
    lines = "\n".join("⚠️ " + e(x) for x in problems[:20]) or "✅ Nomuvofiqlik topilmadi."
    hist = "\n".join(
        f"{e(r['created_at'][5:16])} · {e(r['field_path'])}: {e(r['old_value'])} → {e(r['new_value'])}"
        for r in ptsdb.correction_history(t["id"], 12)) or "Hali yo'q."
    rv = ptsdb.rules_version(t["id"])
    text = (f"<b>🔍 Audit · {e(t['title'])}</b>\n\n{lines}\n\n<b>Qo'lda tuzatishlar (UTC):</b>\n{hist}\n\n"
            f"Reglament versiyasi: {rv or 'standart'}\nJadval kodi: <code>{ptsdb.fingerprint(t['id'])}</code>")
    return text[:4000], K([B("⬅️ Orqaga", f"pt:open:{t['id']}")])


# ---------- yuklab olish, Top Fraggers, dizaynlar, o'yinlar soni ----------

def tour_picker(uid: int, nxt: str, title: str):
    rows = ptsdb.list_tournaments(uid)
    if not rows:
        return None, "Hali turnir yo'q. Avval «PTS CALCULATOR / REZ HISOBLASH» orqali turnir oching."
    if len(rows) == 1:
        return rows[0]["id"], None
    kb = [[B(f"{r['title']} · {r['matches']} match"[:40], f"pt:{nxt}:{r['id']}", "primary")] for r in rows]
    return None, (f"<b>{title}</b>\nQaysi turnir?", K(*kb))


def dl_view(t):
    tid = t["id"]
    ms = {m["num"]: m for m in ptsdb.matches(tid)}
    n = max(int(t["total"] or 1), max(ms, default=0))
    btns = [B(f"Match {i}", f"pt:dlm:{tid}:{i}" if i in ms else "pt:dlm:0:0", "primary" if i in ms else None)
            for i in range(1, n + 1)]
    kb = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    return (f"<b>📥 {e(t['title'])}</b>\nSizga nechinchi carta rezi kerak?",
            K(*kb, [B("⬅️ Turnir menyusi", f"pt:open:{tid}")]))


async def extra_actions(cb, state, uid, act, a):
    if act == "dl":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        await show(cb, *dl_view(t))
        return
    if act == "dlm":
        tid, num = int(a[0]), int(a[1])
        t = own(uid, tid) if tid else None
        if not t:
            return "Bu match hali kiritilmagan."
        kb = [[B(f"📥 Faqat {num}-cartani yuklash", f"pt:dlg:{tid}:{num}:o", "primary")]]
        if num > 1:
            kb.append([B(f"📥 Umumiy qilib (1–{num} carta)", f"pt:dlg:{tid}:{num}:c", "success")])
        kb.append([B("⬅️ Orqaga", f"pt:dl:{tid}")])
        await show(cb, f"<b>Match {num}</b>. Qaysi ko'rinishda?", K(*kb))
        return
    if act == "dlg":
        t = own(uid, int(a[0]))
        num, mode = int(a[1]), a[2]
        if not t:
            return STALE
        m = next((x for x in ptsdb.matches(t["id"]) if x["num"] == num), None)
        if not m:
            return "Bu match topilmadi."
        kb = K(
            [B("✏️ Tahrirlash", f"pt:mo:{m['id']}", "primary"), B("🎁 Bonus/Jarima", f"pt:bonus:{t['id']}", "primary")],
            [B("🗑 O'chirish", f"pt:mdel:{m['id']}", "danger"), B("⬅️ Orqaga", f"pt:dl:{t['id']}")],
        )
        if mode == "o":
            await send_table(cb.message, uid, t, only=num, kb=kb)
        else:
            await send_table(cb.message, uid, t, upto=num, kb=kb)
        return
    if act in ("reg", "regedit", "regreset"):
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        if act == "regreset":
            ptsdb.save_ruleset(t["id"], uid, {"place": [10, 6, 5, 4, 3, 2, 1, 1], "kill": 1})
            await state.clear()
            await show(cb, *reg_view(t))
            return "Standart reglament qaytarildi"
        if act == "regedit":
            await state.set_state(PT.reg)
            await state.update_data(tid=t["id"])
            await show(cb, "✏️ <b>O'rin ochkolarini yozing</b> (probel yoki vergul bilan, 1-o'rindan boshlab).\n"
                           "Masalan: <code>10 6 5 4 3 2 1 1</code>\n"
                           "Kill ochkosini o'zgartirish uchun 2-qatorga raqam yozing (masalan <code>1</code>).\n"
                           "Ixtiyoriy 3-qator, tie-break: <code>total wins placement last_match</code>",
                       K([B("⬅️ Orqaga", f"pt:reg:{t['id']}")]))
            return
        await state.clear()
        await show(cb, *reg_view(t))
        return
    if act == "file":
        t = own(uid, int(a[0]))
        upto, only = int(a[1]) or None, int(a[2]) or None
        if not t:
            return STALE
        rows = table_rows(t["id"], upto, only)
        if not rows:
            return "Ma'lumot yo'q."
        label_ = f"MATCH {only}" if only else ("OVERALL STANDINGS" if not upto or upto <= 1 else f"OVERALL · MATCH 1-{upto}")
        png = await asyncio.to_thread(ptsrender.render_image, t["title"], t["host"], rows, label_, design_of(uid),
                                      [] if only else adjust_notes(t["id"]))
        if not png:
            return "Rasm yaratib bo'lmadi."
        await cb.message.answer_document(BufferedInputFile(png, filename=f"{t['title'][:30]}.png"))
        return
    if act == "total":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        btns = [B(str(n), f"pt:tot:{t['id']}:{n}", "success" if n == t["total"] else "primary") for n in range(1, 9)]
        await show(cb, "<b>🎮 Turnirda nechta o'yin (carta) bo'ladi?</b>\nRasm tagida «1/4» ko'rinishida yoziladi.",
                   K(btns[:4], btns[4:], [B("⬅️ Orqaga", f"pt:open:{t['id']}")]))
        return
    if act == "tot":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        ptsdb.set_total(t["id"], int(a[1]))
        await show(cb, *tour_view(ptsdb.get_tournament(t["id"]),
                                  f"✅ O'yinlar soni: {a[1]}" + ("\n👉 Endi jamoalarni kiriting." if not ptsdb.teams(t["id"]) else "")))
        return
    if act == "top":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        await state.clear()
        await show(cb, *top_view(t))
        return
    if act == "tf":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        n = int(a[1])
        players = [(r["name"], r["kills"]) for r in ptsdb.top_fraggers(t["id"], n)]
        if not players:
            return "Hali o'yinchi killari yo'q."
        png = await asyncio.to_thread(ptsrender.render_fraggers, t["title"], t["host"], players, design_of(uid))
        if png:
            await cb.message.answer_photo(BufferedInputFile(png, filename="fraggers.png"),
                                          caption=f"{e(t['title'])} · Top {len(players)} fraggers")
        else:
            await cb.message.answer("\n".join(f"{i}. {e(nm)} — {k}" for i, (nm, k) in enumerate(players, 1)))
        return
    if act == "tfm":
        t = own(uid, int(a[0]))
        if not t:
            return STALE
        await state.set_state(PT.fragger)
        await state.update_data(tid=t["id"])
        await show(cb, "✏️ <b>Eng ko'p kill qilgan o'yinchilarni yozing</b>, har qatorda bittadan:\n"
                       "<code>ZXC NOXY 9\nshoxkalashnik 7</code>\n(Eski qo'lda kiritilganlar almashtiriladi.)",
                   K([B("⬅️ Orqaga", f"pt:top:{t['id']}")]))
        return
    if act == "dz":
        cur = design_of(uid)
        kb = [[B(("✅ " if n == cur else "") + f"{n}. {th['name']}", f"pt:dzs:{n}", "success" if n == cur else "primary")]
              for n, th in ptsrender.THEMES.items()]
        await show(cb, "<b>🎨 Dizayn tanlang</b>\nTanlanganda namuna rasm yuboriladi. Rezlar shu dizaynda chiqadi.", K(*kb))
        return
    if act == "dzs":
        n = int(a[0])
        if n not in ptsrender.THEMES:
            return STALE
        db.set_text(f"pts_design_{uid}", str(n))
        demo = [dict(pos=i, id=i, slot=i, name=nm, mp=3, cd=c, pp=pp, kp=kp, bonus=0, tt=pp + kp, last=1)
                for i, (nm, c, pp, kp) in enumerate(
                    [("TEAM ALPHA", 2, 21, 14), ("TEAM BRAVO", 1, 16, 12), ("TEAM CHARLIE", 0, 12, 9),
                     ("TEAM DELTA", 0, 8, 7), ("TEAM ECHO", 0, 6, 5)], 1)]
        png = await asyncio.to_thread(ptsrender.render_image, "NAMUNA TURNIR", "HOST", demo, "OVERALL STANDINGS", n)
        if png:
            await cb.message.answer_photo(BufferedInputFile(png, filename="demo.png"),
                                          caption=f"✅ Tanlandi: {ptsrender.THEMES[n]['name']}")
        await show(cb, *design_menu(uid))
        return
    return STALE


def design_menu(uid: int):
    cur = design_of(uid)
    kb = [[B(("✅ " if n == cur else "") + f"{n}. {th['name']}", f"pt:dzs:{n}", "success" if n == cur else "primary")]
          for n, th in ptsrender.THEMES.items()]
    return "<b>🎨 Dizayn tanlang</b>\nTanlanganda namuna rasm yuboriladi. Rezlar shu dizaynda chiqadi.", K(*kb)


def top_view(t):
    rows = ptsdb.top_fraggers(t["id"], 10)
    lines = "\n".join(f"{i}. {e(r['name'])} — {r['kills']}" for i, r in enumerate(rows, 1)) \
        or "Hali ma'lumot yo'q. PRO rejimida rasmlardan avtomatik yig'iladi yoki qo'lda kiriting."
    tid = t["id"]
    return (f"<b>🏆 Top Fraggers · {e(t['title'])}</b>\n\n{lines}",
            K([B("🖼 Top 3", f"pt:tf:{tid}:3", "success"), B("🖼 Top 4", f"pt:tf:{tid}:4", "success"),
               B("🖼 Top 5", f"pt:tf:{tid}:5", "success")],
              [B("✏️ Qo'lda kiritish", f"pt:tfm:{tid}", "primary")]))


@router.message(StateFilter(PT.fragger), NOT_SPECIAL)
async def got_fraggers(message: Message, state: FSMContext):
    d = await state.get_data()
    t = own(message.from_user.id, d.get("tid", 0))
    if not t:
        await state.clear()
        return
    found = []
    for line in (message.text or "").splitlines():
        line = line.strip()
        parts = line.rsplit(None, 1)
        if len(parts) == 2 and parts[1].isdigit():
            found.append((clean_team_name(parts[0], 30) or parts[0][:30], int(parts[1])))
    if not found:
        await message.answer("Format: <code>ism kill</code>, har qatorda bittadan. Masalan: <code>ZXC NOXY 9</code>")
        return
    ptsdb.clear_manual_fraggers(t["id"])
    for nm, k in found:
        ptsdb.add_fragger(t["id"], nm, k)
    await state.clear()
    await message.answer(*top_view(t)[:1], reply_markup=top_view(t)[1])


@router.message(F.text == BTN_PTS_DL)
async def menu_dl(message: Message, state: FSMContext):
    await state.clear()
    tid, alt = tour_picker(message.from_user.id, "dl", "📥 Rezni yuklab olish")
    if tid is None:
        await (message.answer(alt) if isinstance(alt, str) else message.answer(*alt[:1], reply_markup=alt[1]))
        return
    await message.answer(*dl_view(ptsdb.get_tournament(tid))[:1], reply_markup=dl_view(ptsdb.get_tournament(tid))[1])


@router.message(F.text == BTN_PTS_TOP)
async def menu_top(message: Message, state: FSMContext):
    await state.clear()
    tid, alt = tour_picker(message.from_user.id, "top", "🏆 Top Fraggers")
    if tid is None:
        await (message.answer(alt) if isinstance(alt, str) else message.answer(*alt[:1], reply_markup=alt[1]))
        return
    t = ptsdb.get_tournament(tid)
    await message.answer(*top_view(t)[:1], reply_markup=top_view(t)[1])


@router.message(F.text == BTN_PTS_DESIGN)
async def menu_design(message: Message, state: FSMContext):
    await state.clear()
    text, kb = design_menu(message.from_user.id)
    await message.answer(text, reply_markup=kb)


@router.message(StateFilter(PT.reg), NOT_SPECIAL)
async def got_reg(message: Message, state: FSMContext):
    import json
    import re as _re
    d = await state.get_data()
    t = own(message.from_user.id, d.get("tid", 0))
    if not t:
        await state.clear()
        return
    lines = [x for x in (message.text or "").splitlines() if x.strip()]
    try:
        places = [int(x) for x in _re.split(r"[\s,;]+", lines[0].strip()) if x]
        kill = int(lines[1].strip()) if len(lines) > 1 else 1
        if not 1 <= len(places) <= 25 or any(not 0 <= p <= 100 for p in places) or not 0 <= kill <= 20:
            raise ValueError
    except (ValueError, IndexError):
        await message.answer("Format: <code>10 6 5 4 3 2 1 1</code> (1–25 ta son, 0–100). 2-qatorda kill ochkosi (ixtiyoriy).")
        return
    new_rules = {"place": places, "kill": kill}
    ties = [x for x in _re.split(r"[\s,;>]+", lines[2].strip().lower()) if x] if len(lines) > 2 else \
        (rules_of(t["id"]) or {}).get("tie_break")
    if ties:
        if any(x not in ptscalc.TIE_NAMES for x in ties):
            await message.answer("Tie-break so'zlari: " + ", ".join(ptscalc.TIE_NAMES))
            return
        new_rules["tie_break"] = ties
    ptsdb.save_ruleset(t["id"], message.from_user.id, new_rules)
    await state.clear()
    text, kb = reg_view(t)
    await message.answer("✅ Saqlandi. Jadval shu reglament bo'yicha qayta hisoblanadi.\n\n" + text, reply_markup=kb)


@router.message(F.text == BTN_PTS_REG)
async def menu_reg(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "📜 <b>Reglament</b>\nTurnir reglamentlari @tournament_reglament kanalida. Ochkolarni turnir ichida "
        "«📜 Reglament» tugmasi orqali o'zgartirish mumkin.",
        reply_markup=K([ibtn("📢 Reglamentlar kanali", "primary", url=REGLAMENT_URL)]))
