"""Telegram UI: Tournament Manager, Team Management, Player profile, Leaderboard (V13).

Barcha callbacklar `es:<action>:<args>` ko'rinishida va bitta dispatcher orqali o'tadi (ACTIONS).
Noma'lum yoki eskirgan callback ham javob oladi (o'lik tugma yo'q). Faqat shaxsiy chatda ishlaydi.
"""
import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

import botinfo
import esports_db as E
import esports_results as R
import perms
from common import ibtn

router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")


class ES(StatesGroup):
    tournament_title = State()
    team_name = State()
    member_nick = State()
    value = State()      # boshqa matnli kiritishlar: data["kind"]
    logo = State()


STATUS = {"draft": "📝 Draft", "registration": "🟢 Ro'yxatdan o'tish", "check_in": "✅ Check-in", "live": "🔴 Live",
          "review": "🔎 Tekshiruv", "completed": "🏁 Yakunlangan", "cancelled": "❌ Bekor qilingan"}
NEXT = {"draft": "registration", "registration": "check_in", "check_in": "live", "live": "review", "review": "completed"}
ENTRY = {"registered": "📝", "checked_in": "✅", "no_show": "🚫", "withdrawn": "↩️"}
TEXT = F.text & ~F.text.startswith("/")


def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows if r])


def b(text, data):
    return ibtn(text, callback_data=data)


def home_text():
    return ("<b>🏆 PUBG ESPORTS MANAGER</b>\n\n"
            "Turnirlar, jamoalar, o'yinchi profili va reytinglar.")


def home_kb():
    return kb([b("➕ Turnir yaratish", "es:new_tournament"), b("🔎 Turnirlar", "es:browse")],
              [b("👥 Jamoalarim", "es:teams"), b("🏆 Turnirlarim", "es:tournaments")],
              [b("👤 Profilim", "es:profile"), b("🧩 Free Agents", "es:fa")],
              [b("📊 Jamoa reytingi", "es:top:team"), b("🎯 O'yinchi reytingi", "es:top:player")])


HOME_ROW = [b("⬅️ Menyu", "es:home")]


def _err(exc: Exception) -> str:
    if isinstance(exc, (ValueError, PermissionError)):
        return str(exc)
    logging.exception("esports amali bajarilmadi", exc_info=exc)
    return "Amal bajarilmadi. Qaytadan urinib ko'ring."


def _visible(tid: int, uid: int):
    tour = E.get_tournament(tid)
    if not tour or (tour["status"] == "draft" and not E.can_manage(uid, tour["owner_id"])):
        raise PermissionError("Turnir topilmadi yoki ruxsat yo'q")
    return tour


def _audit_override(uid: int, owner_id: int, action: str, kind: str, ident: int) -> None:
    """Admin boshqaning obyektida amal qilsa, admin audit logiga ham yoziladi."""
    if uid != owner_id:
        perms.audit(uid, action, kind, ident)


# ---------- ekranlar: (matn, klaviatura) ----------

def tour_info(t) -> str:
    n = sum(e["status"] != "withdrawn" for e in E.entries(t["id"]))
    return (f"<b>{escape(t['title'])}</b> (#{t['id']})\nFormat: {t['format'].upper()}\n"
            f"Xarita: {escape(t['map_name'])}\nHolat: {STATUS.get(t['status'], t['status'])}\n"
            f"Boshlanishi: {E.fmt_when(t['starts_at'])}\nRo'yxat muddati: {E.fmt_when(t['registration_deadline'])}\n"
            f"Slot: {n}/{t['max_teams']} (vaqtlar: Asia/Tashkent)")


def manage_screen(tid: int, uid: int):
    t = _visible(tid, uid)
    if not E.can_manage(uid, t["owner_id"]):
        return public_screen(tid, uid)
    st, rows = t["status"], []
    if st in NEXT:
        rows.append([b(f"▶️ {STATUS[NEXT[st]]}", f"es:status:{tid}:{NEXT[st]}")])
    if st == "review":
        rows.append([b("↩️ Live holatiga qaytarish", f"es:status:{tid}:live")])
    if st in ("draft", "registration"):
        rows.append([b("🗓 Jadval", f"es:sched:{tid}"), b("📜 Reglament", f"es:rules:{tid}")])
    if st in ("check_in", "live"):
        rows.append([b("🔒 Roster lock", f"es:lock:{tid}")])
    rows.append([b("👥 Qatnashuvchilar", f"es:entries:{tid}"), b("🗺 Round / Match", f"es:rounds:{tid}")])
    rows.append([b("📊 Leaderboard", f"es:lb:{tid}:team"), b("🕓 Tarix", f"es:history:{tid}")])
    if st not in ("completed", "cancelled"):
        rows.append([b("❌ Turnirni bekor qilish", f"es:cancel:{tid}")])
    rows.append([b("🏆 Turnirlarim", "es:tournaments"), *HOME_ROW])
    return tour_info(t), kb(*rows)


def public_screen(tid: int, uid: int):
    t = _visible(tid, uid)
    st, rows = t["status"], []
    entered = {e["team_id"]: e for e in E.entries(tid) if e["status"] != "withdrawn"}
    if st == "registration":
        rows.append([b("📝 Solo yozilish", f"es:solo:{tid}") if t["format"] == "solo"
                     else b("📝 Jamoani yozish", f"es:register:{tid}")])
    for team in E.my_teams(uid):
        e = entered.get(team["id"])
        if not e or uid not in (team["owner_id"], team["captain_user_id"]):
            continue
        if st == "check_in" and e["status"] == "registered":
            rows.append([b(f"✅ Check-in: {team['name']}", f"es:checkin:{tid}:{team['id']}")])
        if st in ("registration", "check_in") and uid == team["owner_id"] and not e["roster_locked"]:
            rows.append([b(f"↩️ Chiqish: {team['name']}", f"es:withdraw:{tid}:{team['id']}")])
    rows.append([b("🗺 Match / Room", f"es:rounds:{tid}"), b("📊 Leaderboard", f"es:lb:{tid}:team")])
    rows.append([b("🔎 Turnirlar", "es:browse"), *HOME_ROW])
    return tour_info(t), kb(*rows)


def register_screen(tid: int, uid: int):
    t = _visible(tid, uid)
    full = sum(e["status"] != "withdrawn" for e in E.entries(tid)) >= t["max_teams"]
    act, note = ("wl", "Slotlar to'lgan. Kutish ro'yxatiga qaysi jamoa yoziladi?") if full else \
        ("register_team", "Turnirga qaysi jamoani ro'yxatdan o'tkazamiz?")
    teams = [x for x in E.list_teams(uid)]
    rows = [[b(x["name"], f"es:{act}:{tid}:{x['id']}")] for x in teams]
    if not teams:
        note += "\n\nSizda jamoa yo'q. Avval jamoa yarating."
        rows.append([b("➕ Yangi jamoa", "es:new_team")])
    rows.append([b("⬅️ Turnir", f"es:tournament:{tid}")])
    return note, kb(*rows)


def entries_screen(tid: int, uid: int):
    t = E.owned_tournament(tid, uid)
    lines, rows = [], []
    for e in E.entries(tid):
        lines.append(f"{ENTRY.get(e['status'], '•')} {escape(e['name'])}{' 🔒' if e['roster_locked'] else ''}")
        if t["status"] == "live" and e["status"] == "checked_in":
            rows.append([b(f"🚫 No-show: {e['name']}", f"es:noshow:{tid}:{e['team_id']}")])
    wait = E.conn.execute("SELECT w.queue_no,t.name FROM es_waitlist w JOIN es_teams t ON t.id=w.team_id "
                          "WHERE w.tournament_id=? AND w.status='waiting' ORDER BY queue_no", (tid,)).fetchall()
    if wait:
        lines += ["", "<b>⏳ Waitlist</b>"] + [f"{w['queue_no']}. {escape(w['name'])}" for w in wait]
        if t["status"] == "registration":
            rows.append([b("⬆️ Navbatdagini qabul qilish", f"es:promote:{tid}")])
    rows.append([b("⬅️ Turnir", f"es:tournament:{tid}")])
    return "<b>👥 Qatnashuvchilar</b>\n\n" + ("\n".join(lines[:80]) or "Hali yo'q."), kb(*rows)


def rounds_screen(tid: int, uid: int):
    t = _visible(tid, uid)
    mine = E.can_manage(uid, t["owner_id"])
    ms = E.matches(tid)
    rows = [[b(f"R{m['round_no']} · M{m['match_no']} · {m['map_name']}", f"es:match:{m['id']}")] for m in ms[-30:]]
    if mine and t["status"] in ("check_in", "live"):
        for r in E.rounds(tid)[-5:]:
            rows.append([b(f"➕ Match → Round {r['round_no']}", f"es:addmatch:{r['id']}")])
        rows.append([b("➕ Round", f"es:addround:{tid}")])
    rows.append([b("⬅️ Turnir", f"es:tournament:{tid}")])
    return "<b>🗺 Round va matchlar</b>" + ("" if ms else "\n\nHali match yo'q."), kb(*rows)


def match_screen(mid: int, uid: int):
    m = E.get_match(mid)
    if not m:
        raise ValueError("Match topilmadi")
    tid = m["tournament_id"]
    _visible(tid, uid)
    mine = E.can_manage(uid, m["owner_id"])
    head, teams, players = R.get_report(mid)
    text = (f"<b>Round {m['round_no']} · Match {m['match_no']}</b>\nXarita: {escape(m['map_name'])}\n"
            f"Vaqt: {E.fmt_when(m['starts_at'])}")
    if mine:
        slots = E.conn.execute("SELECT a.slot_no,t.name FROM es_room_assignments a JOIN es_teams t ON t.id=a.team_id "
                               "WHERE match_id=? ORDER BY slot_no LIMIT 40", (mid,)).fetchall()
        if slots:
            text += "\n\n<b>Slotlar</b>\n" + "\n".join(f"{s['slot_no']}. {escape(s['name'])}" for s in slots)
    if head and (mine or head["status"] == "approved"):
        mark = {"pending": "⏳ tasdiqlanmagan", "approved": "✅ tasdiqlangan", "rejected": "❌ rad etilgan"}
        text += f"\n\n<b>Natija</b> ({mark[head['status']]})\n" + "\n".join(
            f"#{r['placement']} {escape(r['name'])} — {r['kills']} kill" for r in teams[:25])
        mvp = next((p["nickname"] for p in players if p["mvp"]), None)
        if mvp:
            text += f"\nMVP: {escape(mvp)}"
    rows = [[b("🔑 Mening room ma'lumotim", f"es:myroom:{mid}")]]
    if mine and m["tournament_status"] in ("check_in", "live"):
        rows.append([b("🎲 Slotlarni biriktirish", f"es:assign:{mid}"), b("🚪 Room ID", f"es:room:{mid}")])
    if mine and m["tournament_status"] in ("live", "review"):
        rows.append([b("✏️ Natija kiritish", f"es:result:{mid}")])
        if head:
            row = []
            if head["status"] != "approved":
                row.append(b("✅ Tasdiqlash", f"es:approve:{mid}:{head['revision']}"))
            if head["status"] != "rejected":
                row.append(b("❌ Rad etish", f"es:reject:{mid}:{head['revision']}"))
            rows.append(row)
    rows.append([b("⬅️ Matchlar", f"es:rounds:{tid}")])
    return text, kb(*rows)


def lb_screen(tid: int, kind: str, uid: int):
    t = _visible(tid, uid)
    if kind == "player":
        lines = [f"{i}. {escape(p['nickname'])} — {p['kills']} kill · {p['mvp']} MVP · {p['matches']} match"
                 for i, p in enumerate(R.player_table(tid), 1)]
    else:
        lines = [f"{i}. {escape(a['name'])} — <b>{a['total']}</b> (o'rin {a['placement']} + kill {a['kill_points']}; "
                 f"{a['kills']}k, {a['wins']}W, {a['matches']}m)"
                 for i, a in enumerate(R.tournament_leaderboard(tid)[:25], 1)]
    return (f"<b>📊 {escape(t['title'])}</b>\nFaqat tasdiqlangan natijalar.\n\n" +
            ("\n".join(lines) or "Tasdiqlangan natija hali yo'q."),
            kb([b("👥 Jamoalar", f"es:lb:{tid}:team"), b("🎯 O'yinchilar", f"es:lb:{tid}:player")],
               [b("⬅️ Turnir", f"es:tournament:{tid}")]))


def top_screen(kind: str):
    if kind == "player":
        title, lines = "🎯 O'yinchi reytingi", [
            f"{i}. {escape(p['nickname'])} — {p['kills']} kill · {p['mvp']} MVP · {p['matches']} match"
            for i, p in enumerate(R.player_table(), 1)]
    else:
        title, lines = "📊 Jamoa reytingi", [
            f"{i}. {escape(a['name'])} — <b>{a['total']}</b> ball · {a['kills']}k · {a['matches']}m"
            for i, a in enumerate(R.team_rating(), 1)]
    return (f"<b>{title}</b>\nRasmiy (admin) turnirlarning tasdiqlangan natijalari.\n\n" +
            ("\n".join(lines) or "Ma'lumot hali yetarli emas."), kb(HOME_ROW))


def teams_screen(uid: int):
    rows = [[b(f"{r['name']} · {r['active_members'] or 0} a'zo", f"es:team:{r['id']}")] for r in E.my_teams(uid)]
    rows += [[b("➕ Yangi jamoa", "es:new_team")], HOME_ROW]
    return "<b>👥 Jamoalarim</b>\nJamoani tanlang yoki yangisini yarating.", kb(*rows)


def _team_access(team_id: int, uid: int):
    team = E.get_team(team_id)
    roster = E.members(team_id) if team else []
    owner = bool(team) and E.can_manage(uid, team["owner_id"])
    if not team or not (owner or any(m["user_id"] == uid for m in roster)):
        raise PermissionError("Jamoa topilmadi yoki ruxsat yo'q")
    return team, roster, owner


def team_screen(team_id: int, uid: int):
    team, roster, owner = _team_access(team_id, uid)
    icon = {"captain": "⭐", "substitute": "🪑"}
    lines = [f"{icon.get(m['role'], '👤')} {escape(m['nickname'])}" for m in roster]
    tag = f" [{escape(team['tag'])}]" if team["tag"] else ""
    text = f"<b>{escape(team['name'])}</b>{tag}\n\n" + ("\n".join(lines) or "Tarkib hozircha bo'sh.")
    rows = []
    if owner:
        rows.append([b("➕ O'yinchi", f"es:add_member:{team_id}:player"),
                     b("🪑 Zaxira", f"es:add_member:{team_id}:substitute")])
        if not any(m["user_id"] == uid for m in roster) and uid == team["owner_id"]:
            rows.append([b("⭐ Men kapitanman", f"es:me_captain:{team_id}")])
        rows.append([b("🔗 Taklif kodi", f"es:invite:{team_id}"), b("⚙️ A'zolar", f"es:members:{team_id}")])
        rows.append([b("🏷 Tag", f"es:tag:{team_id}"), b("🖼 Logo", f"es:logo:{team_id}")])
    if team["logo_file_id"]:
        rows.append([b("👁 Logoni ko'rish", f"es:showlogo:{team_id}")])
    rows.append([b("🔁 Transfer tarixi", f"es:transfers:{team_id}")])
    if any(m["user_id"] == uid for m in roster):
        rows.append([b("🚪 Jamoadan chiqish", f"es:leave:{team_id}")])
    rows.append([b("👥 Jamoalar", "es:teams")])
    return text, kb(*rows)


def members_screen(team_id: int, uid: int):
    E.owned_team(team_id, uid)
    rows = [[b(f"⭐ {m['nickname']}", f"es:cap:{team_id}:{m['id']}"),
             b("🗑 Chiqarish", f"es:rm:{team_id}:{m['id']}")] for m in E.members(team_id)]
    rows.append([b("⬅️ Jamoa", f"es:team:{team_id}")])
    return "⭐ — kapitan qilish, 🗑 — tarkibdan chiqarish.", kb(*rows)


def tournaments_screen(uid: int):
    rows = [[b(f"{r['title']} · {r['status']} · {r['registered_teams']} team", f"es:tournament:{r['id']}")]
            for r in E.list_tournaments(uid)]
    rows += [[b("➕ Turnir yaratish", "es:new_tournament")], HOME_ROW]
    return "<b>🏆 Turnirlarim</b>", kb(*rows)


def browse_screen():
    ts = E.open_tournaments()
    rows = [[b(f"{t['title']} · {t['status']}", f"es:view:{t['id']}")] for t in ts]
    rows.append(HOME_ROW)
    return "<b>🔎 Turnirlar</b>" + ("" if ts else "\n\nHozircha turnir yo'q."), kb(*rows)


def profile_screen(uid: int):
    prof = E.get_profile(uid)
    st = R.player_stats(uid)
    text = f"<b>👤 O'yinchi profili</b>\nPUBG nickname: {escape(prof['nickname']) if prof else 'kiritilmagan'}"
    if st["matches"]:
        text += (f"\n\nMatch: {st['matches']} · Kill: {st['kills']} · Kill/match: {st['kills'] / st['matches']:.2f}\n"
                 f"1-o'rin: {st['wins']} · O'rtacha o'rin: {st['avg_place']:.1f} · MVP: {st['mvp']}\n\n<b>Oxirgi matchlar</b>\n")
        text += "\n".join(f"{escape(h['title'])} R{h['round_no']}M{h['match_no']} · {escape(h['name'])} · "
                          f"#{h['placement']} · {h['kills']}k{' · MVP' if h['mvp'] else ''}" for h in st["history"])
    else:
        text += "\n\nTasdiqlangan match natijasi hali yo'q."
    hist = E.team_history(uid, 8)
    if hist:
        label = {"joined": "qo'shildi", "left": "chiqdi", "removed": "chiqarildi"}
        text += "\n\n<b>Jamoa tarixi</b>\n" + "\n".join(
            f"{h['created_at'][:10]} · {escape(h['name'])}: {label.get(h['action'], h['action'])}" for h in hist)
    return text, kb([b("✏️ Nickname", "es:nick")], HOME_ROW)


def fa_screen(rows_) -> tuple:
    lines = []
    for r in rows_[:25]:
        line = f"• {escape(r['nickname'])} — {escape(r['position'])} / {escape(r['language'])}"
        if r["contact_consent"]:
            line += f" · <a href=\"tg://user?id={int(r['user_id'])}\">Bog'lanish</a>"
        lines.append(line)
    text = ("<b>🧩 Free Agents</b>\n" + ("\n".join(lines) or "Mos Free Agent topilmadi.")
            + "\n\nShaxsiy kontakt faqat egasining roziligi bilan ulashiladi.")
    return text, kb([b("➕ Men Free Agentman", "es:fa_new")], HOME_ROW)


# ---------- callback amallari ----------

async def show(cb: CallbackQuery, screen) -> None:
    try:
        await cb.message.edit_text(screen[0], reply_markup=screen[1])
    except Exception as exc:
        if "not modified" not in str(exc).lower():
            await cb.message.answer(screen[0], reply_markup=screen[1])


async def ask(cb: CallbackQuery, state: FSMContext, kind: str, prompt: str, back: str, **data) -> None:
    await state.clear()
    await state.set_state(ES.value)
    await state.update_data(kind=kind, back=back, **data)
    await cb.message.answer(prompt, reply_markup=kb([b("❌ Bekor qilish", back)]))


ACTIONS = {}


def action(name: str):
    def reg_(fn):
        ACTIONS[name] = fn
        return fn
    return reg_


@router.callback_query(F.data.startswith("es:"))
async def es_callback(cb: CallbackQuery, state: FSMContext, bot: Bot):
    parts = cb.data.split(":")
    fn = ACTIONS.get(parts[1])
    if not fn:
        await cb.answer("Bu tugma eskirgan. /esports ni bosing.", show_alert=True)
        return
    try:
        # oqim ichidagi tugmalardan boshqa har qanday tugma kutilayotgan matn holatini yopadi
        if parts[1] not in ("format",) and (await state.get_state() or "").startswith("ES:"):
            await state.clear()
        toast = await fn(cb, state, bot, parts[2:])
    except (IndexError, KeyError):
        await cb.answer("Bu tugma eskirgan. /esports ni bosing.", show_alert=True)
        return
    except Exception as exc:
        await cb.answer(_err(exc)[:190], show_alert=True)
        return
    await cb.answer(toast, show_alert=bool(toast)) if toast else await cb.answer()


@action("home")
async def a_home(cb, state, bot, a):
    await state.clear()
    await show(cb, (home_text(), home_kb()))


@action("new_tournament")
async def a_new_tournament(cb, state, bot, a):
    await state.set_state(ES.tournament_title)
    await cb.message.answer("Turnir nomini yuboring (80 belgigacha).", reply_markup=kb([b("❌ Bekor qilish", "es:home")]))


@action("format")
async def a_format(cb, state, bot, a):
    data = await state.get_data()
    title = data.get("tournament_title")
    if await state.get_state() != ES.tournament_title.state or a[0] not in E.FORMATS or not title:
        return "Sessiya tugagan. Qayta boshlang."
    await state.clear()       # ikki marta bosishda ikkinchi turnir yaratilmaydi
    tid = E.create_tournament(cb.from_user.id, title, game_format=a[0])
    await show(cb, manage_screen(tid, cb.from_user.id))


for _name, _screen in {"tournament": manage_screen, "view": public_screen, "register": register_screen,
                       "entries": entries_screen, "rounds": rounds_screen, "match": match_screen,
                       "team": team_screen, "members": members_screen}.items():
    def _make(screen):
        async def handler(cb, state, bot, a):
            await show(cb, screen(int(a[0]), cb.from_user.id))
        return handler
    ACTIONS[_name] = _make(_screen)


@action("teams")
async def a_teams(cb, state, bot, a):
    await show(cb, teams_screen(cb.from_user.id))


@action("tournaments")
async def a_tournaments(cb, state, bot, a):
    await show(cb, tournaments_screen(cb.from_user.id))


@action("browse")
async def a_browse(cb, state, bot, a):
    await show(cb, browse_screen())


@action("profile")
async def a_profile(cb, state, bot, a):
    await show(cb, profile_screen(cb.from_user.id))


@action("fa")
async def a_fa(cb, state, bot, a):
    await show(cb, fa_screen(E.search_free_agents()))


@action("top")
async def a_top(cb, state, bot, a):
    await show(cb, top_screen(a[0]))


@action("lb")
async def a_lb(cb, state, bot, a):
    await show(cb, lb_screen(int(a[0]), a[1], cb.from_user.id))


@action("history")
async def a_history(cb, state, bot, a):
    tid = int(a[0])
    E.owned_tournament(tid, cb.from_user.id)
    lines = [f"{e['created_at'][5:16]} · {e['action']} · <code>{e['actor_id']}</code>"
             for e in E.events("tournament", tid, 25)]
    await show(cb, ("<b>🕓 Turnir tarixi (UTC)</b>\n\n" + "\n".join(lines),
                    kb([b("⬅️ Turnir", f"es:tournament:{tid}")])))


@action("status")
async def a_status(cb, state, bot, a):
    tid, status, uid = int(a[0]), a[1], cb.from_user.id
    owner = E.owned_tournament(tid, uid)["owner_id"]
    E.transition_tournament(tid, uid, status)
    _audit_override(uid, owner, "es_status_" + status, "es_tournament", tid)
    await show(cb, manage_screen(tid, uid))


@action("cancel")
async def a_cancel(cb, state, bot, a):
    tid = int(a[0])
    E.owned_tournament(tid, cb.from_user.id)
    await show(cb, ("Turnirni bekor qilasizmi? Bu qaytarilmaydi.",
                    kb([b("✅ Ha, bekor qilish", f"es:status:{tid}:cancelled"), b("Yo'q", f"es:tournament:{tid}")])))


@action("sched")
async def a_sched(cb, state, bot, a):
    tid = int(a[0])
    E.owned_tournament(tid, cb.from_user.id)
    await ask(cb, state, "sched", "Bitta qatorda yuboring:\n<code>Xarita; boshlanish; ro'yxat muddati; slot soni</code>\n"
              "Masalan: <code>Erangel; 10.01.2027 18:00; 10.01.2027 17:00; 25</code> (Toshkent vaqti)",
              f"es:tournament:{tid}", tid=tid)


@action("rules")
async def a_rules(cb, state, bot, a):
    tid = int(a[0])
    E.owned_tournament(tid, cb.from_user.id)
    await ask(cb, state, "rules", "O'rin ochkolari va kill ochkosi:\n<code>10,6,5,4,3,2,1,1; 1</code>",
              f"es:tournament:{tid}", tid=tid)


@action("solo")
async def a_solo(cb, state, bot, a):
    tid, uid = int(a[0]), cb.from_user.id
    if not E.get_profile(uid):
        await ask(cb, state, "solo_nick", "PUBG nickname yuboring:", f"es:view:{tid}", tid=tid)
        return
    E.register_solo(tid, uid)
    await show(cb, public_screen(tid, uid))
    return "Siz turnirga yozildingiz"


@action("register_team")
async def a_register_team(cb, state, bot, a):
    E.register_team(int(a[0]), int(a[1]), cb.from_user.id)
    await show(cb, public_screen(int(a[0]), cb.from_user.id))
    return "Jamoa turnirga qo'shildi"


@action("wl")
async def a_wl(cb, state, bot, a):
    E.join_waitlist(int(a[0]), int(a[1]), cb.from_user.id)
    await show(cb, public_screen(int(a[0]), cb.from_user.id))
    return "Jamoa kutish ro'yxatiga qo'shildi"


@action("checkin")
async def a_checkin(cb, state, bot, a):
    E.check_in_team(int(a[0]), int(a[1]), cb.from_user.id)
    await show(cb, public_screen(int(a[0]), cb.from_user.id))
    return "Check-in tasdiqlandi"


@action("withdraw")
async def a_withdraw(cb, state, bot, a):
    E.withdraw_entry(int(a[0]), int(a[1]), cb.from_user.id)
    await show(cb, public_screen(int(a[0]), cb.from_user.id))
    return "Jamoa turnirdan chiqdi"


@action("promote")
async def a_promote(cb, state, bot, a):
    tid = int(a[0])
    team_id = E.promote_waitlist(tid, cb.from_user.id)
    await show(cb, entries_screen(tid, cb.from_user.id))
    if not team_id:
        return "Navbatda yaroqli jamoa yo'q"
    try:
        await bot.send_message(E.get_team(team_id)["owner_id"],
                               f"⬆️ Jamoangiz kutish ro'yxatidan turnirga qabul qilindi (#{tid}).")
    except Exception:
        logging.info("waitlist xabari yuborilmadi (team %s)", team_id)
    return "Jamoa qabul qilindi"


@action("noshow")
async def a_noshow(cb, state, bot, a):
    E.mark_no_show(int(a[0]), int(a[1]), cb.from_user.id)
    await show(cb, entries_screen(int(a[0]), cb.from_user.id))


@action("lock")
async def a_lock(cb, state, bot, a):
    tid, uid = int(a[0]), cb.from_user.id
    E.owned_tournament(tid, uid)
    failed = []
    for e in E.entries(tid):
        if e["status"] in ("registered", "checked_in"):
            try:
                E.lock_roster(tid, e["team_id"], uid)
            except ValueError as exc:
                failed.append(f"{e['name']}: {exc}")
    await show(cb, manage_screen(tid, uid))
    return ("Lock qilinmadi: " + "; ".join(failed))[:190] if failed else "Turnir rosterlari lock qilindi"


@action("addround")
async def a_addround(cb, state, bot, a):
    tid = int(a[0])
    no = max([r["round_no"] for r in E.rounds(tid)], default=0) + 1
    E.create_round(tid, cb.from_user.id, no, f"Round {no}")
    await show(cb, rounds_screen(tid, cb.from_user.id))


@action("addmatch")
async def a_addmatch(cb, state, bot, a):
    rid = int(a[0])
    r = E.conn.execute("SELECT tournament_id FROM es_tournament_rounds WHERE id=?", (rid,)).fetchone()
    if not r:
        return "Round topilmadi"
    no = E.conn.execute("SELECT COALESCE(MAX(match_no),0)+1 FROM es_round_matches WHERE round_id=?", (rid,)).fetchone()[0]
    mid = E.create_round_match(rid, cb.from_user.id, no, map_name=E.get_tournament(r["tournament_id"])["map_name"])
    await show(cb, match_screen(mid, cb.from_user.id))


@action("assign")
async def a_assign(cb, state, bot, a):
    n = E.auto_assign_slots(int(a[0]), cb.from_user.id)
    await show(cb, match_screen(int(a[0]), cb.from_user.id))
    return f"{n} ta jamoaga slot berildi" if n else "Yangi check-in qilgan jamoa yo'q"


@action("room")
async def a_room(cb, state, bot, a):
    mid = int(a[0])
    R._need_manager(mid, cb.from_user.id)
    await ask(cb, state, "room", "<code>ROOM_ID PAROL</code> yuboring:", f"es:match:{mid}", mid=mid)


@action("myroom")
async def a_myroom(cb, state, bot, a):
    info = E.my_room(int(a[0]), cb.from_user.id)
    if not info["room_id"]:
        return "Room ID hali kiritilmagan"
    await cb.message.answer(f"🔑 Room ID: <code>{escape(info['room_id'])}</code>\n"
                            f"Parol: <code>{escape(info['password'])}</code>\nSlot: {info['slot'] or '—'}")


@action("result")
async def a_result(cb, state, bot, a):
    mid = int(a[0])
    R._need_manager(mid, cb.from_user.id)
    await ask(cb, state, "result", R.FORMAT_HELP, f"es:match:{mid}", mid=mid)


async def _decide(cb, a, approve: bool):
    mid, uid = int(a[0]), cb.from_user.id
    owner = R._need_manager(mid, uid)["owner_id"]
    R.decide_result(mid, uid, int(a[1]), approve)
    _audit_override(uid, owner, "es_result_" + ("approve" if approve else "reject"), "es_match", mid)
    await show(cb, match_screen(mid, uid))


@action("approve")
async def a_approve(cb, state, bot, a):
    await _decide(cb, a, True)


@action("reject")
async def a_reject(cb, state, bot, a):
    await _decide(cb, a, False)


@action("new_team")
async def a_new_team(cb, state, bot, a):
    await state.set_state(ES.team_name)
    await cb.message.answer("Jamoa nomini yuboring (48 belgigacha).", reply_markup=kb([b("❌ Bekor qilish", "es:teams")]))


@action("add_member")
async def a_add_member(cb, state, bot, a):
    team_id, role = int(a[0]), a[1]
    E.owned_team(team_id, cb.from_user.id)
    await state.set_state(ES.member_nick)
    await state.update_data(team_id=team_id, member_role=role)
    await cb.message.answer("O'yinchi PUBG nickname'ini yuboring.\nStatistika o'yinchining profiliga bog'lanishi uchun "
                            "taklif havolasidan foydalaning.", reply_markup=kb([b("❌ Bekor qilish", f"es:team:{team_id}")]))


@action("me_captain")
async def a_me_captain(cb, state, bot, a):
    team_id, uid = int(a[0]), cb.from_user.id
    team = E.owned_team(team_id, uid)
    if team["owner_id"] != uid:
        return "Faqat jamoa egasi"
    prof = E.get_profile(uid)
    if not prof:
        await ask(cb, state, "cap_nick", "PUBG nickname yuboring:", f"es:team:{team_id}", team_id=team_id)
        return
    _add_self_captain(team_id, uid, prof["nickname"])
    await show(cb, team_screen(team_id, uid))


def _add_self_captain(team_id: int, uid: int, nickname: str) -> None:
    role = "captain" if not any(m["role"] == "captain" for m in E.members(team_id)) else "player"
    member_id = E.add_member(team_id, uid, nickname, user_id=uid, role=role)
    if role != "captain":
        E.set_captain(team_id, member_id, uid)


@action("cap")
async def a_cap(cb, state, bot, a):
    E.set_captain(int(a[0]), int(a[1]), cb.from_user.id)
    await show(cb, team_screen(int(a[0]), cb.from_user.id))


@action("rm")
async def a_rm(cb, state, bot, a):
    E.remove_member(int(a[0]), int(a[1]), cb.from_user.id)
    await show(cb, members_screen(int(a[0]), cb.from_user.id))


@action("leave")
async def a_leave(cb, state, bot, a):
    await show(cb, ("Jamoadan chiqasizmi?", kb([b("✅ Ha", f"es:leave_ok:{int(a[0])}"), b("Yo'q", f"es:team:{int(a[0])}")])))


@action("leave_ok")
async def a_leave_ok(cb, state, bot, a):
    E.leave_team(int(a[0]), cb.from_user.id)
    await show(cb, teams_screen(cb.from_user.id))


@action("invite")
async def a_invite(cb, state, bot, a):
    code = E.create_invite(int(a[0]), cb.from_user.id, max_uses=3)
    link = f"\nHavola: https://t.me/{botinfo.username}?start=tm_{code}" if botinfo.username else ""
    await cb.message.answer(f"🔗 Jamoaga taklif kodi: <code>{escape(code)}</code>{link}\n\n"
                            "7 kun amal qiladi, 3 kishigacha.")


@action("tag")
async def a_tag(cb, state, bot, a):
    E.owned_team(int(a[0]), cb.from_user.id)
    await ask(cb, state, "tag", "Jamoa tagini yuboring (8 belgigacha):", f"es:team:{int(a[0])}", team_id=int(a[0]))


@action("logo")
async def a_logo(cb, state, bot, a):
    E.owned_team(int(a[0]), cb.from_user.id)
    await state.set_state(ES.logo)
    await state.update_data(team_id=int(a[0]))
    await cb.message.answer("Logo rasmini yuboring.", reply_markup=kb([b("❌ Bekor qilish", f"es:team:{int(a[0])}")]))


@action("showlogo")
async def a_showlogo(cb, state, bot, a):
    team, _, _ = _team_access(int(a[0]), cb.from_user.id)
    await cb.message.answer_photo(team["logo_file_id"], caption=escape(team["name"]))


@action("transfers")
async def a_transfers(cb, state, bot, a):
    team, _, _ = _team_access(int(a[0]), cb.from_user.id)
    label = {"joined": "➕", "left": "🚪", "removed": "🗑"}
    lines = [f"{x['created_at'][:10]} {label.get(x['action'], x['action'])} {escape(x['nickname'])}"
             for x in E.transfers(team["id"])]
    await show(cb, ("<b>🔁 Transfer tarixi</b>\n\n" + ("\n".join(lines) or "Yo'q."),
                    kb([b("⬅️ Jamoa", f"es:team:{team['id']}")])))


@action("nick")
async def a_nick(cb, state, bot, a):
    await ask(cb, state, "nick", "PUBG nickname yuboring:", "es:profile")


@action("fa_new")
async def a_fa_new(cb, state, bot, a):
    await ask(cb, state, "fa", "<code>nickname; rol; til; ha</code> (oxirgisi aloqa roziligi: ha/yo'q)", "es:fa")


@action("inv")
async def a_inv(cb, state, bot, a):
    kind, code, uid = a[0], a[1], cb.from_user.id
    if kind == "d":
        E.decline_invite(code, uid)
        await show(cb, ("Taklif rad etildi.", kb(HOME_ROW)))
        return
    prof = E.get_profile(uid)
    if not prof:
        E.invite_info(code, uid)
        await ask(cb, state, "inv_nick", "PUBG nickname yuboring:", "es:home", code=code)
        return
    E.accept_invite(code, uid, prof["nickname"])
    await show(cb, ("✅ Siz jamoa tarkibiga qo'shildingiz.", kb([b("👥 Jamoalarim", "es:teams")], HOME_ROW)))


async def open_invite(message: Message, code: str, uid: int) -> None:
    """/start tm_<code> havolasi (reg_ui chaqiradi)."""
    try:
        team = E.invite_info(code, uid)
    except Exception as exc:
        await message.answer(escape(_err(exc)))
        return
    await message.answer(f"👥 <b>{escape(team['name'])}</b> jamoasiga taklif qilindingiz.",
                         reply_markup=kb([b("✅ Qabul qilish", f"es:inv:a:{code}"), b("❌ Rad etish", f"es:inv:d:{code}")]))


# ---------- matnli kiritishlar ----------

@router.message(Command("esports"))
async def esports_home(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(home_text(), reply_markup=home_kb())


@router.message(StateFilter(ES.tournament_title), TEXT)
async def tournament_title(message: Message, state: FSMContext):
    title = " ".join((message.text or "").split())
    if not title or len(title) > 80:
        await message.answer("Turnir nomi 1-80 belgi bo'lishi kerak. Qayta yuboring.")
        return
    await state.update_data(tournament_title=title)
    await message.answer("O'yin formatini tanlang:", reply_markup=kb(
        [b("SOLO", "es:format:solo"), b("DUO", "es:format:duo"), b("SQUAD", "es:format:squad")],
        [b("❌ Bekor qilish", "es:home")]))


@router.message(StateFilter(ES.team_name), TEXT)
async def team_name(message: Message, state: FSMContext):
    try:
        team_id = E.create_team(message.from_user.id, message.text or "")
    except Exception as exc:
        await message.answer(f"Jamoa yaratilmadi: {escape(_err(exc))}")
        return
    await state.clear()
    text, markup = team_screen(team_id, message.from_user.id)
    await message.answer("✅ Jamoa yaratildi.\n\n" + text, reply_markup=markup)


@router.message(StateFilter(ES.member_nick), TEXT)
async def add_member_nick(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        E.add_member(data["team_id"], message.from_user.id, message.text or "", role=data["member_role"])
    except Exception as exc:
        await message.answer(f"Qo'shib bo'lmadi: {escape(_err(exc))}. Qayta yuboring yoki /esports bosing.")
        return
    await state.clear()
    await message.answer("✅ O'yinchi jamoa tarkibiga qo'shildi.", reply_markup=kb(
        [b("👥 Tarkibni ko'rish", f"es:team:{data['team_id']}")], HOME_ROW))


@router.message(StateFilter(ES.logo), F.photo)
async def team_logo(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        E.set_team_logo(data["team_id"], message.from_user.id, message.photo[-1].file_id)
    except Exception as exc:
        await message.answer(escape(_err(exc)))
        return
    await state.clear()
    await message.answer("✅ Logo saqlandi.", reply_markup=kb([b("👥 Jamoa", f"es:team:{data['team_id']}")]))


def apply_value(uid: int, data: dict, text: str) -> str:
    """Matnli qiymatni qo'llaydi; muvaffaqiyat xabarini qaytaradi."""
    kind = data["kind"]
    if kind == "sched":
        p = [x.strip() for x in text.split(";")]
        if len(p) != 4 or not p[3].isdigit():
            raise ValueError("Format: Xarita; boshlanish; muddat; slot soni")
        E.update_tournament_schedule(data["tid"], uid, map_name=p[0], starts_at=E.parse_when(p[1]),
                                     registration_deadline=E.parse_when(p[2]), max_teams=int(p[3]))
    elif kind == "rules":
        place, _, kill = text.partition(";")
        try:
            rules = {"place": [int(x) for x in place.split(",")], "kill": int(kill)}
        except ValueError:
            raise ValueError("Format: 10,6,5,4,3,2,1,1; 1")
        E.set_rules(data["tid"], uid, rules)
    elif kind == "room":
        room, _, pw = text.strip().partition(" ")
        E.set_room(data["mid"], uid, room, pw.strip())
    elif kind == "result":
        rows, mvp = R.parse_result_text(data["mid"], text)
        R.submit_result(data["mid"], uid, rows, mvp)
        return "✅ Natija saqlandi. Reytingga kirishi uchun matchni ochib tasdiqlang."
    elif kind == "tag":
        E.set_team_tag(data["team_id"], uid, text)
    elif kind == "nick":
        E.set_profile(uid, text)
    elif kind == "solo_nick":
        E.set_profile(uid, text)
        E.register_solo(data["tid"], uid)
        return "✅ Siz turnirga yozildingiz."
    elif kind == "cap_nick":
        E.set_profile(uid, text)
        _add_self_captain(data["team_id"], uid, E.get_profile(uid)["nickname"])
    elif kind == "inv_nick":
        E.set_profile(uid, text)
        E.accept_invite(data["code"], uid, text)
        return "✅ Siz jamoa tarkibiga qo'shildingiz."
    elif kind == "fa":
        p = [x.strip() for x in text.split(";")]
        if len(p) != 4:
            raise ValueError("Format: nickname; rol; til; ha")
        E.free_agent_register(uid, p[0], position=p[1], language=p[2], contact_consent=p[3].lower() in {"ha", "yes"})
    else:
        raise ValueError("Sessiya tugagan. /esports bosing.")
    return "✅ Saqlandi."


@router.message(StateFilter(ES.value), TEXT)
async def got_value(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        done = apply_value(message.from_user.id, data, message.text)
    except Exception as exc:
        await message.answer(escape(_err(exc)))
        return
    await state.clear()
    await message.answer(done, reply_markup=kb([b("⬅️ Davom etish", data.get("back", "es:home"))]))


# ---------- buyruqlar (V11 bilan mos) ----------

async def _run(message: Message, fn, ok: str, fail: str) -> None:
    try:
        result = fn()
    except Exception as exc:
        await message.answer(f"{fail}: {escape(_err(exc))}")
    else:
        await message.answer(ok.format(result))


def _args(command: CommandObject, n: int, digits: int, maxsplit: int = -1):
    parts = (command.args or "").split(maxsplit=maxsplit)
    return parts if len(parts) >= n and all(x.isdigit() for x in parts[:digits]) else None


@router.message(Command("jointeam"))
async def join_team_cmd(message: Message, command: CommandObject):
    p = (command.args or "").split(maxsplit=1)
    if len(p) != 2:
        await message.answer("Format: <code>/jointeam INVITE_CODE PUBG_NICKNAME</code>")
        return
    await _run(message, lambda: E.accept_invite(p[0], message.from_user.id, p[1]),
               "✅ Siz jamoa tarkibiga qo'shildingiz.", "Taklif qabul qilinmadi")


@router.message(Command("join_tournament"))
async def join_tournament_cmd(message: Message, command: CommandObject):
    p = _args(command, 2, 2)
    if not p:
        await message.answer("Format: <code>/join_tournament TOURNAMENT_ID TEAM_ID</code>")
        return
    await _run(message, lambda: E.register_team(int(p[0]), int(p[1]), message.from_user.id),
               "✅ Jamoa turnirga ro'yxatdan o'tdi.", "Ro'yxatdan o'tmadi")


@router.message(Command("freeagent"))
async def free_agent_cmd(message: Message, command: CommandObject):
    p = (command.args or "").split()
    if len(p) < 3:
        await message.answer("Format: <code>/freeagent PUBG_NICK ROLE LANGUAGE [consent_yes]</code>\n"
                             "Masalan: <code>/freeagent Bunyot IGL Uzbek yes</code>")
        return
    consent = len(p) > 3 and p[3].lower() in {"yes", "ha", "1"}
    await _run(message, lambda: E.free_agent_register(message.from_user.id, p[0], position=p[1], language=p[2],
                                                      contact_consent=consent),
               "✅ Free Agent profilingiz saqlandi. Aloqa roziligi: " + ("berilgan" if consent else "berilmagan"),
               "Saqlanmadi")


@router.message(Command("freeagents"))
async def free_agents_cmd(message: Message, command: CommandObject):
    p = (command.args or "").split(maxsplit=1)
    text, markup = fa_screen(E.search_free_agents(position=p[0] if p else None, language=p[1] if len(p) > 1 else None))
    await message.answer(text, reply_markup=markup)


@router.message(Command("es_checkin"))
async def checkin_cmd(message: Message, command: CommandObject):
    p = _args(command, 2, 2)
    if not p:
        await message.answer("Format: <code>/es_checkin TOURNAMENT_ID TEAM_ID</code>")
        return
    await _run(message, lambda: E.check_in_team(int(p[0]), int(p[1]), message.from_user.id),
               "✅ Check-in tasdiqlandi.", "Check-in bajarilmadi")


@router.message(Command("es_waitlist"))
async def waitlist_cmd(message: Message, command: CommandObject):
    p = _args(command, 2, 2)
    if not p:
        await message.answer("Format: <code>/es_waitlist TOURNAMENT_ID TEAM_ID</code>")
        return
    await _run(message, lambda: E.join_waitlist(int(p[0]), int(p[1]), message.from_user.id),
               "⏳ Jamoa kutish ro'yxatiga qo'shildi. Navbat yozuvi: {}", "Kutish ro'yxatiga qo'shilmadi")


@router.message(Command("es_room"))
async def room_assign_cmd(message: Message, command: CommandObject):
    p = _args(command, 3, 3, 4)
    if not p:
        await message.answer("Format: <code>/es_room MATCH_ID TEAM_ID SLOT [ROOM_ID] [PASSWORD]</code>")
        return
    await _run(message, lambda: E.assign_room_slot(int(p[0]), int(p[1]), int(p[2]), message.from_user.id,
                                                   room_id=p[3] if len(p) > 3 else "",
                                                   room_password=p[4] if len(p) > 4 else ""),
               "✅ Room slot biriktirildi.", "Room slot berilmadi")


@router.message(Command("es_schedule"))
async def schedule_cmd(message: Message, command: CommandObject):
    p = (command.args or "").split(maxsplit=4)
    if len(p) != 5 or not p[0].isdigit() or not p[4].isdigit():
        await message.answer("Format: <code>/es_schedule TOURNAMENT_ID MAP START_ISO DEADLINE_ISO MAX_TEAMS</code>\n"
                             "Masalan: <code>/es_schedule 12 Erangel 2027-01-10T18:00:00+05:00 "
                             "2027-01-10T17:00:00+05:00 25</code>")
        return
    await _run(message, lambda: E.update_tournament_schedule(
        int(p[0]), message.from_user.id, map_name=p[1], starts_at=E.parse_when(p[2]),
        registration_deadline=E.parse_when(p[3]), max_teams=int(p[4])),
        "✅ Turnir jadvali yangilandi (Asia/Tashkent).", "Jadval yangilanmadi")


@router.message(Command("es_round"))
async def create_round_cmd(message: Message, command: CommandObject):
    p = _args(command, 2, 2, 2)
    if not p:
        await message.answer("Format: <code>/es_round TOURNAMENT_ID ROUND_NO [TITLE]</code>")
        return
    await _run(message, lambda: E.create_round(int(p[0]), message.from_user.id, int(p[1]),
                                               p[2] if len(p) > 2 else ""),
               "✅ Round yaratildi. ID: <code>{}</code>", "Round yaratilmadi")


@router.message(Command("es_match"))
async def create_match_cmd(message: Message, command: CommandObject):
    p = _args(command, 2, 2, 3)
    if not p:
        await message.answer("Format: <code>/es_match ROUND_ID MATCH_NO [MAP] [START_ISO]</code>")
        return
    await _run(message, lambda: E.create_round_match(int(p[0]), message.from_user.id, int(p[1]),
                                                     map_name=p[2] if len(p) > 2 else "Erangel",
                                                     starts_at=p[3] if len(p) > 3 else None),
               "✅ Match yaratildi. ID: <code>{}</code>", "Match yaratilmadi")


@router.message(Command("es_noshow"))
async def no_show_cmd(message: Message, command: CommandObject):
    p = _args(command, 2, 2)
    if not p:
        await message.answer("Format: <code>/es_noshow TOURNAMENT_ID TEAM_ID</code>")
        return
    await _run(message, lambda: E.mark_no_show(int(p[0]), int(p[1]), message.from_user.id),
               "⚠️ Jamoa no-show deb belgilandi.", "No-show belgilanmadi")
