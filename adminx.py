"""Admin uchun qo'shimcha bo'limlar: Render soati, zaxira holati, hostlar faoliyati, xatolar tarixi."""
import asyncio
import logging
from datetime import datetime, timezone
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import backup
import db
import uptime
from admin import build
from common import NOT_SPECIAL, TZ, AdminOnly

router = Router()
router.message.filter(AdminOnly())
router.callback_query.filter(AdminOnly())

PAGE = 8


class AX(StatesGroup):
    hours = State()


def _local(s: str | None) -> str:
    if not s:
        return "—"
    try:
        dt = datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return dt.astimezone(TZ).strftime("%d.%m %H:%M")
    except ValueError:
        return s[:16]


async def edit(cb: CallbackQuery, text: str, kb=None) -> None:
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass


# ---------- Render soati ----------

def hours_view():
    used = uptime.used_hours()
    lim = uptime.LIMIT_HOURS
    pct = used / lim * 100
    bar = "█" * min(20, int(pct / 5)) + "░" * (20 - min(20, int(pct / 5)))
    text = (
        "<b>⏱ Render bepul soati</b>\n\n"
        f"Shu oy: <b>{used:.1f}</b> / {lim:.0f} soat ({pct:.0f}%)\n<code>{bar}</code>\n"
        f"Qoldi: <b>{max(lim - used, 0):.1f}</b> soat\n\n{uptime.forecast_text()}\n\n"
        "Bot o'zi ishlagan vaqtni sanaydi. Render ko'rsatgan son bilan farq bo'lsa, "
        "«Render qiymatini kiritish» orqali moslang."
    )
    return text, build([("Yangilash", "ax:hours", "success"),
                        ("Render qiymatini kiritish", "ax:hset", "primary")], width=1)


# ---------- zaxira holati ----------

async def backup_view(bot: Bot):
    info = "topilmadi"
    for aid in db_admins():
        m = await backup._pinned_doc(bot, aid)
        if m:
            size = (m.document.file_size or 0) // 1024
            when = m.edit_date or m.date
            info = f"bor ({size} KB, oxirgi yangilanish: {when.astimezone(TZ):%d.%m %H:%M})"
            break
    mem = _local(None)
    text = (
        "<b>💾 Zaxira (doimiy baza)</b>\n\n"
        f"Qadalgan zaxira fayli: <b>{info}</b>\n\n"
        "Bot bazani (hostlar, adminlar, turnirlar, sozlamalar) o'zgarish bo'lsa har 5 daqiqada, "
        "o'chirilishdan oldin esa darrov admin lichkasidagi <b>qadalgan faylga</b> saqlaydi. "
        "Render qayta ishga tushsa, bot shu fayldan o'zi tiklaydi. Hech narsa qilish shart emas.\n\n"
        "⚠️ Qadalgan xabarni o'chirmang yoki qadashni bekor qilmang."
    )
    return text, build([("💾 Hozir saqlash", "ax:bsave", "success"),
                        ("📤 Faylni menga yuborish", "ax:bsend", "primary"),
                        ("Yangilash", "ax:backup")], width=1)


def db_admins():
    from common import ADMIN_IDS
    return list(ADMIN_IDS)


# ---------- hostlar faoliyati ----------

def host_stats():
    q = db.conn.execute
    rows = []
    for u in q("SELECT id, username, name, role FROM users WHERE role IN ('host','admin') ORDER BY joined"):
        uid = u["id"]
        posts = q("SELECT COUNT(*) FROM posts WHERE user_id=?", (uid,)).fetchone()[0]
        tours = q("SELECT COUNT(*) FROM t_tournaments WHERE user_id=?", (uid,)).fetchone()[0]
        matches = q("SELECT COUNT(*) FROM t_matches m JOIN t_tournaments t ON t.id=m.tid WHERE t.user_id=?",
                    (uid,)).fetchone()[0]
        pro = q("SELECT COUNT(*) FROM activity WHERE user_id=? AND kind='pro'", (uid,)).fetchone()[0]
        last = max(filter(None, [
            q("SELECT MAX(created) FROM posts WHERE user_id=?", (uid,)).fetchone()[0],
            q("SELECT MAX(m.created) FROM t_matches m JOIN t_tournaments t ON t.id=m.tid WHERE t.user_id=?",
              (uid,)).fetchone()[0],
            q("SELECT MAX(created) FROM activity WHERE user_id=?", (uid,)).fetchone()[0],
        ]), default=None)
        rows.append({"id": uid, "username": u["username"], "name": u["name"], "role": u["role"],
                     "posts": posts, "tours": tours, "matches": matches, "pro": pro, "last": last})
    rows.sort(key=lambda r: (r["last"] or ""), reverse=True)
    return rows


def _who(r) -> str:
    return escape(("@" + r["username"]) if r["username"] else (r["name"] or str(r["id"])))


def act_view(page: int = 0):
    rows = host_stats()
    tot = {k: sum(r[k] for r in rows) for k in ("posts", "tours", "matches", "pro")}
    chunk = rows[page * PAGE:(page + 1) * PAGE]
    lines = [
        f"<b>{_who(r)}</b>{' 👑' if r['role'] == 'admin' else ''}\n"
        f"   📮 {r['posts']} post · 🏆 {r['tours']} turnir · 🎮 {r['matches']} match · 🤖 {r['pro']} PRO\n"
        f"   oxirgi faollik: {_local(r['last'])}"
        for r in chunk
    ] or ["Hali host yo'q."]
    text = (
        f"<b>👥 Hostlar faoliyati</b> ({len(rows)})\n"
        f"Jami: 📮 {tot['posts']} post · 🏆 {tot['tours']} turnir · 🎮 {tot['matches']} match · 🤖 {tot['pro']} PRO\n\n"
        + "\n\n".join(lines)
    )
    items = [(f"{_who(r)[:22]}", f"ax:host:{r['id']}", "primary") for r in chunk]
    nav = []
    if page > 0:
        nav.append(("⬅️", f"ax:act:{page - 1}", "primary"))
    if (page + 1) * PAGE < len(rows):
        nav.append(("➡️", f"ax:act:{page + 1}", "primary"))
    kb = build(items, width=2, back=None)
    from aiogram.types import InlineKeyboardButton
    extra = [InlineKeyboardButton(text=t, callback_data=d) for t, d, _ in nav]
    rows_kb = list(kb.inline_keyboard)
    if extra:
        rows_kb.append(extra)
    rows_kb.append([InlineKeyboardButton(text="Orqaga", callback_data="adm:menu")])
    kb.inline_keyboard = rows_kb
    return text, kb


def host_view(uid: int):
    u = db.get_user(uid)
    if not u:
        return "Topilmadi.", build([("Orqaga", "ax:act:0")], back=None)
    q = db.conn.execute
    tours = q("""SELECT t.title, t.host, t.created,
                        (SELECT COUNT(*) FROM t_matches m WHERE m.tid=t.id) AS mc,
                        (SELECT COUNT(*) FROM t_teams x WHERE x.tid=t.id) AS tc
                 FROM t_tournaments t WHERE t.user_id=? ORDER BY t.id DESC LIMIT 8""", (uid,)).fetchall()
    posts = q("SELECT map, lobby_id, created FROM posts WHERE user_id=? ORDER BY id DESC LIMIT 5", (uid,)).fetchall()
    pro = q("SELECT COUNT(*) FROM activity WHERE user_id=? AND kind='pro'", (uid,)).fetchone()[0]
    proe = q("SELECT COUNT(*) FROM activity WHERE user_id=? AND kind='pro_fail'", (uid,)).fetchone()[0]
    name = escape(("@" + u["username"]) if u["username"] else (u["name"] or str(uid)))
    t_lines = "\n".join(
        f"• {escape(t['title'])} · {escape(t['host'])} · {t['tc']} jamoa, {t['mc']} match ({_local(t['created'])})"
        for t in tours) or "yo'q"
    p_lines = "\n".join(f"• {_local(p['created'])} {escape(p['map'] or '')} ID {escape(p['lobby_id'] or '')}"
                        for p in posts) or "yo'q"
    text = (f"<b>{name}</b> (<code>{uid}</code>, {u['role']})\n\n"
            f"<b>Turnirlar</b>\n{t_lines}\n\n<b>Oxirgi postlar</b>\n{p_lines}\n\n"
            f"🤖 PRO: {pro} marta ishlatgan, {proe} marta xato")
    return text, build([("Orqaga", "ax:act:0")], back=None)


# ---------- xatolar tarixi ----------

def errs_view():
    rows = db.conn.execute("SELECT * FROM errors ORDER BY id DESC LIMIT 15").fetchall()
    day = db.conn.execute("SELECT COUNT(*) FROM errors WHERE created>=datetime('now','-1 day')").fetchone()[0]
    week = db.conn.execute("SELECT COUNT(*) FROM errors WHERE created>=datetime('now','-7 day')").fetchone()[0]
    lines = "\n".join(f"• {_local(r['created'])} <b>{escape(r['place'] or '')}</b>: {escape((r['message'] or '')[:160])}"
                      for r in rows) or "Xato yo'q 🎉"
    text = f"<b>⚠️ Xatolar tarixi</b>\n24 soatda: {day} · 7 kunda: {week}\n\n{lines}"
    return text[:3900], build([("Yangilash", "ax:errs", "success"), ("🗑 Tozalash", "ax:eclear", "danger")], width=2)


# ---------- tugmalar ----------

@router.callback_query(F.data.startswith("ax:"))
async def ax_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    parts = cb.data.split(":")
    act = parts[1]
    toast = None
    await state.clear()
    if act == "hours":
        await edit(cb, *hours_view())
    elif act == "hset":
        await state.set_state(AX.hours)
        await edit(cb, "Render panelida ko'rsatilgan soatni yozing (masalan <code>85.1</code>).",
                   build([("Bekor qilish", "ax:hours", "danger")], back=None))
    elif act == "backup":
        await edit(cb, *(await backup_view(bot)))
    elif act == "bsave":
        ok = await backup.save_pinned(bot)
        toast = "Saqlandi" if ok else "Saqlab bo'lmadi, loglarga qarang"
        await edit(cb, *(await backup_view(bot)))
    elif act == "bsend":
        n = await backup.send_backup(bot, "qo'lda", only=cb.from_user.id)
        toast = "Yuborildi" if n else "Yuborib bo'lmadi"
    elif act == "act":
        await edit(cb, *act_view(int(parts[2]) if len(parts) > 2 else 0))
    elif act == "host":
        await edit(cb, *host_view(int(parts[2])))
    elif act == "errs":
        await edit(cb, *errs_view())
    elif act == "eclear":
        db.conn.execute("DELETE FROM errors")
        db.conn.commit()
        toast = "Tozalandi"
        await edit(cb, *errs_view())
    await cb.answer(toast)


@router.message(AX.hours, NOT_SPECIAL)
async def got_hours(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".")
    try:
        v = float(raw)
        if not 0 <= v <= 800:
            raise ValueError
    except ValueError:
        await message.answer("Son yozing (0 dan 800 gacha). Masalan: 85.1")
        return
    uptime.calibrate(v)
    await state.clear()
    text, kb = hours_view()
    await message.answer("✅ Moslandi.\n\n" + text, reply_markup=kb)
