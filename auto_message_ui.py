"""AVTO XABAR: tugmalar va menyular (faqat ruxsat berilgan adminlarga)."""
import csv
import io
import logging
from datetime import datetime
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, Filter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (BufferedInputFile, CallbackQuery, InlineKeyboardMarkup,
                           LinkPreviewOptions, Message, MessageEntity)

import auto_message as am
import botcfg
import auto_message_db as adb
import auto_message_scheduler as sched
import auto_message_sender as sender
import db
from auto_message_db import DONE, DRAFT, PAUSED, RUNNING, STATUS_LABEL, STOPPED
from common import NOT_SPECIAL, TZ, ibtn, is_super

PAGE = 8
SUPER_KEYS = {"min_gap_sec", "min_interval_min", "max_groups", "daily_limit", "disable_after"}


class Allowed(Filter):
    """AVTO XABAR hammaga ochiq: har kim (bot emas, bloklanmagan) foydalanishi mumkin."""

    async def __call__(self, event) -> bool:
        from common import AnyUser
        return await AnyUser()(event)


router = Router()
router.message.filter(Allowed())
router.callback_query.filter(Allowed())
deny_router = Router()


class S(StatesGroup):
    name = State()
    content = State()
    tplname = State()
    value = State()
    addchat = State()


# ---------------------------------------------------------------- yordamchilar

def B(text: str, data: str, style: str | None = None):
    return ibtn(text, style, callback_data=data)


def KB(rows, back: str | None = None) -> InlineKeyboardMarkup:
    rows = [list(r) for r in rows]
    if back:
        rows.append([B("⬅️ Orqaga", back)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def pairs(buttons, per_row: int = 2):
    return [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]


def nav(prefix: str, page: int, pages: int):
    row = []
    if page > 0:
        row.append(B("◀️", f"{prefix}:{page - 1}"))
    row.append(B(f"{page + 1}/{pages}", "am:noop"))
    if page < pages - 1:
        row.append(B("▶️", f"{prefix}:{page + 1}"))
    return row


async def show(cb: CallbackQuery, text: str, kb=None) -> None:
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as e:
        if "not modified" not in str(e).lower():
            await cb.message.answer(text, reply_markup=kb)


async def reply(message: Message, view) -> None:
    text, kb = view
    await message.answer(text, reply_markup=kb)


def _scope(uid: int):
    return None if is_super(uid) else uid


def _midnight() -> int:
    return int(datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def _job(uid: int, raw):
    try:
        j = adb.get_job(int(raw))
    except (TypeError, ValueError):
        return None
    return j if am.can_manage(uid, j) else None


def _who(uid: int) -> str:
    if not uid:
        return "tizim"
    u = db.get_username(uid)
    return f"@{u}" if u else str(uid)


def _ents(job) -> list[MessageEntity]:
    out = []
    for e in am.entities_from_json(job["entities"]):
        try:
            out.append(MessageEntity(type=e["type"], offset=e["offset"], length=e["length"],
                                     url=e.get("url"), language=e.get("language"),
                                     custom_emoji_id=e.get("emoji")))
        except Exception:
            pass
    return out


async def send_preview(bot: Bot, chat_id: int, job) -> None:
    ents = _ents(job) or None
    text = job["text"] or None
    if job["media_type"] == "forward":
        src = job["fwd_from"]
        path = "c/" + src[4:] if src.startswith("-100") else src
        await bot.send_message(chat_id, f"↪️ Uzatiladigan post: https://t.me/{path}/{job['fwd_msg']}", parse_mode=None)
    elif job["media_type"] == "photo":
        await bot.send_photo(chat_id, job["media_file_id"], caption=text, caption_entities=ents, parse_mode=None)
    elif job["media_type"] == "video":
        await bot.send_video(chat_id, job["media_file_id"], caption=text, caption_entities=ents, parse_mode=None)
    else:
        await bot.send_message(chat_id, job["text"], entities=ents, parse_mode=None,
                               link_preview_options=LinkPreviewOptions(is_disabled=True))


def _no_account(expired: bool = False):
    head = "<b>Sessiya eskirgan</b>" if expired else "<b>Akkaunt ulanmagan</b>"
    return (head + "\n\nXabarlar ulangan akkauntingiz nomidan yuboriladi.",
            KB([[B("🔑 Akkaunt ulash", "ub:connect", "danger")]], back="am:menu"))


def _ts_hm(ts: int) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%d.%m %H:%M") if ts else "hali yuborilmagan"


def account_line(uid: int) -> str:
    code, label = adb.account_state(uid, bool(db.get_session(uid)))
    a = adb.account_get(uid)
    who = ""
    if a and (a["username"] or a["tg_id"]):
        who = (f"@{a['username']}" if a["username"] else str(a["tg_id"])) + (f" · {a['phone_mask']}" if a["phone_mask"] else "") + " · "
    icon = {"connected": "🟢", "flood": "🟠", "expired": "🔴", "none": "⚪"}[code]
    return f"{icon} {who}{label}"


def v_account(uid: int):
    """Akkaunt kartasi: kim ulangan, holat, guruhlar, oxirgi yuborish."""
    has = bool(db.get_session(uid))
    code, label = adb.account_state(uid, has)
    a = adb.account_get(uid)
    g, ch = adb.kind_counts(uid)
    lines = ["<b>👤 Akkaunt</b>", ""]
    if a and (a["username"] or a["tg_id"]):
        lines.append(f"Akkaunt: <b>{escape(a['name'] or '—')}</b> " + (f"@{a['username']}" if a["username"] else f"ID {a['tg_id']}"))
        lines.append(f"ID: <code>{a['tg_id']}</code>" + (f" · raqam: {a['phone_mask']}" if a["phone_mask"] else ""))
    elif has:
        lines.append("Akkaunt ulangan (ma'lumoti hali olinmagan: «🔄 Tekshirish» ni bosing).")
    lines += [f"Holat: <b>{label}</b>",
              f"Tanlangan: <b>{g}</b> guruh · <b>{ch}</b> kanal",
              f"Oxirgi yuborish: <b>{_ts_hm(adb.last_send_ts(uid))}</b>"]
    if code == "flood":
        lines.append("\nTelegram vaqtincha cheklagan. Bot kutib, o'zi davom etadi.")
    if code == "expired":
        lines.append("\nSessiya Telegram tomonidan bekor qilingan. Akkauntni qayta ulang.")
    rows = []
    if has and code != "expired":
        rows.append([B("🔄 Tekshirish", "am:acck"), B("🔁 Almashtirish", "am:accsw")])
        rows.append([B("⏏️ Akkauntni uzish", "am:accoff", "danger")])
    else:
        rows.append([B("🔑 Akkaunt ulash", "ub:connect", "danger")])
    return "\n".join(lines), KB(rows, back="am:menu")


# ---------------------------------------------------------------- ko'rinishlar

def v_menu(uid: int):
    jobs = adb.list_jobs(_scope(uid))
    active = sum(1 for j in jobs if j["status"] == RUNNING)
    paused = sum(1 for j in jobs if j["status"] == PAUSED)
    t0 = _midnight()
    g, ch = adb.kind_counts(uid)
    last = adb.last_send_ts(uid)
    text = (
        "<b>📢 AVTO XABAR</b>\n\n"
        f"👤 Guruhlar ro'yxati: {account_line(uid)} · 🤖 Yuboruvchi: bot\n"
        f"📌 Vazifalar: <b>{active}</b> faol" + (f" · <b>{paused}</b> pauzada" if paused else "") + "\n"
        f"👥 Tanlangan: <b>{g}</b> guruh · <b>{ch}</b> kanal\n"
        f"🕘 Oxirgi: <b>{_ts_hm(last)}</b> · bugun {adb.sent_since(t0, _scope(uid))} ta, xato {adb.errors_since(t0)}"
    )
    rows = [
        [B("➕ Yangi vazifa", "am:new", "success"), B("📋 Vazifalarim", "am:jobs:0", "primary")],
        [B("👤 Akkaunt", "am:acc"), B("👥 Guruhlar", "am:grps:0")],
    ]
    if active:
        rows.append([B("🚨 Barcha vazifalarni pauza qilish", "am:panic", "danger")])
    rows.append([B("⚙️ Qo'shimcha bo'limlar", "am:more")])
    rows.append([B("🏠 Asosiy menyu", "nx:home")])
    return text, KB(rows)


def v_more():
    rows = [
        [B("⏱ Umumiy jadval", "am:sched"), B("📊 Umumiy statistika", "am:stats")],
        [B("📑 Shablonlar", "am:tpls"), B("🕘 Harakatlar tarixi", "am:aud")],
        [B("⚙️ Tizim sozlamalari", "am:set")],
    ]
    return "<b>⚙️ Boshqa</b>", KB(rows, back="am:menu")


def v_jobs(uid: int, page: int):
    jobs = adb.list_jobs(_scope(uid))
    pages = max(1, (len(jobs) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    rows = []
    for j in jobs[page * PAGE:(page + 1) * PAGE]:
        icon = STATUS_LABEL.get(j["status"], "").split(" ")[0]
        n = len(adb.job_chats(j["id"], only_enabled=True))
        owner = f" · {_who(j['owner_id'])}" if is_super(uid) and j["owner_id"] != uid else ""
        rows.append([B(f"{icon} {j['name'][:24]} · {n} guruh{owner}", f"am:job:{j['id']}")])
    if pages > 1:
        rows.append(nav("am:jobs", page, pages))
    rows.append([B("➕ Yangi xabar", "am:new", "success")])
    text = "<b>📋 Boshqaruv</b>\n\n" + ("Vazifani tanlang:" if jobs else "Hozircha vazifa yo'q. «Yangi xabar» ni bosing.")
    return text, KB(rows, back="am:menu")


def v_hub(job):
    st, jid = job["status"], job["id"]
    rows = []
    guide = ""
    if st == DRAFT:                       # 3 qadamli yo'l: xabar -> guruhlar -> interval -> boshlash
        has_msg = bool(job["text"].strip() or job["media_type"])
        has_chats = bool(adb.job_chats(jid, only_enabled=True))
        if not has_msg:
            guide = "\n\n<b>1/3 · Xabarni yozing.</b>"
        elif not has_chats:
            guide = "\n\n<b>2/3 · Guruhlarni tanlang.</b>"
        else:
            guide = f"\n\n<b>3/3 · Intervalni tanlang</b> (hozir: har {am.fmt_interval(job['interval_min'])}), so'ng boshlang."
            rows.append([B(lbl, f"am:wiv:{jid}:{m}") for lbl, m in (("30 daq", 30), ("1 soat", 60), ("2 soat", 120), ("4 soat", 240))])
            rows.append([B("🚀 Boshlash", f"am:go:{jid}", "success")])
    if st in (STOPPED, DONE):
        rows.append([B("🚀 Ishga tushirish", f"am:go:{jid}", "success")])
    elif st == RUNNING:
        rows.append([B("⏸ Pauza", f"am:pause:{jid}", "primary"), B("⏹ To'xtatish", f"am:stop:{jid}", "danger")])
        rows.append([B("🔁 Qayta boshlash", f"am:restart:{jid}")])
    elif st == PAUSED:
        rows.append([B("▶️ Davom ettirish", f"am:resume:{jid}", "success"), B("⏹ To'xtatish", f"am:stop:{jid}", "danger")])
        rows.append([B("🔁 Qayta boshlash", f"am:restart:{jid}")])
    rows += [
        [B("📝 Xabar matni", f"am:msg:{jid}"), B("👥 Qabul qiluvchilar", f"am:grp:{jid}:0")],
        [B("⏱ Yuborish jadvali", f"am:sch:{jid}"), B("👁 Ko'rib chiqish", f"am:prev:{jid}")],
        [B("🧪 Sinov yuborish", f"am:test:{jid}"), B("📊 Natijalar", f"am:jst:{jid}")],
        [B("💾 Shablon sifatida saqlash", f"am:tsave:{jid}"), B("✏️ Vazifa nomi", f"am:ren:{jid}")],
        [B("🗑 Vazifani o'chirish", f"am:del:{jid}", "danger")],
    ]
    return am.job_card(job) + guide, KB(rows, back="am:jobs:0")


def v_sched(job):
    jid = job["id"]
    rows = [
        [B(f"⏱ Takrorlash oralig'i: {am.fmt_interval(job['interval_min'])}", f"am:schi:{jid}")],
        [B(f"⏳ Guruhlar orasidagi kutish: {am.fmt_gap(job['gap_sec'])}", f"am:schg:{jid}")],
        [B("🔁 Takrorlash" if job["repeat"] else "1️⃣ Bir marta", f"am:rep:{jid}")],
        [B("🕐 Boshlanish vaqti", f"am:schs:{jid}"), B("🏁 Tugash vaqti", f"am:sche:{jid}")],
        [B("🔢 Sikllar soni", f"am:schc:{jid}")],
    ]
    text = ("<b>⏱ Jadval</b>\n\n" + am.schedule_text(job) +
            "\n\n<i>Interval barcha guruhlarga bitta sikl yuborib bo'lingandan keyin boshlanadi.</i>")
    return text, KB(rows, back=f"am:job:{jid}")


def v_chooser(job, title: str, kind: str, options, current, custom_cb: str, extra=None, hint: str = ""):
    jid = job["id"]
    btns = [B(("✅ " if val == current else "") + label, f"am:{kind}:{jid}:{val}") for label, val in options]
    rows = pairs(btns, 3)
    if extra:
        rows += extra
    rows.append([B("✍️ O'zim kiritaman", custom_cb)])
    return f"<b>{title}</b>\n\n{hint}", KB(rows, back=f"am:sch:{jid}")


INTERVALS = [("30 daq", 30), ("1 soat", 60), ("2 soat", 120), ("3 soat", 180), ("4 soat", 240),
             ("6 soat", 360), ("12 soat", 720), ("24 soat", 1440)]
GAPS = [("3 s", 3), ("5 s", 5), ("7 s", 7), ("10 s", 10), ("15 s", 15), ("20 s", 20), ("30 s", 30), ("60 s", 60)]


def v_groups(uid: int, job, page: int, items):
    jid = job["id"]
    chosen = adb.chat_ids(jid)
    mx = adb.get_int("max_groups")
    pages = max(1, (len(items) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    rows = []
    for g in items[page * PAGE:(page + 1) * PAGE]:
        mark = "🚫" if not g["can"] else ("✅" if g["id"] in chosen else "▫️")
        tag = " 📣" if g["kind"] == "kanal" else ""
        rows.append([B(f"{mark} {g['title'][:30]}{tag}", f"am:gt:{jid}:{g['id']}:{page}")])
    if pages > 1:
        rows.append(nav(f"am:grp:{jid}", page, pages))
    rows.append([B("✅ Hammasini tanlash", f"am:gall:{jid}"), B("🧹 Tozalash", f"am:gclr:{jid}")])
    rows.append([B("🔄 Yangilash", f"am:gref:{jid}"), B("➕ @username", f"am:gadd:{jid}")])
    rows.append([B(f"👁 Tanlanganlar ({len(chosen)})", f"am:sel:{jid}:0", "primary")])
    text = (f"<b>👥 Guruhlarni tanlash</b> ({len(chosen)}/{mx})\n\n"
            "✅ tanlangan · ▫️ tanlanmagan · 🚫 yozish huquqi yo'q (tanlab bo'lmaydi) · 📣 kanal\n"
            "Faqat akkaunt xabar yubora oladigan guruhlar ishlatiladi.")
    return text, KB(rows, back=f"am:job:{jid}")


def v_selected(job, page: int):
    jid = job["id"]
    chats = adb.job_chats(jid)
    pages = max(1, (len(chats) + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    rows, notes = [], []
    for c in chats[page * PAGE:(page + 1) * PAGE]:
        if not c["enabled"]:
            icon = "⛔"
        elif c["last_status"] == "error":
            icon = "⚠️"
        else:
            icon = "✅"
        if c["last_status"] == "error" and c["last_error"]:
            notes.append(f"{icon} {escape(c['title'][:30])}: {escape(c['last_error'])}")
        rows.append([B(f"{icon} {c['title'][:28]}", f"am:ce:{jid}:{c['chat_id']}:{page}"),
                     B("🗑", f"am:cd:{jid}:{c['chat_id']}:{page}")])
    if pages > 1:
        rows.append(nav(f"am:sel:{jid}", page, pages))
    text = (f"<b>Tanlangan guruhlar</b> ({len(chats)})\n\n"
            "✅ ishlayapti · ⚠️ oxirgi yuborish xato · ⛔ o'chirilgan (yuborilmaydi)\n"
            "Nom — yoqish/o'chirish, 🗑 — ro'yxatdan olib tashlash.")
    if notes:
        text += "\n\n" + "\n".join(notes[:6])
    return text, KB(rows, back=f"am:grp:{jid}:0")


def _line(r) -> str:
    t = datetime.fromtimestamp(r["ts"], TZ).strftime("%d.%m %H:%M")
    icon = {"ok": "✅", "test": "🧪", "error": "❌", "sending": "⏳"}.get(r["status"], "•")
    cyc = f"sikl {r['cycle']}" if r["cycle"] else "sinov"
    s = f"{icon} {t} · {escape(r['chat_title'][:28])} · {cyc}"
    if r["error"]:
        s += f"\n    └ {escape(r['error'])}"
    return s


def v_hist(job, page: int, errors_only: bool):
    jid = job["id"]
    per = 10
    rows_ = adb.logs(jid, per, page * per, errors_only)
    total = adb.logs_count(jid)
    suffix = ":e" if errors_only else ""
    text = f"<b>🕘 Yuborish tarixi</b> — {escape(job['name'])}\n\n" + (
        "\n".join(_line(r) for r in rows_) if rows_ else "Hozircha yozuv yo'q.")
    nav_row = []
    if page > 0:
        nav_row.append(B("◀️", f"am:hist:{jid}:{page - 1}{suffix}"))
    if len(rows_) == per:
        nav_row.append(B("▶️", f"am:hist:{jid}:{page + 1}{suffix}"))
    kb = [nav_row] if nav_row else []
    kb.append([B("✅ Hammasi" if errors_only else "❌ Faqat xatolar", f"am:hist:{jid}:0" + ("" if errors_only else ":e")),
               B("📄 CSV fayl", f"am:csv:{jid}")])
    return text + f"\n\nJami yozuvlar: {total}", KB(kb, back=f"am:jst:{jid}")


def v_jstats(job):
    jid = job["id"]
    st = adb.job_stats(jid)
    chats = adb.job_chats(jid)
    text = [f"<b>📊 {escape(job['name'])}</b>", "",
            f"Sikllar: <b>{job['cycle_no']}</b>",
            f"Yuborilgan: <b>{st['ok']}</b> · Xato: <b>{st['err']}</b>",
            f"Oxirgi yuborish: <b>{am.fmt_ts(st['last'])}</b>", ""]
    for c in chats[:20]:
        icon = "⛔" if not c["enabled"] else ("⚠️" if c["last_status"] == "error" else "✅")
        text.append(f"{icon} {escape(c['title'][:30])}" + (f" — {escape(c['last_error'])}" if c["last_error"] else ""))
    rows = [[B("🕘 Tarix", f"am:hist:{jid}:0"), B("📄 CSV fayl", f"am:csv:{jid}")]]
    return "\n".join(text), KB(rows, back=f"am:job:{jid}")


def v_stats(uid: int):
    t0 = _midnight()
    week = t0 - 6 * 86400
    per = adb.per_job_since(t0)
    lim = adb.get_int("daily_limit")
    used = adb.sent_since(t0, uid)
    lines = ["<b>📊 Statistika</b>", "",
             f"Bugun: ✅ <b>{adb.sent_since(t0, _scope(uid))}</b> · ❌ <b>{adb.errors_since(t0)}</b>",
             f"7 kun: ✅ <b>{adb.sent_since(week, _scope(uid))}</b> · ❌ <b>{adb.errors_since(week)}</b>",
             f"Sizning kunlik limitingiz: <b>{used}</b>" + (f" / {lim}" if lim else " (cheksiz)"), "",
             "<b>Bugun vazifalar bo'yicha:</b>"]
    rows = []
    allowed = {j["id"] for j in adb.list_jobs(_scope(uid))}
    shown = False
    for r in per:
        if r["id"] in allowed:
            shown = True
            lines.append(f"• {escape(r['name'][:28])}: ✅ {r['ok'] or 0} · ❌ {r['err'] or 0}")
            rows.append([B(f"📊 {r['name'][:30]}", f"am:jst:{r['id']}")])
    if not shown:
        lines.append("hali yuborilmagan")
    return "\n".join(lines), KB(rows[:8], back="am:menu")


def v_sched_overview(uid: int):
    jobs = [j for j in adb.list_jobs(_scope(uid)) if j["status"] in (RUNNING, PAUSED)]
    lines = ["<b>⏱ Jadval</b>", ""]
    rows = []
    run = sched.running_ids()
    for j in jobs:
        if j["status"] == PAUSED:
            nxt = f"⏸ pauza{': ' + escape(j['pause_reason']) if j['pause_reason'] else ''}"
        elif j["id"] in run or j["cycle_active"]:
            nxt = "hozir yuborilmoqda"
        elif j["start_ts"] > adb.now():
            nxt = f"boshlanadi: {am.fmt_short(j['start_ts'])}"
        else:
            nxt = f"keyingi: {am.fmt_short(j['next_run_ts'])}"
        every = f"har {am.fmt_interval(j['interval_min'])}" if j["repeat"] else "bir marta"
        lines.append(f"{STATUS_LABEL[j['status']].split(' ')[0]} <b>{escape(j['name'])}</b>\n    {nxt} · {every} · {am.fmt_gap(j['gap_sec'])}")
        rows.append([B(j["name"][:34], f"am:job:{j['id']}")])
    if not jobs:
        lines.append("Faol yoki pauzadagi vazifa yo'q.")
    return "\n".join(lines), KB(rows[:10], back="am:menu")


def v_account_groups(items, uid: int, page: int):
    per = 12
    pages = max(1, (len(items) + per - 1) // per)
    page = max(0, min(page, pages - 1))
    health = adb.chat_health(uid)
    lines = [f"<b>👥 Akkaunt guruhlari</b> ({len(items)})", "",
             "✅ yozish mumkin · 🚫 ruxsat yo'q · ⚠️ oxirgi yuborish xato", ""]
    for g in items[page * per:(page + 1) * per]:
        icon = "🚫" if not g["can"] else ("⚠️" if g["id"] in health else "✅")
        u = f" @{g['username']}" if g["username"] else ""
        m = f" · {g['members']}" if g["members"] else ""
        extra = f"\n    └ {escape(g['why'])}" if not g["can"] else (f"\n    └ {escape(health[g['id']])}" if g["id"] in health else "")
        lines.append(f"{icon} {escape(g['title'][:34])}{escape(u)}{m}{extra}")
    rows = []
    if pages > 1:
        rows.append(nav("am:grps", page, pages))
    rows.append([B("🔄 Yangilash", "am:grefa")])
    return "\n".join(lines), KB(rows, back="am:menu")


def v_templates():
    tpls = adb.list_templates()
    rows = [[B(f"📑 {t['name'][:32]}", f"am:tv:{t['id']}")] for t in tpls[:20]]
    text = "<b>📑 Shablonlar</b>\n\n" + (
        "Saqlangan e'lonlar. Vazifa ichida «📝 Xabar» → «Shablondan» orqali ishlatiladi."
        if tpls else "Hozircha shablon yo'q. Vazifa ichida «💾 Shablon» tugmasi bilan saqlang.")
    return text, KB(rows, back="am:menu")


def v_settings(uid: int):
    g = adb.get_int
    sup = is_super(uid)
    lock = "" if sup else " 🔒"
    mode = "faqat tanlangan adminlar" if adb.get_setting("perm_mode") == "list" else "barcha adminlar"
    text = (
        "<b>⚙️ Sozlamalar</b>\n\n"
        "<b>Yangi vazifalar uchun standart:</b>\n"
        f"⏱ Interval: <b>{am.fmt_interval(g('interval_min'))}</b>\n"
        f"⏳ Guruhlar orasida: <b>{am.fmt_gap(g('gap_sec'))}</b>\n\n"
        "<b>Xavfsizlik chegaralari</b> (bosh admin o'zgartiradi):\n"
        f"• Eng kam kutish: {am.fmt_gap(g('min_gap_sec'))}\n"
        f"• Eng kam interval: {am.fmt_interval(g('min_interval_min'))}\n"
        f"• Vazifadagi eng ko'p guruh: {g('max_groups')}\n"
        f"• Kunlik limit (akkaunt): {g('daily_limit') or 'cheksiz'}\n"
        f"• Ketma-ket {g('disable_after')} xatodan keyin guruh o'chiriladi\n\n"
        f"Kirish huquqi: <b>{mode}</b>\n"
        f"Sikl hisoboti: <b>{'yoqilgan' if adb.get_setting('notify_done') == '1' else 'oʻchirilgan'}</b>"
    )
    rows = [
        [B("⏱ Standart interval", "am:sv:interval_min"), B("⏳ Standart kutish", "am:sv:gap_sec")],
        [B("🔔 Sikl hisoboti", "am:snotify")],
        [B("Eng kam kutish" + lock, "am:sv:min_gap_sec"), B("Eng kam interval" + lock, "am:sv:min_interval_min")],
        [B("Eng ko'p guruh" + lock, "am:sv:max_groups"), B("Kunlik limit" + lock, "am:sv:daily_limit")],
        [B("Xato bo'yicha o'chirish" + lock, "am:sv:disable_after")],
    ]
    if sup:
        rows.append([B("👤 Kirish huquqi", "am:adm", "primary")])
    return text, KB(rows, back="am:menu")


def v_perm():
    mode = adb.get_setting("perm_mode")
    ids = [x.strip() for x in adb.get_setting("allowed_admins").split(",") if x.strip()]
    text = ("<b>👤 Kirish huquqi</b>\n\nBosh admin doim kira oladi.\n"
            f"Rejim: <b>{'faqat ro‘yxatdagi adminlar' if mode == 'list' else 'barcha adminlar'}</b>\n\n")
    text += ("Ruxsat berilganlar:\n" + "\n".join(f"• {escape(_who(int(i)))}" for i in ids if i.isdigit())
             if ids else "Ro'yxat bo'sh.")
    rows = [[B("Rejim: barcha adminlar ✅" if mode != "list" else "Rejim: faqat ro'yxat ✅", "am:admmode")],
            [B("➕ Admin qo'shish", "am:admadd")]]
    rows += [[B(f"❌ {_who(int(i))}", f"am:admdel:{i}")] for i in ids[:10] if i.isdigit()]
    return text, KB(rows, back="am:set")


def v_audit():
    rows = adb.audit_list(20)
    names = {"start": "ishga tushirdi", "pause": "pauza qildi", "auto-pause": "avto-pauza", "resume": "davom ettirdi",
             "stop": "to'xtatdi", "restart": "qayta boshladi", "delete": "o'chirdi", "create": "yaratdi",
             "message": "xabarni o'zgartirdi", "groups": "guruhlarni o'zgartirdi",
             "schedule": "jadvalni o'zgartirdi", "done": "yakunlandi", "test": "sinov yubordi",
             "settings": "sozlamani o'zgartirdi", "rename": "nomini o'zgartirdi", "template": "shablon"}
    lines = ["<b>🕘 Admin tarixi</b> (so'nggi 20)", ""]
    for r in rows:
        t = datetime.fromtimestamp(r["ts"], TZ).strftime("%d.%m %H:%M")
        job = adb.get_job(r["job_id"]) if r["job_id"] else None
        jn = f" · {escape(job['name'][:20])}" if job else ""
        det = f" ({escape(r['details'][:40])})" if r["details"] else ""
        lines.append(f"{t} · {escape(_who(r['actor_id']))} {names.get(r['action'], r['action'])}{jn}{det}")
    if not rows:
        lines.append("Hozircha yozuv yo'q.")
    return "\n".join(lines), KB([], back="am:menu")


# ---------------------------------------------------------------- kirish

@router.callback_query(F.data == "am:panic")
async def cb_panic(cb: CallbackQuery):
    """Bir bosishda hamma ishlayotgan vazifani pauzaga qo'yadi (oddiy admin faqat o'zinikini)."""
    uid = cb.from_user.id
    n = am.emergency_pause(uid, _scope(uid))
    await cb.answer(f"🚨 {n} ta vazifa pauzaga qo'yildi" if n else "Ishlayotgan vazifa yo'q", show_alert=True)
    text, kb = v_menu(uid)
    await show(cb, text, kb)


@router.message(Command("avto", "avtoxabar"))
async def cmd_avto(message: Message, state: FSMContext):
    await state.clear()
    text, kb = v_menu(message.from_user.id)
    await message.answer(text, reply_markup=kb)


@router.message(botcfg.Btn("automsg"))
async def btn_avto(message: Message, state: FSMContext):
    """Asosiy menyudagi «📢 AVTO XABAR» tugmasi."""
    await state.clear()
    text, kb = v_menu(message.from_user.id)
    await message.answer(text, reply_markup=kb)


@deny_router.message(botcfg.Btn("automsg"))
async def btn_avto_denied(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Sizda AVTO XABAR bo'limiga ruxsat yo'q.")


@deny_router.callback_query(F.data.startswith("am:"))
async def denied(cb: CallbackQuery):
    await cb.answer("Sizda AVTO XABAR bo'limiga ruxsat yo'q.", show_alert=True)


# ---------------------------------------------------------------- tugmalar

@router.callback_query(F.data.startswith("am:"))
async def on_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    uid = cb.from_user.id
    p = cb.data.split(":")
    act = p[1]
    a = p[2:]
    if act == "noop":
        await cb.answer()
        return
    await state.clear()
    toast, alert = None, False

    async def hub(job, note=None):
        nonlocal toast
        toast = note or toast
        await show(cb, *v_hub(adb.get_job(job["id"])))

    # ---- umumiy menyular
    if act == "menu":
        await show(cb, *v_menu(uid))
    elif act == "jobs":
        await show(cb, *v_jobs(uid, int(a[0]) if a else 0))
    elif act == "sched":
        await show(cb, *v_sched_overview(uid))
    elif act == "stats":
        await show(cb, *v_stats(uid))
    elif act == "aud":
        await show(cb, *v_audit())
    elif act == "tpls":
        await show(cb, *v_templates())
    elif act == "set":
        await show(cb, *v_settings(uid))

    # ---- yangi vazifa
    elif act == "more":
        await show(cb, *v_more())
    elif act == "acc":
        await show(cb, *v_account(uid))
    elif act == "acck":          # akkaunt ma'lumotini Telegramdan yangilash
        c = await sender.userbot.get_client(uid)
        if c is None:
            toast, alert = "Akkauntga ulanib bo'lmadi: qayta ulang.", True
        else:
            try:
                me = await c.get_me()
                sender.userbot._account_hook("save", uid, me)
                toast = "Akkaunt faol"
            except Exception:
                logging.exception("akkauntni tekshirib bo'lmadi")
                toast, alert = "Tekshirib bo'lmadi, birozdan keyin urinib ko'ring.", True
        await show(cb, *v_account(uid))
    elif act == "accsw":
        await show(cb, "<b>Akkauntni almashtirish</b>\n\nHozirgi akkaunt uziladi (Telegramdagi seans tugatiladi), ishlayotgan "
                       "vazifalar pauzaga qo'yiladi. So'ng yangi akkauntni ulaysiz.",
                   KB([[B("✅ Ha, almashtirish", "am:accswy", "danger")]], back="am:acc"))
    elif act == "accswy":
        await sender.userbot.logout(uid)
        am.emergency_pause(uid, uid)
        text, kb = sender.userbot.consent_view()
        await show(cb, "Eski akkaunt uzildi.\n\n" + text, kb)
    elif act == "accoff":
        await show(cb, "<b>Akkaunt uzilsinmi?</b>\n\nTelegramdagi seans tugatiladi, shifrlangan sessiya va akkaunt ma'lumoti "
                       "o'chiriladi, ishlayotgan vazifalar pauzaga qo'yiladi. Vazifalar va xabarlar saqlanib qoladi.",
                   KB([[B("⏏️ Ha, uzish", "am:accoffy", "danger")]], back="am:acc"))
    elif act == "accoffy":
        await sender.userbot.logout(uid)
        n = am.emergency_pause(uid, uid)
        adb.audit(uid, "account", 0, "akkaunt uzildi")
        toast = "Akkaunt uzildi" + (f", {n} ta vazifa pauzada" if n else "")
        await show(cb, *v_account(uid))
    elif act == "wiv":           # tez interval tanlash (3-qadam)
        job = _job(uid, a[0])
        if not job:
            toast, alert = "Vazifa topilmadi", True
            await show(cb, *v_menu(uid))
        else:
            if len(a) > 1 and a[1].isdigit() and int(a[1]) >= adb.get_int("min_interval_min"):
                adb.update_job(job["id"], interval_min=int(a[1]), repeat=1)
            await hub(job)
    elif act == "new":
        jid = adb.create_job(uid, "")
        adb.audit(uid, "create", jid)
        await state.set_state(S.content)
        await state.update_data(job=jid)
        await show(cb, "<b>1/3 · Xabarni yuboring</b>\n\n" + CONTENT_PROMPT,
                   KB([[B("Shablondan", f"am:tpl:{jid}")]], back=f"am:job:{jid}"))
    elif act == "newdef":
        jid = adb.create_job(uid, "")
        adb.audit(uid, "create", jid)
        await state.set_state(S.content)
        await state.update_data(job=jid)
        await show(cb, CONTENT_PROMPT, KB([[B("Shablondan", f"am:tpl:{jid}")]], back=f"am:job:{jid}"))

    # ---- guruhlar (akkaunt bo'yicha umumiy ko'rinish)
    elif act in ("grps", "grefa"):
        items = await sender.get_groups(uid, refresh=(act == "grefa"))
        if items is None:
            await show(cb, *_no_account())
        else:
            await show(cb, *v_account_groups(items, uid, int(a[0]) if a and act == "grps" else 0))

    # ---- shablonlar
    elif act == "tv":
        t = adb.get_template(int(a[0]))
        if not t:
            toast = "Shablon topilmadi"
            await show(cb, *v_templates())
        else:
            tmp = {"text": t["text"], "entities": t["entities"], "media_type": t["media_type"],
                   "media_file_id": t["media_file_id"], "fwd_from": t["fwd_from"], "fwd_msg": t["fwd_msg"]}
            await send_preview(bot, uid, tmp)
            await cb.message.answer(f"📑 <b>{escape(t['name'])}</b>",
                                    reply_markup=KB([[B("🗑 O'chirish", f"am:tdel:{t['id']}", "danger")]], back="am:tpls"))
    elif act == "tdel":
        adb.del_template(int(a[0]))
        adb.audit(uid, "template", 0, "o'chirildi")
        toast = "Shablon o'chirildi"
        await show(cb, *v_templates())

    # ---- sozlamalar
    elif act == "sv":
        key = a[0]
        if key in SUPER_KEYS and not is_super(uid):
            toast, alert = "Bu chegarani faqat bosh admin o'zgartiradi.", True
            await show(cb, *v_settings(uid))
        else:
            await state.set_state(S.value)
            await state.update_data(kind="set", key=key)
            await show(cb, SET_PROMPTS.get(key, "Yangi qiymatni yozing."), KB([], back="am:set"))
    elif act == "snotify":
        adb.set_setting("notify_done", "0" if adb.get_setting("notify_done") == "1" else "1")
        await show(cb, *v_settings(uid))
    elif act in ("adm", "admmode", "admadd", "admdel"):
        if not is_super(uid):
            toast, alert = "Faqat bosh admin.", True
            await show(cb, *v_settings(uid))
        elif act == "adm":
            await show(cb, *v_perm())
        elif act == "admmode":
            adb.set_setting("perm_mode", "all" if adb.get_setting("perm_mode") == "list" else "list")
            adb.audit(uid, "settings", 0, "kirish rejimi")
            await show(cb, *v_perm())
        elif act == "admadd":
            await state.set_state(S.value)
            await state.update_data(kind="admadd")
            await show(cb, "Ruxsat bermoqchi bo'lgan adminning Telegram ID yoki @username ini yozing "
                           "(u avval admin bo'lishi kerak).", KB([], back="am:adm"))
        else:
            ids = [x for x in adb.get_setting("allowed_admins").split(",") if x.strip() and x.strip() != a[0]]
            adb.set_setting("allowed_admins", ",".join(ids))
            adb.audit(uid, "settings", 0, f"ruxsat olindi: {a[0]}")
            await show(cb, *v_perm())

    # ---- bitta vazifa
    else:
        job = _job(uid, a[0] if a else None)
        if not job:
            toast, alert = "Vazifa topilmadi yoki sizga tegishli emas.", True
            await show(cb, *v_jobs(uid, 0))
            await cb.answer(toast, show_alert=alert)
            return
        res = await job_action(cb, state, bot, uid, act, a, job)
        if res is None:                       # callback ichida allaqachon javob berilgan
            return
        toast, alert = res
    await cb.answer(toast, show_alert=alert)


CONTENT_PROMPT = (
    "<b>📝 Xabarni yuboring</b>\n\n"
    "Matn, rasm (izoh bilan) yoki video (izoh bilan) yuboring. Formatlash (qalin, havola, emoji, "
    "spoyler) saqlanadi.\n\n↪️ Kanaldagi postni forward qilsangiz, guruhlarga ham o'sha kanaldan uzatilgan bo'lib boradi.\n\n"
    "ℹ️ O'zingiz yozgan xabarda tugma bo'lmaydi. Akkauntingiz kanalni ko'ra olishi kerak.\n"
    "Rasm/video izohi 1024 belgigacha, fayl 20 MB gacha."
)
SET_PROMPTS = {
    "interval_min": "Standart intervalni yozing (yangi vazifalar uchun).\nMasalan: <code>2</code> (soat), <code>90m</code>, <code>1.5 soat</code>, <code>1 kun</code>",
    "gap_sec": "Guruhlar orasidagi standart kutishni yozing.\nMasalan: <code>5</code> (soniya), <code>30</code>, <code>1m</code>",
    "min_gap_sec": "Guruhlar orasidagi ENG KAM kutish (soniya). Masalan: <code>2</code>",
    "min_interval_min": "ENG KAM interval. Masalan: <code>5m</code> yoki <code>1 soat</code>",
    "max_groups": "Bitta vazifadagi eng ko'p guruh soni (1–200). Masalan: <code>50</code>",
    "daily_limit": "Bitta akkauntdan kuniga eng ko'p xabar soni (0 = cheksiz). Masalan: <code>500</code>",
    "disable_after": "Necha marta ketma-ket xatodan keyin guruh o'chirilsin (1–20)? Masalan: <code>3</code>",
}


async def job_action(cb: CallbackQuery, state: FSMContext, bot: Bot, uid: int, act: str, a: list, job):
    """Bitta vazifa bilan bog'liq tugmalar. (toast, alert) qaytaradi."""
    jid = job["id"]
    toast, alert = None, False

    async def hub(note=None):
        await show(cb, *v_hub(adb.get_job(jid)))
        return note

    if act == "job":
        await hub()

    # ---- nomi
    elif act == "ren":
        await state.set_state(S.name)
        await state.update_data(job=jid)
        await show(cb, "Yangi nomni yozing:", KB([], back=f"am:job:{jid}"))

    # ---- xabar
    elif act == "msg":
        await state.set_state(S.content)
        await state.update_data(job=jid)
        await show(cb, CONTENT_PROMPT, KB([[B("Shablondan", f"am:tpl:{jid}")]], back=f"am:job:{jid}"))
    elif act == "tpl":
        tpls = adb.list_templates()
        rows = [[B(f"📑 {t['name'][:32]}", f"am:tplu:{jid}:{t['id']}")] for t in tpls[:20]]
        await show(cb, "<b>Shablonni tanlang</b>" if tpls else "Hozircha shablon yo'q.", KB(rows, back=f"am:msg:{jid}"))
    elif act == "tplu":
        t = adb.get_template(int(a[1]))
        if not t:
            toast = "Shablon topilmadi"
        else:
            am.set_content(uid, jid, {"text": t["text"], "entities": t["entities"], "media_type": t["media_type"],
                                      "media_file_id": t["media_file_id"], "media_uid": t["media_uid"],
                                      "fwd_from": t["fwd_from"], "fwd_msg": t["fwd_msg"]})
            toast = "Shablon qo'llandi"
        toast = await hub(toast)
    elif act == "tsave":
        if not (job["text"].strip() or job["media_type"]):
            toast, alert = "Avval xabar yarating.", True
        else:
            await state.set_state(S.tplname)
            await state.update_data(job=jid)
            await show(cb, "Shablon nomini yozing:", KB([[B("Vazifa nomi bilan", f"am:tsaved:{jid}")]], back=f"am:job:{jid}"))
    elif act == "tsaved":
        _save_template(uid, job, job["name"])
        toast = "Shablon saqlandi"
        toast = await hub(toast)

    # ---- preview / ishga tushirish
    elif act == "prev":
        if not (job["text"].strip() or job["media_type"]):
            toast, alert = "Avval xabar yarating.", True
        else:
            await send_preview(bot, uid, job)
            toast = "Preview yuborildi"
    elif act == "go" and not db.get_session(job["owner_id"]):
        await show(cb, *_no_account(expired=adb.account_state(job["owner_id"], False)[0] == "expired"))
    elif act == "go":
        probs = am.job_problems(job)
        if probs:
            toast, alert = "Ishga tushirib bo'lmaydi: " + ", ".join(probs) + ".", True
        else:
            await send_preview(bot, uid, job)
            await cb.message.answer(
                "<b>🚀 Ishga tushirishni tasdiqlang</b>\n\n" + am.job_card(job),
                reply_markup=KB([[B("🚀 Ishga tushirish", f"am:goy:{jid}", "success")]], back=f"am:job:{jid}"))
    elif act == "goy":
        err = am.start_job(uid, jid)
        if err:
            toast, alert = err, True
        else:
            toast = "🚀 Ishga tushdi"
        await hub()
    elif act == "pause":
        am.pause_job(uid, jid)
        toast = "Pauza"
        await hub()
    elif act == "resume":
        err = am.resume_job(uid, jid)
        toast, alert = (err, True) if err else ("Davom etmoqda", False)
        await hub()
    elif act == "stop":
        await show(cb, f"<b>{escape(job['name'])}</b> to'liq to'xtatilsinmi? Keyin uni qayta ishga tushirish mumkin.",
                   KB([[B("⏹ Ha, to'xtatish", f"am:stopy:{jid}", "danger")]], back=f"am:job:{jid}"))
    elif act == "stopy":
        am.stop_job(uid, jid)
        toast = "To'xtatildi"
        await hub()
    elif act == "restart":
        await show(cb, "Yangi sikl darhol boshlansinmi? (Jadvalni kutmasdan, barcha guruhlarga qaytadan yuboriladi.)",
                   KB([[B("🔁 Ha, qayta boshlash", f"am:restarty:{jid}", "primary")]], back=f"am:job:{jid}"))
    elif act == "restarty":
        err = am.restart_job(uid, jid)
        toast, alert = (err, True) if err else ("Yangi sikl boshlanadi", False)
        await hub()
    elif act == "del":
        await show(cb, f"<b>{escape(job['name'])}</b> o'chirilsinmi? Yuborish tarixi saqlanib qoladi.",
                   KB([[B("🗑 Ha, o'chirish", f"am:dely:{jid}", "danger")]], back=f"am:job:{jid}"))
    elif act == "dely":
        am.delete_job(uid, jid)
        toast = "O'chirildi"
        await show(cb, *v_jobs(uid, 0))

    # ---- sinov (bitta guruhga)
    elif act == "test":
        chats = adb.job_chats(jid, only_enabled=True)
        if not (job["text"].strip() or job["media_type"]):
            toast, alert = "Avval xabar yarating.", True
        elif not chats:
            toast, alert = "Avval guruh tanlang.", True
        else:
            rows = [[B(f"🧪 {c['title'][:34]}", f"am:testy:{jid}:{c['chat_id']}")] for c in chats[:15]]
            await show(cb, "<b>🧪 Sinov</b>\n\nXabar faqat tanlangan BITTA guruhga yuboriladi "
                           "(jadvalga ta'sir qilmaydi).", KB(rows, back=f"am:job:{jid}"))
    elif act == "testy":
        cid = int(a[1])
        await cb.answer("Yuborilmoqda…")
        ok, err = await sender.send_test(bot, jid, cid)
        chat = next((c for c in adb.job_chats(jid) if c["chat_id"] == cid), None)
        title = escape(chat["title"]) if chat else str(cid)
        adb.audit(uid, "test", jid, title[:40])
        await cb.message.answer(f"✅ Sinov xabari yuborildi: <b>{title}</b>" if ok else
                                f"❌ Sinov muvaffaqiyatsiz: <b>{title}</b>\n{escape(err)}",
                                reply_markup=KB([], back=f"am:job:{jid}"))
        return None

    # ---- guruhlar
    elif act in ("grp", "gt", "gall", "gclr", "gref", "gadd", "sel", "ce", "cd"):
        return await groups_action(cb, state, uid, act, a, job)

    # ---- jadval
    elif act in ("sch", "schi", "schg", "schs", "sche", "schc", "int", "intc", "gap", "gapc", "rep",
                 "sti", "stic", "eni", "enic", "cyc", "cycc"):
        return await schedule_action(cb, state, uid, act, a, job)

    # ---- statistika / tarix
    elif act == "jst":
        await show(cb, *v_jstats(job))
    elif act == "hist":
        await show(cb, *v_hist(job, int(a[1]) if len(a) > 1 else 0, len(a) > 2 and a[2] == "e"))
    elif act == "csv":
        await bot.send_document(uid, BufferedInputFile(_csv(job), filename=f"avto_xabar_{jid:03d}.csv"),
                                caption=f"{escape(job['name'])}: yuborish tarixi")
        toast = "Fayl yuborildi"
    else:
        await hub()
    return toast, alert


async def groups_action(cb, state, uid, act, a, job):
    jid = job["id"]
    toast, alert = None, False
    mx = adb.get_int("max_groups")
    if act in ("grp", "gt", "gall", "gref"):
        items = await sender.get_groups(uid, refresh=(act == "gref"))
        if items is None:
            await show(cb, *_no_account())
            return None, False
    if act == "grp":
        await show(cb, *v_groups(uid, job, int(a[1]) if len(a) > 1 else 0, items))
    elif act == "gref":
        toast = "Ro'yxat yangilandi"
        await show(cb, *v_groups(uid, job, 0, items))
    elif act == "gt":
        cid, page = int(a[1]), int(a[2])
        g = next((x for x in items if x["id"] == cid), None)
        if g is None:
            toast = "Guruh topilmadi, ro'yxatni yangilang"
        elif not g["can"]:
            toast, alert = f"🚫 {g['why']}", True
        elif cid in adb.chat_ids(jid):
            adb.del_chat(jid, cid)
            adb.audit(uid, "groups", jid, f"− {g['title'][:30]}")
        elif len(adb.chat_ids(jid)) >= mx:
            toast, alert = f"Eng ko'pi {mx} ta guruh.", True
        else:
            adb.add_chat(jid, cid, g["title"], g["username"], g.get("kind", ""))
            adb.audit(uid, "groups", jid, f"+ {g['title'][:30]}")
        await show(cb, *v_groups(uid, adb.get_job(jid), page, items))
    elif act == "gall":
        have = adb.chat_ids(jid)
        added = 0
        for g in items:
            if g["can"] and g["id"] not in have and len(have) < mx:
                adb.add_chat(jid, g["id"], g["title"], g["username"], g.get("kind", ""))
                have.add(g["id"])
                added += 1
        adb.audit(uid, "groups", jid, f"+{added} (hammasi)")
        toast = f"{added} ta qo'shildi" + (f" (chegara {mx})" if len(have) >= mx else "")
        await show(cb, *v_groups(uid, adb.get_job(jid), 0, items))
    elif act == "gclr":
        adb.clear_chats(jid)
        adb.audit(uid, "groups", jid, "tozalandi")
        toast = "Tozalandi"
        items = await sender.get_groups(uid) or []
        await show(cb, *v_groups(uid, adb.get_job(jid), 0, items))
    elif act == "gadd":
        await state.set_state(S.addchat)
        await state.update_data(job=jid)
        await show(cb, "Guruh yoki kanalning @username i yoki havolasini yozing.\nMasalan: <code>@guruh_nomi</code>\n"
                       "(Taklif havolasi t.me/+... ishlamaydi: avval o'sha guruhga akkaunt bilan kiring va ro'yxatdan tanlang.)",
                   KB([], back=f"am:grp:{jid}:0"))
    elif act == "sel":
        await show(cb, *v_selected(job, int(a[1]) if len(a) > 1 else 0))
    elif act == "ce":
        cid, page = int(a[1]), int(a[2])
        row = next((c for c in adb.job_chats(jid) if c["chat_id"] == cid), None)
        if row:
            adb.set_chat_enabled(jid, cid, not row["enabled"])
            adb.audit(uid, "groups", jid, ("yoqildi " if not row["enabled"] else "o'chirildi ") + row["title"][:30])
        await show(cb, *v_selected(adb.get_job(jid), page))
    elif act == "cd":
        cid, page = int(a[1]), int(a[2])
        adb.del_chat(jid, cid)
        adb.audit(uid, "groups", jid, f"− {cid}")
        await show(cb, *v_selected(adb.get_job(jid), page))
    return toast, alert


async def schedule_action(cb, state, uid, act, a, job):
    jid = job["id"]
    toast, alert = None, False
    now = adb.now()

    def done(note, field_audit):
        adb.audit(uid, "schedule", jid, field_audit)
        return note

    if act == "sch":
        await show(cb, *v_sched(job))
    elif act == "schi":
        await show(cb, *v_chooser(job, "⏱ Takrorlash oralig'i", "int", INTERVALS, job["interval_min"], f"am:intc:{jid}",
                                  hint="Interval barcha guruhlarga bitta sikl yuborib bo'linganidan keyin boshlanadi."))
    elif act == "int":
        m = int(a[1])
        err = am.validate_interval(m)
        if err:
            toast, alert = err, True
        else:
            adb.update_job(jid, interval_min=m)
            toast = done("Saqlandi", f"interval {am.fmt_interval(m)}")
        await show(cb, *v_sched(adb.get_job(jid)))
    elif act in ("intc", "gapc", "stic", "enic", "cycc"):
        kind = {"intc": "int", "gapc": "gap", "stic": "st", "enic": "en", "cycc": "cyc"}[act]
        prompts = {
            "int": "Intervalni yozing.\nMasalan: <code>2</code> (soat), <code>90m</code>, <code>1.5 soat</code>, <code>1:30</code>, <code>1 kun</code>",
            "gap": "Guruhlar orasidagi kutishni yozing.\nMasalan: <code>5</code> (soniya), <code>12</code>, <code>1m</code>",
            "st": "Boshlanish vaqtini yozing.\nMasalan: <code>18:30</code> (bugun/ertaga), <code>25.12 20:00</code>, <code>25.12.2026 20:00</code>",
            "en": "Tugash sanasini yozing.\nMasalan: <code>31.12</code> (kun oxirigacha), <code>31.12.2026 23:00</code>",
            "cyc": "Nechta sikl bajarilsin? Son yozing (0 = cheksiz).",
        }
        await state.set_state(S.value)
        await state.update_data(kind=kind, job=jid)
        await show(cb, prompts[kind], KB([], back=f"am:sch:{jid}"))
    elif act == "schg":
        await show(cb, *v_chooser(job, "⏳ Guruhlar orasidagi kutish", "gap", GAPS, job["gap_sec"], f"am:gapc:{jid}",
                                  hint="Har bir guruhga yuborgandan keyin keyingisigacha kutiladi."))
    elif act == "gap":
        s = int(a[1])
        err = am.validate_gap(s)
        if err:
            toast, alert = err, True
        else:
            adb.update_job(jid, gap_sec=s)
            toast = done("Saqlandi", f"kutish {am.fmt_gap(s)}")
        await show(cb, *v_sched(adb.get_job(jid)))
    elif act == "rep":
        adb.update_job(jid, repeat=0 if job["repeat"] else 1)
        toast = done("Saqlandi", "bir marta" if job["repeat"] else "takrorlash")
        await show(cb, *v_sched(adb.get_job(jid)))
    elif act == "schs":
        opts = [("Hozir", "now"), ("+30 daq", "30"), ("+1 soat", "60"), ("+3 soat", "180")]
        cur = "now" if not job["start_ts"] else None
        await show(cb, *v_chooser(job, "🕐 Boshlanish vaqti", "sti", opts, cur, f"am:stic:{jid}",
                                  hint=f"Hozir: <b>{am.fmt_ts(job['start_ts']) if job['start_ts'] else 'ishga tushirilishi bilan'}</b>"))
    elif act == "sti":
        v = a[1]
        adb.update_job(jid, start_ts=0 if v == "now" else now + int(v) * 60)
        if v != "now" and job["status"] == RUNNING and not job["cycle_active"]:
            adb.update_job(jid, next_run_ts=now + int(v) * 60)
        toast = done("Saqlandi", "boshlanish")
        await show(cb, *v_sched(adb.get_job(jid)))
    elif act == "sche":
        opts = [("Cheksiz", "0"), ("Bugun 23:59", "today"), ("+1 kun", "1"), ("+3 kun", "3"), ("+7 kun", "7"), ("+30 kun", "30")]
        cur = "0" if not job["end_ts"] else None
        await show(cb, *v_chooser(job, "🏁 Tugash vaqti", "eni", opts, cur, f"am:enic:{jid}",
                                  hint=f"Hozir: <b>{am.fmt_ts(job['end_ts']) if job['end_ts'] else 'cheksiz'}</b>"))
    elif act == "eni":
        v = a[1]
        if v == "0":
            ts = 0
        elif v == "today":
            ts = int(datetime.now(TZ).replace(hour=23, minute=59, second=0, microsecond=0).timestamp())
        else:
            ts = now + int(v) * 86400
        adb.update_job(jid, end_ts=ts)
        toast = done("Saqlandi", "tugash")
        await show(cb, *v_sched(adb.get_job(jid)))
    elif act == "schc":
        opts = [("Cheksiz", "0"), ("1", "1"), ("3", "3"), ("5", "5"), ("10", "10"), ("24", "24")]
        cur = str(job["max_cycles"])
        await show(cb, *v_chooser(job, "🔢 Sikllar soni", "cyc", opts, cur, f"am:cycc:{jid}",
                                  hint="Shuncha sikldan keyin vazifa yakunlanadi."))
    elif act == "cyc":
        adb.update_job(jid, max_cycles=int(a[1]))
        toast = done("Saqlandi", "sikllar soni")
        await show(cb, *v_sched(adb.get_job(jid)))
    return toast, alert


# ---------------------------------------------------------------- matn kiritish (FSM)

def _save_template(uid: int, job, name: str) -> None:
    adb.add_template(name[:60], job["text"], job["entities"], job["media_type"], job["media_file_id"],
                     job["media_uid"], uid, job["fwd_from"], job["fwd_msg"])
    adb.audit(uid, "template", job["id"], name[:40])


def _csv(job) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Xabar ID", "Sikl raqami", "Guruh nomi", "Yuborilgan vaqt", "Holat", "Xato sababi"])
    for r in adb.all_logs(job["id"]):
        w.writerow([job["id"], r["cycle"], r["chat_title"],
                    datetime.fromtimestamp(r["ts"], TZ).strftime("%Y-%m-%d %H:%M:%S"),
                    {"ok": "Yuborildi", "test": "Sinov", "error": "Xato", "sending": "Noaniq"}.get(r["status"], r["status"]),
                    r["error"]])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


async def _own_job(message: Message, state: FSMContext):
    data = await state.get_data()
    job = _job(message.from_user.id, data.get("job"))
    return data, job


@router.message(S.name, NOT_SPECIAL)
async def got_name(message: Message, state: FSMContext):
    uid = message.from_user.id
    name = message.text.strip()[:60]
    data = await state.get_data()
    if data.get("job"):                                  # nomini o'zgartirish
        job = _job(uid, data["job"])
        await state.clear()
        if job:
            adb.update_job(job["id"], name=name)
            adb.audit(uid, "rename", job["id"], name[:40])
            await reply(message, v_hub(adb.get_job(job["id"])))
        return
    jid = adb.create_job(uid, name)
    adb.audit(uid, "create", jid, name[:40])
    await state.set_state(S.content)
    await state.update_data(job=jid)
    await message.answer(CONTENT_PROMPT, reply_markup=KB([[B("Shablondan", f"am:tpl:{jid}")]], back=f"am:job:{jid}"))


@router.message(S.content, F.forward_origin | F.photo | F.video | F.text & ~F.text.startswith("/"))
async def got_content(message: Message, state: FSMContext, bot: Bot):
    uid = message.from_user.id
    data, job = await _own_job(message, state)
    if not job:
        await state.clear()
        await message.answer("Vazifa topilmadi.")
        return
    content, err = am.capture_content(message)
    if err:
        await message.answer("❌ " + err)
        return
    try:                                                  # rasm/video keshi: Telethon bot file_id ni ishlata olmaydi
        if content["media_type"] in ("photo", "video"):
            tmp = dict(job)
            tmp.update(media_type=content["media_type"], media_file_id=content["media_file_id"],
                       media_uid=content["media_uid"])
            await sender.ensure_media(bot, tmp)
    except Exception:
        logging.exception("avto xabar: media yuklab bo'lmadi")
        await message.answer("❌ Faylni yuklab bo'lmadi. Qayta yuboring.")
        return
    await state.clear()
    am.set_content(uid, job["id"], content)
    job = adb.get_job(job["id"])
    note = "✅ Xabar saqlandi."
    if content["links"]:
        note += f" ({content['links']} ta tugma matn tagiga havola qilib qo'shildi.)"
    if job["status"] == RUNNING:
        note += " Keyingi yuborishlardan boshlab yangi xabar ketadi."
    await message.answer(note)
    await send_preview(bot, uid, job)
    await reply(message, v_hub(job))


@router.message(S.tplname, NOT_SPECIAL)
async def got_tplname(message: Message, state: FSMContext):
    data, job = await _own_job(message, state)
    await state.clear()
    if job:
        _save_template(message.from_user.id, job, message.text.strip())
        await message.answer("💾 Shablon saqlandi.")
        await reply(message, v_hub(job))


@router.message(S.addchat, NOT_SPECIAL)
async def got_addchat(message: Message, state: FSMContext):
    uid = message.from_user.id
    data, job = await _own_job(message, state)
    if not job:
        await state.clear()
        return
    g = await sender.resolve_chat(uid, message.text)
    await state.clear()
    items = await sender.get_groups(uid) or []
    if g is None:
        await message.answer("❌ Guruh topilmadi (yoki bu oddiy foydalanuvchi / taklif havolasi).")
    elif not g["can"]:
        await message.answer(f"🚫 «{escape(g['title'])}» ga yozib bo'lmaydi: {escape(g['why'])}")
    elif len(adb.chat_ids(job["id"])) >= adb.get_int("max_groups"):
        await message.answer("Guruhlar chegarasiga yetildi.")
    else:
        adb.add_chat(job["id"], g["id"], g["title"], g["username"], g.get("kind", ""))
        adb.audit(uid, "groups", job["id"], f"+ {g['title'][:30]}")
        await message.answer(f"✅ Qo'shildi: <b>{escape(g['title'])}</b>")
    await reply(message, v_groups(uid, adb.get_job(job["id"]), 0, items))


INT_RANGES = {"max_groups": (1, 200), "daily_limit": (0, 5000), "disable_after": (1, 20)}


@router.message(S.value, NOT_SPECIAL)
async def got_value(message: Message, state: FSMContext):
    uid = message.from_user.id
    data = await state.get_data()
    kind, text = data.get("kind"), message.text.strip()

    if kind == "set":
        key = data["key"]
        if key in SUPER_KEYS and not is_super(uid):
            await state.clear()
            await message.answer("Bu chegarani faqat bosh admin o'zgartiradi.")
            return
        if key in ("interval_min", "min_interval_min"):
            val = am.parse_interval_min(text)
        elif key in ("gap_sec", "min_gap_sec"):
            val = am.parse_gap_sec(text)
        else:
            lo, hi = INT_RANGES[key]
            val = int(text) if text.isdigit() and lo <= int(text) <= hi else None
        if val is None:
            await message.answer("❌ Noto'g'ri qiymat. Qayta yozing (yoki /cancel).")
            return
        await state.clear()
        adb.set_setting(key, val)
        adb.audit(uid, "settings", 0, f"{key}={val}")
        await message.answer("✅ Saqlandi.")
        await reply(message, v_settings(uid))
        return

    if kind == "admadd":
        from admin import parse_target
        target = parse_target(text)
        from common import is_admin
        if target is None or not is_admin(target):
            await message.answer("❌ Admin topilmadi. U avval admin bo'lishi va botga /start bosgan bo'lishi kerak.")
            return
        await state.clear()
        ids = {x for x in adb.get_setting("allowed_admins").split(",") if x.strip()}
        ids.add(str(target))
        adb.set_setting("allowed_admins", ",".join(sorted(ids)))
        adb.audit(uid, "settings", 0, f"ruxsat berildi: {target}")
        await reply(message, v_perm())
        return

    job = _job(uid, data.get("job"))
    if not job:
        await state.clear()
        await message.answer("Vazifa topilmadi.")
        return
    jid, now = job["id"], adb.now()
    if kind == "int":
        m = am.parse_interval_min(text)
        err = "❌ Tushunmadim. Masalan: 2, 90m, 1.5 soat" if m is None else am.validate_interval(m)
        if err:
            await message.answer(err)
            return
        adb.update_job(jid, interval_min=m)
    elif kind == "gap":
        s = am.parse_gap_sec(text)
        err = "❌ Tushunmadim. Masalan: 5, 12, 1m" if s is None else am.validate_gap(s)
        if err:
            await message.answer(err)
            return
        adb.update_job(jid, gap_sec=s)
    elif kind == "st":
        ts = am.parse_when(text)
        if ts is None:
            await message.answer("❌ Format: 18:30 yoki 25.12 20:00")
            return
        adb.update_job(jid, start_ts=ts)
        if job["status"] == RUNNING and not job["cycle_active"]:
            adb.update_job(jid, next_run_ts=ts)
    elif kind == "en":
        ts = am.parse_when(text, end_of_day=True)
        if ts is None or ts <= now:
            await message.answer("❌ Format: 31.12 yoki 31.12.2026 23:00 (kelajakdagi vaqt).")
            return
        adb.update_job(jid, end_ts=ts)
    elif kind == "cyc":
        if not text.isdigit() or int(text) > 10000:
            await message.answer("❌ Son yozing (0 = cheksiz).")
            return
        adb.update_job(jid, max_cycles=int(text))
    else:
        await state.clear()
        return
    await state.clear()
    adb.audit(uid, "schedule", jid, kind)
    await message.answer("✅ Saqlandi.")
    await reply(message, v_sched(adb.get_job(jid)))
