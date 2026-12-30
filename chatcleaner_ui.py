"""CHATCLEANER admin ekranlari: to'liq statistika, chatlar ro'yxati, har bir chat kartasi (faqat bot adminlari)."""
from datetime import datetime
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import chatcleaner as cc
from adm_common import K, edit
from common import is_admin

router = Router()

HELP = (
    "<b>🧹 CHATCLEANER qanday ishlaydi</b>\n\n"
    "1️⃣ Botni guruhga qo'shing va <b>admin</b> qiling. Ikkita huquq kerak: «Xabarlarni o'chirish» va "
    "«Guruh ma'lumotlarini o'zgartirish».\n"
    "2️⃣ Shu zahoti bot ishga tushadi: kimdir guruhga <b>kirsa</b> yoki <b>chiqsa</b>, «... qo'shildi» / «... chiqib ketdi» "
    "xabari darhol o'chiriladi.\n"
    "3️⃣ Guruhda <b>rasm yo'q</b> bo'lsa, bot admin bo'lgan paytda guruh nomi yozilgan rasm qo'yadi. Rasm bor bo'lsa tegmaydi.\n"
    "4️⃣ Guruh adminlari <code>/newphoto</code> yozsa, yangi rasm qo'yiladi (har safar fon boshqacha, yozuv uslubi bir xil).\n"
    "5️⃣ Bu yerda — statistika. Har bir chatda tozalashni alohida o'chirib-yoqish mumkin.\n\n"
    "Belgilar: 🟢 ishlayapti · 🟡 admin, lekin o'chirish huquqi yo'q · ⚪ admin emas · 🔴 botni chiqarib yuborishgan · ⛔ o'chirilgan"
)


def _nav(back="nx:ap"):
    return [("⬅️ Orqaga", back), ("🏠 Asosiy menyu", "nx:home")]


def _p(d: dict) -> str:
    return f"{d['join']} kirish · {d['leave']} chiqish · {d['photo']} rasm" + (f" · ⚠️ {d['fail']} xato" if d["fail"] else "")


def menu_view():
    o = cc.overview()
    p = o["periods"]
    lines = [f"<b>🧹 CHATCLEANER</b> — {'✅ yoqilgan' if cc.is_on() else '⛔ o`chirilgan'}", "",
             f"Chatlar: <b>{o['chats']}</b>",
             f"🟢 Ishlayapti: {o['active']}   🟡 Huquq yetmaydi: {o['norights']}",
             f"⚪ Admin emas: {o['notadmin']}   🔴 Chiqarilgan: {o['removed']}   ⛔ O'chirilgan: {o['off']}",
             f"🖼 Rasm qo'yib bo'lmagan: {o['nophoto']}", "",
             "<b>O'chirilgan xabarlar va rasmlar</b>",
             f"Bugun: {_p(p['today'])}", f"7 kun: {_p(p['week'])}", f"Hammasi: {_p(p['all'])}", "",
             f"Rasmlar: avtomatik {o['photo_auto']} · /newphoto orqali {o['photo_cmd']}"]
    if o["top"]:
        lines += ["", "<b>Eng faol chatlar</b>"] + [
            f"• {escape(t['title'] or str(t['chat_id']))} — {t['joins']} kirish, {t['leaves']} chiqish" for t in o["top"]]
    rows = [[("📋 Chatlar ro'yxati", "cc:l:0")],
            [("⛔ Barcha chatlarda o'chirish" if cc.is_on() else "✅ Barcha chatlarda yoqish", "cc:g")],
            [("ℹ️ Qo'llanma", "cc:help")], _nav()]
    return "\n".join(lines), K(rows)


def _icon(r: dict) -> str:
    if r["status"] in ("left", "kicked"):
        return "🔴"
    if not r["enabled"]:
        return "⛔"
    if r["status"] in ("administrator", "creator"):
        return "🟢" if r["can_delete"] else "🟡"
    return "⚪"


def list_view(page: int):
    rows, total = cc.list_chats(page)
    if not rows:
        return "<b>📋 Chatlar</b>\n\nHali chat yo'q. Botni guruhga admin qilib qo'shing.", K([_nav("cc:menu")])
    kb = [[(f"{_icon(r)} {(r['title'] or str(r['chat_id']))[:28]} · {r['joins'] + r['leaves']}", f"cc:c:{r['chat_id']}")] for r in rows]
    nav = []
    if page > 0:
        nav.append(("◀️", f"cc:l:{page - 1}"))
    if (page + 1) * 8 < total:
        nav.append(("▶️", f"cc:l:{page + 1}"))
    if nav:
        kb.append(nav)
    kb.append(_nav("cc:menu"))
    return f"<b>📋 Chatlar</b> ({total})\nSon raqam — o'chirilgan kirdi/chiqdi xabarlari soni.", K(kb)


_PHOTO = {"had": "avvaldan bor edi", "auto": "bot qo'ydi (avtomatik)", "cmd": "/newphoto bilan qo'yilgan",
          "need_right": "yo'q (botda huquq yo'q)", "fail": "qo'yib bo'lmadi", "": "noma'lum"}
_TYPE = {"group": "guruh", "supergroup": "superguruh", "channel": "kanal"}


def _ts(v: int) -> str:
    return datetime.fromtimestamp(v, cc._TZ).strftime("%d.%m.%Y %H:%M") if v else "—"


def chat_view(chat_id: int):
    r = cc.get_chat_row(chat_id)
    if not r:
        return "Chat topilmadi.", K([_nav("cc:l:0")])
    pc = cc.period_counts(chat_id)
    ok = lambda v: "✅" if v else "❌"
    text = (f"<b>{_icon(r)} {escape(r['title'] or '—')}</b>\n"
            f"Turi: {_TYPE.get(r['ctype'], r['ctype'])}" + (f" · @{escape(r['username'])}" if r["username"] else "") + "\n"
            f"ID: <code>{r['chat_id']}</code>\n"
            f"Bot holati: {r['status'] or '—'}\n"
            f"Huquqlar: xabar o'chirish {ok(r['can_delete'])} · ma'lumotni o'zgartirish {ok(r['can_photo'])}\n"
            f"Tozalash: {'✅ yoqilgan' if r['enabled'] else '⛔ o`chirilgan'}\n"
            f"Rasm: {_PHOTO.get(r['photo'], r['photo'])}\n\n"
            f"Bugun: {_p(pc['today'])}\n7 kun: {_p(pc['week'])}\nHammasi: {_p(pc['all'])}\n\n"
            f"Qo'shilgan: {_ts(r['added_ts'])}\nOxirgi harakat: {_ts(r['last_ts'])}")
    rows = [[("🖼 Yangi rasm", f"cc:np:{chat_id}"), ("🔄 Tekshirish", f"cc:rc:{chat_id}")],
            [("⛔ Tozalashni o'chirish" if r["enabled"] else "✅ Tozalashni yoqish", f"cc:tg:{chat_id}")], _nav("cc:l:0")]
    return text, K(rows)


async def _guard(cb: CallbackQuery) -> bool:
    if not is_admin(cb.from_user.id):
        await cb.answer("Faqat admin.", show_alert=True)
        return False
    return True


@router.callback_query(F.data.startswith("cc:"))
async def cb_cc(cb: CallbackQuery, bot: Bot):
    if not await _guard(cb):
        return
    p = cb.data.split(":")
    act = p[1]
    arg = p[2] if len(p) > 2 else ""
    note = None
    if act == "menu":
        view = menu_view()
    elif act == "help":
        view = (HELP, K([_nav("cc:menu")]))
    elif act == "g":
        cc.set_global(not cc.is_on())
        view = menu_view()
    elif act == "l":
        view = list_view(int(arg) if arg.isdigit() else 0)
    else:
        try:
            cid = int(arg)
        except ValueError:
            await cb.answer()
            return
        if act == "tg":
            r = cc.get_chat_row(cid)
            if r:
                cc.set_enabled(cid, not r["enabled"])
        elif act == "rc":
            note = await cc.recheck(bot, cid)
        elif act == "np":
            note = await _admin_new_photo(bot, cid)
        view = chat_view(cid)
    await edit(cb, *view)
    await cb.answer(note[:190] if note else None)


async def _admin_new_photo(bot: Bot, cid: int) -> str:
    r = cc.get_chat_row(cid)
    if not r:
        return "Chat topilmadi."
    try:
        await cc._set_photo(bot, cid, r["title"])
    except Exception as e:
        cc.bump(cid, "fail")
        return f"Rasm qo'yib bo'lmadi: {e}"[:180]
    cc.set_photo_state(cid, "cmd")
    cc.bump(cid, "photo_cmd")
    return "✅ Yangi rasm qo'yildi."


@router.message(Command("chatcleaner", "chats"))
async def c_chatcleaner(m: Message):
    if not m.from_user or not is_admin(m.from_user.id) or m.chat.type != "private":
        return
    text, kb = menu_view()
    await m.answer(text, reply_markup=kb)
