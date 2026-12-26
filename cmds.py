"""Buyruqlar: ommaviy / hostlar / adminlar (Telegram «/» menyusida faqat o'z rolidagilari ko'rinadi),
ban, hamda bosh admin uchun tugma muharriri (/tugma: matn, rang, premium emoji)."""
import asyncio
import hashlib
import json
import logging
import time
from datetime import datetime, timezone
from html import escape

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BotCommand, BotCommandScopeChat, BotCommandScopeDefault, CallbackQuery, Message)

import common
import db
import i18n
import ptsdb
from common import ADMIN_IDS, AdminOnly, HostOnly, ibtn, is_admin, is_host, is_super, main_kb

router = Router()

# ---------------------------------------------------------------------------------------------
# «/» menyusi (rol bo'yicha)
# ---------------------------------------------------------------------------------------------

PUBLIC = [("start", "Boshlash"), ("menu", "Asosiy menyu"), ("back", "Orqaga"), ("lang", "Tilni tanlash"), ("profil", "Mening profilim"),
          ("cancel", "Joriy amalni bekor qilish"), ("dizayn", "Dizaynlar"), ("id", "Mening ID raqamim")]
HOST = [("turnirlar", "Mening turnirlarim"), ("natija", "Oxirgi turnir: Overall"), ("fraggers", "Oxirgi turnir: Top 5 fragger"),
        ("match", "Matchni qayta hisoblash"), ("screenshot", "Screenshot orqali rez va fraggers"),
        ("weekday", "Week / Day o'rnatish"), ("vaqt", "Post vaqti")]
ADMIN = [("stats", "Statistika"), ("broadcast", "Xabar yuborish"), ("ban", "Bloklash"), ("unban", "Blokdan chiqarish"),
         ("pro", "PRO ruxsatlari"), ("logs", "Xatolar tarixi"), ("ping", "Bot tezligi"), ("tugma", "Tugmalarni tahrirlash"),
         ("backup", "Zaxira nusxa"), ("version", "Versiya"), ("hosts", "Hostlar ro'yxati"), ("addhost", "Host qo'shish"),
         ("delhost", "Host o'chirish"), ("addadmin", "Admin qo'shish"), ("deladmin", "Admin o'chirish"),
         ("settext", "Matnni o'zgartirish"), ("avto", "AVTO XABAR"), ("ai", "AI o'qishni yoqish/o'chirish"),
         ("chatcleaner", "CHATCLEANER statistikasi")]


def _cmds(rows):
    return [BotCommand(command=c, description=d[:250]) for c, d in rows]


def commands_for(uid: int):
    rows = list(PUBLIC)
    if is_host(uid):
        rows += HOST
    if is_admin(uid):
        rows += ADMIN
    return _cmds(rows)


async def set_menus(bot: Bot) -> None:
    """Hamma uchun ommaviy ro'yxat; host/adminlarga o'z chatlari doirasida kengaytirilgani."""
    try:   # FOR HOST hamma uchun ochiq bo'lsa, host buyruqlari ham umumiy ro'yxatda
        await bot.set_my_commands(_cmds(PUBLIC + (HOST if common.host_open() else [])), scope=BotCommandScopeDefault())
    except Exception:
        logging.exception("set_my_commands(default)")
    import chatcleaner
    await chatcleaner.set_group_menu(bot)      # guruh adminlari uchun /newphoto
    ids = set(ADMIN_IDS)
    try:
        ids |= {r["id"] for r in db.conn.execute("SELECT id FROM users WHERE role IN ('host','admin')")}
    except Exception:
        logging.exception("menyu: hostlar ro'yxati")
    known = set(json.loads(db.get_text("cmd_scoped", "[]") or "[]"))
    for uid in ids:
        try:
            await bot.set_my_commands(commands_for(uid), scope=BotCommandScopeChat(chat_id=uid))
        except Exception:
            pass
    for uid in known - ids:                # roli olib tashlanganlar: ommaviy ro'yxatga qaytadi
        try:
            await bot.delete_my_commands(scope=BotCommandScopeChat(chat_id=uid))
        except Exception:
            pass
    db.set_text("cmd_scoped", json.dumps(sorted(ids)))


async def menu_loop(bot: Bot) -> None:
    while True:
        await set_menus(bot)
        await asyncio.sleep(900)


# ---------------------------------------------------------------------------------------------
# ban
# ---------------------------------------------------------------------------------------------

def banned() -> set[int]:
    """Bloklanganlar (users.banned). Eski /ban ro'yxati migratsiya bilan shu yerga ko'chirilgan."""
    return {r[0] for r in db.conn.execute("SELECT id FROM users WHERE banned=1")}


def _ban(uid: int, on: bool, reason: str = "/ban") -> None:
    import reg
    db.conn.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
    db.conn.commit()
    reg.set_banned(uid, on, reason if on else "")


async def ban_guard(handler, event, data):
    """Bloklangan foydalanuvchi hech narsa qila olmaydi (adminlardan tashqari). Asosiy to'siq: reg_ui.RegistrationMiddleware."""
    u = getattr(event, "from_user", None)
    if u and u.id in banned() and not is_admin(u.id):
        return None
    return await handler(event, data)


# ---------------------------------------------------------------------------------------------
# ommaviy buyruqlar
# ---------------------------------------------------------------------------------------------

def _latest(uid: int):
    rows = ptsdb.list_tournaments(uid, 1)
    return rows[0] if rows else None


@router.message(Command("cancel", "bekor"))
async def c_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("✅ Joriy amal bekor qilindi.", reply_markup=main_kb(message.from_user.id))


@router.message(Command("profil", "profile"))
async def c_profile(message: Message):
    """Profil: menyudagi 👤 PROFIL bilan bir xil (bitta joyda)."""
    import menu_ui
    await message.answer(menu_ui.profile_text(message.from_user.id), reply_markup=menu_ui.profile_kb())


@router.message(Command("ai"))
async def c_ai(message: Message):
    """AI (Gemini) bilan screenshot o'qishni admin yoqadi/o'chiradi. Kalit bo'lsa ham o'zi yoqilmaydi."""
    import ai_vision
    if not common.is_admin(message.from_user.id):
        return
    parts = (message.text or "").split()
    if len(parts) == 2 and parts[1].lower() in ("on", "off"):
        ai_vision.set_admin_enabled(parts[1].lower() == "on")
    await message.answer(f"🤖 AI ko'rish: <b>{ai_vision.status()}</b>\n<code>/ai on</code> · <code>/ai off</code>\n"
                         "AI o'chiq bo'lsa lokal OCR ishlaydi; hisob-kitob buzilmaydi.")


@router.message(Command("back", "orqaga"))
async def c_back(message: Message, state: FSMContext):
    """Bir qadam orqaga: ochiq amal bo'lsa uni yopadi va bo'lim menyusiga qaytaradi, bo'lim menyusida bo'lsa asosiy menyuga."""
    uid = message.from_user.id
    had = bool(await state.get_state())
    await state.clear()
    row = db.conn.execute("SELECT menu_section FROM users WHERE id=?", (uid,)).fetchone()
    if had and row and row["menu_section"] == "host" and common.is_host(uid):
        import botcfg
        await botcfg.send(message, "host_intro", reply_markup=common.host_kb(uid), lang=i18n.lang_of(uid))
        return
    common.set_section(uid, "main")
    await message.answer("🏠 Asosiy menyu", reply_markup=common.community_kb(uid))


@router.message(Command("menu"))
async def c_menu(message: Message, state: FSMContext):
    await state.clear()
    common.set_section(message.from_user.id, "main")
    await message.answer("🏠 Asosiy menyu", reply_markup=common.community_kb(message.from_user.id))


@router.message(Command("dizayn", "design"))
async def c_design(message: Message, state: FSMContext):
    import pts
    await state.clear()
    text, kb = pts.design_menu(message.from_user.id)
    await message.answer(text, reply_markup=kb)


# ---------------------------------------------------------------------------------------------
# host buyruqlari
# ---------------------------------------------------------------------------------------------

@router.message(Command("turnirlar"), HostOnly())
async def c_tours(message: Message, state: FSMContext):
    import pts
    await state.clear()
    text, kb = pts.list_view(message.from_user.id)
    await message.answer(text, reply_markup=kb)


async def _need_tour(message: Message):
    t = _latest(message.from_user.id)
    if not t:
        await message.answer("Hali turnir yo'q. «📊 PTS CALCULATOR» orqali yangi turnir oching.")
    return t


@router.message(Command("natija"), HostOnly())
async def c_result(message: Message):
    t = await _need_tour(message)
    if not t:
        return
    rows = ptsdb.standings_of(t["id"])
    if not rows or not any(r["mp"] for r in rows):
        await message.answer(f"<b>{escape(t['title'])}</b>\nHali tasdiqlangan match yo'q.")
        return
    lines = ["POS TEAM            MP CD PP KP TT"]
    for r in rows[:25]:
        lines.append(f"{r['pos']:>3} {r['name'][:15]:<15} {r['mp']:>3} {r['cd']:>2} {r['pp']:>2} {r['kp']:>2} {r['tt']:>2}")
    await message.answer(f"🏆 <b>{escape(t['title'])}</b> — Overall\n<pre>" + escape("\n".join(lines)) + "</pre>")


@router.message(Command("fraggers"), HostOnly())
async def c_fraggers(message: Message):
    t = await _need_tour(message)
    if not t:
        return
    fr = ptsdb.top_fraggers(t["id"], 5)
    if not fr:
        await message.answer(f"<b>{escape(t['title'])}</b>\nHali o'yinchi killari yo'q.")
        return
    await message.answer(f"🔫 <b>{escape(t['title'])}</b> — Top 5\n" +
                         "\n".join(f"{i}. {escape(r['name'])} — <b>{r['kills']}</b>" for i, r in enumerate(fr, 1)))


@router.message(Command("match", "screenshot"), HostOnly())
async def c_screenshot(message: Message, state: FSMContext, bot: Bot):
    import pro
    t = await _need_tour(message)
    if not t:
        return
    cmd = (message.text or "").split()[0].lstrip("/").split("@")[0].lower()
    await pro.begin(message, state, bot, message.from_user.id, t["id"], "start", None, direct=(cmd == "screenshot"))


@router.message(Command("weekday"), HostOnly())
async def c_weekday(message: Message, state: FSMContext):
    import pro
    t = await _need_tour(message)
    if not t:
        return
    from aiogram.fsm.state import State as _S  # noqa: F401
    await state.set_state(pro.PRO.text)
    await state.update_data(tid=t["id"], ask="wd", ts=time.time(), back="")
    cur = pro._wd(t["id"])
    await message.answer(f"📅 <b>{escape(t['title'])}</b>\nHozir: Week {cur[0]:02d} · Day {cur[1]:02d}\n\n"
                         "Yangisini yuboring, masalan <code>1 3</code> yoki <code>Week 1, Day 3</code>. Standart: <code>0 0</code>.")


# ---------------------------------------------------------------------------------------------
# admin buyruqlari
# ---------------------------------------------------------------------------------------------

@router.message(Command("stats"), AdminOnly())
async def c_stats(message: Message):
    import admin
    text, kb = admin.stats_view()
    await message.answer(text, reply_markup=kb)


@router.message(Command("broadcast"), AdminOnly())
async def c_broadcast(message: Message, state: FSMContext):
    import admin
    await state.set_state(admin.AdminInput.broadcast)
    await message.answer("Hamma foydalanuvchilarga yuboriladigan xabarni yuboring (matn, rasm, video, formatlash bilan).")


def _target(message: Message):
    parts = (message.text or "").split()
    if len(parts) > 1 and parts[1].lstrip("-").isdigit():
        return int(parts[1])
    if message.reply_to_message and message.reply_to_message.from_user:
        return message.reply_to_message.from_user.id
    return None


@router.message(Command("ban"), AdminOnly())
async def c_ban(message: Message):
    uid = _target(message)
    if uid is None:
        await message.answer("Foydalanish: <code>/ban 123456789</code> (yoki foydalanuvchi xabariga javoban).")
        return
    if is_admin(uid):
        await message.answer("Adminni bloklab bo'lmaydi.")
        return
    _ban(uid, True)
    import perms
    perms.audit(message.from_user.id, "ban", "user", uid, "/ban")
    await message.answer(f"🚫 <code>{uid}</code> bloklandi.")


@router.message(Command("unban"), AdminOnly())
async def c_unban(message: Message):
    uid = _target(message)
    if uid is None:
        b = banned()
        await message.answer("Bloklanganlar: " + (", ".join(f"<code>{i}</code>" for i in sorted(b)) or "yo'q") +
                             "\nFoydalanish: <code>/unban 123456789</code>")
        return
    _ban(uid, False)
    import perms
    perms.audit(message.from_user.id, "unban", "user", uid, "/unban")
    await message.answer(f"✅ <code>{uid}</code> blokdan chiqarildi.")


@router.message(Command("pro"), AdminOnly())
async def c_pro(message: Message):
    parts = (message.text or "").split()
    raw = db.get_text("pro_users", "")
    ids = [x for x in raw.replace(" ", "").split(",") if x]
    if len(parts) == 2 and parts[1].lower() in ("open", "close"):
        import pts
        pts.set_pro_open(parts[1].lower() == "open", message.from_user.id)
        await message.answer("✅ Screenshot rez hamma hostlar uchun <b>ochildi</b>." if parts[1].lower() == "open"
                             else "✅ Screenshot rez <b>yopildi</b>: faqat admin va PRO ro'yxati.")
        return
    if len(parts) >= 3 and parts[1].lower() in ("add", "del") and parts[2].lstrip("-").isdigit():
        if parts[1].lower() == "add" and parts[2] not in ids:
            ids.append(parts[2])
        if parts[1].lower() == "del":
            ids = [x for x in ids if x != parts[2]]
        db.set_text("pro_users", ",".join(ids))
        await message.answer("✅ Saqlandi.")
        return
    await message.answer("🤖 <b>PRO ruxsatlari</b>\n" + (", ".join(f"<code>{i}</code>" for i in ids) or "ro'yxat bo'sh") +
                         "\n\nHolat: " + ("✅ hamma hostlar uchun ochiq" if __import__("pts").pro_beta() else "⛔ yopiq (faqat ro'yxat)") +
                         "\n<code>/pro open</code> · <code>/pro close</code>\n<code>/pro add 123456789</code>\n<code>/pro del 123456789</code>")


@router.message(Command("logs"), AdminOnly())
async def c_logs(message: Message):
    import adminx
    text, kb = adminx.errs_view()
    await message.answer(text, reply_markup=kb)


@router.message(Command("ping"), AdminOnly())
async def c_ping(message: Message):
    t0 = time.perf_counter()
    lag = (datetime.now(timezone.utc) - message.date.astimezone(timezone.utc)).total_seconds() * 1000
    sent = await message.answer("🏓 ...")
    rt = (time.perf_counter() - t0) * 1000
    try:
        import ai_vision
        ai = ai_vision.status() + (" (" + ai_vision.models()[0] + ")" if ai_vision.available() else ", lokal OCR")
        await sent.edit_text(f"🏓 Pong\nTelegram → bot: <b>{max(lag, 0):.0f} ms</b>\nBot → Telegram (yuborish): <b>{rt:.0f} ms</b>\n🤖 AI ko'rish: <b>{ai}</b>")
    except Exception:
        pass


# ---------------------------------------------------------------------------------------------
# /tugma — bosh admin: tugma matni, rangi, premium emoji
# ---------------------------------------------------------------------------------------------

class BtnEdit(StatesGroup):
    text = State()
    emoji = State()


def _hid(t: str) -> str:
    return hashlib.sha1(t.encode()).hexdigest()[:8]


def _catalog() -> list[str]:
    names = {v for k, v in vars(common).items() if k.startswith("BTN_") and isinstance(v, str)}
    names |= {t for t in common.SEEN_BUTTONS}
    return sorted((n for n in names if n and len(n) <= 40 and not any(c.isdigit() for c in n)), key=str.casefold)


def _find(h: str):
    for t in _catalog():
        if _hid(t) == h:
            return t
    return None


def _save_ov(data: dict) -> None:
    db.set_text("btn_over", json.dumps(data, ensure_ascii=False))
    common.btn_override_reset_cache()


def _list_view(page: int):
    cat = _catalog()
    per = 8
    pages = max(1, (len(cat) + per - 1) // per)
    page = max(0, min(page, pages - 1))
    ov = common.btn_overrides()
    rows = [[ibtn(("🎛 " if t in ov else "") + t, "primary", callback_data=f"bt:s:{_hid(t)}")] for t in cat[page * per:(page + 1) * per]]
    nav = []
    if page > 0:
        nav.append(ibtn("⬅️", callback_data=f"bt:l:{page - 1}"))
    nav.append(ibtn(f"{page + 1}/{pages}", callback_data="bt:l:%d" % page))
    if page < pages - 1:
        nav.append(ibtn("➡️", callback_data=f"bt:l:{page + 1}"))
    rows.append(nav)
    from aiogram.types import InlineKeyboardMarkup
    return ("🎛 <b>Tugmalarni tahrirlash</b>\nTahrirlanadigan tugmani tanlang (🎛 — o'zgartirilgan).\n"
            "<i>Pastdagi menyu tugmalarida matn o'zgarmaydi (bot ularni matni bo'yicha taniydi), rang va premium emoji o'zgaradi. "
            "Xabar ostidagi tugmalarda matn ham o'zgaradi. Ro'yxat tugmalar ishlatilgani sari to'ladi.</i>",
            InlineKeyboardMarkup(inline_keyboard=rows))


def _item_view(t: str):
    from aiogram.types import InlineKeyboardMarkup
    o = common.btn_overrides().get(t, {})
    h = _hid(t)
    inline = common.SEEN_BUTTONS.get(t, True)
    txt = (f"🎛 <b>{escape(t)}</b>\nMatn: {escape(o.get('t') or '— (o‘zgarmagan)')}\n"
           f"Rang: {escape(o.get('s') or '— (o‘zgarmagan)')}\nPremium emoji: {escape(o.get('e') or '—')}")
    rows = []
    if inline:
        rows.append([ibtn("✏️ Matnni yozish", "primary", callback_data=f"bt:t:{h}")])
    rows.append([ibtn("🔵 Ko'k", "primary", callback_data=f"bt:c:{h}:primary"), ibtn("🟢 Yashil", "success", callback_data=f"bt:c:{h}:success"),
                 ibtn("🔴 Qizil", "danger", callback_data=f"bt:c:{h}:danger"), ibtn("⚪ Oddiy", callback_data=f"bt:c:{h}:default")])
    rows.append([ibtn("😀 Premium emoji qo'yish", "primary", callback_data=f"bt:e:{h}")])
    rows.append([ibtn("♻️ Asliga qaytarish", "danger", callback_data=f"bt:r:{h}"), ibtn("⬅️ Ro'yxat", callback_data="bt:l:0")])
    return txt, InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("tugma"))
async def c_btn(message: Message, state: FSMContext):
    if not is_super(message.from_user.id):
        await message.answer("Bu buyruq faqat bosh admin uchun.")
        return
    await state.clear()
    text, kb = _list_view(0)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("bt:"))
async def btn_cb(cb: CallbackQuery, state: FSMContext):
    if not is_super(cb.from_user.id):
        await cb.answer("Faqat bosh admin.", show_alert=True)
        return
    parts = cb.data.split(":")
    act = parts[1]
    if act == "l":
        text, kb = _list_view(int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0)
        await state.clear()
        await cb.message.edit_text(text, reply_markup=kb)
        await cb.answer()
        return
    t = _find(parts[2]) if len(parts) > 2 else None
    if not t:
        await cb.answer("Tugma topilmadi (ro'yxatni yangilang).", show_alert=True)
        return
    ov = dict(common.btn_overrides())
    cur = dict(ov.get(t, {}))
    if act == "s":
        await state.clear()
        text, kb = _item_view(t)
        await cb.message.edit_text(text, reply_markup=kb)
    elif act == "c":
        cur["s"] = parts[3]
        ov[t] = cur
        _save_ov(ov)
        text, kb = _item_view(t)
        await cb.message.edit_text(text, reply_markup=kb)
        await cb.answer("Rang saqlandi")
        return
    elif act == "r":
        ov.pop(t, None)
        _save_ov(ov)
        text, kb = _item_view(t)
        await cb.message.edit_text(text, reply_markup=kb)
        await cb.answer("Asliga qaytdi")
        return
    elif act == "t":
        await state.set_state(BtnEdit.text)
        await state.update_data(key=t)
        await cb.message.edit_text(f"✏️ <b>{escape(t)}</b> tugmasi uchun yangi matnni yozing (<code>-</code> = asliga qaytarish).")
    elif act == "e":
        await state.set_state(BtnEdit.emoji)
        await state.update_data(key=t)
        await cb.message.edit_text("😀 Shu tugma uchun <b>premium emoji</b> yuboring (faqat bitta emoji; <code>-</code> = olib tashlash).\n"
                                   "<i>Telegram talabi: bot egasida Premium bo'lishi kerak.</i>")
    await cb.answer()


@router.message(BtnEdit.text, F.text)
async def btn_text_in(message: Message, state: FSMContext):
    if not is_super(message.from_user.id):
        await state.clear()
        raise SkipHandler
    d = await state.get_data()
    t = d.get("key")
    ov = dict(common.btn_overrides())
    cur = dict(ov.get(t, {}))
    new = (message.text or "").strip()
    if new == "-":
        cur.pop("t", None)
    else:
        cur["t"] = new[:60]
    if cur:
        ov[t] = cur
    else:
        ov.pop(t, None)
    _save_ov(ov)
    await state.clear()
    text, kb = _item_view(t)
    await message.answer("✅ Saqlandi.\n\n" + text, reply_markup=kb)


@router.message(BtnEdit.emoji)
async def btn_emoji_in(message: Message, state: FSMContext):
    if not is_super(message.from_user.id):
        await state.clear()
        raise SkipHandler
    d = await state.get_data()
    t = d.get("key")
    ov = dict(common.btn_overrides())
    cur = dict(ov.get(t, {}))
    if (message.text or "").strip() == "-":
        cur.pop("e", None)
    else:
        ids = [x.custom_emoji_id for x in (message.entities or []) if x.type == "custom_emoji"]
        if not ids:
            await message.answer("⚠️ Bu premium (maxsus) emoji emas. Premium emoji yuboring yoki <code>-</code>.")
            return
        cur["e"] = ids[0]
    if cur:
        ov[t] = cur
    else:
        ov.pop(t, None)
    _save_ov(ov)
    await state.clear()
    text, kb = _item_view(t)
    await message.answer("✅ Saqlandi.\n\n" + text, reply_markup=kb)
