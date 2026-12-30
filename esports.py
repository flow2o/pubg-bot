"""Telegram UI for the additive Tournament Manager + Team Management modules."""
from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import esports_db as E

router = Router()


class ES(StatesGroup):
    tournament_title = State()
    team_name = State()
    member_nick = State()


def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def b(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


def home_text():
    return ("<b>🏆 PUBG ESPORTS MANAGER</b>\n\n"
            "Turnirlarni, jamoalarni va jamoa tarkibini boshqaring.\n"
            "O'yinchilar alohida statistika moduli emas — jamoa rosteri tarkibida yuritiladi.")


@router.message(Command("esports"))
async def esports_home(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(home_text(), reply_markup=kb(
        [b("➕ Turnir yaratish", "es:new_tournament")],
        [b("👥 Jamoalarim", "es:teams"), b("🏆 Turnirlarim", "es:tournaments")],
    ))


@router.callback_query(F.data == "es:home")
async def esports_home_cb(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text(home_text(), reply_markup=kb(
        [b("➕ Turnir yaratish", "es:new_tournament")],
        [b("👥 Jamoalarim", "es:teams"), b("🏆 Turnirlarim", "es:tournaments")],
    ))
    await cb.answer()


@router.callback_query(F.data == "es:new_tournament")
async def new_tournament(cb: CallbackQuery, state: FSMContext):
    await state.set_state(ES.tournament_title)
    await cb.message.answer("Turnir nomini yuboring (80 belgigacha).")
    await cb.answer()


@router.message(StateFilter(ES.tournament_title))
async def tournament_title(message: Message, state: FSMContext):
    title = (message.text or "").strip()
    if not title or len(title) > 80:
        await message.answer("Turnir nomi 1-80 belgi bo'lishi kerak. Qayta yuboring.")
        return
    await state.update_data(tournament_title=title)
    await message.answer("O'yin formatini tanlang:", reply_markup=kb(
        [b("SOLO", "es:format:solo"), b("DUO", "es:format:duo"), b("SQUAD", "es:format:squad")],
        [b("❌ Bekor qilish", "es:home")],
    ))


@router.callback_query(F.data.startswith("es:format:"))
async def tournament_format(cb: CallbackQuery, state: FSMContext):
    fmt = cb.data.rsplit(":", 1)[-1]
    data = await state.get_data()
    if await state.get_state() != ES.tournament_title.state or fmt not in E.FORMATS or not data.get("tournament_title"):
        await cb.answer("Sessiya tugagan. Qayta boshlang.", show_alert=True)
        return
    try:
        tid = E.create_tournament(cb.from_user.id, data["tournament_title"], game_format=fmt)
        await state.clear()
        await cb.message.edit_text(
            f"✅ <b>{escape(data['tournament_title'])}</b> yaratildi.\nFormat: {fmt.upper()}\nHolat: draft",
            reply_markup=kb([b("📝 Ro'yxatdan o'tishni ochish", f"es:status:{tid}:registration")],
                            [b("🏆 Turnirlarim", "es:tournaments"), b("⬅️ Menyu", "es:home")]))
    except Exception as exc:
        await cb.message.answer(f"Turnir yaratilmadi: {escape(str(exc))}")
    await cb.answer()


@router.callback_query(F.data == "es:teams")
async def teams_list(cb: CallbackQuery):
    rows = E.list_teams(cb.from_user.id)
    buttons = [[b(f"{r['name']} · {r['active_members'] or 0} a'zo", f"es:team:{r['id']}")] for r in rows]
    buttons += [[b("➕ Yangi jamoa", "es:new_team")], [b("⬅️ Menyu", "es:home")]]
    await cb.message.edit_text("<b>👥 Jamoalarim</b>\nJamoani tanlang yoki yangisini yarating.", reply_markup=kb(*buttons))
    await cb.answer()


@router.callback_query(F.data == "es:new_team")
async def new_team(cb: CallbackQuery, state: FSMContext):
    await state.set_state(ES.team_name)
    await cb.message.answer("Jamoa nomini yuboring (48 belgigacha).")
    await cb.answer()


@router.message(StateFilter(ES.team_name))
async def team_name(message: Message, state: FSMContext):
    name = (message.text or "").strip()
    if not name or len(name) > 48:
        await message.answer("Jamoa nomi 1-48 belgi bo'lishi kerak.")
        return
    try:
        team_id = E.create_team(message.from_user.id, name)
        await state.clear()
        await message.answer(f"✅ <b>{escape(name)}</b> jamoasi yaratildi.", reply_markup=kb(
            [b("➕ O'yinchi qo'shish", f"es:add_member:{team_id}:player"),
             b("⭐ Kapitan qo'shish", f"es:add_member:{team_id}:captain")],
            [b("👥 Jamoa tarkibi", f"es:team:{team_id}"), b("Jamoalarim", "es:teams")],
        ))
    except Exception as exc:
        await message.answer(f"Jamoa yaratilmadi: {escape(str(exc))}")


@router.callback_query(F.data.startswith("es:team:"))
async def team_detail(cb: CallbackQuery):
    try:
        team_id = int(cb.data.rsplit(":", 1)[-1])
        team = E.get_team(team_id)
        if not team or team["owner_id"] != cb.from_user.id:
            raise PermissionError("Jamoa topilmadi yoki ruxsat yo'q")
        roster = E.members(team_id)
        lines = [f"{'⭐' if m['role']=='captain' else '🪑' if m['role']=='substitute' else '👤'} {escape(m['nickname'])}" for m in roster]
        text = f"<b>{escape(team['name'])}</b>\n\n" + ("\n".join(lines) if lines else "Tarkib hozircha bo'sh.")
        await cb.message.edit_text(text, reply_markup=kb(
            [b("➕ O'yinchi", f"es:add_member:{team_id}:player"), b("🪑 Zaxira", f"es:add_member:{team_id}:substitute")],
            [b("🔗 Taklif kodi", f"es:invite:{team_id}"), b("👥 Jamoalar", "es:teams")],
        ))
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await cb.answer()


@router.callback_query(F.data.startswith("es:add_member:"))
async def add_member_prompt(cb: CallbackQuery, state: FSMContext):
    _, _, team_id, role = cb.data.split(":", 3)
    try:
        team = E.get_team(int(team_id))
        if not team or team["owner_id"] != cb.from_user.id:
            raise PermissionError("Jamoa topilmadi yoki ruxsat yo'q")
        await state.set_state(ES.member_nick)
        await state.update_data(team_id=int(team_id), member_role=role)
        await cb.message.answer("O'yinchi PUBG nickname'ini yuboring.")
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await cb.answer()


@router.message(StateFilter(ES.member_nick))
async def add_member_nick(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        E.add_member(data["team_id"], message.from_user.id, message.text or "", role=data["member_role"])
        await state.clear()
        await message.answer("✅ O'yinchi jamoa tarkibiga qo'shildi.", reply_markup=kb(
            [b("👥 Tarkibni ko'rish", f"es:team:{data['team_id']}")], [b("Menyu", "es:home")]))
    except Exception as exc:
        await message.answer(f"Qo'shib bo'lmadi: {escape(str(exc))}. Nickname'ni qayta yuboring yoki /esports bosing.")


@router.callback_query(F.data.startswith("es:invite:"))
async def team_invite(cb: CallbackQuery):
    try:
        team_id = int(cb.data.rsplit(":", 1)[-1])
        code = E.create_invite(team_id, cb.from_user.id, max_uses=3)
        await cb.message.answer(f"🔗 Jamoaga taklif kodi: <code>{escape(code)}</code>\n\nQabul qilish oqimi keyingi versiyada Telegram deep-link bilan bog'lanadi.")
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)
    else:
        await cb.answer()


@router.callback_query(F.data == "es:tournaments")
async def tournaments_list(cb: CallbackQuery):
    rows = E.list_tournaments(cb.from_user.id)
    buttons = [[b(f"{r['title']} · {r['status']} · {r['registered_teams']} team", f"es:tournament:{r['id']}")] for r in rows]
    buttons += [[b("➕ Turnir yaratish", "es:new_tournament")], [b("⬅️ Menyu", "es:home")]]
    await cb.message.edit_text("<b>🏆 Turnirlarim</b>", reply_markup=kb(*buttons))
    await cb.answer()


@router.callback_query(F.data.startswith("es:tournament:"))
async def tournament_detail(cb: CallbackQuery):
    try:
        tid = int(cb.data.rsplit(":", 1)[-1])
        tour = E.get_tournament(tid)
        if not tour or tour["owner_id"] != cb.from_user.id:
            raise PermissionError("Turnir topilmadi yoki ruxsat yo'q")
        text = (f"<b>{escape(tour['title'])}</b>\nFormat: {tour['format'].upper()}\nXarita: {escape(tour['map_name'])}\n"
                f"Holat: {tour['status']}\nSlot: {tour['max_teams']}")
        next_status = {"draft": "registration", "registration": "check_in", "check_in": "live", "live": "review", "review": "completed"}.get(tour["status"])
        rows = []
        if next_status:
            rows.append([b(f"Holatni o'zgartirish → {next_status}", f"es:status:{tid}:{next_status}")])
        rows += [[b("Jamoa ro'yxatdan o'tkazish", f"es:register:{tid}")], [b("🏆 Turnirlarim", "es:tournaments")]]
        rows.append([b("🔒 Roster lock", f"es:lock:{tid}")])
        await cb.message.edit_text(text, reply_markup=kb(*rows))
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await cb.answer()


@router.callback_query(F.data.startswith("es:status:"))
async def tournament_status(cb: CallbackQuery):
    try:
        _, _, tid, status = cb.data.split(":", 3)
        E.transition_tournament(int(tid), cb.from_user.id, status)
        tour = E.get_tournament(int(tid))
        text = f"<b>{escape(tour['title'])}</b>\nFormat: {tour['format'].upper()}\nHolat: {tour['status']}"
        next_status = {"draft": "registration", "registration": "check_in", "check_in": "live", "live": "review", "review": "completed"}.get(tour["status"])
        rows = [[b(f"Holatni o'zgartirish → {next_status}", f"es:status:{tid}:{next_status}")]] if next_status else []
        rows += [[b("Jamoalar / ro'yxat", f"es:register:{tid}")], [b("🏆 Turnirlarim", "es:tournaments")]]
        await cb.message.edit_text(text, reply_markup=kb(*rows))
        await cb.answer(f"Turnir holati: {status}")
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)


@router.callback_query(F.data.startswith("es:register:"))
async def register_team_prompt(cb: CallbackQuery):
    tid = int(cb.data.rsplit(":", 1)[-1])
    rows = E.list_teams(cb.from_user.id)
    buttons = [[b(r["name"], f"es:register_team:{tid}:{r['id']}")] for r in rows]
    buttons.append([b("⬅️ Turnir", f"es:tournament:{tid}")])
    await cb.message.edit_text("Turnirga qaysi jamoani ro'yxatdan o'tkazamiz?", reply_markup=kb(*buttons))
    await cb.answer()


@router.callback_query(F.data.startswith("es:register_team:"))
async def register_team_action(cb: CallbackQuery):
    try:
        _, _, tid, team_id = cb.data.split(":", 3)
        E.register_team(int(tid), int(team_id), cb.from_user.id)
        await cb.answer("Jamoa turnirga qo'shildi", show_alert=True)
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)


@router.message(Command("jointeam"))
async def join_team_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.answer("Format: <code>/jointeam INVITE_CODE PUBG_NICKNAME</code>")
        return
    try:
        E.accept_invite(parts[0], message.from_user.id, parts[1])
        await message.answer("✅ Siz jamoa tarkibiga qo'shildingiz.")
    except Exception as exc:
        await message.answer(f"Taklif qabul qilinmadi: {escape(str(exc))}")


@router.message(Command("join_tournament"))
async def join_tournament_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split()
    if len(parts) != 2 or not all(x.isdigit() for x in parts):
        await message.answer("Format: <code>/join_tournament TOURNAMENT_ID TEAM_ID</code>")
        return
    try:
        E.register_team(int(parts[0]), int(parts[1]), message.from_user.id)
        await message.answer("✅ Jamoa turnirga ro'yxatdan o'tdi.")
    except Exception as exc:
        await message.answer(f"Ro'yxatdan o'tmadi: {escape(str(exc))}")


@router.callback_query(F.data.startswith("es:lock:"))
async def lock_team_roster(cb: CallbackQuery):
    try:
        tid = int(cb.data.rsplit(":", 1)[-1])
        tour = E.get_tournament(tid)
        if not tour or tour["owner_id"] != cb.from_user.id:
            raise PermissionError("Turnir egasi emas")
        entries = E.conn.execute("SELECT team_id FROM es_tournament_entries WHERE tournament_id=? AND status!='withdrawn'", (tid,)).fetchall()
        for entry in entries:
            E.lock_roster(tid, entry["team_id"], cb.from_user.id)
        await cb.answer("Turnir rosterlari lock qilindi", show_alert=True)
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)


@router.message(Command("freeagent"))
async def free_agent_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split()
    if len(parts) < 3:
        await message.answer("Format: <code>/freeagent PUBG_NICK ROLE LANGUAGE [consent_yes]</code>\nMasalan: <code>/freeagent Bunyot IGL Uzbek yes</code>")
        return
    consent = len(parts) > 3 and parts[3].lower() in {"yes", "ha", "1"}
    try:
        E.free_agent_register(message.from_user.id, parts[0], position=parts[1], language=parts[2], contact_consent=consent)
        await message.answer("✅ Free Agent profilingiz saqlandi. Aloqa roziligi: " + ("berilgan" if consent else "berilmagan"))
    except Exception as exc:
        await message.answer(f"Saqlanmadi: {escape(str(exc))}")


@router.message(Command("freeagents"))
async def free_agents_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split(maxsplit=1)
    rows = E.search_free_agents(position=parts[0] if parts else None,
                                language=parts[1] if len(parts) > 1 else None)
    if not rows:
        await message.answer("Mos Free Agent topilmadi.")
        return
    lines = []
    for r in rows:
        line = f"• {escape(r['nickname'])} — {escape(r['position'])} / {escape(r['language'])}"
        if r["contact_consent"]:
            line += f" · <a href=\"tg://user?id={int(r['user_id'])}\">Bog'lanish</a>"
        lines.append(line)
    await message.answer("<b>🧩 Free Agents</b>\n" + "\n".join(lines) +
                         "\n\nShaxsiy kontakt ma'lumotlari faqat egasining roziligi bilan ulashiladi.")


@router.message(Command("es_checkin"))
async def checkin_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split()
    if len(parts) != 2 or not all(x.isdigit() for x in parts):
        await message.answer("Format: <code>/es_checkin TOURNAMENT_ID TEAM_ID</code>")
        return
    try:
        E.check_in_team(int(parts[0]), int(parts[1]), message.from_user.id)
        await message.answer("✅ Check-in tasdiqlandi.")
    except Exception as exc:
        await message.answer(f"Check-in bajarilmadi: {escape(str(exc))}")


@router.message(Command("es_waitlist"))
async def waitlist_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split()
    if len(parts) != 2 or not all(x.isdigit() for x in parts):
        await message.answer("Format: <code>/es_waitlist TOURNAMENT_ID TEAM_ID</code>")
        return
    try:
        queue_id = E.join_waitlist(int(parts[0]), int(parts[1]), message.from_user.id)
        await message.answer(f"⏳ Jamoa kutish ro'yxatiga qo'shildi. Navbat yozuvi: {queue_id}")
    except Exception as exc:
        await message.answer(f"Kutish ro'yxatiga qo'shilmadi: {escape(str(exc))}")


@router.message(Command("es_room"))
async def room_assign_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split(maxsplit=4)
    if len(parts) < 3 or not all(x.isdigit() for x in parts[:3]):
        await message.answer("Format: <code>/es_room MATCH_ID TEAM_ID SLOT [ROOM_ID] [PASSWORD]</code>")
        return
    try:
        E.assign_room_slot(int(parts[0]), int(parts[1]), int(parts[2]), message.from_user.id,
                           room_id=parts[3] if len(parts) > 3 else "",
                           room_password=parts[4] if len(parts) > 4 else "")
        await message.answer("✅ Room slot biriktirildi.")
    except Exception as exc:
        await message.answer(f"Room slot berilmadi: {escape(str(exc))}")


@router.message(Command("es_schedule"))
async def schedule_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split(maxsplit=4)
    if len(parts) != 5 or not parts[0].isdigit() or not parts[4].isdigit():
        await message.answer("Format: <code>/es_schedule TOURNAMENT_ID MAP START_ISO DEADLINE_ISO MAX_TEAMS</code>\n"
                             "Masalan: <code>/es_schedule 12 Erangel 2027-01-10T18:00:00+05:00 2027-01-10T17:00:00+05:00 25</code>")
        return
    try:
        E.update_tournament_schedule(int(parts[0]), message.from_user.id, map_name=parts[1],
                                     starts_at=parts[2], registration_deadline=parts[3], max_teams=int(parts[4]))
        await message.answer("✅ Turnir jadvali yangilandi. Vaqtlar Asia/Tashkent offseti bilan saqlansin (+05:00).")
    except Exception as exc:
        await message.answer(f"Jadval yangilanmadi: {escape(str(exc))}")


@router.message(Command("es_round"))
async def create_round_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split(maxsplit=2)
    if len(parts) < 2 or not all(x.isdigit() for x in parts[:2]):
        await message.answer("Format: <code>/es_round TOURNAMENT_ID ROUND_NO [TITLE]</code>")
        return
    try:
        rid = E.create_round(int(parts[0]), message.from_user.id, int(parts[1]), parts[2] if len(parts) > 2 else "")
        await message.answer(f"✅ Round yaratildi. ID: <code>{rid}</code>")
    except Exception as exc:
        await message.answer(f"Round yaratilmadi: {escape(str(exc))}")


@router.message(Command("es_match"))
async def create_match_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split(maxsplit=3)
    if len(parts) < 2 or not all(x.isdigit() for x in parts[:2]):
        await message.answer("Format: <code>/es_match ROUND_ID MATCH_NO [MAP] [START_ISO]</code>")
        return
    try:
        mid = E.create_round_match(int(parts[0]), message.from_user.id, int(parts[1]),
                                   map_name=parts[2] if len(parts) > 2 else "Erangel",
                                   starts_at=parts[3] if len(parts) > 3 else None)
        await message.answer(f"✅ Match yaratildi. ID: <code>{mid}</code>")
    except Exception as exc:
        await message.answer(f"Match yaratilmadi: {escape(str(exc))}")


@router.message(Command("es_noshow"))
async def no_show_cmd(message: Message, command: CommandObject):
    parts = (command.args or "").split()
    if len(parts) != 2 or not all(x.isdigit() for x in parts):
        await message.answer("Format: <code>/es_noshow TOURNAMENT_ID TEAM_ID</code>")
        return
    try:
        E.mark_no_show(int(parts[0]), int(parts[1]), message.from_user.id)
        await message.answer("⚠️ Jamoa no-show deb belgilandi.")
    except Exception as exc:
        await message.answer(f"No-show belgilanmadi: {escape(str(exc))}")
