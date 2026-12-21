"""Yangi Admin Panel (2-qism): Referal, Giveaway, Bot Editor, Scrims & Free Agents boshqaruvi."""
import asyncio
import logging
from html import escape

from aiogram import Bot, F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import botcfg
import db
import giveaway as gw
import notifier
import perms
import referral
from adm_common import K, ask, edit, need, op, router, who
from common import is_super

_loc = lambda s: gw.fmt_local(s) if s else "—"


# =====================================================================================
#                                   REFERAL BOSHQARUVI
# =====================================================================================

def ref_view():
    def q(status: str = "") -> int:
        if status:
            return db.conn.execute("SELECT COUNT(*) FROM referrals WHERE status=?", (status,)).fetchone()[0]
        return db.conn.execute("SELECT COUNT(*) FROM referral_rewards").fetchone()[0]

    text = ("<b>👥 Referal boshqaruvi</b>\n\n"
            f"Haqiqiy: {q('valid')} · Bekor: {q('cancelled')} · Tekshiruvda: {q('pending')}\n"
            f"Berilgan mukofotlar: {q()}\n"
            "Kanaldan chiqqanda referal bekor qilinadi. Qayta obuna bo'lsa avtomatik tiklash: "
            f"<b>{'yoqilgan' if botcfg.cfg('referral_restore', '1') == '1' else 'o‘chirilgan'}</b>\n\n<b>Mukofotlar:</b>")
    rows = []
    for t in referral.tiers(False):
        text += f"\n{'🟢' if t['enabled'] else '⚪'} {t['need']} ta referal = {escape(t['title'])} ({t['slots']} slot)"
        rows.append([(f"⚙️ {t['need']} → {t['title']}"[:50], f"nx:ar:t:{t['id']}", "primary")])
    rows.append([("➕ Mukofot qo'shish", "nx:ar:add", "success")])
    rows.append([("♻️ Qayta obunada tiklash: almashtirish", "nx:ar:rest", "primary")])
    rows.append([("🔎 Foydalanuvchi bo'yicha tekshirish", "nx:au:find")])
    rows.append([("⬅️ Orqaga", "nx:ap")])
    return text, K(rows)


def tier_view(tid: int):
    t = db.conn.execute("SELECT * FROM referral_tiers WHERE id=?", (tid,)).fetchone()
    if not t:
        return "Topilmadi.", K([[("⬅️", "nx:ar")]])
    text = (f"<b>⚙️ Mukofot #{tid}</b>\nReferal soni: <b>{t['need']}</b>\nSlot miqdori: <b>{t['slots']}</b>\n"
            f"Nomi: {escape(t['title'])}\nShartlari: {escape(t['conditions'] or '—')}\nHolat: {'yoqilgan' if t['enabled'] else 'vaqtincha o‘chirilgan'}")
    return text, K([
        [("🔢 Referal soni", f"nx:ar:e:{tid}:need"), ("🎮 Slot miqdori", f"nx:ar:e:{tid}:slots")],
        [("✏️ Nomi", f"nx:ar:e:{tid}:title"), ("📋 Shartlari", f"nx:ar:e:{tid}:conditions")],
        [("🔴 O'chirish" if t["enabled"] else "🟢 Yoqish", f"nx:ar:tg:{tid}", "danger" if t["enabled"] else "success")],
        [("🗑 Butunlay o'chirish", f"nx:ar:dl:{tid}", "danger"), ("⬅️ Orqaga", "nx:ar")]])


async def ref_user_view(uid: int):
    c = referral.counts(uid)
    u = db.get_user(uid)
    rows, _ = referral.list_for(uid, 0, 10)
    icon = {"valid": "✅", "pending": "⏳", "cancelled": "❌"}
    lines = [f"{icon.get(r['status'], '•')} {escape(('@' + r['username']) if r['username'] else '—')} <code>{r['referred_id']}</code> · "
             f"obuna: {r['sub_status']}" + (f" · {escape(r['cancel_reason'])}" if r["cancel_reason"] else "") for r in rows]
    text = (f"<b>👥 Referal: {who(u)}</b> (<code>{uid}</code>)\nHaqiqiy {c['valid']} (mukofotsiz {c['available']}) · bekor {c['cancelled']} · "
            f"tekshiruvda {c['pending']} · olingan mukofot {c['rewards']}\n\n" + ("\n".join(lines) or "Referal yo'q.") +
            "\n\n<i>Obuna holati «unknown» — tekshirib bo'lmagan: tasdiqlangan deb hisoblanmaydi.</i>")
    kb = []
    for r in rows:
        if r["status"] == "cancelled" or r["status"] == "pending":
            kb.append([(f"✅ Tasdiqlash {r['referred_id']}", f"nx:ar:f:{r['id']}", "success")])
        elif r["reward_id"] is None:
            kb.append([(f"❌ Bekor qilish {r['referred_id']}", f"nx:ar:c:{r['id']}", "danger")])
    for t in referral.ready_tiers(uid):
        kb.append([(f"🎁 Mukofot berish: {t['title']}", f"nx:ar:g:{uid}:{t['id']}", "success")])
    kb.append([("🔄 Obunani qayta tekshirish", f"nx:ar:rc:{uid}", "primary")])
    kb.append([("⬅️ Kartochka", f"nx:au:u:{uid}")])
    return text, K(kb)


@router.callback_query(F.data == "nx:ar")
async def cb_ar(cb: CallbackQuery, state: FSMContext):
    if not await need(cb, "referral"):
        return
    await state.clear()
    await edit(cb, *ref_view())
    await cb.answer()


@router.callback_query(F.data.startswith("nx:ar:"))
async def cb_ar_actions(cb: CallbackQuery, state: FSMContext, bot: Bot):
    if not await need(cb, "referral"):
        return
    admin = cb.from_user.id
    p = cb.data.split(":")
    act = p[2]
    toast = None
    if act == "t":
        await edit(cb, *tier_view(int(p[3])))
    elif act == "tg":
        db.conn.execute("UPDATE referral_tiers SET enabled=1-enabled WHERE id=?", (int(p[3]),))
        db.conn.commit()
        perms.audit(admin, "ref_tier_toggle", "tier", p[3])
        await edit(cb, *tier_view(int(p[3])))
    elif act == "dl":
        used = db.conn.execute("SELECT COUNT(*) FROM referral_rewards WHERE tier_id=?", (int(p[3]),)).fetchone()[0]
        if used:
            toast = "Bu mukofot berilgan: o'chirmasdan «O'chirish» (vaqtincha) dan foydalaning."
        else:
            db.conn.execute("DELETE FROM referral_tiers WHERE id=?", (int(p[3]),))
            db.conn.commit()
            perms.audit(admin, "ref_tier_delete", "tier", p[3])
        await edit(cb, *ref_view())
    elif act == "rest":
        botcfg.set_cfg("referral_restore", "0" if botcfg.cfg("referral_restore", "1") == "1" else "1", admin)
        perms.audit(admin, "ref_restore_policy", "cfg", "referral_restore", botcfg.cfg("referral_restore", "1"))
        await edit(cb, *ref_view())
    elif act == "e":
        field = p[4]
        await cb.answer()
        prompts = {"need": "Nechta haqiqiy referal kerak? (son)", "slots": "Nechta HOST SLOT beriladi? (son, 0 = faqat nom)",
                   "title": "Mukofot nomini yozing (masalan: «1 ta HOST SLOT»):", "conditions": "Mukofot shartlarini yozing:"}
        await ask(cb, state, "tier_edit", prompts[field], back=f"nx:ar:t:{p[3]}", tid=int(p[3]), field=field)
        return
    elif act == "add":
        await cb.answer()
        await ask(cb, state, "tier_add", "Yangi mukofot: <code>referal_soni slot_soni Nomi</code>\nMasalan: <code>50 3 3 ta HOST SLOT</code>", back="nx:ar")
        return
    elif act == "u":
        await edit(cb, *(await ref_user_view(int(p[3]))))
    elif act in ("c", "f"):
        rid = int(p[3])
        r = db.conn.execute("SELECT referrer_id FROM referrals WHERE id=?", (rid,)).fetchone()
        ok, toast = referral.admin_cancel(rid, admin, "admin qarori") if act == "c" else referral.admin_confirm(rid, admin)
        await edit(cb, *(await ref_user_view(r["referrer_id"] if r else 0)))
    elif act == "rc":
        await cb.answer("Tekshirilmoqda...")
        uid = int(p[3])
        await verify_all(bot, uid)
        await edit(cb, *(await ref_user_view(uid)))
        return
    elif act == "g":
        uid, tid = int(p[3]), int(p[4])
        await cb.answer("Obuna qayta tekshirilmoqda...")
        await verify_all(bot, uid)         # mukofot berilishidan OLDIN obunani qayta tekshirish
        ok, msg, _ = referral.grant(uid, tid, admin)
        await cb.message.answer(("✅ " if ok else "⚠️ ") + msg)
        await edit(cb, *(await ref_user_view(uid)))
        return
    await cb.answer(toast)


async def verify_all(bot: Bot, uid: int) -> None:
    import referral_ui
    rows, _ = referral.list_for(uid, 0, 500)
    for r in rows:
        if r["status"] in ("valid", "pending") and r["reward_id"] is None or (r["status"] == "cancelled" and r["cancel_kind"] == "left"):
            await referral_ui.verify_user(bot, r["referred_id"])
            await asyncio.sleep(0.05)


@op("tier_edit")
async def op_tier_edit(message: Message, state: FSMContext, d: dict):
    if not await need(message, "referral"):
        return
    field, tid, val = d["field"], d["tid"], (message.text or "").strip()
    if field in ("need", "slots"):
        if not val.isdigit() or not (1 if field == "need" else 0) <= int(val) <= 100000:
            await message.answer("To'g'ri son yozing.")
            return
        val = int(val)
    elif not val or len(val) > 200:
        await message.answer("1-200 belgi yozing.")
        return
    db.conn.execute(f"UPDATE referral_tiers SET {field}=? WHERE id=?", (val, tid))
    db.conn.commit()
    perms.audit(message.from_user.id, "ref_tier_edit", "tier", tid, f"{field}={val}")
    await state.clear()
    await message.answer(*tier_view(tid)[:1], reply_markup=tier_view(tid)[1])


@op("tier_add")
async def op_tier_add(message: Message, state: FSMContext, d: dict):
    if not await need(message, "referral"):
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit() or int(parts[0]) < 1:
        await message.answer("Format: <code>50 3 3 ta HOST SLOT</code>")
        return
    db.conn.execute("INSERT INTO referral_tiers(need, slots, title) VALUES(?, ?, ?)", (int(parts[0]), int(parts[1]), parts[2][:100]))
    db.conn.commit()
    perms.audit(message.from_user.id, "ref_tier_add", "tier", "", message.text[:100])
    await state.clear()
    await message.answer(*ref_view()[:1], reply_markup=ref_view()[1])


# =====================================================================================
#                                   GIVEAWAY BOSHQARUVI
# =====================================================================================

def agw_list(before: int):
    rows = db.conn.execute("SELECT * FROM giveaways WHERE status!='failed'" + (" AND id<?" if before else "") + " ORDER BY id DESC LIMIT 9",
                           ([before] if before else [])).fetchall()
    more = len(rows) > 8
    rows = rows[:8]
    kb = [[(f"#{g['id']} {gw.STATUS_UZ.get(g['status'], '')[:2]} {g['title'][:28]} · {gw.who(g['owner_id'])[:14]}", f"nx:agw:v:{g['id']}", "primary")] for g in rows]
    if more:
        kb.append([("➡️ Keyingi", f"nx:agw:l:{rows[-1]['id']}")])
    kb.append([("⚙️ Limitlar", "nx:agw:set"), ("⬅️ Orqaga", "nx:ap")])
    active = db.conn.execute("SELECT COUNT(*) FROM giveaways WHERE status='active'").fetchone()[0]
    return f"<b>🎁 Giveaway boshqaruvi</b>\nFaol: {active}", K(kb)


def agw_view(gid: int):
    g = gw.get(gid)
    if not g:
        return "Topilmadi.", K([[("⬅️", "nx:agw:l:0")]])
    comp = db.conn.execute("SELECT COUNT(*) FROM giveaway_complaints WHERE giveaway_id=?", (gid,)).fetchone()[0]
    text = (f"<b>🎁 {escape(g['title'])}</b> (#{gid})\nTashkilotchi: {escape(gw.who(g['owner_id']))} (<code>{g['owner_id']}</code>)\n"
            f"Holat: {gw.STATUS_UZ.get(g['status'], g['status'])}\nSovrin: {escape(g['prize'])}\nIshtirokchilar: {gw.participants_count(gid)} · "
            f"G'oliblar: {g['winners_count']}\nTugash: {_loc(g['ends_at'])}\n🚩 Shikoyatlar: {comp}")
    if g["stop_reason"]:
        text += f"\nSabab: {escape(g['stop_reason'])}"
    ev = db.conn.execute("SELECT * FROM giveaway_events WHERE giveaway_id=? ORDER BY id DESC LIMIT 6", (gid,)).fetchall()
    text += "\n\n<b>Oxirgi hodisalar:</b>\n" + "\n".join(f"{_loc(e['created'])} {e['event']} {escape(e['detail'] or '')[:50]}" for e in ev)
    rows = []
    if g["status"] == "active":
        rows.append([("⛔ To'xtatish", f"nx:agw:sp:{gid}", "danger")])
    if g["status"] == "suspended":
        rows.append([("▶️ Davom ettirish", f"nx:agw:rs:{gid}", "success")])
    if g["status"] == "finished":
        rows.append([("🔁 G'olibni almashtirish", f"nx:agw:w:{gid}", "primary")])
    rows.append([("⚙️ Tahrirlash / yakunlash / bekor qilish", f"nx:gwm:v:{gid}", "primary")])
    rows.append([("🧾 Shikoyatlar", f"nx:agw:cp:{gid}"), ("⬅️ Orqaga", "nx:agw:l:0")])
    return text, K(rows)


@router.callback_query(F.data.startswith("nx:agw:"))
async def cb_agw(cb: CallbackQuery, state: FSMContext, bot: Bot):
    if not await need(cb, "giveaway"):
        return
    admin = cb.from_user.id
    p = cb.data.split(":")
    act = p[2]
    gid = int(p[3]) if len(p) > 3 and p[3].isdigit() else 0
    toast = None
    if act == "l":
        await edit(cb, *agw_list(gid))
    elif act == "v":
        await edit(cb, *agw_view(gid))
    elif act == "set":
        await edit(cb, f"<b>⚙️ Giveaway limitlari</b>\nHaftalik bepul limit (hamma uchun): <b>{botcfg.cfg_int('gw_weekly_limit', gw.DEFAULT_WEEKLY)}</b>\n"
                       f"Bir vaqtda faol konkurslar: <b>{botcfg.cfg_int('gw_max_active', gw.DEFAULT_MAX_ACTIVE)}</b>\n"
                       "Alohida foydalanuvchiga limit: foydalanuvchi kartochkasi > «Konkurs limiti».",
                   K([[("📊 Haftalik limitni o'zgartirish", "nx:agw:wl", "primary")], [("📌 Faol konkurslar limiti", "nx:agw:ml", "primary")],
                      [("⬅️ Orqaga", "nx:agw:l:0")]]))
    elif act in ("wl", "ml"):
        await cb.answer()
        await ask(cb, state, "gw_limit", "Yangi qiymatni yozing (son):", back="nx:agw:set", which=act)
        return
    elif act == "sp":
        await cb.answer()
        await ask(cb, state, "gw_suspend", "To'xtatish sababini yozing (tashkilotchiga ko'rsatiladi):", back=f"nx:agw:v:{gid}", gid=gid)
        return
    elif act == "rs":
        ok, toast = gw.resume(gid, admin)
        await edit(cb, *agw_view(gid))
    elif act == "cp":
        rows = db.conn.execute("SELECT * FROM giveaway_complaints WHERE giveaway_id=? ORDER BY id DESC LIMIT 15", (gid,)).fetchall()
        await edit(cb, "<b>🧾 Shikoyatlar</b>\n\n" + ("\n".join(f"{_loc(r['created'])} · <code>{r['user_id']}</code> · {escape(r['reason'])}" for r in rows) or "Yo'q."),
                   K([[("⬅️ Orqaga", f"nx:agw:v:{gid}")]]))
    elif act == "w":
        ws = gw.winners_of(gid)
        kb = [[(f"🔁 {w['place']}. {('@' + w['username']) if w['username'] else w['user_id']}", f"nx:agw:rw:{gid}:{w['user_id']}", "danger")] for w in ws]
        kb.append([("⬅️ Orqaga", f"nx:agw:v:{gid}")])
        await edit(cb, "<b>G'olibni almashtirish</b>\nQoidani buzgan g'olibni tanlang: yangi g'olib tasodifiy tanlanadi. Amal audit logga yoziladi.", K(kb))
    elif act == "rw":
        await cb.answer()
        await ask(cb, state, "gw_reroll", "Almashtirish sababini yozing:", back=f"nx:agw:v:{gid}", gid=gid, old=int(p[4]))
        return
    await cb.answer(toast)


@op("gw_limit")
async def op_gw_limit(message: Message, state: FSMContext, d: dict):
    if not await need(message, "giveaway"):
        return
    t = (message.text or "").strip()
    if not t.isdigit() or not 0 <= int(t) <= 1000:
        await message.answer("0-1000 oralig'ida son yozing.")
        return
    key = "gw_weekly_limit" if d["which"] == "wl" else "gw_max_active"
    botcfg.set_cfg(key, int(t), message.from_user.id)
    perms.audit(message.from_user.id, "gw_global_limit", "cfg", key, t)
    await state.clear()
    await message.answer(f"✅ Saqlandi: {t}", reply_markup=K([[("⬅️ Orqaga", "nx:agw:set")]]))


@op("gw_suspend")
async def op_gw_suspend(message: Message, state: FSMContext, d: dict):
    ok, msg = gw.suspend(d["gid"], message.from_user.id, (message.text or "")[:200])
    await state.clear()
    await message.answer(msg, reply_markup=K([[("⬅️ Konkurs", f"nx:agw:v:{d['gid']}")]]))


@op("gw_reroll")
async def op_gw_reroll(message: Message, state: FSMContext, d: dict):
    import giveaway_ui
    import sub
    gid, old = d["gid"], d["old"]
    admin = message.from_user.id
    if not await need(message, "giveaway"):
        return
    bot = message.bot
    ever = {w["user_id"] for w in gw.winners_of(gid, active_only=False)}
    chans = gw.channels(gid)
    new = None
    for uid in gw.draw_order(gid, exclude=ever):
        if all(await sub.is_member(bot, c["chat_id"], uid) is not False for c in chans):
            new = uid
            break
    await state.clear()
    if new is None:
        await message.answer("Almashtirish uchun mos qatnashuvchi qolmadi.")
        return
    ok, msg = gw.replace_winner(gid, old, new, admin, (message.text or "")[:200])
    await message.answer(msg, reply_markup=K([[("⬅️ Konkurs", f"nx:agw:v:{gid}")]]))
    if ok:
        g = gw.get(gid)
        text = (f"🔁 <b>{escape(g['title'])}</b>: g'olib almashtirildi. Yangi g'olib: "
                f"{escape(gw.who(new))}. Natija admin nazoratida yangilandi.")
        try:
            await bot.send_message(g["post_chat_id"], text, reply_to_message_id=g["post_message_id"])
        except Exception:
            logging.info("almashtirish xabarini postga yozib bo'lmadi")
        notifier.enqueue(new, f"🏆 Tabriklaymiz! Siz «{escape(g['title'])}» konkursida g'olib bo'ldingiz! Sovrin: {escape(g['prize'])}", "giveaway_win")
        notifier.enqueue(g["owner_id"], text, "giveaway_reroll")
        notifier.enqueue(old, f"«{escape(g['title'])}» konkursida natijangiz admin tomonidan qayta ko'rib chiqildi.", "giveaway_reroll")


# =====================================================================================
#                                     BOT EDITOR
# =====================================================================================

def enc(k: str) -> str:
    return k.replace("c:", "c")


def dec(k: str) -> str:
    return "c:" + k[1:] if k[:1] == "c" and k[1:].isdigit() else k


def ed_menu():
    return ("<b>✏️ Bot Editor</b>\nBot matnlari, tugmalari va menyusini kodsiz o'zgartiring. Har bir o'zgarish tarixga yoziladi va "
            "avvalgi versiyaga qaytarish mumkin.\n\nCustom emoji: matnga <code>&lt;tg-emoji emoji-id=\"ID\"&gt;🔥&lt;/tg-emoji&gt;</code> "
            "yozing yoki Premium emoji bilan xabarni to'g'ridan-to'g'ri yuboring (Telegram qoidalariga ko'ra ba'zi botlarda ishlamasligi mumkin).",
            K([[("📝 Matnlar", "nx:ed:tl", "primary"), ("🔘 Tugmalar va menyu", "nx:ed:bl", "primary")],
               [("🎨 Tugma rangi / premium emoji", "bt:l:0", "primary"), ("📜 O'zgarishlar tarixi", "nx:ed:h:all", "primary")],
               [("⬅️ Orqaga", "nx:ap")]]))


def layout_text() -> str:
    rows = botcfg.layout()
    t = "\n".join("[ " + " | ".join(botcfg.label(k) for k in r) + " ]" for r in rows) or "(bo'sh)"
    h = botcfg.hidden_keys()
    return f"<pre>{escape(t)}</pre>" + (f"\nYashirin: {', '.join(escape(botcfg.label(k)) for k in h)}" if h else "")


@router.callback_query(F.data.startswith("nx:ed"))
async def cb_ed(cb: CallbackQuery, state: FSMContext, bot: Bot):
    if not await need(cb, "editor"):
        return
    admin = cb.from_user.id
    p = cb.data.split(":")
    act = p[2] if len(p) > 2 else ""
    toast = None
    if not act:
        await state.clear()
        await edit(cb, *ed_menu())
    elif act == "tl":
        kb = [[(name, f"nx:ed:t:{k}", "primary")] for k, (name, _) in botcfg.TEXTS.items()]
        kb.append([("⬅️ Orqaga", "nx:ed")])
        await edit(cb, "<b>📝 Matnlar</b>\nQaysi matnni o'zgartirasiz?", K(kb))
    elif act == "t":
        key = p[3]
        if key not in botcfg.TEXTS:
            await cb.answer()
            return
        name = botcfg.TEXTS[key][0]
        await edit(cb, f"<b>{escape(name)}</b> ({key})\nPastda hozirgi ko'rinishi yuboriladi. {{name}} kabi o'rinbosarlar standart matnda bor.",
                   K([[("✏️ O'zbekcha", f"nx:ed:te:{key}:uz", "primary"), ("🇷🇺", f"nx:ed:te:{key}:ru"), ("🇬🇧", f"nx:ed:te:{key}:en")],
                      [("🖼 Media qo'yish", f"nx:ed:te:{key}:media"), ("🗑 Mediani olish", f"nx:ed:mr:{key}")],
                      [("♻️ Standartga qaytarish", f"nx:ed:rs:{key}", "danger"), ("📜 Tarix", f"nx:ed:h:{key}")],
                      [("⬅️ Orqaga", "nx:ed:tl")]]))
        try:
            await botcfg.send(cb.message, key, name="Ism")
        except Exception as e:
            await cb.message.answer(f"⚠️ Matnni ko'rsatib bo'lmadi: {escape(str(e))}")
    elif act == "te":
        await cb.answer()
        key, lang = p[3], p[4]
        prompt = ("Yangi matnni yuboring (Telegram formatlash: qalin, kursiv, tagiga chizilgan, havola, Premium emoji). "
                  "Rasm/video + izoh yuborsangiz media ham saqlanadi." if lang != "media"
                  else "Rasm, video, GIF yoki stiker yuboring (izoh bo'lsa matn sifatida ishlatiladi).")
        await ask(cb, state, "ed_text", prompt, back=f"nx:ed:t:{key}", key=key, lang=("uz" if lang == "media" else lang))
        return
    elif act == "sv":
        d = await state.get_data()
        if d.get("op") != "ed_text" or ("pend_html" not in d and "pend_media" not in d):
            await cb.answer("Saqlanadigan o'zgarish yo'q.", show_alert=True)
            return
        key, lang = d["key"], d.get("lang", "uz")
        if d.get("pend_html"):
            botcfg.set_raw(botcfg.text_key(key, lang), d["pend_html"], admin)
        if d.get("pend_media"):
            botcfg.set_raw("media:" + key, d["pend_media"], admin)
        perms.audit(admin, "editor_text", "text", key, lang)
        await state.clear()
        await edit(cb, "✅ Saqlandi.", K([[("⬅️ Matnga qaytish", f"nx:ed:t:{key}")]]))
    elif act == "cx":
        await state.clear()
        await edit(cb, "Bekor qilindi.", K([[("⬅️ Editor", "nx:ed")]]))
    elif act == "rs":
        for lang in botcfg.LANGS:
            botcfg.set_raw(botcfg.text_key(p[3], lang), None, admin)
        perms.audit(admin, "editor_text_reset", "text", p[3])
        toast = "Standartga qaytarildi"
    elif act == "mr":
        botcfg.set_raw("media:" + p[3], None, admin)
        toast = "Media olib tashlandi"
    elif act == "h":
        key = "" if p[3] == "all" else "text:" + p[3]
        rows = botcfg.history(key, 10)
        kb = [[(f"↩️ #{r['id']} {r['key']}"[:40] + " ni qaytarish", f"nx:ed:rv:{r['id']}", "danger")] for r in rows]
        kb.append([("⬅️ Orqaga", "nx:ed")])
        lines = [f"#{r['id']} {_loc(r['created'])} · <code>{escape(r['key'])}</code> · muharrir {r['editor_id']}" for r in rows]
        await edit(cb, "<b>📜 O'zgarishlar tarixi</b>\n«Qaytarish» tanlangan o'zgarishdan OLDINGI holatni tiklaydi.\n\n" + ("\n".join(lines) or "Hali o'zgarish yo'q."), K(kb))
    elif act == "rv":
        ok, toast = botcfg.revert(int(p[3]), admin)
        perms.audit(admin, "editor_revert", "version", p[3])
    elif act == "bl":
        kb = []
        for k in [x for r in botcfg.layout() for x in r] + botcfg.hidden_keys():
            kb.append([(f"{botcfg.label(k)}"[:40] + ("  (yashirin)" if k in botcfg.hidden_keys() else ""), f"nx:ed:b:{enc(k)}", "primary")])
        kb.append([("🏠 «Asosiy menyu» tugmasi nomi", "nx:ed:hn")])
        kb.append([("➕ Maxsus tugma qo'shish", "nx:ed:ca", "success"), ("⬅️ Orqaga", "nx:ed")])
        await edit(cb, "<b>🔘 Tugmalar va menyu</b>\nHozirgi menyu:\n" + layout_text(), K(kb))
    elif act == "b":
        k = dec(p[3])
        hidden = k in botcfg.hidden_keys()
        fn = botcfg.ACTIONS.get(botcfg.BUTTONS[k][1], "") if k in botcfg.BUTTONS else ("maxsus: " + botcfg.customs().get(k[2:], {}).get("kind", ""))
        rows = [[("✏️ Nomini o'zgartirish", f"nx:ed:bn:{enc(k)}", "primary")],
                [("⬆️", f"nx:ed:bm:{enc(k)}:-1"), ("⬇️", f"nx:ed:bm:{enc(k)}:1"), ("↔️ Yonma-yon/alohida", f"nx:ed:bs:{enc(k)}")],
                [("👁 Ko'rsatish" if hidden else "🙈 Yashirish", f"nx:ed:bh:{enc(k)}", "success" if hidden else "danger")]]
        if k.startswith("c:"):
            rows.append([("🗑 Maxsus tugmani o'chirish", f"nx:ed:cd:{enc(k)}", "danger")])
        else:
            rows.append([("♻️ Standart nom", f"nx:ed:br:{enc(k)}")])
        rows.append([("⬅️ Orqaga", "nx:ed:bl")])
        await edit(cb, f"<b>{escape(botcfg.label(k))}</b>\nFunksiyasi: {escape(fn)} (kodda, o'zgarmaydi)\n\n" + layout_text(), K(rows))
    elif act in ("bm", "bs", "bh"):
        k = dec(p[3])
        lay = botcfg.layout()
        if act == "bm":
            lay = botcfg.move(lay, k, int(p[4]))
        elif act == "bs":
            lay = botcfg.toggle_side(lay, k)
        else:
            lay = botcfg.show(lay, k) if k in botcfg.hidden_keys() else botcfg.hide(lay, k)
        botcfg.set_layout(lay, admin)
        perms.audit(admin, "editor_layout", "button", k, act)
        await edit(cb, f"<b>{escape(botcfg.label(k))}</b>\n\n" + layout_text(),
                   K([[("⬆️", f"nx:ed:bm:{enc(k)}:-1"), ("⬇️", f"nx:ed:bm:{enc(k)}:1"), ("↔️", f"nx:ed:bs:{enc(k)}")],
                      [("⬅️ Orqaga", "nx:ed:bl")]]))
    elif act == "br":
        botcfg.set_raw("btn:" + dec(p[3]), None, admin)
        toast = "Standart nom tiklandi"
    elif act in ("bn", "hn"):
        await cb.answer()
        key = "home" if act == "hn" else dec(p[3])
        await ask(cb, state, "ed_label", "Tugma uchun yangi nom yozing (emoji bilan, 1-40 belgi):", back="nx:ed:bl", key=key)
        return
    elif act == "ca":
        await edit(cb, "Maxsus tugma turi:\n• <b>Matn</b>: bosilganda siz yozgan matnni ko'rsatadi\n• <b>Havola</b>: https havolani ochadi\n"
                       "(Maxsus tugma kod bajarmaydi.)", K([[("📄 Matn", "nx:ed:ck:text", "primary"), ("🔗 Havola", "nx:ed:ck:link", "primary")], [("⬅️ Orqaga", "nx:ed:bl")]]))
    elif act == "ck":
        await cb.answer()
        await ask(cb, state, "ed_clabel", "Tugma nomini yozing:", back="nx:ed:bl", kind=p[3])
        return
    elif act == "cd":
        k = dec(p[3])
        botcfg.del_custom(k[2:], admin)
        perms.audit(admin, "editor_custom_delete", "button", k)
        toast = "O'chirildi"
        await edit(cb, "<b>🔘 Tugmalar va menyu</b>\n" + layout_text(), K([[("⬅️ Orqaga", "nx:ed:bl")]]))
    await cb.answer(toast)


@op("ed_text")
async def op_ed_text(message: Message, state: FSMContext, d: dict):
    """Yangi matn/media: avval PREVIEW, so'ng admin tasdiqlaydi."""
    if not await need(message, "editor"):
        return
    key = d["key"]
    html, media = None, None
    if message.sticker:
        media = "sticker:" + message.sticker.file_id
    elif message.photo:
        media = "photo:" + message.photo[-1].file_id
    elif message.video:
        media = "video:" + message.video.file_id
    elif message.animation:
        media = "animation:" + message.animation.file_id
    if message.text:
        html = message.html_text if message.entities else message.text
    elif message.caption:
        html = message.html_text if message.caption_entities else message.caption
    if html is not None and len(html) > 3500:
        await message.answer("Matn 3500 belgidan oshmasin.")
        return
    if html is None and media is None:
        await message.answer("Matn yoki media yuboring.")
        return
    try:   # ko'rinishi: Telegram formatlashni qabul qilmasa shu yerda xato chiqadi
        if media and media.startswith("sticker:"):
            await message.answer_sticker(media.split(":", 1)[1])
        if html is not None:
            await message.answer("👀 <b>Preview:</b>\n\n" + html.replace("{name}", "Ism"))
    except Exception as e:
        await message.answer(f"⚠️ Formatlashda xato: {escape(str(e))}\nQayta yuboring.")
        return
    await state.update_data(pend_html=html, pend_media=media)
    await message.answer("Saqlaysizmi?", reply_markup=K([[("✅ Saqlash", "nx:ed:sv", "success"), ("❌ Bekor qilish", "nx:ed:cx", "danger")]]))


@op("ed_label")
async def op_ed_label(message: Message, state: FSMContext, d: dict):
    if not await need(message, "editor"):
        return
    err = botcfg.validate_label(message.text or "", d["key"])
    if err:
        await message.answer(err)
        return
    botcfg.set_raw("btn:" + d["key"], message.text.strip(), message.from_user.id)
    perms.audit(message.from_user.id, "editor_button_rename", "button", d["key"], message.text[:40])
    await state.clear()
    await message.answer("✅ Saqlandi. Foydalanuvchida /start dan keyin yangilanadi.\n\n" + layout_text(),
                         reply_markup=K([[("⬅️ Tugmalar", "nx:ed:bl")]]))


@op("ed_clabel")
async def op_ed_clabel(message: Message, state: FSMContext, d: dict):
    err = botcfg.validate_label(message.text or "")
    if err:
        await message.answer(err)
        return
    await state.update_data(op="ed_cvalue", label=message.text.strip())
    await message.answer("Matn yuboring" if d["kind"] == "text" else "https:// bilan boshlanadigan havolani yuboring:")


@op("ed_cvalue")
async def op_ed_cvalue(message: Message, state: FSMContext, d: dict):
    if not await need(message, "editor"):
        return
    value = (message.html_text if message.entities else message.text or "") if d["kind"] == "text" else (message.text or "")
    ok, res = botcfg.add_custom(d["kind"], d["label"], value, message.from_user.id)
    if not ok:
        await message.answer(res)
        return
    perms.audit(message.from_user.id, "editor_custom_add", "button", res, d["label"])
    await state.clear()
    await message.answer("✅ Maxsus tugma qo'shildi.\n\n" + layout_text(), reply_markup=K([[("⬅️ Tugmalar", "nx:ed:bl")]]))


# =====================================================================================
#                            SCRIMS KANALLAR & FREE AGENTS (admin)
# =====================================================================================

def _renumber(table: str, where: str, args: tuple, move_id: int, direction: int) -> None:
    ids = [r[0] for r in db.conn.execute(f"SELECT id FROM {table} WHERE {where} ORDER BY sort, id", args)]
    if move_id in ids:
        i = ids.index(move_id)
        j = i + direction
        if 0 <= j < len(ids):
            ids[i], ids[j] = ids[j], ids[i]
    for n, i in enumerate(ids, 1):
        db.conn.execute(f"UPDATE {table} SET sort=? WHERE id=?", (n, i))
    db.conn.commit()


def asc_view():
    secs = db.conn.execute("SELECT * FROM community_sections ORDER BY sort, id").fetchall()
    kb = [[(("🙈 " if s["hidden"] else "") + s["title"], f"nx:asc:s:{s['id']}", "primary")] for s in secs]
    kb.append([("➕ Yangi bo'lim", "nx:asc:sa", "success"), ("🏆 Eski «Turnir kanallar»", "adm:channels")])
    kb.append([("⬅️ Orqaga", "nx:ap")])
    return "<b>🌐 Scrims kanallar & Free Agents</b>\nBo'limlar va havolalarni boshqaring. Foydalanuvchilar faqat ko'radi.", K(kb)


def sec_view(sid: int):
    s = db.conn.execute("SELECT * FROM community_sections WHERE id=?", (sid,)).fetchone()
    if not s:
        return "Topilmadi.", K([[("⬅️", "nx:asc")]])
    links = db.conn.execute("SELECT * FROM community_links WHERE section_id=? ORDER BY sort, id", (sid,)).fetchall()
    kb = []
    for l in links:
        kb.append([(("🙈 " if l["hidden"] else "") + l["title"][:30], f"nx:asc:l:{l['id']}", "primary")])
    kb += [[("➕ Havola qo'shish", f"nx:asc:la:{sid}", "success")],
           [("✏️ Nomi", f"nx:asc:sr:{sid}"), ("⬆️", f"nx:asc:sm:{sid}:-1"), ("⬇️", f"nx:asc:sm:{sid}:1")],
           [("👁 Ko'rsatish" if s["hidden"] else "🙈 Yashirish", f"nx:asc:sh:{sid}"), ("🗑 O'chirish", f"nx:asc:sd:{sid}", "danger")],
           [("⬅️ Orqaga", "nx:asc")]]
    return f"<b>{escape(s['title'])}</b>\nHolat: {'yashirin' if s['hidden'] else 'ko‘rinadi'} · Havolalar: {len(links)}", K(kb)


def link_view(lid: int):
    l = db.conn.execute("SELECT * FROM community_links WHERE id=?", (lid,)).fetchone()
    if not l:
        return "Topilmadi.", K([[("⬅️", "nx:asc")]])
    return (f"<b>{escape(l['title'])}</b>\n{escape(l['url'])}\nHolat: {'yashirin' if l['hidden'] else 'ko‘rinadi'}",
            K([[("✏️ Nom va havola", f"nx:asc:le:{lid}"), ("⬆️", f"nx:asc:lm:{lid}:-1"), ("⬇️", f"nx:asc:lm:{lid}:1")],
               [("👁 Ko'rsatish" if l["hidden"] else "🙈 Yashirish", f"nx:asc:lh:{lid}"), ("🗑 O'chirish", f"nx:asc:ld:{lid}", "danger")],
               [("⬅️ Orqaga", f"nx:asc:s:{l['section_id']}")]]))


def parse_link(text: str):
    if "|" not in (text or ""):
        return None
    title, url = (x.strip() for x in text.split("|", 1))
    if url.startswith("@"):
        url = "https://t.me/" + url[1:]
    elif url.startswith("t.me/"):
        url = "https://" + url
    if not 1 <= len(title) <= 40 or not url.startswith(("https://", "http://")):
        return None
    return title, url


@router.callback_query(F.data.startswith("nx:asc"))
async def cb_asc(cb: CallbackQuery, state: FSMContext):
    if not await need(cb, "scrims"):
        return
    admin = cb.from_user.id
    p = cb.data.split(":")
    act = p[2] if len(p) > 2 else ""
    n = int(p[3]) if len(p) > 3 and p[3].lstrip("-").isdigit() else 0
    q = db.conn.execute
    if not act:
        await state.clear()
        await edit(cb, *asc_view())
    elif act == "s":
        await edit(cb, *sec_view(n))
    elif act == "l":
        await edit(cb, *link_view(n))
    elif act == "sa":
        await cb.answer()
        await ask(cb, state, "sc_sec_add", "Yangi bo'lim nomini yozing (emoji bilan):", back="nx:asc")
        return
    elif act == "sr":
        await cb.answer()
        await ask(cb, state, "sc_sec_ren", "Bo'limning yangi nomini yozing:", back=f"nx:asc:s:{n}", sid=n)
        return
    elif act == "sm":
        _renumber("community_sections", "1=1", (), n, int(p[4]))
        await edit(cb, *sec_view(n))
    elif act == "sh":
        q("UPDATE community_sections SET hidden=1-hidden WHERE id=?", (n,))
        db.conn.commit()
        await edit(cb, *sec_view(n))
    elif act == "sd":
        await edit(cb, "Bo'lim va undagi hamma havolalar o'chiriladi. Ishonchingiz komilmi?",
                   K([[("✅ Ha", f"nx:asc:sdo:{n}", "danger"), ("Yo'q", f"nx:asc:s:{n}")]]))
    elif act == "sdo":
        q("DELETE FROM community_links WHERE section_id=?", (n,))
        q("DELETE FROM community_sections WHERE id=?", (n,))
        db.conn.commit()
        perms.audit(admin, "scrims_section_delete", "section", n)
        await edit(cb, *asc_view())
    elif act == "la":
        await cb.answer()
        await ask(cb, state, "sc_link_add", "Havolani shunday yuboring:\n<code>Nomi | https://t.me/kanal</code>", back=f"nx:asc:s:{n}", sid=n)
        return
    elif act == "le":
        await cb.answer()
        await ask(cb, state, "sc_link_edit", "Yangi qiymat:\n<code>Nomi | https://t.me/kanal</code>", back=f"nx:asc:l:{n}", lid=n)
        return
    elif act == "lm":
        row = q("SELECT section_id FROM community_links WHERE id=?", (n,)).fetchone()
        if row:
            _renumber("community_links", "section_id=?", (row[0],), n, int(p[4]))
        await edit(cb, *link_view(n))
    elif act == "lh":
        q("UPDATE community_links SET hidden=1-hidden WHERE id=?", (n,))
        db.conn.commit()
        await edit(cb, *link_view(n))
    elif act == "ld":
        row = q("SELECT section_id FROM community_links WHERE id=?", (n,)).fetchone()
        q("DELETE FROM community_links WHERE id=?", (n,))
        db.conn.commit()
        perms.audit(admin, "scrims_link_delete", "link", n)
        await edit(cb, *sec_view(row[0] if row else 0))
    await cb.answer()


@op("sc_sec_add")
async def op_sec_add(message: Message, state: FSMContext, d: dict):
    if not await need(message, "scrims"):
        return
    t = (message.text or "").strip()
    if not 1 <= len(t) <= 50:
        await message.answer("Nom 1-50 belgi bo'lsin.")
        return
    mx = db.conn.execute("SELECT COALESCE(MAX(sort),0) FROM community_sections").fetchone()[0]
    sid = db.conn.execute("INSERT INTO community_sections(title, sort) VALUES(?, ?)", (t, mx + 1)).lastrowid
    db.conn.commit()
    perms.audit(message.from_user.id, "scrims_section_add", "section", sid, t)
    await state.clear()
    await message.answer(*sec_view(sid)[:1], reply_markup=sec_view(sid)[1])


@op("sc_sec_ren")
async def op_sec_ren(message: Message, state: FSMContext, d: dict):
    if not await need(message, "scrims"):
        return
    t = (message.text or "").strip()
    if not 1 <= len(t) <= 50:
        await message.answer("Nom 1-50 belgi bo'lsin.")
        return
    db.conn.execute("UPDATE community_sections SET title=? WHERE id=?", (t, d["sid"]))
    db.conn.commit()
    perms.audit(message.from_user.id, "scrims_section_rename", "section", d["sid"], t)
    await state.clear()
    await message.answer(*sec_view(d["sid"])[:1], reply_markup=sec_view(d["sid"])[1])


@op("sc_link_add")
async def op_link_add(message: Message, state: FSMContext, d: dict):
    if not await need(message, "scrims"):
        return
    r = parse_link(message.text or "")
    if not r:
        await message.answer("Format: <code>Nomi | https://t.me/kanal</code>")
        return
    mx = db.conn.execute("SELECT COALESCE(MAX(sort),0) FROM community_links WHERE section_id=?", (d["sid"],)).fetchone()[0]
    db.conn.execute("INSERT INTO community_links(section_id, title, url, sort) VALUES(?, ?, ?, ?)", (d["sid"], r[0], r[1], mx + 1))
    db.conn.commit()
    perms.audit(message.from_user.id, "scrims_link_add", "section", d["sid"], r[0])
    await state.clear()
    await message.answer(*sec_view(d["sid"])[:1], reply_markup=sec_view(d["sid"])[1])


@op("sc_link_edit")
async def op_link_edit(message: Message, state: FSMContext, d: dict):
    if not await need(message, "scrims"):
        return
    r = parse_link(message.text or "")
    if not r:
        await message.answer("Format: <code>Nomi | https://t.me/kanal</code>")
        return
    db.conn.execute("UPDATE community_links SET title=?, url=? WHERE id=?", (r[0], r[1], d["lid"]))
    db.conn.commit()
    perms.audit(message.from_user.id, "scrims_link_edit", "link", d["lid"], r[0])
    await state.clear()
    await message.answer(*link_view(d["lid"])[:1], reply_markup=link_view(d["lid"])[1])
