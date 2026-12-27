"""Telegram xizmatlari: foydalanuvchi ekranlari (Stars bilan to'lov) va admin boshqaruvi.

Mantiq: tgsvc.py. Raqamli xizmat faqat Telegram Stars (XTR) bilan sotiladi — Telegram Payments qoidasi.
Telegram asl narxi faqat admin ekranlarida ko'rinadi.
"""
import logging
import os
from datetime import datetime
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Message,
                           PreCheckoutQuery)

import botcfg
import fragment_api
import tgsvc
from common import ADMIN_IDS, ibtn, is_admin

log = logging.getLogger(__name__)
router = Router()

ADMIN_CONTACT = os.getenv("TGS_ADMIN_USERNAME", "sayfullayev2o").lstrip("@")


class TgsFSM(StatesGroup):
    recipient = State()   # do'stning ID / username sini kutish (data: months)
    set_price = State()   # admin: Stars narx (data: months)
    find = State()        # admin: buyurtma raqami
    stars_user = State()  # do'stga Stars: @username (data: amount)
    set_stars_price = State()  # admin: Stars paket narxi (data: amount)


def _fmt_date(s: str) -> str:
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError):
        return s or "—"


def _kb(rows) -> InlineKeyboardMarkup:
    """rows: [[(matn, callback, stil_yoki_None), ...], ...]"""
    return InlineKeyboardMarkup(inline_keyboard=[[ibtn(t, st, callback_data=d) for t, d, st in row] for row in rows])


def _back_home(back: str) -> list:
    return [[("⬅️ Orqaga", back, None)], [("🏠 Asosiy menyu", "nx:home", None)]]


def _contact_kb(extra=()) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="📞 Admin bilan bog'lanish", url=f"https://t.me/{ADMIN_CONTACT}")]]
    rows += [[ibtn(t, st, callback_data=d)] for t, d, st in extra]
    rows.append([ibtn("🏠 Asosiy menyu", None, callback_data="nx:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _off() -> bool:
    return not tgsvc.enabled()


# ---------- foydalanuvchi ekranlari ----------

MAIN_TEXT = ("<b>📱 Telegram xizmatlari</b>\n\n"
             "Telegram Premium obunasini o'zingiz yoki do'stingiz uchun oling. "
             "To'lov Telegram Stars (⭐) bilan bo'ladi.")


def _main_kb() -> InlineKeyboardMarkup:
    return _kb([
        [("🎁 Telegram Premium", "tgs:prem", "success")],
        [("⭐ Stars do'stga", "tgs:stars", "success")],
        [("📦 Buyurtmalarim", "tgs:orders", "primary")],
        [("ℹ️ Qo'llanma", "tgs:help", "primary")],
        [("🏠 Asosiy menyu", "nx:home", None)],
    ])


@router.message(botcfg.Btn("tgsvc"))
async def open_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(MAIN_TEXT, parse_mode="HTML", reply_markup=_main_kb())


@router.callback_query(F.data == "tgs:menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text(MAIN_TEXT, parse_mode="HTML", reply_markup=_main_kb())
    await cb.answer()


def _prem_kb() -> InlineKeyboardMarkup:
    rows = []
    for m in tgsvc.MONTHS:
        if m in tgsvc.ADMIN_ONLY_MONTHS:
            rows.append([(f"{m} oy — admin orqali", "tgs:adm", "primary")])
        else:
            rows.append([(f"{m} oy — ⭐ {tgsvc.price_of(m)}", f"tgs:pm:{m}", "success")])
    return _kb([*rows, *_back_home("tgs:menu")])


@router.callback_query(F.data == "tgs:prem")
async def cb_prem(cb: CallbackQuery):
    if _off():
        await cb.answer("Xizmat vaqtincha to'xtatilgan.", show_alert=True)
        return
    await cb.message.edit_text("<b>🎁 Telegram Premium</b>\n\nMuddatni tanlang:", parse_mode="HTML",
                               reply_markup=_prem_kb())
    await cb.answer()


@router.callback_query(F.data == "tgs:adm")
async def cb_admin_order(cb: CallbackQuery):
    await cb.message.edit_text(
        "<b>🎁 1 oylik Premium</b>\n\nBu muddat admin orqali beriladi. Admin bilan bog'lanib, buyurtma bering.",
        parse_mode="HTML", reply_markup=_contact_kb([("⬅️ Orqaga", "tgs:prem", None)]))
    await cb.answer()


@router.callback_query(F.data.startswith("tgs:pm:"))
async def cb_who(cb: CallbackQuery):
    months = int(cb.data.split(":")[2])
    await cb.message.edit_text(
        f"<b>🎁 Premium — {months} oy</b>\n\nKim uchun?", parse_mode="HTML", reply_markup=_kb([
            [("👤 O'zim uchun", f"tgs:self:{months}", "success")],
            [("👥 Do'stim uchun", f"tgs:fr:{months}", "primary")],
            *_back_home("tgs:prem"),
        ]))
    await cb.answer()


def _summary(months: int, rid: int, uid: int) -> tuple[str, InlineKeyboardMarkup]:
    who = "o'zingiz" if rid == uid else f"<code>{rid}</code>"
    price = tgsvc.price_of(months)
    text = ("<b>🧾 Buyurtma tafsiloti</b>\n\n"
            f"🎁 Xizmat: Telegram Premium\n"
            f"📅 Muddat: {months} oy\n"
            f"👤 Qabul qiluvchi: {who}\n"
            f"💰 Narx: <b>⭐ {price}</b>\n\n"
            "To'lov Telegram Stars bilan amalga oshiriladi. Tasdiqlangach Premium avtomatik yuboriladi.")
    return text, _kb([
        [(f"⭐ Stars bilan to'lash — {price}", f"tgs:pay:{months}:{rid}", "success")],
        [("⬅️ Orqaga", f"tgs:pm:{months}", None)],
        [("🏠 Asosiy menyu", "nx:home", None)],
    ])


@router.callback_query(F.data.startswith("tgs:self:"))
async def cb_self(cb: CallbackQuery):
    if _off():
        await cb.answer("Xizmat vaqtincha to'xtatilgan.", show_alert=True)
        return
    months = int(cb.data.split(":")[2])
    text, kb = _summary(months, cb.from_user.id, cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data.startswith("tgs:fr:"))
async def cb_friend(cb: CallbackQuery, state: FSMContext):
    if _off():
        await cb.answer("Xizmat vaqtincha to'xtatilgan.", show_alert=True)
        return
    months = int(cb.data.split(":")[2])
    await state.set_state(TgsFSM.recipient)
    await state.update_data(months=months)
    await cb.message.edit_text(
        "<b>👥 Do'stingiz</b>\n\nDo'stingizning Telegram ID raqamini yoki @username ini yuboring.\n"
        "<i>Eslatma: @username faqat foydalanuvchi uni ommaga ochgan bo'lsa ishlaydi. ID ishonchliroq.</i>",
        parse_mode="HTML", reply_markup=_kb(_back_home(f"tgs:pm:{months}")))
    await cb.answer()


@router.message(TgsFSM.recipient, F.text)
async def on_recipient(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    months = int(data.get("months", 0))
    rid = await tgsvc.resolve_recipient(bot, message.text)
    if not rid:
        await message.answer("Foydalanuvchi topilmadi. Telegram ID raqamini yuboring (masalan 123456789).")
        return
    await state.clear()
    text, kb = _summary(months, rid, message.from_user.id)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("tgs:pay:"))
async def cb_pay(cb: CallbackQuery, bot: Bot):
    if _off():
        await cb.answer("Xizmat vaqtincha to'xtatilgan.", show_alert=True)
        return
    _, _, months_s, rid_s = cb.data.split(":")
    months, rid = int(months_s), int(rid_s)
    if months not in tgsvc.AUTO_MONTHS:
        await cb.answer("Bu muddat admin orqali beriladi.", show_alert=True)
        return
    oid = tgsvc.create_order(cb.from_user.id, rid, months)
    price = tgsvc.price_of(months)
    await bot.send_invoice(
        chat_id=cb.from_user.id,
        title=f"Telegram Premium — {months} oy",
        description="Premium obuna. Tasdiqlangach avtomatik yuboriladi.",
        payload=f"tgs:{oid}",
        provider_token="",              # raqamli xizmat: provider kerak emas
        currency="XTR",
        prices=[LabeledPrice(label=f"Premium {months} oy", amount=price)],
    )
    await cb.answer("To'lov so'rovi yuborildi.")


@router.pre_checkout_query()
async def on_pre_checkout(q: PreCheckoutQuery, bot: Bot):
    ok, why = tgsvc.check_precheckout(q.invoice_payload, q.total_amount, q.from_user.id)
    await bot.answer_pre_checkout_query(q.id, ok=ok, error_message=None if ok else why)


@router.message(F.successful_payment)
async def on_paid(message: Message, bot: Bot):
    if message.chat.type != "private":
        return
    sp = message.successful_payment
    if not sp.invoice_payload.startswith("tgs:"):
        return
    oid = tgsvc.mark_paid(sp.invoice_payload, sp.telegram_payment_charge_id, sp.total_amount, message.from_user.id)
    if oid is None:
        log.warning("tgsvc: takror yoki noto'g'ri to'lov: %s", sp.telegram_payment_charge_id)
        return
    row = tgsvc.get_order(oid)
    is_stars = row is not None and row["kind"] == "stars"
    await message.answer(f"✅ To'lov qabul qilindi. Buyurtma #{oid}. "
                         f"{'Stars yuborilmoqda...' if is_stars else 'Premium yuborilmoqda...'}")
    notify = lambda t: _notify_admins(bot, t)  # noqa: E731
    if is_stars:
        result = await tgsvc.deliver_stars(bot, oid, notify_admins=notify)
        uname = escape((row["note"] or "").split(" ")[0])
        msg = {
            "sent": f"⭐ Stars {uname} ga yuborildi. Buyurtma #{oid}.",
            "refunded": f"⚠️ Stars hozir yuborilmadi. To'lov qaytarildi. Buyurtma #{oid}.",
            "check": f"🟠 Holat tekshirilmoqda. Admin tasdiqlaydi. Buyurtma #{oid}.",
        }.get(result, f"⚠️ Xatolik. Admin bilan bog'laning. Buyurtma #{oid}.")
    else:
        result = await tgsvc.deliver(bot, oid, notify_admins=notify)
        if result == "done":
            msg = f"🎁 Premium yuborildi. Buyurtma #{oid}."
        elif result == "refunded":
            msg = f"⚠️ Premium hozir yuborilmadi. To'lov Stars sifatida qaytarildi. Buyurtma #{oid}."
        else:
            msg = f"⚠️ Premium yuborilmadi. Admin bilan bog'laning. Buyurtma #{oid}."
    await message.answer(msg, reply_markup=_kb([[("📦 Buyurtmalarim", "tgs:orders", "primary")],
                                                [("🏠 Asosiy menyu", "nx:home", None)]]))


async def _notify_admins(bot: Bot, text: str) -> None:
    for aid in ADMIN_IDS:
        try:
            await bot.send_message(aid, text)
        except Exception:
            pass


@router.callback_query(F.data == "tgs:stars")
async def cb_stars(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    if not fragment_api.configured():
        await cb.message.edit_text("<b>⭐ Stars do'stga</b>\n\nHozircha ulanmagan. Admin bilan bog'laning.",
                                   parse_mode="HTML", reply_markup=_kb(_back_home("tgs:menu")))
        await cb.answer()
        return
    rows = [[(f"⭐ {a} — sotuv ⭐ {tgsvc.stars_price(a)}", f"tgs:sp:{a}", "success")]
            for a in tgsvc.STARS_PACKAGES]
    await cb.message.edit_text(
        "<b>⭐ Stars do'stga</b>\n\nPaketni tanlang. Stars do'stingizning @username iga tushadi.",
        parse_mode="HTML", reply_markup=_kb([*rows, *_back_home("tgs:menu")]))
    await cb.answer()


@router.callback_query(F.data.startswith("tgs:sp:"))
async def cb_stars_pick(cb: CallbackQuery, state: FSMContext):
    if _off() or not fragment_api.configured():
        await cb.answer("Xizmat vaqtincha to'xtatilgan.", show_alert=True)
        return
    amount = int(cb.data.split(":")[2])
    if amount not in tgsvc.STARS_PACKAGES:
        await cb.answer("Noto'g'ri paket.", show_alert=True)
        return
    await state.set_state(TgsFSM.stars_user)
    await state.update_data(amount=amount)
    await cb.message.edit_text(
        f"<b>⭐ {amount} Stars</b>\n\nStars olinadigan foydalanuvchining @username ini yuboring.\n"
        "<i>Username ommaga ochiq bo'lishi kerak.</i>", parse_mode="HTML",
        reply_markup=_kb(_back_home("tgs:stars")))
    await cb.answer()


@router.message(TgsFSM.stars_user, F.text)
async def on_stars_user(message: Message, state: FSMContext):
    data = await state.get_data()
    amount = int(data.get("amount", 0))
    uname = message.text.strip().lstrip("@")
    if not tgsvc.USERNAME_RE.fullmatch(uname):
        await message.answer("Username noto'g'ri. Masalan: @durov")
        return
    try:
        info = await fragment_api.get_info(uname)
    except fragment_api.FragmentError as e:
        await message.answer(f"Foydalanuvchi tekshirilmadi: {e.message or e.code}. Qayta urinib ko'ring.")
        return
    await state.clear()
    price = tgsvc.stars_price(amount)
    text = ("<b>🧾 Buyurtma tafsiloti</b>\n\n"
            f"⭐ Miqdor: {amount} Stars\n"
            f"👤 Qabul qiluvchi: @{escape(uname)} ({escape(str(info.get('name') or '—'))})\n"
            f"💰 Narx: <b>⭐ {price}</b>\n\n"
            "To'lov tasdiqlangach Stars avtomatik yuboriladi.")
    await message.answer(text, parse_mode="HTML", reply_markup=_kb([
        [(f"⭐ Stars bilan to'lash — {price}", f"tgs:spay:{amount}:{uname}", "success")],
        [("🏠 Asosiy menyu", "nx:home", None)],
    ]))


@router.callback_query(F.data.startswith("tgs:spay:"))
async def cb_stars_pay(cb: CallbackQuery, bot: Bot):
    if _off():
        await cb.answer("Xizmat vaqtincha to'xtatilgan.", show_alert=True)
        return
    _, _, amount_s, uname = cb.data.split(":", 3)
    amount = int(amount_s)
    if amount not in tgsvc.STARS_PACKAGES:
        await cb.answer("Noto'g'ri paket.", show_alert=True)
        return
    oid = tgsvc.create_stars_order(cb.from_user.id, uname, amount)
    price = tgsvc.stars_price(amount)
    await bot.send_invoice(
        chat_id=cb.from_user.id,
        title=f"{amount} Telegram Stars",
        description=f"Stars @{uname} ga yuboriladi.",
        payload=f"tgs:{oid}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=f"{amount} Stars", amount=price)],
    )
    await cb.answer("To'lov so'rovi yuborildi.")


@router.callback_query(F.data == "tgs:orders")
async def cb_orders(cb: CallbackQuery):
    rows = tgsvc.user_orders(cb.from_user.id)
    body = "\n\n".join(
        f"<b>#{r['id']}</b> · {r['months']} oy · ⭐ {r['price_stars']}\n"
        f"{tgsvc.STATUS_LABEL.get(r['status'], r['status'])}\n"
        f"<i>{_fmt_date(r['created_at'])}</i>" for r in rows) or "Hali buyurtmalar yo'q."
    await cb.message.edit_text("<b>📦 Buyurtmalarim</b>\n\n" + body, parse_mode="HTML",
                               reply_markup=_kb(_back_home("tgs:menu")))
    await cb.answer()


@router.callback_query(F.data == "tgs:help")
async def cb_help(cb: CallbackQuery):
    text = ("<b>ℹ️ Qo'llanma</b>\n\n"
            "1. «🎁 Telegram Premium» ni tanlang, muddatni belgilang.\n"
            "2. Kimga ekanini ko'rsating: o'zingiz yoki do'stingiz (ID yoki @username).\n"
            "3. «Stars bilan to'lash» ni bosing va Telegram oynasida to'lang.\n"
            "4. To'lov tasdiqlangach Premium avtomatik yuboriladi.\n\n"
            "Premium yuborilmasa, to'lov Stars sifatida qaytariladi.\n"
            "1 oylik Premium admin orqali beriladi.\n\n"
            "/support — yordam, /paysupport — to'lov bo'yicha yordam, /terms — shartlar.")
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=_kb(_back_home("tgs:menu")))
    await cb.answer()


@router.message(Command("paysupport"))
async def paysupport(message: Message):
    await message.answer("To'lov bo'yicha yordam: buyurtma raqamingizni (#...) yozing. Admin ko'rib chiqadi.")


@router.message(Command("support"))
async def support(message: Message):
    await message.answer(f"Yordam uchun admin: @{ADMIN_CONTACT}")


@router.message(Command("terms"))
async def terms(message: Message):
    await message.answer("Foydalanish shartlari: Premium sotuvi Telegram Stars bilan amalga oshiriladi. "
                         "Yetkazilmagan buyurtmalar Stars sifatida qaytariladi. Savollar uchun /support.")


# ---------- admin ----------

def _deny(cb) -> bool:
    return not is_admin(cb.from_user.id)


def _admin_kb() -> InlineKeyboardMarkup:
    return _kb([
        [("📊 Statistika", "tgs:ast", "primary"), ("📦 Buyurtmalar", "tgs:aall", "primary")],
        [("👥 Xaridorlar", "tgs:ausers", "primary"), ("🔍 Buyurtma qidirish", "tgs:afind", "primary")],
        [("💰 Narxlarni boshqarish", "tgs:aprices", "success"), ("⭐ Stars paketlari", "tgs:asp", "success")],
        [("🔑 Fragment hamyoni", "tgs:afrag", "primary")],
        [("⏸ Xizmatni o'chirish" if tgsvc.enabled() else "▶️ Xizmatni yoqish",
          "tgs:atog", "danger" if tgsvc.enabled() else "success")],
        [("⬅️ Admin panel", "nx:ap", None)],
        [("🏠 Asosiy menyu", "nx:home", None)],
    ])


def _admin_text() -> str:
    s = tgsvc.stats()
    return ("<b>📱 Telegram xizmatlari — admin</b>\n\n"
            f"Holat: {'🟢 yoqilgan' if tgsvc.enabled() else '🔴 o‘chirilgan'}\n"
            f"Premium sotildi: <b>{s['done_n']}</b> ta\n"
            f"Sotuv: ⭐ {s['sale']} · Telegram xarajati: ⭐ {s['cost']}\n"
            f"Foyda: <b>⭐ {s['profit']}</b>")


@router.callback_query(F.data == "tgs:admin")
async def cb_admin(cb: CallbackQuery, state: FSMContext):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    await state.clear()
    await cb.message.edit_text(_admin_text(), parse_mode="HTML", reply_markup=_admin_kb())
    await cb.answer()


@router.callback_query(F.data == "tgs:ast")
async def cb_ast(cb: CallbackQuery):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    s = tgsvc.stats()
    st = "\n".join(f"{tgsvc.STATUS_LABEL.get(k, k)}: {v} ta" for k, v in s["status"].items()) or "Buyurtma yo'q."
    text = (f"<b>📊 Statistika</b>\n\nPremium sotildi: <b>{s['done_n']}</b> ta\n"
            f"Sotuv: ⭐ {s['sale']} · Telegram xarajati: ⭐ {s['cost']}\n"
            f"Foyda: <b>⭐ {s['profit']}</b>\n\n{st}")
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=_kb(_back_home("tgs:admin")))
    await cb.answer()


@router.callback_query(F.data == "tgs:ausers")
async def cb_ausers(cb: CallbackQuery):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    lines = []
    for r in tgsvc.buyers():
        name = escape(r["name"] or "—")
        uname = f" @{escape(r['username'])}" if r["username"] else ""
        lines.append(f"<code>{r['buyer_id']}</code> {name}{uname} · {r['n']} ta buyurtma")
    body = "\n".join(lines) or "Hali xaridorlar yo'q."
    await cb.message.edit_text(f"<b>👥 Xaridorlar</b>\n\n{body}", parse_mode="HTML",
                               reply_markup=_kb(_back_home("tgs:admin")))
    await cb.answer()


@router.callback_query(F.data == "tgs:aall")
async def cb_aall(cb: CallbackQuery):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    body = "\n".join(f"#{r['id']} {r['months']} oy · ⭐{r['price_stars']} · "
                     f"{tgsvc.STATUS_LABEL.get(r['status'], r['status'])} · {r['buyer_id']}→{r['recipient_id']}"
                     for r in tgsvc.recent_orders()) or "Buyurtma yo'q."
    await cb.message.edit_text(f"<b>📦 So'nggi buyurtmalar</b>\n\n<code>{escape(body)}</code>", parse_mode="HTML",
                               reply_markup=_kb(_back_home("tgs:admin")))
    await cb.answer()


@router.callback_query(F.data == "tgs:afind")
async def cb_afind(cb: CallbackQuery, state: FSMContext):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    await state.set_state(TgsFSM.find)
    await cb.message.edit_text("Buyurtma raqamini yuboring (masalan 15).", reply_markup=_kb(_back_home("tgs:admin")))
    await cb.answer()


@router.message(TgsFSM.find, F.text)
async def on_find(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    raw = message.text.strip().lstrip("#")
    row = tgsvc.get_order(int(raw)) if raw.isdigit() else None
    await state.clear()
    if row is None:
        await message.answer("Buyurtma topilmadi.")
        return
    await message.answer(
        f"<b>#{row['id']}</b> · {row['months']} oy\n"
        f"Xaridor: <code>{row['buyer_id']}</code> · Qabul qiluvchi: <code>{row['recipient_id']}</code>\n"
        f"Sotuv: ⭐ {row['price_stars']} · Telegram asl narxi: ⭐ {row['cost_stars']}\n"
        f"Holat: {tgsvc.STATUS_LABEL.get(row['status'], row['status'])}\n"
        f"Izoh: {escape(row['note'] or '—')}\nYaratilgan: {_fmt_date(row['created_at'])}",
        parse_mode="HTML")


@router.callback_query(F.data == "tgs:aprices")
async def cb_aprices(cb: CallbackQuery):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    lines = [f"• {m} oy — sotuv <b>⭐ {tgsvc.price_of(m)}</b> · Telegram asl narxi ⭐ {tgsvc.OFFICIAL_STARS[m]}"
             for m in tgsvc.AUTO_MONTHS]
    rows = [[(f"✏️ {m} oy: ⭐ {tgsvc.price_of(m)}", f"tgs:aset:{m}", "primary")] for m in tgsvc.AUTO_MONTHS]
    await cb.message.edit_text(
        "<b>💰 Narxlar (faqat admin ko'radi)</b>\n\n" + "\n".join(lines) +
        "\n\nSotuv narxi Telegram asl narxidan past bo'lmaydi. 1 oylik narx admin orqali.",
        parse_mode="HTML", reply_markup=_kb([*rows, *_back_home("tgs:admin")]))
    await cb.answer()


@router.callback_query(F.data.startswith("tgs:aset:"))
async def cb_aset(cb: CallbackQuery, state: FSMContext):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    months = int(cb.data.split(":")[2])
    await state.set_state(TgsFSM.set_price)
    await state.update_data(months=months)
    await cb.message.edit_text(
        f"{months} oy uchun yangi sotuv narxini Stars da yuboring (kamida {tgsvc.OFFICIAL_STARS[months]}).",
        reply_markup=_kb(_back_home("tgs:aprices")))
    await cb.answer()


@router.message(TgsFSM.set_price, F.text)
async def on_set_price(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    data = await state.get_data()
    months = int(data.get("months", 0))
    raw = message.text.strip()
    await state.clear()
    if not raw.isdigit():
        await message.answer("Faqat raqam yuboring.")
        return
    ok, msg = tgsvc.set_price(months, int(raw))
    await message.answer(("✅ " if ok else "⚠️ ") + msg)


@router.callback_query(F.data == "tgs:atog")
async def cb_atog(cb: CallbackQuery):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    tgsvc.set_enabled(not tgsvc.enabled())
    await cb.message.edit_text(
        f"Telegram xizmatlari: {'🟢 yoqildi' if tgsvc.enabled() else '🔴 o‘chirildi'}.",
        reply_markup=_admin_kb())
    await cb.answer()


@router.callback_query(F.data == "tgs:asp")
async def cb_asp(cb: CallbackQuery):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    lines = [f"• {a} ⭐ — sotuv ⭐ {tgsvc.stars_price(a)}" for a in tgsvc.STARS_PACKAGES]
    rows = [[(f"✏️ {a} ⭐ narxi", f"tgs:asset:{a}", "primary")] for a in tgsvc.STARS_PACKAGES]
    await cb.message.edit_text("<b>⭐ Stars paketlari narxi (qo'lda)</b>\n\n" + "\n".join(lines),
                               parse_mode="HTML", reply_markup=_kb([*rows, *_back_home("tgs:admin")]))
    await cb.answer()


@router.callback_query(F.data.startswith("tgs:asset:"))
async def cb_asset(cb: CallbackQuery, state: FSMContext):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    amount = int(cb.data.split(":")[2])
    await state.set_state(TgsFSM.set_stars_price)
    await state.update_data(amount=amount)
    await cb.message.edit_text(f"{amount} ⭐ paketi uchun sotuv narxini (Stars) yuboring.",
                               reply_markup=_kb(_back_home("tgs:asp")))
    await cb.answer()


@router.message(TgsFSM.set_stars_price, F.text)
async def on_set_stars_price(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        await state.clear()
        return
    data = await state.get_data()
    amount = int(data.get("amount", 0))
    raw = message.text.strip()
    await state.clear()
    if not raw.isdigit():
        await message.answer("Faqat raqam yuboring.")
        return
    ok, msg = tgsvc.set_stars_price(amount, int(raw))
    await message.answer(("✅ " if ok else "⚠️ ") + msg)


@router.callback_query(F.data == "tgs:afrag")
async def cb_afrag(cb: CallbackQuery):
    if _deny(cb):
        await cb.answer("Faqat admin.", show_alert=True)
        return
    if not fragment_api.configured():
        text = "FRAGMENT_API_KEY o'rnatilmagan. Render Environment'ga kiriting."
    else:
        try:
            w = await fragment_api.wallet_balance()
            text = (f"Hamyon manzili: <code>{escape(str(w.get('address', '—')))}</code>\n"
                    f"TON: {w.get('balance_ton', '—')} · USDT: {w.get('balance_usdt', '—')}")
        except fragment_api.FragmentError as e:
            text = f"Hamyon holatini olib bo'lmadi: {escape(e.message or e.code)}"
    await cb.message.edit_text(f"<b>🔑 Fragment hamyoni</b>\n\n{text}", parse_mode="HTML",
                               reply_markup=_kb(_back_home("tgs:admin")))
    await cb.answer()
