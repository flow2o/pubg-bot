"""Yangi Admin Panel (1-qism): bosh menyu, dashboard, foydalanuvchilar, to'liq tarix, huquqlar, database, audit log.

Eski panel (statistika, hostlar, adminlar, kanallar, matnlar, majburiy obuna, OCR, AI, zaxira, Render soati) butunlay
saqlangan: «🗂 Eski panel» bo'limida va yangi bo'limlar ichida ham mavjud.
"""
import asyncio
import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import activity
import adminsvc
import db
import giveaway
import hslots
import migrations
import perms
import referral
import reg
from adm_common import K, PAGE, ask, edit, need, op, router, who
from common import ADMIN_IDS, TZ, is_admin, is_super

__all__ = ["router", "panel_view"]


def _loc(s):
    return giveaway.fmt_local(s) if s else "—"


# ---------- bosh menyu ----------

def panel_view():
    paused = db.get_text("paused", "0") == "1"
    rows = [
        [("📊 Dashboard", "nx:ad", "primary"), ("👥 Foydalanuvchilar", "nx:au:l:0", "primary")],
        [("🔎 Foydalanuvchi qidirish", "nx:au:find", "primary"), ("🎮 HOST boshqaruvi", "nx:hm", "primary")],
        [("🎁 Giveaway", "nx:agw:l:0", "primary"), ("👥 Referal", "nx:ar", "primary")],
        [("📢 Majburiy obuna", "rq:menu", "primary"), ("✏️ Bot Editor", "nx:ed", "primary")],
        [("🔔 Xabarnomalar", "nx:nt", "primary"), ("📈 Statistika", "adm:stats", "primary")],
        [("🛡 Admin huquqlari", "nx:perm", "primary"), ("💾 Baza va zaxira", "nx:db", "primary")],
        [("🧾 Audit tarixi", "nx:audit:0", "primary"), ("🗂 Eski panel", "adm:legacy", "primary")],
        [("📢 AVTO XABAR", "am:menu", "success"), ("📱 Telegram xizmatlari", "tgs:admin", "primary")],
        [("⚙️ Bot funksiyalari", "nx:af", "primary")],
        [(("▶️ Botni yoqish" if paused else "⏸ Botni vaqtincha to'xtatish"), "adm:pause", "success" if paused else "danger")],
    ]
    return "<b>🛠 Admin panel — TOURNAMENT COMMUNITY</b>\nBo'limni tanlang:", K(rows)


def features_view():
    import ai_vision
    import pts
    pro_on = pts.pro_beta()
    ai_on = ai_vision.admin_enabled()
    rows = [
        [("📸 Screenshot rez: " + ("✅ ochiq" if pro_on else "⛔ yopiq"), "nx:proopen", "primary")],
        [("🤖 AI o'qish: " + ("yoqilgan" if ai_on else "o'chiq"), "nx:aivis", "primary")],
        [("🧹 CHATCLEANER", "cc:menu", "primary"), ("🛡 Guruh moderatsiyasi", "nx:new:gg", "primary")],
        [("🆕 Yangi funksiyalar haqida", "nx:new", "primary")],
        [("⬅️ Admin panel", "nx:ap", "primary")],
    ]
    return "<b>⚙️ Bot funksiyalari</b>\n\nKerakli funksiyani tanlang:", K(rows)


@router.callback_query(F.data == "nx:af")
async def cb_features(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    await edit(cb, *features_view())
    await cb.answer()


@router.callback_query(F.data == "nx:proopen")
async def cb_pro_open(cb: CallbackQuery):
    """Screenshot orqali rez bo'limini hamma hostlar uchun ochish / yopish (yopilsa: faqat admin va /pro add ro'yxati)."""
    import pts
    if not is_admin(cb.from_user.id):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    on = not pts.pro_beta()
    pts.set_pro_open(on, cb.from_user.id)
    perms.audit(cb.from_user.id, "pro_open", "bot", 0, "ochildi" if on else "yopildi")
    await cb.answer("Screenshot rez hamma hostlar uchun OCHILDI" if on else "Screenshot rez YOPILDI (faqat admin va PRO ro'yxati)",
                    show_alert=True)
    await edit(cb, *panel_view())


@router.callback_query(F.data == "nx:aivis")
async def cb_ai_vis(cb: CallbackQuery):
    import ai_vision
    if not is_admin(cb.from_user.id):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    on = not ai_vision.admin_enabled()
    ai_vision.set_admin_enabled(on)
    perms.audit(cb.from_user.id, "ai_vision", "bot", 0, "yoqildi" if on else "o'chirildi")
    note = "" if ai_vision.api_key() else "\n(GEMINI_API_KEY hali Render'da yo'q: shu paytgacha lokal OCR ishlaydi.)"
    await cb.answer(("AI o'qish yoqildi." if on else "AI o'qish o'chirildi, lokal OCR ishlaydi.") + note, show_alert=True)
    await edit(cb, *panel_view())


def new_features_view():
    """v5 dan keyin qo'shilgan funksiyalar uchun alohida bo'lim."""
    text = (
        "<b>🆕 Yangi funksiyalar (v5 dan keyin)</b>\n\n"
        "🛡 <b>Guruh moderatsiyasi</b> — /guruh orqali sozlanadi: anti-spam, majburiy obuna, "
        "qo'shilish so'rovlari, xush kelibsiz xabari. Admin buyruqlari: /mute, /unmute, "
        "/ban, /kick, /warn, /trust.\n"
        "🧹 <b>CHATCLEANER</b> — guruhdagi servis xabarlar va ortiqcha xabarlarni tozalash statistikasi.\n"
        "🎰 <b>Slot teg</b> — HOST slotlarida teg va ulanish ma'lumoti.\n"
        "📢 <b>AVTO XABAR</b> — endi hammaga ochiq: har kim o'z akkauntini ulab, o'z xabarini avto yuborishi mumkin.\n\n"
        "Kerakli bo'limni tanlang:"
    )
    rows = [
        [("🛡 Guruh moderatsiyasi", "nx:new:gg", "success")],
        [("🧹 CHATCLEANER", "cc:menu", "primary")],
        [("📢 AVTO XABAR", "am:menu", "success")],
        [("⬅️ Admin panel", "nx:ap", "primary")],
    ]
    return text, K(rows)


@router.callback_query(F.data == "nx:new")
async def cb_new_features(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    await state.clear()
    await edit(cb, *new_features_view())
    await cb.answer()


@router.callback_query(F.data == "nx:new:gg")
async def cb_new_guard(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    await cb.answer()
    await cb.message.answer(
        "🛡 Guruh moderatsiyasi: guruhda /guruh buyrug'ini yuboring — sozlama paneli shaxsiy xabarda ochiladi.\n"
        "Admin buyruqlari guruh menyusida ko'rinadi: /mute, /unmute, /ban, /kick, /warn, /trust."
    )


@router.callback_query(F.data == "nx:ap")
async def cb_panel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await edit(cb, *panel_view())
    await cb.answer()


# ---------- dashboard ----------

@router.callback_query(F.data == "nx:ad")
async def cb_dash(cb: CallbackQuery):
    d = adminsvc.dashboard()
    text = (
        "<b>📊 Dashboard</b>\n\n"
        f"👥 Foydalanuvchilar: <b>{d['users']}</b> (ro'yxatdan o'tgan {d['registered']}, bloklangan {d['banned']})\n"
        f"🆕 Yangi: 24 soatda {d['new_day']}, 7 kunda {d['new_week']}\n"
        f"📞 Raqam ulamagan eski foydalanuvchilar: {d['legacy_unreg']}\n"
        f"🎮 Hostlar: {d['hosts']} · 🛡 Adminlar: {d['admins']}\n\n"
        f"🎁 Giveaway: faol {d['gw_active']}, jami {d['gw_total']}, 24 soatda qatnashuvchi {d['gw_part_day']}, shikoyat {d['complaints']}\n"
        f"👥 Referal: haqiqiy {d['ref_valid']}, bekor {d['ref_cancelled']}, tekshiruvda {d['ref_pending']}, mukofot {d['rewards']}\n"
        f"🎮 Faol HOST SLOT: {d['slots']}\n📮 24 soatdagi hostpostlar: {d['posts_day']}\n"
        f"🗄 Baza versiyasi: {migrations.current_version(db.conn)}"
    )
    await edit(cb, text, K([[("🔄 Yangilash", "nx:ad", "success")], [("⬅️ Orqaga", "nx:ap")]]))
    await cb.answer()


# ---------- eski panel: admin.legacy_view (adm:legacy admin.py da) ----------


def host_mgmt_view():
    from common import host_open
    on = host_open()
    return ("<b>🎮 HOST boshqaruvi</b>\n\nFOR HOST hozir: <b>" + ("hamma ro'yxatdan o'tgan foydalanuvchiga ochiq" if on else
            "faqat tasdiqlangan hostlar uchun") + "</b>\n<i>Ochiq bo'lsa OCR/PTS yuklamasi oshadi (Render bepul CPU sekin).</i>",
            K([[("🔒 Faqat tasdiqlanganlarga yopish" if on else "🔓 Hammaga ochish", "nx:hm:tog", "danger" if on else "success")],
               [("Hostlar ro'yxati", "adm:hosts", "primary"), ("👥 Hostlar faoliyati", "ax:act:0", "primary")],
               [("🎮 Slot berish: foydalanuvchini qidiring", "nx:au:find")], [("⬅️ Orqaga", "nx:ap")]]))


@router.callback_query(F.data.startswith("nx:hm"))
async def cb_host_mgmt(cb: CallbackQuery):
    if not await need(cb, "host"):
        return
    if cb.data == "nx:hm:tog":
        import botcfg
        from common import host_open
        botcfg.set_cfg("host_open", "0" if host_open() else "1", cb.from_user.id)
        perms.audit(cb.from_user.id, "host_open_toggle", "cfg", "host_open", botcfg.cfg("host_open", "1"))
    await edit(cb, *host_mgmt_view())
    await cb.answer()


@router.callback_query(F.data == "nx:nt")
async def cb_notifications(cb: CallbackQuery):
    if not await need(cb, "broadcast"):
        return
    rows = db.conn.execute("SELECT * FROM announcements ORDER BY id DESC LIMIT 8").fetchall()
    lines = [f"{_loc(r['created'])} · {r['audience']} · yuborildi {r['sent']}, xato {r['failed']}\n   <i>{escape(r['preview'][:60])}</i>"
             for r in rows] or ["Hali xabar yuborilmagan."]
    pend = db.conn.execute("SELECT COUNT(*) FROM notifications WHERE status='pending'").fetchone()[0]
    await edit(cb, "<b>🔔 Xabarnomalar</b>\nNavbatdagi tizim xabarlari: " + str(pend) + "\n\n<b>Oxirgi e'lonlar</b>\n" + "\n".join(lines),
               K([[("📣 Hammaga xabar yuborish", "adm:bc", "success")], [("⬅️ Orqaga", "nx:ap")]]))
    await cb.answer()


# ---------- foydalanuvchilar ro'yxati va qidiruv ----------

def users_view(query: str, offset: int):
    rows, more = adminsvc.search(query, offset)
    lines = []
    for r in rows:
        flags = ("⛔" if r["banned"] else "") + ("✅" if r["phone_verified"] else "📵") + {"admin": "🛡", "host": "🎮"}.get(r["role"], "")
        lines.append((f"{flags} {who(r)} · {r['id']}"[:60], f"nx:au:u:{r['id']}"))
    kb = [[(t, d, "primary")] for t, d in lines]
    nav = []
    code = "l" if not query else "s"
    if offset:
        nav.append(("⬅️", f"nx:au:{code}:{max(offset - PAGE, 0)}"))
    if more:
        nav.append(("➡️", f"nx:au:{code}:{offset + PAGE}"))
    if nav:
        kb.append(nav)
    kb.append([("🔎 Qidirish", "nx:au:find"), ("⬅️ Orqaga", "nx:ap")])
    title = f"<b>👥 Foydalanuvchilar</b> ({adminsvc.count_users()})" if not query else f"<b>🔎 Natija:</b> {escape(query)}"
    return title + ("" if rows else "\n\nTopilmadi."), K(kb)


_last_query: dict[int, str] = {}


@router.callback_query(F.data.startswith("nx:au:l:") | F.data.startswith("nx:au:s:"))
async def cb_users(cb: CallbackQuery):
    if not await need(cb, "users"):
        return
    p = cb.data.split(":")
    q = _last_query.get(cb.from_user.id, "") if p[2] == "s" else ""
    await edit(cb, *users_view(q, int(p[3])))
    await cb.answer()


@router.callback_query(F.data == "nx:au:find")
async def cb_find(cb: CallbackQuery, state: FSMContext):
    if not await need(cb, "users"):
        return
    await cb.answer()
    await ask(cb, state, "find", "Username, Telegram ID yoki ismni yozing:")


@op("find")
async def op_find(message: Message, state: FSMContext, d: dict):
    if not await need(message, "users"):
        return
    await state.clear()
    _last_query[message.from_user.id] = (message.text or "").strip()
    text, kb = users_view(_last_query[message.from_user.id], 0)
    await message.answer(text, reply_markup=kb)


# ---------- foydalanuvchi kartochkasi ----------

def card_view(admin: int, uid: int):
    c = adminsvc.card(uid)
    if not c:
        return "Foydalanuvchi topilmadi.", K([[("⬅️ Orqaga", "nx:au:l:0")]])
    u = c["user"]
    r = c["referrals"]
    g = c["giveaways"]
    status = []
    status.append("⛔ bloklangan" if u["banned"] else "🟢 faol" if u["active"] else "⚪ botni bloklagan")
    status.append("📱 raqam tasdiqlangan" if u["phone_verified"] else "📵 raqam yo'q" + (" (eski foydalanuvchi)" if u["legacy"] else ""))
    req = db.list_required()
    text = (
        f"<b>👤 {who(u)}</b>\nTelegram ID: <code>{uid}</code>\nRol: {u['role']}\n"
        f"Ro'yxatdan o'tgan: {_loc(u['registered_at'] or u['joined'])}\nHolat: {', '.join(status)}\n"
        f"Majburiy kanallar: {len(req)} ta (tekshirish uchun «Referalni tekshirish»)\n\n"
        f"👥 Referal: haqiqiy {r['valid']}, bekor {r['cancelled']}, tekshiruvda {r['pending']}, jami {r['total']}, mukofot {r['rewards']}"
        + (f"\n   Taklif qilgan: <code>{c['invited_by']}</code>" if c["invited_by"] else "")
        + f"\n🎮 HOST SLOT: {c['slots']}\n"
        f"🎁 Konkurs: yaratgan {g['created']}, qatnashgan {g['joined']}, yutgan {g['won']} (limit {giveaway.limit_text(uid)})\n"
        f"📮 Post {c['posts']} · 🏆 Turnir {c['tournaments']} · 🎮 Match {c['matches']} · 📸 Rez {c['rez']}\n"
        f"📜 Faoliyat yozuvlari: {c['history']} · 🛡 Admin amallari: {c['admin_actions']}"
    )
    rows = [
        [("📜 Tarix", f"nx:au:h:{uid}:0", "primary"), ("👥 Referallar", f"nx:au:r:{uid}:0", "primary")],
        [("🎁 Konkurslar", f"nx:au:g:{uid}", "primary"), ("🎮 Host ishlari", f"nx:au:hw:{uid}", "primary")],
        [("🎮 Slotlar", f"nx:au:sl:{uid}", "primary"), ("🧾 Admin amallari", f"nx:au:aa:{uid}", "primary")],
    ]
    if not is_admin(uid):
        rows.append([("✅ Blokdan chiqarish" if u["banned"] else "⛔ Bloklash", f"nx:au:{'unban' if u['banned'] else 'ban'}:{uid}",
                      "success" if u["banned"] else "danger"),
                     ("🎮 Hostlikni olish" if u["role"] == "host" else "🎮 Host qilish", f"nx:au:{'hoff' if u['role'] == 'host' else 'hon'}:{uid}", "primary")])
    rows.append([("➕ Slot berish", f"nx:au:slg:{uid}", "success"), ("🔄 Referalni tekshirish", f"nx:ar:u:{uid}", "primary")])
    rows.append([("✉️ Xabar yuborish", f"nx:au:msg:{uid}", "primary"), ("📊 Konkurs limiti", f"nx:au:lim:{uid}", "primary")])
    if perms.has_perm(admin, "phone_view"):
        rows.append([("📞 Telefon raqamini ko'rish", f"nx:au:ph:{uid}", "danger")])
    if is_super(admin) and u["phone_verified"]:
        rows.append([("🔓 Raqamni ajratish", f"nx:au:unl:{uid}", "danger")])
    rows.append([("⬅️ Orqaga", "nx:au:l:0")])
    return text, K(rows)


@router.callback_query(F.data.startswith("nx:au:"))
async def cb_user(cb: CallbackQuery, state: FSMContext, bot: Bot):
    admin = cb.from_user.id
    p = cb.data.split(":")
    act = p[2]
    if act in ("l", "s", "find"):
        return  # yuqoridagi handlerlar
    if not await need(cb, "users"):
        return
    uid = int(p[3]) if len(p) > 3 and p[3].lstrip("-").isdigit() else 0
    toast = None
    if act == "u":
        await edit(cb, *card_view(admin, uid))
    elif act == "h":
        rows, more = activity.page(uid, int(p[4]))
        lines = [f"{_loc(r['created'])} · {activity.label(r['kind'])}" + (f"\n   <i>{escape(r['text'])}</i>" if r["text"] else "") for r in rows]
        kb = ([[("➡️ Keyingi", f"nx:au:h:{uid}:{rows[-1]['id']}")]] if more else []) + [[("⬅️ Kartochka", f"nx:au:u:{uid}")]]
        await edit(cb, "<b>📜 Umumiy faoliyat tarixi</b>\n\n" + ("\n".join(lines) or "Yozuv yo'q."), K(kb))
    elif act == "r":
        rows, more = referral.list_for(uid, int(p[4]))
        icon = {"valid": "✅", "pending": "⏳", "cancelled": "❌"}
        lines = [f"{icon.get(r['status'], '•')} {escape(('@' + r['username']) if r['username'] else '—')} "
                 f"<code>{r['referred_id']}</code> · {_loc(r['invited_at'])}"
                 f"{' · ' + escape(r['cancel_reason']) if r['cancel_reason'] else ''}" for r in rows]
        kb = ([[("➡️ Keyingi", f"nx:au:r:{uid}:{rows[-1]['id']}")]] if more else []) + [[("🔄 Tekshirish va boshqarish", f"nx:ar:u:{uid}")], [("⬅️ Kartochka", f"nx:au:u:{uid}")]]
        await edit(cb, "<b>👥 Taklif qilganlari</b>\n\n" + ("\n".join(lines) or "Yo'q."), K(kb))
    elif act == "g":
        made, _ = giveaway.list_by_owner(uid, 0, 5)
        joined, _ = giveaway.list_joined(uid, 0, 5)
        won = db.conn.execute("SELECT g.title FROM giveaway_winners w JOIN giveaways g ON g.id=w.giveaway_id WHERE w.user_id=? AND w.status='active' "
                              "ORDER BY w.id DESC LIMIT 5", (uid,)).fetchall()
        f = lambda rows: "\n".join("• " + escape(g["title"]) for g in rows) or "—"
        await edit(cb, f"<b>🎁 Konkurslari</b>\n\n<b>Yaratgan (oxirgi 5):</b>\n{f(made)}\n\n<b>Qatnashgan:</b>\n{f(joined)}\n\n<b>Yutgan:</b>\n{f(won)}",
                   K([[("⬅️ Kartochka", f"nx:au:u:{uid}")]]))
    elif act == "hw":
        q = db.conn.execute
        posts = q("SELECT map, lobby_id, created FROM posts WHERE user_id=? ORDER BY id DESC LIMIT 5", (uid,)).fetchall()
        tours = q("SELECT title, created FROM t_tournaments WHERE user_id=? ORDER BY id DESC LIMIT 5", (uid,)).fetchall()
        pl = "\n".join(f"• {_loc(x['created'])} {escape(x['map'] or '')} {escape(x['lobby_id'] or '')}" for x in posts) or "—"
        tl = "\n".join(f"• {_loc(x['created'])} {escape(x['title'])}" for x in tours) or "—"
        await edit(cb, f"<b>🎮 Host ishlari</b>\n\n<b>Oxirgi postlar:</b>\n{pl}\n\n<b>Turnirlar:</b>\n{tl}",
                   K([[("To'liq host faoliyati", f"ax:host:{uid}")], [("⬅️ Kartochka", f"nx:au:u:{uid}")]]))
    elif act == "sl":
        rows = hslots.history(uid, 10)
        lines = [f"#{r['id']} {'+' if r['status'] == 'active' else '✖'}{r['amount']} · {r['source']} · {_loc(r['created'])} · {escape(r['note'] or '')}" for r in rows]
        kb = [[(f"🚫 #{r['id']} ni bekor qilish", f"nx:au:slr:{r['id']}", "danger")] for r in rows if r["status"] == "active"]
        kb.append([("⬅️ Kartochka", f"nx:au:u:{uid}")])
        await edit(cb, f"<b>🎮 Slotlar</b> (faol: {hslots.balance(uid)})\n\n" + ("\n".join(lines) or "Yo'q."), K(kb))
    elif act == "slr":
        if not await need(cb, "slots"):
            return
        row = db.conn.execute("SELECT user_id FROM host_slots WHERE id=?", (uid,)).fetchone()
        ok, toast = hslots.revoke(uid, admin, "admin qarori")
        await edit(cb, *card_view(admin, row["user_id"] if row else 0))
    elif act == "aa":
        rows, _ = perms.audit_page(0, 10, "user", uid)
        lines = [f"{_loc(r['created'])} · {r['action']} · admin {r['admin_id']}" + (f"\n   <i>{escape(r['detail'])}</i>" if r["detail"] else "") for r in rows]
        await edit(cb, "<b>🧾 Shu foydalanuvchiga nisbatan admin amallari</b>\n\n" + ("\n".join(lines) or "Yo'q."), K([[("⬅️ Kartochka", f"nx:au:u:{uid}")]]))
    elif act in ("ban", "unban", "hon", "hoff"):
        need_perm = "users_ban" if act in ("ban", "unban") else "host"
        if not await need(cb, need_perm):
            return
        if act == "ban":
            ok, toast = adminsvc.set_ban(admin, uid, True, "admin qarori")
        elif act == "unban":
            ok, toast = adminsvc.set_ban(admin, uid, False)
        else:
            ok, toast = adminsvc.set_host(admin, uid, act == "hon")
        await edit(cb, *card_view(admin, uid))
    elif act == "slg":
        if not await need(cb, "slots"):
            return
        await cb.answer()
        await ask(cb, state, "slot", "Nechta HOST SLOT berasiz? Son yozing (izoh ixtiyoriy: <code>2 turnir uchun</code>):", back=f"nx:au:u:{uid}", uid=uid)
        return
    elif act == "msg":
        await cb.answer()
        await ask(cb, state, "umsg", "Foydalanuvchiga yuboriladigan xabarni yozing:", back=f"nx:au:u:{uid}", uid=uid)
        return
    elif act == "lim":
        if not await need(cb, "giveaway"):
            return
        await cb.answer()
        await ask(cb, state, "ulim", f"Haftalik bepul konkurs limitini yozing (hozir {giveaway.weekly_limit(uid)}). "
                                      "Standartga qaytarish uchun <code>-</code> yozing.", back=f"nx:au:u:{uid}", uid=uid)
        return
    elif act == "ph":
        ok, val = adminsvc.view_phone(admin, uid)
        await cb.answer(val if ok else val, show_alert=True)
        return
    elif act == "unl":
        if is_super(admin):
            reg.unlink_phone(uid)
            perms.audit(admin, "phone_unlink", "user", uid)
            toast = "Raqam ajratildi"
        await edit(cb, *card_view(admin, uid))
    await cb.answer(toast)


@op("slot")
async def op_slot(message: Message, state: FSMContext, d: dict):
    if not await need(message, "slots"):
        return
    parts = (message.text or "").split(maxsplit=1)
    if not parts or not parts[0].isdigit():
        await message.answer("Son yozing. Masalan: 1")
        return
    ok, msg = hslots.grant(d["uid"], int(parts[0]), message.from_user.id, parts[1] if len(parts) > 1 else "admin tomonidan")
    await state.clear()
    await message.answer(msg, reply_markup=K([[("⬅️ Kartochka", f"nx:au:u:{d['uid']}")]]))


@op("umsg")
async def op_umsg(message: Message, state: FSMContext, d: dict):
    if not await need(message, "users"):
        return
    await state.clear()
    try:
        await message.bot.copy_message(d["uid"], message.chat.id, message.message_id)
        perms.audit(message.from_user.id, "user_message", "user", d["uid"])
        await message.answer("✅ Yuborildi.", reply_markup=K([[("⬅️ Kartochka", f"nx:au:u:{d['uid']}")]]))
    except Exception:
        await message.answer("Yuborib bo'lmadi (foydalanuvchi botni bloklagan bo'lishi mumkin).")


@op("ulim")
async def op_ulim(message: Message, state: FSMContext, d: dict):
    if not await need(message, "giveaway"):
        return
    t = (message.text or "").strip()
    if t == "-":
        giveaway.set_user_limit(d["uid"], None, message.from_user.id)
    elif t.isdigit() and int(t) <= 1000:
        giveaway.set_user_limit(d["uid"], int(t), message.from_user.id)
    else:
        await message.answer("Son (0-1000) yoki - yozing.")
        return
    await state.clear()
    await message.answer(f"✅ Limit: {giveaway.weekly_limit(d['uid'])}", reply_markup=K([[("⬅️ Kartochka", f"nx:au:u:{d['uid']}")]]))


# ---------- audit log ----------

@router.callback_query(F.data.startswith("nx:audit:"))
async def cb_audit(cb: CallbackQuery):
    if not await need(cb, "audit"):
        return
    before = int(cb.data.split(":")[2])
    rows, more = perms.audit_page(before, 10)
    lines = [f"<code>{r['id']}</code> {_loc(r['created'])} · admin <code>{r['admin_id']}</code> · <b>{r['action']}</b> "
             f"{r['target_type']}:{r['target_id']}" + (f"\n   <i>{escape(r['detail'])}</i>" if r["detail"] else "") for r in rows]
    kb = ([[("➡️ Eskiroq", f"nx:audit:{rows[-1]['id']}")]] if more else []) + [[("⬅️ Orqaga", "nx:ap")]]
    await edit(cb, "<b>🧾 Audit log</b>\n\n" + ("\n".join(lines) or "Hali yozuv yo'q."), K(kb))
    await cb.answer()


# ---------- adminlar va huquqlar ----------

@router.callback_query(F.data.startswith("nx:perm"))
async def cb_perm(cb: CallbackQuery):
    admin = cb.from_user.id
    p = cb.data.split(":")
    if len(p) == 2:
        rows = db.conn.execute("SELECT id, username, name FROM users WHERE role='admin' ORDER BY id").fetchall()
        sup = ", ".join(f"<code>{a}</code>" for a in ADMIN_IDS)
        kb = [[(f"{who(r)} ({r['id']})", f"nx:perm:u:{r['id']}", "primary")] for r in rows[:40]]
        kb.append([("➕ Admin qo'shish", "adm:aadd", "success"), ("⬅️ Orqaga", "nx:ap")])
        await edit(cb, f"<b>🛡 Adminlar va huquqlar</b>\n\nBosh adminlar (hamma huquq): {sup}\n"
                       "Oddiy adminlarga standart bo'yicha eski panel imkoniyatlari saqlangan; telefon raqamini ko'rish "
                       "huquqi alohida beriladi. Huquqlarni faqat bosh admin o'zgartiradi.", K(kb))
    else:
        uid = int(p[3])
        if p[2] == "t":
            ok, msg = perms.set_perm(admin, uid, p[4], p[5] == "1")
            await cb.answer(msg)
        u = db.get_user(uid)
        pm = perms.perm_map(uid)
        kb = [[(("✅ " if pm[k] else "⛔ ") + name, f"nx:perm:t:{uid}:{k}:{0 if pm[k] else 1}", "success" if pm[k] else "danger")]
              for k, name in perms.PERMS.items()]
        kb.append([("⬅️ Orqaga", "nx:perm")])
        await edit(cb, f"<b>🛡 {who(u)}</b> huquqlari" + ("" if is_super(admin) else "\n(faqat ko'rish)"), K(kb))
    await cb.answer()


# ---------- database va backup ----------

@router.callback_query(F.data == "nx:db")
async def cb_db(cb: CallbackQuery):
    if not await need(cb, "db"):
        return
    mig = migrations.applied(db.conn)
    backs = migrations.list_backups(db.DATA_DIR / "backups")
    size = (db.DB_PATH.stat().st_size // 1024) if db.DB_PATH.exists() else 0
    text = ("<b>💾 Database va backup</b>\n\n"
            f"Fayl: bot.db ({size} KB), SQLite\nMigratsiyalar: " + (", ".join(f"v{m[0]} {m[1]}" for m in mig) or "yo'q") +
            f"\n\nMahalliy zaxiralar ({len(backs)}):\n" + ("\n".join(f"• {b.name}" for b in backs[:5]) or "yo'q") +
            "\n\nEslatma: Render'da mahalliy fayllar qayta ishga tushganda o'chadi. Doimiy zaxira: Telegramdagi qadalgan fayl.")
    await edit(cb, text, K([[("💾 Hozir zaxira olish", "nx:dbm", "success")], [("📤 Zaxirani menga yuborish", "ax:bsend", "primary")],
                            [("💾 Qadalgan zaxira holati", "ax:backup", "primary")], [("⬅️ Orqaga", "nx:ap")]]))
    await cb.answer()


@router.callback_query(F.data == "nx:dbm")
async def cb_db_make(cb: CallbackQuery):
    if not await need(cb, "db"):
        return
    p = await asyncio.to_thread(migrations.make_backup, db.conn, db.DATA_DIR / "backups", "manual")
    perms.audit(cb.from_user.id, "db_backup", "db", "", p.name if p else "")
    await cb.answer("Zaxira olindi" if p else "Baza bo'sh", show_alert=True)
