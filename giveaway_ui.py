"""Giveaway: yaratish ustasi, qatnashish, boshqaruv, avtomatik yakunlash. Mantiq: giveaway.py."""
import asyncio
import logging
from datetime import datetime, timezone
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, LinkPreviewOptions, Message

import activity
import botcfg
import botinfo
import db
import giveaway as gw
import i18n
import notifier
import perms
import referral
from common import ADMIN_IDS, NOT_SPECIAL, home_row, ibtn, is_admin, rich

router = Router()
MAX_CHANNELS = 5
WINNER_CHOICES = (1, 2, 3, 5, 10)
REFERRAL_CHOICES = (0, 1, 3, 5, 10)
_publishing: set[int] = set()


class GWC(StatesGroup):
    title = State()
    desc = State()
    prize = State()
    media = State()
    channels = State()
    chat = State()
    channel = State()
    ends = State()
    winners = State()
    post = State()
    button = State()
    preview = State()


class GWE(StatesGroup):
    value = State()


STEPS = ["post", "channels", "ends", "preview"]
OPTIONAL = set()
PROMPTS = {
    "post": "📝 <b>Konkurs postini yuboring</b>\n\nTayyor matnni yozing. Rasm yoki video bilan ham yuborishingiz mumkin.",
    "channels": "🔗 <b>Majburiy obuna kanallari</b>\n\nKanal @username yoki t.me havolasini yuboring. Bir nechta kanal qo'shishingiz mumkin. Bot har biriga administrator bo'lishi kerak.",
    "ends": "⏰ <b>Konkurs qachon tugasin?</b>\nTugmani bosing yoki vaqtni yozing: <code>31.12.2026 20:00</code> (Toshkent vaqti).",
}


def E(cb: CallbackQuery):
    async def edit(text: str, kb=None):
        try:
            await cb.message.edit_text(text, reply_markup=kb, link_preview_options=LinkPreviewOptions(is_disabled=True))
        except Exception:
            pass
    return edit


def kb_of(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def nav(step: str, extra=None) -> InlineKeyboardMarkup:
    rows = list(extra or [])
    row = []
    if step in STEPS and STEPS.index(step) > 0:
        row.append(ibtn("⬅️ Orqaga", callback_data="nx:gwc:back"))
    if step in OPTIONAL:
        row.append(ibtn("⏭ O'tkazib yuborish", callback_data="nx:gwc:skip"))
    row.append(ibtn("❌ Bekor qilish", "danger", callback_data="nx:gwc:cancel"))
    rows.append(row)
    return kb_of(rows)


# ---------- menyu ----------

def menu_view(uid: int):
    text = (botcfg.tt("giveaway_intro", i18n.lang_of(uid))
            + f"\n\n📊 Haftalik bepul limit: <b>{gw.limit_text(uid)}</b>")
    rows = [
        [ibtn("➕ Yangi konkurs", "success", callback_data="nx:gw:new")],
        [ibtn("🟢 Faollar", callback_data="nx:gwm:mya:0"),
         ibtn("🗄 Arxiv", callback_data="nx:gwm:arc:0")],
        [ibtn("🎟 Men qatnashganlar", callback_data="nx:gwm:joined:0")],
        home_row(),
    ]
    return text, kb_of(rows)


@router.message(botcfg.Btn("giveaway"))
async def open_menu(message: Message, state: FSMContext):
    await state.clear()
    text, kb = menu_view(message.from_user.id)
    await message.answer(text, reply_markup=kb)


# ---------- yaratish ustasi ----------

async def ask(target: Message, state: FSMContext, step: str) -> None:
    await state.set_state(getattr(GWC, step))
    d = await state.get_data()
    extra = None
    if step == "channels":
        n = len(d.get("channels", []))
        text = PROMPTS[step] + (f"\n\n✅ Qo'shilgan: {', '.join(escape(c['title']) for c in d['channels'])}" if n else "")
        extra = [[ibtn("✅ Davom etish", "success", callback_data="nx:gwc:channels_done")]] if n else None
    elif step == "ends":
        text = PROMPTS[step]
        extra = [[ibtn("+1 soat", callback_data="nx:gwc:end:1h"), ibtn("+1 kun", callback_data="nx:gwc:end:1d")],
                 [ibtn("+3 kun", callback_data="nx:gwc:end:3d"), ibtn("+7 kun", callback_data="nx:gwc:end:7d")]]
    elif step == "preview":
        await show_preview(target, state)
        return
    else:
        text = PROMPTS[step]
    await target.answer(text, reply_markup=nav(step, extra))


async def next_step(target: Message, state: FSMContext, step: str) -> None:
    await ask(target, state, STEPS[STEPS.index(step) + 1])


@router.callback_query(F.data == "nx:gw:new")
async def gw_new(cb: CallbackQuery, state: FSMContext):
    uid = cb.from_user.id
    if not is_admin(uid) and gw.weekly_used(uid) >= gw.weekly_limit(uid):
        await cb.answer(gw.limit_block_text(), show_alert=True)
        return
    await state.clear()
    await state.update_data(channels=[], button_text="🎁 Qatnashish", accepted=False, winners_count=1,
                            prize="", title="Konkurs")
    await cb.answer()
    await ask(cb.message, state, "post")


@router.callback_query(F.data == "nx:gwc:cancel")
async def gwc_cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.answer("Bekor qilindi")
    await E(cb)("❌ Konkurs yaratish bekor qilindi.", kb_of([[ibtn("🎁 Konkurslar", callback_data="nx:gw:menu")], home_row()]))


@router.callback_query(F.data == "nx:gwc:back")
async def gwc_back(cb: CallbackQuery, state: FSMContext):
    cur = (await state.get_state() or "").split(":")[-1]
    await cb.answer()
    if cur in STEPS and STEPS.index(cur) > 0:
        await ask(cb.message, state, STEPS[STEPS.index(cur) - 1])


@router.callback_query(F.data == "nx:gwc:skip")
async def gwc_skip(cb: CallbackQuery, state: FSMContext):
    cur = (await state.get_state() or "").split(":")[-1]
    await cb.answer()
    if cur not in OPTIONAL:
        return
    if cur == "channel":
        await state.update_data(channels=[], publish_chat_id=None, publish_chat_title="")
    elif cur == "chat":
        await state.update_data(publish_chat_id=None, publish_chat_title="")
    elif cur == "post":
        await state.update_data(post_text="")
    elif cur == "media":
        await state.update_data(media_type="", media_file_id="")
    await next_step(cb.message, state, cur)


def _state_is(name: str):
    return StateFilter_(getattr(GWC, name))


def StateFilter_(st):
    from aiogram.filters import StateFilter
    return StateFilter(st)


@router.message(_state_is("title"), NOT_SPECIAL)
async def in_title(message: Message, state: FSMContext):
    t = message.text.strip()
    if not 1 <= len(t) <= 100:
        await message.answer("Nom 1-100 belgi bo'lsin.")
        return
    await state.update_data(title=t)
    await next_step(message, state, "title")


@router.message(_state_is("desc"), NOT_SPECIAL)
async def in_desc(message: Message, state: FSMContext):
    if len(message.text) > 600:
        await message.answer("Tavsif 600 belgidan oshmasin.")
        return
    await state.update_data(description=message.text.strip())
    await next_step(message, state, "desc")


@router.message(_state_is("prize"), NOT_SPECIAL)
async def in_prize(message: Message, state: FSMContext):
    t = message.text.strip()
    if not 1 <= len(t) <= 200:
        await message.answer("Sovrin matni 1-200 belgi bo'lsin.")
        return
    await state.update_data(prize=t)
    await next_step(message, state, "prize")


@router.message(_state_is("media"), F.photo | F.video | F.animation)
async def in_media(message: Message, state: FSMContext):
    if message.photo:
        mt, fid = "photo", message.photo[-1].file_id
    elif message.video:
        mt, fid = "video", message.video.file_id
    else:
        mt, fid = "animation", message.animation.file_id
    await state.update_data(media_type=mt, media_file_id=fid)
    await next_step(message, state, "media")


async def resolve_chat(message: Message, bot: Bot, need_post: bool):
    """Kanalni aniqlaydi va tekshiradi. (dict | None, xato matni). Boshqalarning kanaliga ruxsatsiz post yuborilmaydi."""
    import sub
    ref, err = sub._resolve_ref(message)
    if err:
        return None, err
    try:
        chat = await bot.get_chat(ref)
    except Exception:
        return None, "Kanal topilmadi yoki bot unga kira olmaydi. Botni administrator qiling va qayta yuboring."
    if chat.type == "private":
        return None, "Bu shaxsiy chat. Kanal yoki guruh yuboring."
    try:
        me = await bot.get_me()
        bm = await bot.get_chat_member(chat.id, me.id)
    except Exception:
        return None, "Botning kanaldagi huquqini tekshirib bo'lmadi. Botni administrator qiling."
    if bm.status != "administrator":
        return None, (f"Bot «{escape(chat.title or '')}» da administrator emas. Botni kanalga <b>administrator</b> qiling "
                      "(post yuborish huquqi bilan) va qayta yuboring.")
    if need_post and chat.type == "channel" and not getattr(bm, "can_post_messages", False):
        return None, "Botda kanalga post yuborish huquqi yo'q. Administrator huquqlarida «Xabar yuborish» ni yoqing."
    uid = message.from_user.id
    if not is_admin(uid):
        try:
            um = await bot.get_chat_member(chat.id, uid)
        except Exception:
            um = None
        if not um or um.status not in ("creator", "administrator"):
            return None, "Siz bu kanal/guruhning administratori emassiz. Faqat o'z kanalingizdan foydalanishingiz mumkin."
    if chat.username:
        url = f"https://t.me/{chat.username}"
    else:
        try:
            url = (await bot.create_chat_invite_link(chat.id, name="Giveaway")).invite_link
        except Exception:
            return None, "Yopiq kanal uchun taklif havolasini yarata olmadim: botga «Havola orqali taklif qilish» huquqini bering."
    return {"chat_id": chat.id, "title": chat.title or str(chat.id), "url": url}, None


@router.message(_state_is("channel"))
async def in_channel(message: Message, state: FSMContext, bot: Bot):
    """Bitta kanal: post shu yerga chiqadi va qatnashish uchun shu kanalga obuna bo'lish shart."""
    if message.text and message.text.startswith("/"):
        return
    ch, err = await resolve_chat(message, bot, need_post=True)
    if err:
        await message.answer(err)
        return
    await state.update_data(channels=[ch], publish_chat_id=ch["chat_id"], publish_chat_title=ch["title"])
    await message.answer(f"✅ Kanal: <b>{escape(ch['title'])}</b>")
    await next_step(message, state, "channel")


@router.callback_query(F.data.startswith("nx:gwc:win:"))
async def gwc_quick_winners(cb: CallbackQuery, state: FSMContext):
    n = cb.data.split(":")[3]
    if not n.isdigit() or (await state.get_state() or "").split(":")[-1] != "winners":
        await cb.answer()
        return
    await state.update_data(winners_count=int(n))
    await cb.answer()
    await next_step(cb.message, state, "winners")


@router.message(_state_is("channels"))
async def in_channels(message: Message, state: FSMContext, bot: Bot):
    d = await state.get_data()
    chans = d.get("channels", [])
    if len(chans) >= MAX_CHANNELS:
        await message.answer(f"Eng ko'pi {MAX_CHANNELS} ta kanal.")
        return
    ch, err = await resolve_chat(message, bot, need_post=True)
    if err:
        await message.answer(err)
        return
    if any(c["chat_id"] == ch["chat_id"] for c in chans):
        await message.answer("Bu kanal allaqachon qo'shilgan.")
        return
    chans.append(ch)
    updates = {"channels": chans}
    if len(chans) == 1:
        updates.update(publish_chat_id=ch["chat_id"], publish_chat_title=ch["title"])
    await state.update_data(**updates)
    await ask(message, state, "channels")




@router.callback_query(F.data == "nx:gwc:channels_done", _state_is("channels"))
async def gwc_channels_done(cb: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    if not d.get("channels"):
        await cb.answer("Kamida bitta obuna kanalini kiriting.", show_alert=True)
        return
    await cb.answer()
    await next_step(cb.message, state, "channels")


@router.message(_state_is("chat"))
async def in_chat(message: Message, state: FSMContext, bot: Bot):
    ch, err = await resolve_chat(message, bot, need_post=True)
    if err:
        await message.answer(err)
        return
    await state.update_data(publish_chat_id=ch["chat_id"], publish_chat_title=ch["title"])
    await message.answer(f"✅ E'lon kanali: <b>{escape(ch['title'])}</b>")
    await next_step(message, state, "chat")


def parse_local_dt(text: str) -> str | None:
    t = text.strip()
    for fmt in ("%d.%m.%Y %H:%M", "%d.%m.%y %H:%M"):
        try:
            return datetime.strptime(t, fmt).replace(tzinfo=gw.TZ).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    try:
        dt = datetime.strptime(t, "%d.%m %H:%M").replace(year=datetime.now(gw.TZ).year, tzinfo=gw.TZ)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


@router.callback_query(F.data.startswith("nx:gwc:end:"))
async def gwc_quick_end(cb: CallbackQuery, state: FSMContext):
    from datetime import timedelta
    code = cb.data.split(":")[3]
    delta = {"1h": timedelta(hours=1), "1d": timedelta(days=1), "3d": timedelta(days=3), "7d": timedelta(days=7)}.get(code)
    if not delta or (await state.get_state() or "").split(":")[-1] != "ends":
        await cb.answer()
        return
    await state.update_data(ends_at=(datetime.now(timezone.utc) + delta).strftime("%Y-%m-%d %H:%M:%S"))
    await cb.answer()
    await next_step(cb.message, state, "ends")


@router.message(_state_is("ends"), NOT_SPECIAL)
async def in_ends(message: Message, state: FSMContext):
    val = parse_local_dt(message.text)
    if not val:
        await message.answer("Format: <code>31.12.2026 20:00</code>")
        return
    now = datetime.now(timezone.utc)
    if gw.parse_utc(val) <= now:
        await message.answer("Vaqt kelajakda bo'lsin.")
        return
    await state.update_data(ends_at=val)
    await next_step(message, state, "ends")


@router.message(_state_is("winners"), NOT_SPECIAL)
async def in_winners(message: Message, state: FSMContext):
    if not message.text.strip().isdigit() or not 1 <= int(message.text) <= 100:
        await message.answer("1 dan 100 gacha son yozing.")
        return
    await state.update_data(winners_count=int(message.text))
    await next_step(message, state, "winners")


@router.message(_state_is("post"), NOT_SPECIAL)
async def in_post(message: Message, state: FSMContext):
    txt = rich(message).strip()
    if len(txt) > 700:
        await message.answer("Post matni 700 belgidan oshmasin (sovrin va shartlar qo'shiladi).")
        return
    await state.update_data(post_text=txt)
    await next_step(message, state, "post")


@router.message(_state_is("button"), NOT_SPECIAL)
async def in_button(message: Message, state: FSMContext):
    t = message.text.strip()
    if not 1 <= len(t) <= 40:
        await message.answer("Tugma matni 1-40 belgi bo'lsin.")
        return
    await state.update_data(button_text=t)
    await next_step(message, state, "button")


def draft_gw(d: dict, uid: int) -> dict:
    post = d.get("post_text", "").strip()
    title = next((line.strip(" #🎁\t") for line in post.splitlines() if line.strip()), "Konkurs")[:100]
    return {"owner_id": uid, "title": title, "description": d.get("description", ""), "prize": d.get("prize", ""),
            "post_text": post, "winners_count": d.get("winners_count", 1), "ends_at": d.get("ends_at"),
            "min_referrals": d.get("min_referrals", 0),
            "button_text": "🎁 Qatnashish", "channels": d.get("channels", []),
            "publish_chat_id": d.get("publish_chat_id"), "publish_chat_title": d.get("publish_chat_title", ""),
            "media_type": d.get("media_type", ""), "media_file_id": d.get("media_file_id", "")}


async def show_preview(target: Message, state: FSMContext) -> None:
    await state.set_state(GWC.preview)
    d = await state.get_data()
    uid = target.chat.id
    text = gw.render_post(draft_gw(d, uid), d.get("channels", []))
    limit = 1000 if d.get("media_type") else 3800
    if len(text) > limit:
        await target.answer(f"⚠️ Post matni juda uzun ({len(text)}/{limit}). Orqaga qaytib, nom yoki sovrinni qisqartiring.",
                            reply_markup=nav("preview"))
        return
    head = "👀 <b>Post ko'rinishi (preview)</b>\n" + (f"E'lon kanali: {escape(d['publish_chat_title'])}" if d.get("publish_chat_id")
                                                    else "E'lon kanali: yo'q (post sizga yuboriladi)")
    await target.answer(head)
    kb_btn = kb_of([[ibtn(d.get("button_text", "🎁 Qatnashish"), "success", callback_data="nx:gwc:noop")]])
    try:
        if d.get("media_type") == "photo":
            await target.answer_photo(d["media_file_id"], caption=text, reply_markup=kb_btn)
        elif d.get("media_type") == "video":
            await target.answer_video(d["media_file_id"], caption=text, reply_markup=kb_btn)
        elif d.get("media_type") == "animation":
            await target.answer_animation(d["media_file_id"], caption=text, reply_markup=kb_btn)
        else:
            await target.answer(text, reply_markup=kb_btn, link_preview_options=LinkPreviewOptions(is_disabled=True))
    except Exception as e:
        await target.answer(f"⚠️ Postni ko'rsatib bo'lmadi: {escape(str(e))}\nMatndagi formatlashni tekshiring.", reply_markup=nav("preview"))
        return
    await state.update_data(accepted=True)
    rows = [[ibtn(f"👥 G'oliblar: {d.get('winners_count', 1)}", callback_data="nx:gwc:wn"),
             ibtn(f"🔗 Referal sharti: {d.get('min_referrals', 0)}", callback_data="nx:gwc:ref")],
            [ibtn("🚀 E'lon qilish", "success", callback_data="nx:gwc:go")]]
    await target.answer("Hammasi to'g'rimi? «E'lon qilish» ni bosib, tashkilotchi qoidalariga rozilik bildirasiz: "
                        "sovrinni faqat siz berasiz, bot sovrinni bermaydi va kafolatlamaydi.", reply_markup=nav("preview", rows))


@router.callback_query(F.data.in_({"nx:gwc:wn", "nx:gwc:ref"}), _state_is("preview"))
async def gwc_options(cb: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    key, choices = (("winners_count", WINNER_CHOICES) if cb.data.endswith("wn")
                    else ("min_referrals", REFERRAL_CHOICES))
    cur = d.get(key, choices[0])
    new = choices[(choices.index(cur) + 1) % len(choices)] if cur in choices else choices[0]
    await state.update_data(**{key: new})
    d = await state.get_data()
    rows = [[ibtn(f"👥 G'oliblar: {d.get('winners_count', 1)}", callback_data="nx:gwc:wn"),
             ibtn(f"🔗 Referal sharti: {d.get('min_referrals', 0)}", callback_data="nx:gwc:ref")],
            [ibtn("🚀 E'lon qilish", "success", callback_data="nx:gwc:go")]]
    try:
        await cb.message.edit_reply_markup(reply_markup=nav("preview", rows))
    except Exception:
        pass
    await cb.answer("Referal sharti: konkurs boshlangandan keyingi haqiqiy takliflar" if key == "min_referrals" else None)


@router.callback_query(F.data == "nx:gwc:noop")
async def gwc_noop(cb: CallbackQuery):
    await cb.answer("Bu faqat ko'rinish (preview).")


@router.callback_query(F.data == "nx:gwc:acc", _state_is("preview"))
async def gwc_accept(cb: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    await state.update_data(accepted=not d.get("accepted"))
    d = await state.get_data()
    ok = d["accepted"]
    rows = [[ibtn(("✅ " if ok else "☐ ") + "Qoidalarni qabul qilaman", "primary", callback_data="nx:gwc:acc")]]
    if ok:
        rows.append([ibtn("🚀 E'lon qilish", "success", callback_data="nx:gwc:go")])
    await cb.answer()
    await E(cb)(botcfg.tt("giveaway_rules") + "\n\nE'lon qilish uchun qoidalarni qabul qiling.", nav("preview", rows))


@router.callback_query(F.data == "nx:gwc:go", _state_is("preview"))
async def gwc_publish(cb: CallbackQuery, state: FSMContext, bot: Bot):
    uid = cb.from_user.id
    d = await state.get_data()
    if not d.get("accepted"):
        await cb.answer("Avval qoidalarni qabul qiling.", show_alert=True)
        return
    if uid in _publishing:          # tugma ikki marta bosilsa ikkinchi konkurs yaratilmaydi
        await cb.answer("E'lon qilinmoqda...")
        return
    _publishing.add(uid)
    try:
        ok, msg, gid = gw.create(uid, draft_gw(d, uid), admin_bypass=is_admin(uid))
        if not ok:
            await cb.answer(msg[:190], show_alert=True)
            return
        await state.clear()
    finally:
        _publishing.discard(uid)
    await cb.answer()
    err = await publish(bot, gid)
    if err:
        await E(cb)(f"⚠️ Konkurs e'lon qilinmadi: {escape(err)}\nHaftalik limitga hisoblanmaydi. Qayta urinib ko'ring.")
        return
    await E(cb)(f"✅ Konkurs e'lon qilindi! (haftalik limit: {gw.limit_text(uid)})")
    await bot.send_message(uid, "Konkursni boshqarish uchun:", reply_markup=kb_of(
        [[ibtn("⚙️ Boshqarish", "primary", callback_data=f"nx:gwm:v:{gid}")]]))


async def publish(bot: Bot, gid: int) -> str | None:
    """Postni botning o'zidan yuboradi. Xato bo'lsa matnini qaytaradi."""
    g = gw.get(gid)
    chans = gw.channels(gid)
    text = gw.render_post(g, chans, joined=gw.participants_count(gid))
    url = gw.deep_link(botinfo.username, gid)     # URL-tugma: forward qilinganda ham ishlaydi (callback emas)
    kb = kb_of([[ibtn(g["button_text"], "success", url=url)]])
    target = g["publish_chat_id"] or g["owner_id"]
    try:
        if g["media_type"] == "photo":
            m = await bot.send_photo(target, g["media_file_id"], caption=text, reply_markup=kb)
        elif g["media_type"] == "video":
            m = await bot.send_video(target, g["media_file_id"], caption=text, reply_markup=kb)
        elif g["media_type"] == "animation":
            m = await bot.send_animation(target, g["media_file_id"], caption=text, reply_markup=kb)
        else:
            m = await bot.send_message(target, text, reply_markup=kb, link_preview_options=LinkPreviewOptions(is_disabled=True))
    except Exception as e:
        logging.exception("konkurs postini yuborib bo'lmadi")
        gw.mark_failed(gid, str(e))
        return str(e)[:200]
    gw.mark_published(gid, m.chat.id, m.message_id)
    return None


# ---------- qatnashish ----------

async def missing_for(bot: Bot, gid: int, uid: int):
    """(obuna bo'lmagan kanallar, tekshirib bo'lmaganlar)"""
    import sub
    miss, unk = [], []
    for ch in gw.channels(gid):
        res = await sub.is_member(bot, ch["chat_id"], uid)
        if res is False:
            miss.append(ch)
        elif res is None:
            unk.append(ch)
    return miss, unk


async def open_giveaway(message: Message, bot: Bot, gid: int, uid: int) -> None:
    g = gw.get(gid)
    if not g or g["status"] in ("pending", "failed"):
        await message.answer("Bunday konkurs topilmadi.")
        return
    info = (f"<b>🎁 {escape(g['title'])}</b>\n🏆 Sovrin: {escape(g['prize'])}\n"
            f"⏰ Tugaydi: {gw.fmt_local(g['ends_at'])}\n🎟 Qatnashmoqda: {gw.participants_count(gid)}\n"
            f"Holat: {gw.STATUS_UZ.get(g['status'], g['status'])}")
    report = [ibtn("🚩 Shikoyat qilish", callback_data=f"nx:gwj:rep:{gid}")]
    if g["status"] == "finished":
        ws = gw.winners_of(gid)
        rows = [report]
        if any(w["user_id"] == uid for w in ws) and uid not in gw.winner_replies(gid):
            rows.insert(0, confirm_row(gid))
        await message.answer(gw.result_text(g, ws), reply_markup=kb_of(rows))
        return
    if not gw.is_open(g):
        await message.answer(info + "\n\nBu konkursga hozir qatnashib bo'lmaydi.", reply_markup=kb_of([report]))
        return
    if g["owner_id"] == uid:
        await message.answer(info + "\n\nTashkilotchi o'z konkursida qatnasha olmaydi.",
                             reply_markup=kb_of([[ibtn("⚙️ Boshqarish", callback_data=f"nx:gwm:v:{gid}")]]))
        return
    if gw.has_joined(gid, uid):
        await message.answer(info + "\n\n✅ Siz allaqachon qatnashyapsiz. Omad!", reply_markup=kb_of([report]))
        return
    await try_join(message, bot, gid, uid, info, report)


def confirm_row(gid: int) -> list:
    return [ibtn("✅ Sovrinni tasdiqlayman", "success", callback_data=f"nx:gwj:ok:{gid}"),
            ibtn("❌ Rad etaman", "danger", callback_data=f"nx:gwj:no:{gid}")]


def notify_winner(g, uid: int) -> None:
    """Navbatga qo'yadi (yuborilmasa qayta uriniladi). Tasdiqlash tugmalari havola orqali ochiladi."""
    notifier.enqueue(uid, f"🏆 Tabriklaymiz! Siz «{escape(g['title'])}» konkursida g'olib bo'ldingiz!\n"
                     f"Sovrin: <b>{escape(g['prize'])}</b>\nTashkilotchi: {escape(gw.who(g['owner_id']))}\n\n"
                     f"✅ Tasdiqlash: {gw.deep_link(botinfo.username or 'bot', g['id'])}", "giveaway_win")


async def try_join(message: Message, bot: Bot, gid: int, uid: int, info: str = "", report=None) -> None:
    miss, unk = await missing_for(bot, gid, uid)
    rows = []
    if miss:
        rows = [[ibtn(f"📢 {c['title']}", "primary", url=c["url"])] for c in miss]
        rows.append([ibtn("✅ Tekshirish", "success", callback_data=f"nx:gwj:chk:{gid}")])
        await message.answer((info + "\n\n" if info else "") + "Qatnashish uchun quyidagi kanallarga obuna bo'ling, so'ng «✅ Tekshirish» ni bosing:",
                             reply_markup=kb_of(rows))
        return
    if unk:  # tekshirib bo'lmaydi: qatnashuvchini "tasdiqlangan" deb hisoblamaymiz
        g = gw.get(gid)
        notifier.enqueue(g["owner_id"], f"⚠️ «{escape(g['title'])}» konkursida obunani tekshirib bo'lmadi: botni "
                         "kanallarda administrator qiling.", "giveaway_check_fail")
        await message.answer("⚠️ Hozir obunani tekshirib bo'lmadi. Birozdan keyin urinib ko'ring (tashkilotchiga xabar berildi).")
        return
    need = gw.min_referrals(gid)
    if need and not gw.has_joined(gid, uid) and gw.referrals_since(gid, uid) < need:
        await message.answer(f"Qatnashish uchun konkurs boshlangandan beri <b>{need}</b> ta haqiqiy referal kerak "
                             f"(sizda: {gw.referrals_since(gid, uid)}).\nHavolangiz: "
                             f"<code>{escape(referral.link(botinfo.username or 'bot', uid))}</code>",
                             reply_markup=kb_of([[ibtn("✅ Tekshirish", "success", callback_data=f"nx:gwj:chk:{gid}")]]))
        return
    res = gw.join(gid, uid, db.get_username(uid))
    if res == "joined":
        schedule_refresh(bot, gid)
    texts = {"joined": "✅ Siz konkursga muvaffaqiyatli qo'shildingiz! Omad tilaymiz 🍀",
             "already": "Siz allaqachon qatnashyapsiz.", "closed": "Konkurs yopilgan.",
             "own": "Tashkilotchi o'z konkursida qatnasha olmaydi.", "banned": "Siz qatnasha olmaysiz.",
             "referrals": "Referal sharti hali bajarilmagan."}
    await message.answer(texts[res])


@router.callback_query(F.data.startswith("nx:gwj:"))
async def join_cb(cb: CallbackQuery, bot: Bot):
    parts = cb.data.split(":")
    gid = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
    uid = cb.from_user.id
    if parts[2] == "chk":
        await cb.answer()
        g = gw.get(gid)
        if not gw.is_open(g):
            await cb.message.answer("Konkurs yopilgan.")
            return
        await try_join(cb.message, bot, gid, uid)
    elif parts[2] in ("ok", "no"):
        ok, msg = gw.reply_winner(gid, uid, parts[2] == "ok")
        await cb.answer(msg, show_alert=True)
        if ok:
            g = gw.get(gid)
            notifier.enqueue(g["owner_id"], f"{'✅' if parts[2] == 'ok' else '❌'} «{escape(g['title'])}»: g'olib "
                             f"{escape(gw.who(uid))} sovrinni {'tasdiqladi' if parts[2] == 'ok' else 'rad etdi'}.",
                             "giveaway_winner_reply")
    elif parts[2] == "rep":
        res, n = gw.complain(gid, uid, "foydalanuvchi shikoyati")
        if res == "missing":
            await cb.answer("Konkurs topilmadi.", show_alert=True)
            return
        await cb.answer("Shikoyatingiz adminga yuborildi." if res == "ok" else "Siz allaqachon shikoyat qilgansiz.", show_alert=True)
        if res == "ok" and n == gw.COMPLAINT_ALERT:
            g = gw.get(gid)
            for aid in ADMIN_IDS:
                try:
                    await bot.send_message(aid, f"🚩 «{escape(g['title'])}» (#{gid}) konkursiga {n} ta shikoyat tushdi.",
                                           reply_markup=kb_of([[ibtn("Ko'rish", callback_data=f"nx:agw:v:{gid}")]]))
                except Exception:
                    pass


# ---------- boshqaruv (faqat egasi yoki ruxsatli admin) ----------

def _g_or_none(uid: int, gid: int):
    g = gw.get(gid)
    return g if gw.can_manage(uid, g) else None


def manage_view(g):
    gid = g["id"]
    ws = gw.winners_of(gid) if g["status"] == "finished" else []
    text = (f"<b>🎁 {escape(g['title'])}</b> (#{gid})\nHolat: {gw.STATUS_UZ.get(g['status'], g['status'])}\n"
            f"🏆 {escape(g['prize'])}\n👥 G'oliblar soni: {g['winners_count']}\n🎟 Ishtirokchilar: {gw.participants_count(gid)}\n"
            f"⏰ Tugash: {gw.fmt_local(g['ends_at'])}\n📍 E'lon: {escape(g['publish_chat_title'] or 'tashkilotchi chati')}")
    if g["stop_reason"]:
        text += f"\nSabab: {escape(g['stop_reason'])}"
    if ws:
        done = gw.delivered_ids(gid)
        text += "\n\n" + gw.result_text(g, ws) + f"\n\n📦 Topshirilgan: {sum(1 for w in ws if w['user_id'] in done)}/{len(ws)}"
        replies = gw.winner_replies(gid)
        text += (f"\n✅ Tasdiqlagan: {sum(replies.get(w['user_id']) == 'confirmed' for w in ws)}"
                 f" · ❌ Rad etgan: {sum(replies.get(w['user_id']) == 'declined' for w in ws)}")
    rows = []
    if g["status"] in ("active", "suspended"):
        rows += [[ibtn("✏️ Tahrirlash", "primary", callback_data=f"nx:gwm:ed:{gid}")],
                 [ibtn("🏁 Hozir yakunlash", "success", callback_data=f"nx:gwm:fin:{gid}"),
                  ibtn("❌ Bekor qilish", "danger", callback_data=f"nx:gwm:can:{gid}")]]
    rows.append([ibtn("👥 Ishtirokchilar", callback_data=f"nx:gwm:pl:{gid}:0"),
                 ibtn("🔗 Havola", callback_data=f"nx:gwm:lnk:{gid}"),
                 ibtn("🕓 Tarix", callback_data=f"nx:gwm:hist:{gid}")])
    if g["status"] == "finished":
        n_c = len(gw.complaints_of(gid))
        rows.append([ibtn("🔁 Qayta tanlash", callback_data=f"nx:gwm:rr:{gid}"),
                     ibtn("📦 Topshirildi", callback_data=f"nx:gwm:dl:{gid}")])
        if n_c:
            rows.append([ibtn(f"🚩 Shikoyatlar ({n_c})", callback_data=f"nx:gwm:cp:{gid}")])
    back = "nx:gwm:arc:0" if g["status"] in gw.ARCHIVE_STATUSES else "nx:gwm:mya:0"
    rows.append([ibtn("⬅️ Orqaga", callback_data=back)])
    return text, kb_of(rows)


def list_view(title: str, rows, more: bool, prefix: str, back: str | None = "nx:gw:menu"):
    kb = [[ibtn(f"{gw.STATUS_UZ.get(g['status'], '')[:2]} {g['title'][:30]}", "primary", callback_data=f"nx:gwm:v:{g['id']}"
                if prefix in ("my", "mya", "arc") else f"nx:gwm:o:{g['id']}")] for g in rows]
    if more:
        kb.append([ibtn("➡️ Keyingi", callback_data=f"nx:gwm:{prefix}:{rows[-1]['id']}")])
    if back:
        kb.append([ibtn("⬅️ Orqaga", callback_data=back)])
    return (f"<b>{title}</b>" + ("" if rows else "\n\nHozircha yo'q.")), kb_of(kb)


EDIT_FIELDS = {"title": "nom", "prize": "sovrin", "winners_count": "g'oliblar soni", "ends_at": "tugash vaqti"}


@router.callback_query(F.data == "nx:gw:menu")
async def back_menu(cb: CallbackQuery):
    text, kb = menu_view(cb.from_user.id)
    await E(cb)(text, kb)
    await cb.answer()


@router.callback_query(F.data.startswith("nx:gwm:"))
async def manage_cb(cb: CallbackQuery, state: FSMContext, bot: Bot):
    uid = cb.from_user.id
    p = cb.data.split(":")
    act = p[2]
    arg = int(p[3]) if len(p) > 3 and p[3].isdigit() else 0
    edit = E(cb)
    if act in ("my", "act", "joined", "mya", "arc"):
        if act == "mya":
            rows, more = gw.list_owner_status(uid, gw.ACTIVE_STATUSES, arg)
            await edit(*list_view("🟢 Faollarim", rows, more, "mya"))
        elif act == "arc":
            rows, more = gw.list_owner_status(uid, gw.ARCHIVE_STATUSES, arg)
            await edit(*list_view("🗄 Arxiv", rows, more, "arc"))
        elif act == "my":
            rows, more = gw.list_by_owner(uid, arg)
            await edit(*list_view("📋 Mening konkurslarim", rows, more, "my"))
        elif act == "act":
            rows, more = gw.list_active(arg)
            await edit(*list_view("🟢 Faollar", rows, more, "act"))
        else:
            rows, more = gw.list_joined(uid, arg)
            await edit(*list_view("🎟 Qatnashgan konkurslarim", rows, more, "joined"))
        await cb.answer()
        return
    if act == "o":   # boshqalarning konkursi: faqat umumiy ma'lumot
        await cb.answer()
        await open_giveaway(cb.message, bot, arg, uid)
        return
    g = _g_or_none(uid, arg)
    if not g:
        await cb.answer("Bu konkursni boshqarishga ruxsatingiz yo'q.", show_alert=True)
        return
    if act == "hist":
        lines = [f"{gw.fmt_local(x['created'])} · {escape(x['event'])}" for x in gw.history(arg)]
        await edit("<b>🕓 Konkurs tarixi</b>\n\n" + ("\n".join(lines) or "Yo'q."),
                   kb_of([[ibtn("⬅️ Orqaga", callback_data=f"nx:gwm:v:{arg}")]]))
    elif act == "v":
        await state.clear()
        await edit(*manage_view(g))
    elif act == "lnk":
        await cb.message.answer(gw.deep_link(botinfo.username, arg))
    elif act == "pl":
        before = int(p[4]) if len(p) > 4 and p[4].isdigit() else 0
        rows, more = gw.participants_page(arg, before)
        lines = [f"{('@' + r['username']) if r['username'] else escape(r['name'] or '—')} · <code>{r['user_id']}</code>" for r in rows]
        kb = ([[ibtn("➡️ Keyingi", callback_data=f"nx:gwm:pl:{arg}:{rows[-1]['id']}")]] if more else []) + \
             [[ibtn("⬅️ Orqaga", callback_data=f"nx:gwm:v:{arg}")]]
        await edit(f"<b>👥 Ishtirokchilar</b> ({gw.participants_count(arg)})\n\n" + ("\n".join(lines) or "Hali yo'q."), kb_of(kb))
    elif act == "ed":
        rows = [[ibtn(name.capitalize(), callback_data=f"nx:gwm:ef:{arg}:{f}")] for f, name in EDIT_FIELDS.items()]
        rows.append([ibtn("⬅️ Orqaga", callback_data=f"nx:gwm:v:{arg}")])
        await edit("Nimani o'zgartirasiz?", kb_of(rows))
    elif act == "ef" and len(p) > 4 and p[4] in EDIT_FIELDS:
        await state.set_state(GWE.value)
        await state.update_data(gid=arg, field=p[4])
        hint = " (format: 31.12.2026 20:00, Toshkent vaqti)" if p[4] == "ends_at" else ""
        await cb.message.answer(f"Yangi {EDIT_FIELDS[p[4]]}ni yuboring{hint}:")
    elif act == "fin":
        await edit("Konkurs hozir yakunlanib, g'oliblar tanlansinmi?", kb_of([[
            ibtn("✅ Ha", "success", callback_data=f"nx:gwm:fino:{arg}"), ibtn("Yo'q", callback_data=f"nx:gwm:v:{arg}")]]))
    elif act == "fino":
        await cb.answer("Yakunlanmoqda...")
        ok = await finish(bot, arg, uid)
        g = gw.get(arg)
        await edit(*manage_view(g))
        if not ok:
            await cb.message.answer("Konkurs allaqachon yakunlangan yoki faol emas.")
        return
    elif act == "rr":      # qayta tanlash: kimni almashtiramiz?
        ws = gw.winners_of(arg)
        rows = [[ibtn(f"{w['place']}. " + (f"@{w['username']}" if w["username"] else escape(w["name"] or str(w["user_id"]))),
                      callback_data=f"nx:gwm:rro:{arg}:{w['user_id']}")] for w in ws]
        rows.append([ibtn("⬅️ Orqaga", callback_data=f"nx:gwm:v:{arg}")])
        await edit("Javob bermagan yoki shartni buzgan g'olibni tanlang. Uning o'rniga qatnashuvchilardan yangi g'olib "
                   "tasodifiy tanlanadi:", kb_of(rows))
    elif act == "rro" and len(p) > 4 and p[4].isdigit():
        await edit("Bu g'olib almashtirilsinmi? Eski g'olib yozuvi arxivda qoladi.", kb_of([[
            ibtn("✅ Ha, almashtirish", "danger", callback_data=f"nx:gwm:rry:{arg}:{p[4]}"),
            ibtn("Yo'q", callback_data=f"nx:gwm:v:{arg}")]]))
    elif act == "rry" and len(p) > 4 and p[4].isdigit():
        new_uid = await pick_replacement(bot, arg)
        if not new_uid:
            await cb.answer("Almashtirish uchun mos qatnashuvchi qolmadi.", show_alert=True)
            return
        ok, msg = gw.replace_winner(arg, int(p[4]), new_uid, uid, "tashkilotchi qayta tanladi", by_owner=True)
        await cb.answer(msg, show_alert=True)
        if ok:
            g2 = gw.get(arg)
            notify_winner(g2, new_uid)
            try:
                await bot.send_message(g2["post_chat_id"], gw.result_text(g2, gw.winners_of(arg)),
                                       reply_to_message_id=g2["post_message_id"])
            except Exception:
                logging.info("qayta tanlash natijasini postga yozib bo'lmadi (#%s)", arg)
        await edit(*manage_view(gw.get(arg)))
        return
    elif act == "dl":      # topshirish tasdig'i
        ws, done = gw.winners_of(arg), gw.delivered_ids(arg)
        rows = [[ibtn(("✅ " if w["user_id"] in done else "☐ ") + (f"@{w['username']}" if w["username"] else escape(w["name"] or str(w["user_id"]))),
                      callback_data=f"nx:gwm:dlo:{arg}:{w['user_id']}")] for w in ws]
        rows.append([ibtn("⬅️ Orqaga", callback_data=f"nx:gwm:v:{arg}")])
        await edit("Sovrin topshirilgan g'olibni belgilang:", kb_of(rows))
    elif act == "dlo" and len(p) > 4 and p[4].isdigit():
        ok, msg = gw.mark_delivered(arg, int(p[4]), uid)
        await cb.answer(msg)
        ws, done = gw.winners_of(arg), gw.delivered_ids(arg)
        rows = [[ibtn(("✅ " if w["user_id"] in done else "☐ ") + (f"@{w['username']}" if w["username"] else escape(w["name"] or str(w["user_id"]))),
                      callback_data=f"nx:gwm:dlo:{arg}:{w['user_id']}")] for w in ws]
        rows.append([ibtn("⬅️ Orqaga", callback_data=f"nx:gwm:v:{arg}")])
        await edit("Sovrin topshirilgan g'olibni belgilang:", kb_of(rows))
        return
    elif act == "cp":
        lines = [f"• {gw.fmt_local(c['created'])}: {escape(c['reason'] or '—')}" for c in gw.complaints_of(arg)]
        await edit("<b>🚩 Shikoyatlar</b>\n\n" + ("\n".join(lines) or "Yo'q."), kb_of([[ibtn("⬅️ Orqaga", callback_data=f"nx:gwm:v:{arg}")]]))
    elif act == "can":
        await edit("Konkursni bekor qilasizmi? Bu qaytarilmaydi.", kb_of([[
            ibtn("✅ Ha, bekor qilish", "danger", callback_data=f"nx:gwm:cano:{arg}"), ibtn("Yo'q", callback_data=f"nx:gwm:v:{arg}")]]))
    elif act == "cano":
        ok, msg = gw.cancel(arg, uid, "tashkilotchi bekor qildi")
        if ok:
            await mark_post(bot, gw.get(arg), "❌ Konkurs bekor qilindi.")
        await cb.answer(msg, show_alert=True)
        await edit(*manage_view(gw.get(arg)))
        return
    await cb.answer()


@router.message(GWE.value, NOT_SPECIAL)
async def edit_value(message: Message, state: FSMContext, bot: Bot):
    d = await state.get_data()
    gid, field = d.get("gid"), d.get("field")
    uid = message.from_user.id
    val = rich(message).strip() if field == "post_text" else message.text.strip()
    if field == "ends_at":
        val = parse_local_dt(val)
        if not val:
            await message.answer("Format: <code>31.12.2026 20:00</code>")
            return
    elif field == "winners_count":
        if not val.isdigit():
            await message.answer("Son yozing.")
            return
        val = int(val)
    ok, msg = gw.edit(gid, uid, field, val)
    await message.answer(msg)
    if ok:
        await state.clear()
        g = gw.get(gid)
        await refresh_post(bot, g)
        await message.answer(*manage_view(g)[:1], reply_markup=manage_view(g)[1])


async def pick_replacement(bot: Bot, gid: int):
    """Hech qachon g'olib bo'lmagan, shartlarga (obuna) hali rioya qilayotgan tasodifiy qatnashuvchi yoki None."""
    import sub
    chans = gw.channels(gid)
    for cand in gw.reroll_candidates(gid):
        ok = gw.eligible(gid, cand)
        for ch in chans:
            if await sub.is_member(bot, ch["chat_id"], cand) is False:
                ok = False
                break
        if ok:
            return cand
    return None


# ---------- postni yangilash ----------

async def refresh_post(bot: Bot, g, finished: bool = False, joined: int | None = None) -> None:
    if not g or not g["post_message_id"]:
        return
    if joined is None:
        joined = gw.participants_count(g["id"])
    text = gw.render_post(g, gw.channels(g["id"]), joined=joined, finished=finished)
    url = gw.deep_link(botinfo.username, g["id"])
    kb = None if finished else kb_of([[ibtn(g["button_text"], "success", url=url)]])
    try:
        if g["media_type"]:
            await bot.edit_message_caption(chat_id=g["post_chat_id"], message_id=g["post_message_id"], caption=text, reply_markup=kb)
        else:
            await bot.edit_message_text(text, chat_id=g["post_chat_id"], message_id=g["post_message_id"], reply_markup=kb,
                                        link_preview_options=LinkPreviewOptions(is_disabled=True))
    except Exception:
        logging.info("konkurs postini yangilab bo'lmadi (#%s)", g["id"])


_last_refresh: dict[int, float] = {}
_refresh_tasks: set = set()


def schedule_refresh(bot: Bot, gid: int, min_gap: float = 60.0) -> None:
    """Postdagi «Qatnashmoqda» sonini kamida `min_gap` soniyada bir marta yangilaydi (Telegram edit limiti uchun)."""
    import time as _t
    if any(getattr(t, "_gid", None) == gid for t in _refresh_tasks):
        return

    async def run():
        wait = min_gap - (_t.time() - _last_refresh.get(gid, 0))
        if wait > 0:
            await asyncio.sleep(wait)
        g = gw.get(gid)
        if g and g["status"] == "active":
            await refresh_post(bot, g)
        _last_refresh[gid] = _t.time()

    task = asyncio.create_task(run())
    task._gid = gid
    _refresh_tasks.add(task)
    task.add_done_callback(_refresh_tasks.discard)


async def mark_post(bot: Bot, g, note: str) -> None:
    """Bekor qilingan/yopilgan postga izoh qo'shib tugmasini olib tashlaydi."""
    if not g or not g["post_message_id"]:
        return
    try:
        await bot.edit_message_reply_markup(chat_id=g["post_chat_id"], message_id=g["post_message_id"], reply_markup=None)
        await bot.send_message(g["post_chat_id"], note, reply_to_message_id=g["post_message_id"])
    except Exception:
        logging.info("postga izoh yozib bo'lmadi (#%s)", g["id"])


# ---------- yakunlash ----------

async def finish(bot: Bot, gid: int, actor: int | None = None) -> bool:
    """Konkursni BIR MARTA yakunlaydi: obunani qayta tekshiradi, tasodifiy g'olib tanlaydi, natijani e'lon qiladi."""
    if not gw.begin_finish(gid, actor):
        return False
    try:
        return await _finish(bot, gid, actor)
    except Exception:
        # xato bo'lsa konkurs «yakunlanmoqda» holatida qotib qolmaydi: keyingi siklda qayta uriniladi
        db.conn.execute("UPDATE giveaways SET status='active' WHERE id=? AND status='finishing'", (gid,))
        db.conn.commit()
        raise


async def _finish(bot: Bot, gid: int, actor: int | None) -> bool:
    import sub
    g = gw.get(gid)
    chans = gw.channels(gid)
    winners = []
    for uid in gw.draw_order(gid):
        if len(winners) >= g["winners_count"]:
            break
        if not gw.eligible(gid, uid):
            gw.event(gid, "disqualified", f"user={uid} shart bajarilmagan")
            continue
        ok = True
        for ch in chans:
            if await sub.is_member(bot, ch["chat_id"], uid) is False:   # chiqib ketgan: g'olib bo'lolmaydi
                ok = False
                gw.event(gid, "disqualified", f"user={uid} kanaldan chiqqan")
                break
        if ok:
            winners.append(uid)
    if not gw.save_winners(gid, winners, actor):
        return False
    g = gw.get(gid)
    ws = gw.winners_of(gid)
    text = gw.result_text(g, ws)
    try:
        await bot.send_message(g["post_chat_id"], text, reply_to_message_id=g["post_message_id"])
    except Exception:
        try:
            await bot.send_message(g["post_chat_id"], text)
        except Exception:
            logging.exception("natijani postga chiqarib bo'lmadi (#%s)", gid)
    await refresh_post(bot, g, finished=True, joined=gw.participants_count(gid))
    notifier.enqueue(g["owner_id"], f"🏁 Konkursingiz «{escape(g['title'])}» yakunlandi.\n\n{text}", "giveaway_finished")
    for w in ws:
        notify_winner(g, w["user_id"])
    return True


async def loop(bot: Bot) -> None:
    """Muddati tugagan konkurslarni avtomatik yakunlaydi (har 30 soniyada)."""
    db.conn.execute("UPDATE giveaways SET status='active' WHERE status='finishing'")   # qayta ishga tushganda yarim qolganlar
    db.conn.commit()
    while True:
        try:
            for g in gw.due():
                await finish(bot, g["id"], None)
                await asyncio.sleep(0.2)
        except Exception:
            logging.exception("konkurslarni yakunlash sikli xatosi")
        await asyncio.sleep(30)
