"""Asosiy menyu bo'limlari: FOR HOST, Scrims & Free Agents, Profil, PRO (tez orada), Yordam, Asosiy menyu."""
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

import activity
import botcfg
import db
import giveaway
import hslots
import i18n
import referral
import secure
import reg
from common import (BTN_GUIDE, TZ, community_kb, home_row, host_kb, ibtn, is_admin, is_host, main_kb, set_section)

router = Router()
router.message.filter(F.chat.type == "private")


def _lang(uid: int) -> str:
    return i18n.lang_of(uid)


# ---------- FOR HOST ----------

@router.message(botcfg.Btn("host"))
async def open_host(message: Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    if not is_host(uid):   # faqat admin FOR HOST ni yopib qo'ygan bo'lsa
        await botcfg.send(message, "host_denied", reply_markup=community_kb(uid), lang=_lang(uid))
        return
    set_section(uid, "host")
    await botcfg.send(message, "host_intro", reply_markup=host_kb(uid), lang=_lang(uid))


@router.message(botcfg.HomeBtn())
async def open_home(message: Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    set_section(uid, "main")
    await message.answer("🏠 Asosiy menyu", reply_markup=community_kb(uid))


@router.callback_query(F.data == "nx:home")
async def cb_home(cb: CallbackQuery, state: FSMContext, bot: Bot):
    """Har qanday ichki ekrandagi «🏠 Asosiy menyu» tugmasi."""
    await state.clear()
    uid = cb.from_user.id
    set_section(uid, "main")
    await cb.answer()
    await bot.send_message(uid, "🏠 Asosiy menyu", reply_markup=community_kb(uid))


# ---------- PRO (hozircha faqat «tez orada») ----------

@router.message(botcfg.Btn("pro"))
async def open_pro(message: Message, state: FSMContext):
    await state.clear()
    await botcfg.send(message, "pro_soon", reply_markup=InlineKeyboardMarkup(inline_keyboard=[home_row()]),
                      lang=_lang(message.from_user.id))


# ---------- YORDAM ----------

@router.message(botcfg.Btn("help"))
async def open_help(message: Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    text = botcfg.tt("help", _lang(uid))
    contact = db.get_text("contact", "")
    if contact and "hozircha ma'lumot kiritilmagan" not in contact and contact not in text:
        text += "\n\n" + contact
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[home_row()]))
    if is_host(uid):
        import guide
        t, kb = guide.menu(uid)
        await message.answer(t, reply_markup=kb)


# ---------- maxsus tugmalar (Bot Editor) ----------

@router.message(botcfg.CustomBtn())
async def custom_button(message: Message, custom: dict, state: FSMContext):
    await state.clear()
    if custom["kind"] == "link":
        await message.answer(escape(custom["label"]),
                             reply_markup=InlineKeyboardMarkup(inline_keyboard=[[ibtn("🔗 Ochish", url=custom["value"])]]))
    else:
        await message.answer(custom["value"])


# ---------- SCRIMS KANALLAR & FREE AGENTS ----------

def scrims_view():
    secs = db.conn.execute("SELECT * FROM community_sections WHERE hidden=0 ORDER BY sort, id").fetchall()
    rows = [[ibtn(s["title"], "primary", callback_data=f"nx:sc:s:{s['id']}")] for s in secs]
    if db.list_channels():
        rows.append([ibtn("🏆 Turnir kanallar", "primary", callback_data="nx:sc:legacy")])
    rows.append(home_row())
    return rows


@router.message(botcfg.Btn("scrims"))
async def open_scrims(message: Message, state: FSMContext):
    await state.clear()
    rows = scrims_view()
    if len(rows) <= 1:
        await message.answer("Hozircha bu bo'limda ma'lumot yo'q. Tez orada qo'shiladi.",
                             reply_markup=InlineKeyboardMarkup(inline_keyboard=[home_row()]))
        return
    await botcfg.send(message, "scrims_intro", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
                      lang=_lang(message.from_user.id))


@router.callback_query(F.data.startswith("nx:sc:"))
async def scrims_cb(cb: CallbackQuery):
    parts = cb.data.split(":")
    back = [[ibtn("⬅️ Orqaga", callback_data="nx:sc:menu")]]
    if parts[2] == "menu":
        rows = scrims_view()
        await _edit(cb, botcfg.tt("scrims_intro", _lang(cb.from_user.id)), InlineKeyboardMarkup(inline_keyboard=rows))
    elif parts[2] == "s" and parts[3].isdigit():
        s = db.conn.execute("SELECT * FROM community_sections WHERE id=? AND hidden=0", (int(parts[3]),)).fetchone()
        links = db.conn.execute("SELECT * FROM community_links WHERE section_id=? AND hidden=0 ORDER BY sort, id",
                                (int(parts[3]),)).fetchall() if s else []
        rows = [[ibtn(l["title"], url=l["url"])] for l in links] + back
        text = f"<b>{escape(s['title'])}</b>" + ("" if links else "\n\nHozircha havola qo'shilmagan.") if s else "Topilmadi."
        await _edit(cb, text, InlineKeyboardMarkup(inline_keyboard=rows))
    elif parts[2] == "legacy":
        rows = [[ibtn(c["title"], url=c["url"])] for c in db.list_channels()] + back
        await _edit(cb, db.get_text("channels", "Turnir kanallari:"), InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


async def _edit(cb: CallbackQuery, text: str, kb=None) -> None:
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except Exception:
        pass


# ---------- PROFIL ----------

def _local(s: str | None) -> str:
    return giveaway.fmt_local(s) if s else "—"


def profile_text(uid: int) -> str:
    u = db.conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        return "Profil topilmadi."
    q = lambda sql, *a: db.conn.execute(sql, a).fetchone()[0]
    roles = ["foydalanuvchi"]
    if u["role"] == "host":
        roles.append("host")
    if u["role"] == "admin":
        roles.append("admin")
    gs = giveaway.user_stats(uid)
    if gs["created"]:
        roles.append("tashkilotchi")
    phone = reg.get_phone(uid)
    rc = referral.counts(uid)
    name = escape(u["name"] or "—")
    lines = [
        f"<b>👤 {name}</b>",
        f"Username: {('@' + escape(u['username'])) if u['username'] else '—'}",
        f"Telegram ID: <code>{uid}</code>",
        f"Ro'yxatdan o'tgan: {_local(u['registered_at'] or u['joined'])}",
        f"Telefon: {secure.mask(phone) if phone else 'ulanmagan'}",
        f"Rollar: {', '.join(roles)}",
        "",
        f"<b>👥 Referal:</b> haqiqiy {rc['valid']} · bekor {rc['cancelled']} · mukofot {rc['rewards']}",
        f"<b>🎮 HOST SLOT:</b> {hslots.balance(uid)}",
        f"<b>🎁 Giveaway:</b> yaratgan {gs['created']} · qatnashgan {gs['joined']} · yutgan {gs['won']}",
        f"Haftalik limit: {giveaway.limit_text(uid)}",
    ]
    posts = q("SELECT COUNT(*) FROM posts WHERE user_id=?", uid)
    tours = q("SELECT COUNT(*) FROM t_tournaments WHERE user_id=?", uid)
    rez = q("SELECT COUNT(*) FROM activity WHERE user_id=? AND kind='pro'", uid)
    if posts or tours or rez or u["role"] in ("host", "admin"):
        matches = q("SELECT COUNT(*) FROM t_matches m JOIN t_tournaments t ON t.id=m.tid WHERE t.user_id=?", uid)
        lines += ["", f"<b>🎮 Host faoliyati:</b> post {posts} · turnir {tours} · match {matches} · rez yuklash {rez}"]
    return "\n".join(lines)


def profile_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ibtn("📜 Faoliyat tarixi", "primary", callback_data="nx:pr:h:0")],
        [ibtn("🔄 Yangilash", callback_data="nx:pr:me")],
        home_row(),
    ])


@router.message(botcfg.Btn("profile"))
async def open_profile(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(profile_text(message.from_user.id), reply_markup=profile_kb())


@router.callback_query(F.data.startswith("nx:pr:"))
async def profile_cb(cb: CallbackQuery):
    """Har kim FAQAT o'z profilini ko'radi: user_id callback'dan emas, Telegram'dan olinadi."""
    uid = cb.from_user.id
    parts = cb.data.split(":")
    if parts[2] == "me":
        await _edit(cb, profile_text(uid), profile_kb())
    elif parts[2] == "h":
        before = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
        rows, more = activity.page(uid, before)
        lines = [f"{_local(r['created'])} · {activity.label(r['kind'])}" + (f"\n    <i>{escape(r['text'])}</i>" if r["text"] else "")
                 for r in rows] or ["Hozircha yozuv yo'q."]
        kb = []
        if more:
            kb.append([ibtn("➡️ Keyingi", callback_data=f"nx:pr:h:{rows[-1]['id']}")])
        kb.append([ibtn("⬅️ Profil", callback_data="nx:pr:me")])
        await _edit(cb, "<b>📜 Faoliyat tarixi</b>\n\n" + "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb))
    await cb.answer()
