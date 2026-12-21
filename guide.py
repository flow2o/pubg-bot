"""Qo'llanma (3 tilda) va til tanlash."""
from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

import i18n
from common import ibtn, main_kb

router = Router()

SECTIONS = ["post", "settings", "pts", "pro", "rules", "faq"]
TITLES = {
    "uz": {"post": "📮 Post yaratish", "settings": "⚙️ Sozlamalar", "pts": "📊 Natija hisoblash",
           "pro": "🤖 PRO", "rules": "📜 Reglament", "faq": "❓ Savollar", "back": "⬅️ Mundarija",
           "head": "<b>📖 Qo'llanma</b>\nBo'limni tanlang:"},
    "ru": {"post": "📮 Создание поста", "settings": "⚙️ Настройки", "pts": "📊 Подсчёт результатов",
           "pro": "🤖 PRO", "rules": "📜 Регламент", "faq": "❓ Вопросы", "back": "⬅️ Оглавление",
           "head": "<b>📖 Руководство</b>\nВыберите раздел:"},
    "en": {"post": "📮 Creating a post", "settings": "⚙️ Settings", "pts": "📊 Results calculator",
           "pro": "🤖 PRO", "rules": "📜 Rules", "faq": "❓ FAQ", "back": "⬅️ Contents",
           "head": "<b>📖 Guide</b>\nChoose a section:"},
}
TEXT = {
    "uz": {
        "post": "<b>📮 Post yaratish</b>\n1. «Post yaratish» ni bosing, kartalar sonini tanlang (3/4/5).\n2. Lobby ID va parol rasmini yoki ID ni yuboring.\n3. Bot postni tayyorlaydi: ID ustiga bossangiz nusxalanadi.\n4. Pastdagi +4…+10 tugmalari start vaqtini (zaddeshka) belgilaydi, «Boshqa vaqt» orqali istalgan son.\n5. «Kartani tanlash» bilan 2- yoki 4-kartadan boshlash mumkin.",
        "settings": "<b>⚙️ Sozlamalar</b>\n• <b>Vaqt farqi</b>: ID yuborilgandan necha daqiqa keyin start.\n• <b>Parol</b>: carta bo'yicha (g1, g2…) yoki hamma cartada bir xil.\n• <b>Host lichkasi</b>: avtomatik (sizning Telegramingiz) yoki @username.\n• <b>Ogohlantirish</b>, <b>Kartalar</b>, post qolipi.\n• <b>🌐 Til</b>: o'zbek, rus, ingliz.",
        "pts": "<b>📊 Natija hisoblash</b>\n1. «PTS CALCULATOR» → «Yangi turnir»: kanal nomi va host nomi.\n2. Jamoalarni kiriting (bittalab yoki ro'yxatni birdan, odatda 3-slotdan).\n3. «▶️ Match N»: har Top uchun jamoani va killarni (0–30) tugmadan tanlang.\n4. «Tugatish» → ro'yxatni tekshiring → «Tasdiqlash»: natija rasmi sizga yuboriladi.\n5. «REZNI YUKLAB OLISH»: carta bo'yicha yoki umumiy rez, tahrirlash va bonus/jarima.\n6. «DIZAYNLAR»: rasm ko'rinishini tanlang. «TOP FRAGGERS»: eng yaxshi o'yinchilar.",
        "pro": "<b>🤖 PRO</b>\nTurnir ichida «PRO» tugmasi: slotlar ro'yxati va natija screenshotlarini yuboring, bot o'zi o'qiydi va «Top1 — slot — kill» ro'yxatini beradi. Tasdiqlaysiz yoki tuzatasiz.\n🎁 Beta: 20–27 dekabr hamma hostlar uchun bepul. AI kalit admin tomonidan ulanishi kerak.",
        "rules": "<b>📜 Reglament</b>\nReglamentlar: @tournament_reglament.\nStandart: Top1=10, Top2=6, Top3=5, Top4=4, Top5=3, Top6=2, Top7–8=1; 1 kill=1 pts. Turnir ichida «📜 Reglament» orqali ochkolarni o'zgartirish mumkin.\nTeng ochko: Top1 soni → umumiy pts → oxirgi o'yin o'rni.",
        "faq": "<b>❓ Savollar</b>\n• Tugma ishlamasa: /start bosing.\n• Bot «ta'mirda» desa: @sayfullayev2o ga yozing.\n• Natija rasmi aniq bo'lishi uchun «📎 Fayl sifatida» tugmasini bosing.\n• Tilni o'zgartirish: /lang",
    },
    "ru": {
        "post": "<b>📮 Создание поста</b>\n1. Нажмите «Создать пост», выберите число карт (3/4/5).\n2. Отправьте скриншот с ID и паролем или сам ID.\n3. Бот подготовит пост: ID копируется нажатием.\n4. Кнопки +4…+10 внизу задают время старта (задержку), «Другое время» — любое число.\n5. «Выбрать карту» — начать со 2-й или 4-й карты.",
        "settings": "<b>⚙️ Настройки</b>\n• <b>Разница во времени</b>: через сколько минут старт после ID.\n• <b>Пароль</b>: по картам (g1, g2…) или один на все карты.\n• <b>Личка хоста</b>: автоматически (ваш Telegram) или @username.\n• <b>Предупреждение</b>, <b>Карты</b>, шаблон поста.\n• <b>🌐 Язык</b>: узбекский, русский, английский.",
        "pts": "<b>📊 Подсчёт результатов</b>\n1. «PTS КАЛЬКУЛЯТОР» → «Новый турнир»: название канала и имя хоста.\n2. Введите команды (по одной или списком, обычно с 3-го слота).\n3. «▶️ Матч N»: для каждого Топа выберите команду и киллы (0–30) кнопками.\n4. «Закончить» → проверьте список → «Подтвердить»: картинка с результатом придёт вам.\n5. «СКАЧАТЬ РЕЗУЛЬТАТ»: по карте или общий, изменение и бонус/штраф.\n6. «ДИЗАЙНЫ»: вид картинки. «ТОП ФРАГГЕРЫ»: лучшие игроки.",
        "pro": "<b>🤖 PRO</b>\nВнутри турнира кнопка «PRO»: отправьте список слотов и скриншоты результатов — бот сам прочитает и выдаст список «Top1 — слот — килл». Вы подтверждаете или исправляете.\n🎁 Бета: 20–27 декабря бесплатно для всех хостов. AI-ключ должен подключить админ.",
        "rules": "<b>📜 Регламент</b>\nРегламенты: @tournament_reglament.\nСтандарт: Top1=10, Top2=6, Top3=5, Top4=4, Top5=3, Top6=2, Top7–8=1; 1 килл=1 очко. Очки можно изменить в турнире через «📜 Регламент».\nПри равенстве: число Top1 → общие очки → место в последней игре.",
        "faq": "<b>❓ Вопросы</b>\n• Кнопка не работает: нажмите /start.\n• Если бот «на ремонте»: напишите @sayfullayev2o.\n• Для чёткой картинки нажмите «📎 Файлом».\n• Сменить язык: /lang",
    },
    "en": {
        "post": "<b>📮 Creating a post</b>\n1. Press “Create post” and choose the number of maps (3/4/5).\n2. Send the screenshot with the ID and password, or just the ID.\n3. The bot prepares the post: tap the ID to copy it.\n4. The +4…+10 buttons below set the start delay; “Other time” accepts any number.\n5. “Pick a map” lets you start from map 2 or 4.",
        "settings": "<b>⚙️ Settings</b>\n• <b>Time offset</b>: minutes between the ID and the start.\n• <b>Password</b>: per map (g1, g2…) or one for all maps.\n• <b>Host contact</b>: automatic (your Telegram) or @username.\n• <b>Warning</b>, <b>Maps</b>, post template.\n• <b>🌐 Language</b>: Uzbek, Russian, English.",
        "pts": "<b>📊 Results calculator</b>\n1. “PTS CALCULATOR” → “New tournament”: channel name and host name.\n2. Add the teams (one by one or as a list, usually from slot 3).\n3. “▶️ Match N”: for each Top pick the team and kills (0–30) with buttons.\n4. “Finish” → check the list → “Confirm”: the result image is sent to you.\n5. “DOWNLOAD RESULTS”: per map or overall, editing and bonus/penalty.\n6. “DESIGNS”: image style. “TOP FRAGGERS”: best players.",
        "pro": "<b>🤖 PRO</b>\nInside a tournament press “PRO”: send the slot list and result screenshots, the bot reads them and returns “Top1 — slot — kills”. You confirm or fix.\n🎁 Beta: free for all hosts Dec 20–27. The admin must connect an AI key.",
        "rules": "<b>📜 Rules</b>\nRules: @tournament_reglament.\nStandard: Top1=10, Top2=6, Top3=5, Top4=4, Top5=3, Top6=2, Top7–8=1; 1 kill=1 point. Change points inside a tournament via “📜 Rules”.\nTie-break: number of Top1 → total points → last match placement.",
        "faq": "<b>❓ FAQ</b>\n• Button not working: press /start.\n• If the bot says “under maintenance”: write to @sayfullayev2o.\n• For a crisp image press “📎 As a file”.\n• Change language: /lang",
    },
}


def menu(uid: int):
    lang = i18n.lang_of(uid)
    tt = TITLES[lang]
    rows = [[ibtn(tt[k], "primary", callback_data=f"gd:{k}")] for k in SECTIONS]
    rows.append([ibtn("🌐 Til / Язык / Language", None, callback_data="lg:menu")])
    return tt["head"], InlineKeyboardMarkup(inline_keyboard=rows)


def lang_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ibtn(name, "primary", callback_data=f"lg:{code}")] for code, name in i18n.LANGS.items()])


@router.callback_query(F.data.startswith("gd:"))
async def gd_cb(cb: CallbackQuery):
    uid = cb.from_user.id
    lang = i18n.lang_of(uid)
    key = cb.data.split(":")[1]
    if key not in SECTIONS:
        await cb.answer()
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[ibtn(TITLES[lang]["back"], None, callback_data="gd:menu")]])
    try:
        await cb.message.edit_text(TEXT[lang][key], reply_markup=kb)
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data == "gd:menu")
async def gd_menu(cb: CallbackQuery):
    text, kb = menu(cb.from_user.id)
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass
    await cb.answer()


@router.callback_query(F.data.startswith("lg:"))
async def lg_cb(cb: CallbackQuery, state: FSMContext):
    code = cb.data.split(":")[1]
    if code == "menu":
        await cb.message.answer(i18n.PICK_TEXT, reply_markup=lang_kb())
        await cb.answer()
        return
    if code not in i18n.LANGS:
        await cb.answer()
        return
    uid = cb.from_user.id
    i18n.set_lang(uid, code)
    await state.clear()
    done = {"uz": "✅ Til: O'zbekcha", "ru": "✅ Язык: Русский", "en": "✅ Language: English"}[code]
    try:
        await cb.message.edit_text(done)
    except TelegramBadRequest:
        pass
    import reg_ui
    import reg
    await cb.answer()
    await reg_ui.send_start(cb.message, cb.from_user, cb.bot)
    payload = reg.pop_payload(uid) if reg.allowed(uid) else ""
    if payload:
        await reg_ui.open_payload(cb.message, cb.bot, payload)


@router.message(Command("lang", "language", "til"))
async def cmd_lang(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(i18n.PICK_TEXT, reply_markup=lang_kb())
