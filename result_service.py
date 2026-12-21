"""Screenshot natijalarini hisoblash va boshqarish (aiogram/OpenCV'ga bog'liq emas -> alohida sinash mumkin).

Oqim:
    pages (OCR) --merge--> build_preview() --> pv (preview, JSON-ga mos dict)
    pv ustida edit_* amallari  ->  refresh()  ->  issues
    format_report(pv, ctx) -> hostga ko'rsatiladigan matn
    commit_data(pv, ctx)   -> ptsdb.commit_match uchun ma'lumot (faqat host tasdiqlagach yoziladi)

`ctx` - turnirning joriy holati (jamoalar, tasdiqlangan roster, boshqa matchlar, reglament).
Tasdiqlanmaguncha hech narsa asosiy jadvallarga yozilmaydi.
"""
from __future__ import annotations

import copy
from html import escape as _escape

import ptscalc
import result_matcher as M
import result_parser as P

MAX_SLOT = ptscalc.MAX_SLOT


def escape(s, quote=False):
    return _escape(str(s), quote=quote)


# ---------------------------------------------------------------------------------------------
# kontekst (turnir holati)
# ---------------------------------------------------------------------------------------------

def make_ctx(teams, roster, results, players, adjusts, rules, mnum, replace_num=None, title="", host=""):
    """Sof ma'lumotdan kontekst. results/players da almashtiriladigan match (replace_num) olib tashlanadi."""
    teams = [dict(t) for t in teams]
    results = [dict(r) for r in results if replace_num is None or r["num"] != replace_num]
    return {
        "teams": teams,
        "by_slot": {t["slot"]: t for t in teams},
        "roster": {int(k): list(v) for k, v in roster.items()},
        "results": results,
        "players": [tuple(p) for p in players],      # [(num, slot, name, kills)] almashtiriladiganidan tashqari
        "adjusts": [dict(a) for a in adjusts],
        "rules": rules,
        "mnum": mnum,
        "title": title,
        "host": host,
    }


def load_ctx(tid: int, mnum: int | None = None, replace_mid: int | None = None) -> dict:
    """DB'dan kontekst (ptsdb faqat shu yerda import qilinadi)."""
    import ptsdb
    t = ptsdb.get_tournament(tid)
    replace_num = None
    if replace_mid:
        m = ptsdb.get_match(replace_mid)
        if m and m["tid"] == tid:
            replace_num = m["num"]
            mnum = m["num"]
    if mnum is None:
        mnum = ptsdb.next_match_num(tid)
    players = [(r["num"], r["slot"], r["name"], r["kills"]) for r in
               ptsdb.conn.execute("SELECT num, slot, name, kills FROM t_players WHERE tid=?", (tid,))
               if replace_num is None or r["num"] != replace_num]
    return make_ctx(ptsdb.teams(tid), ptsdb.get_roster(tid), ptsdb.all_results(tid), players,
                    ptsdb.adjusts(tid), ptsdb._rules(tid), mnum, replace_num,
                    t["title"] if t else "", t["host"] if t else "")


# ---------------------------------------------------------------------------------------------
# preview qurish
# ---------------------------------------------------------------------------------------------

def _roster_for_matching(roster_db: dict, roster_scr: dict) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for slot in set(roster_db) | set(roster_scr):
        out[slot] = M.dedupe_names(list(roster_db.get(slot, [])) + list(roster_scr.get(slot, [])), 0.9)
    return out


def _canonicalize(players: list[dict], confirmed_names: list[str]) -> None:
    """Natijadagi nikni tasdiqlangan (host ko'rgan) roster nikiga almashtiradi (original yozuv saqlanadi)."""
    pool = list(confirmed_names)
    scored = []
    for i, p in enumerate(players):
        for j, n in enumerate(pool):
            scored.append((M.nick_sim(p["name"], n), i, j))
    scored.sort(reverse=True)
    done_p, done_n = set(), set()
    for s, i, j in scored:
        if s < 0.80 or i in done_p or j in done_n:
            continue
        done_p.add(i)
        done_n.add(j)
        players[i]["name"] = pool[j]
        players[i]["canon"] = True


def build_preview(pages: list[dict], ctx: dict, replace_mid: int | None = None) -> dict:
    parsed = P.merge_pages(pages)
    roster_db = ctx["roster"]
    roster_scr: dict[int, list[str]] = {}
    unslotted = []
    for b in parsed["roster"]:
        names = [p["name"] for p in b["players"]]
        if b["slot"] is not None:
            roster_scr[b["slot"]] = names
        else:
            unslotted.append(names)
    if unslotted:   # raqami o'qilmagan roster bloklarini oldingi tasdiqlangan roster orqali aniqlaymiz
        known = _roster_for_matching(roster_db, roster_scr)
        for names, (slot, _) in zip(unslotted, M.assign_slots(unslotted, known)):
            if slot is not None and slot not in roster_scr:
                roster_scr[slot] = names
    roster_all = _roster_for_matching(roster_db, roster_scr)

    teams = parsed["teams"]
    assigned = M.assign_slots([[p["name"] for p in t["players"]] for t in teams], roster_all)
    pv_teams = []
    for t, (slot, cands) in zip(teams, assigned):
        players = [dict(p, canon=False) for p in t["players"]]
        if slot is not None and roster_db.get(slot):
            _canonicalize(players, roster_db[slot])
        pv_teams.append({
            "place": t["place"], "place_ok": t["place_ok"], "slot": slot, "slot_auto": slot is not None,
            "slot_cands": [[s, round(sc, 2)] for s, sc in cands], "players": players,
            "crown": t.get("crown", False),
        })
    pv = {
        "tid": None, "mnum": ctx["mnum"], "replace_mid": replace_mid, "teams": pv_teams,
        "warnings": list(parsed["warnings"]), "stats": parsed["stats"], "roster_new": roster_scr,
        "no_roster": not roster_all,
    }
    if pv["no_roster"]:
        pv["warnings"].append("Roster (slotlar) topilmadi: jamoa slotlarini «Tahrirlash» orqali tanlang.")
    refresh(pv, ctx)
    return pv


# ---------------------------------------------------------------------------------------------
# tekshiruv
# ---------------------------------------------------------------------------------------------

def team_kills(t: dict) -> int | None:
    ks = [p["kills"] for p in t["players"]]
    if not ks or any(k is None for k in ks):
        return None
    return sum(ks)


def refresh(pv: dict, ctx: dict) -> dict:
    """pv["issues"] ni qayta hisoblaydi: [{sev:'err'|'warn', team:int|None, msg}]."""
    issues = []
    teams = pv["teams"]
    seen_slot: dict[int, int] = {}
    seen_place: dict[int, int] = {}
    for i, t in enumerate(teams):
        tag = f"Top {t['place']}" if t["place"] else f"#{i + 1}"
        if not t["players"]:
            issues.append({"sev": "err", "team": i, "msg": f"{tag}: o'yinchi yo'q"})
        if t["place"] is None:
            issues.append({"sev": "err", "team": i, "msg": f"{tag}: o'rin (placement) aniqlanmadi"})
        elif not 1 <= t["place"] <= 25:
            issues.append({"sev": "err", "team": i, "msg": f"{tag}: o'rin 1-25 oralig'ida emas"})
        else:
            if t["place"] in seen_place:
                issues.append({"sev": "err", "team": i, "msg": f"Top {t['place']} ikki jamoada takrorlandi"})
            seen_place[t["place"]] = i
            if not t.get("place_ok"):
                issues.append({"sev": "warn", "team": i, "msg": f"{tag}: o'rin raqami ishonchsiz - tekshiring"})
        if t["slot"] is None:
            cands = ", ".join(f"{s}" for s, _ in t["slot_cands"][:3])
            extra = f" (nomzodlar: {cands})" if cands else ""
            issues.append({"sev": "err", "team": i, "msg": f"{tag}: ❓ Aniqlanmadi — qo'lda tanlang{extra}"})
        else:
            if t["slot"] in seen_slot:
                issues.append({"sev": "err", "team": i, "msg": f"{t['slot']}-slot ikki jamoaga berilgan"})
            seen_slot[t["slot"]] = i
            if t["slot"] not in ctx["by_slot"]:
                issues.append({"sev": "err", "team": i,
                               "msg": f"{tag}: {t['slot']}-slot nomi turnirda kiritilmagan"})
        for j, p in enumerate(t["players"]):
            if p["kills"] is None:
                issues.append({"sev": "err", "team": i, "msg": f"{tag}: «{p['name']}» kill o'qilmadi"})
            elif not p["ok"]:
                issues.append({"sev": "warn", "team": i,
                               "msg": f"{tag}: «{p['name']}» kill={p['kills']} shubhali ({p.get('note') or 'tekshiring'})"})
            if p.get("conf", 100) < P.LOW_NAME_CONF and not p.get("canon") and not p.get("edited"):
                issues.append({"sev": "warn", "team": i, "msg": f"{tag}: «{p['name']}» nik shubhali"})
    places = sorted(seen_place)
    if places:
        gaps = [n for n in range(1, places[-1] + 1) if n not in seen_place]
        if gaps:
            issues.append({"sev": "warn", "team": None,
                           "msg": "Topilmagan o'rinlar: " + ", ".join(f"Top {g}" for g in gaps)})
    if not teams:
        issues.append({"sev": "err", "team": None, "msg": "Natija jamoalari topilmadi"})
    missing = [t for t in ctx["teams"] if t["slot"] not in seen_slot]
    if teams and missing and not pv.get("no_roster"):
        issues.append({"sev": "warn", "team": None,
                       "msg": "Rasmlarda ko'rinmagan jamoalar (bu matchda hisoblanmaydi): "
                              + ", ".join(f"{t['slot']}" for t in missing[:12])})
    pv["issues"] = issues
    return pv


def errors(pv: dict) -> list[dict]:
    return [x for x in pv.get("issues", []) if x["sev"] == "err"]


def ready(pv: dict) -> bool:
    return not errors(pv) and bool(pv["teams"])


# ---------------------------------------------------------------------------------------------
# tahrirlash amallari (pv ni o'zgartiradi, issues qayta hisoblanadi)
# ---------------------------------------------------------------------------------------------

def set_slot(pv, ctx, ti: int, slot: int | None):
    t = pv["teams"][ti]
    t["slot"], t["slot_auto"] = slot, False
    if slot is not None:                   # shu slotga tegishli tasdiqlangan nik bo'lsa moslab beramiz
        conf = ctx["roster"].get(slot)
        if conf:
            _canonicalize(t["players"], conf)
        for k, other in enumerate(pv["teams"]):
            if k != ti and other["slot"] == slot:
                other["slot"] = None     # slot bir jamoaga: ikkinchisi qayta tanlanadi
    return refresh(pv, ctx)


def set_place(pv, ctx, ti: int, place: int):
    t = pv["teams"][ti]
    for other in pv["teams"]:
        if other is not t and other["place"] == place:      # o'rinlarni almashtirib qo'yamiz
            other["place"], other["place_ok"] = t["place"], True
            break
    t["place"], t["place_ok"] = place, True
    t["crown"] = place == 1
    return refresh(pv, ctx)


def set_nick(pv, ctx, ti: int, pi: int, name: str):
    p = pv["teams"][ti]["players"][pi]
    p["name"], p["edited"], p["canon"] = M.clean_nick(name), True, False
    return refresh(pv, ctx)


def set_kills(pv, ctx, ti: int, pi: int, kills: int):
    p = pv["teams"][ti]["players"][pi]
    p["kills"], p["ok"], p["note"], p["edited"] = max(0, int(kills)), True, "", True
    return refresh(pv, ctx)


def add_player(pv, ctx, ti: int, name: str, kills: int):
    pv["teams"][ti]["players"].append({"name": M.clean_nick(name), "kills": max(0, int(kills)), "ok": True,
                                       "note": "", "conf": 100.0, "edited": True, "canon": False,
                                       "clipped": False})
    return refresh(pv, ctx)


def remove_player(pv, ctx, ti: int, pi: int):
    del pv["teams"][ti]["players"][pi]
    return refresh(pv, ctx)


def remove_team(pv, ctx, ti: int):
    del pv["teams"][ti]
    return refresh(pv, ctx)


# ---------------------------------------------------------------------------------------------
# hisob-kitob
# ---------------------------------------------------------------------------------------------

def match_table(pv: dict, ctx: dict) -> list[dict]:
    """Bu match bo'yicha jamoalar: place, slot, kills, pp, kp, tt (faqat to'liq ma'lumotlilar)."""
    rules = ctx["rules"]
    rows = []
    for i, t in enumerate(pv["teams"]):
        k = team_kills(t)
        if t["place"] is None or k is None:
            continue
        pp = ptscalc.place_points(t["place"], rules)
        kp = k * ptscalc.kill_point(rules)
        team = ctx["by_slot"].get(t["slot"]) if t["slot"] else None
        rows.append({"i": i, "place": t["place"], "slot": t["slot"], "name": team["name"] if team else "?",
                     "kills": k, "pp": pp, "kp": kp, "tt": pp + kp})
    rows.sort(key=lambda r: (r["place"], r["slot"] or 0))
    return rows


def entries(pv: dict, ctx: dict) -> list[tuple[int, int, int]]:
    out = []
    for t in pv["teams"]:
        team = ctx["by_slot"].get(t["slot"])
        out.append((team["id"], t["place"], team_kills(t)))
    return out


def player_rows(pv: dict) -> list[tuple[int, str, int]]:
    return [(t["slot"], p["name"], p["kills"]) for t in pv["teams"] for p in t["players"]]


def projected(pv: dict, ctx: dict) -> tuple[list[dict], list[dict]]:
    """(overall standings, top fraggers) - shu match tasdiqlangan deb faraz qilib; bazaga yozilmaydi."""
    results = list(ctx["results"])
    for t in pv["teams"]:
        team = ctx["by_slot"].get(t["slot"]) if t["slot"] else None
        k = team_kills(t)
        if team and t["place"] and k is not None:
            results.append({"num": ctx["mnum"], "team_id": team["id"], "place": t["place"], "kills": k})
    stand = ptscalc.standings(ctx["teams"], results, ctx["adjusts"], ctx["rules"])
    pos = {r["slot"]: r["pos"] for r in stand}
    allp = [(s, n, k) for (_, s, n, k) in ctx["players"]]
    allp += [(s, n, k) for s, n, k in player_rows(pv) if s is not None and k is not None]
    return stand, ptscalc.rank_fraggers(allp, pos, 5)


def merge_roster_names(old: list[str], new: list[str]) -> list[str]:
    out = list(new)
    for n in old:
        if len(out) >= 4:
            break
        if not any(M.nick_sim(n, m) >= 0.8 for m in out):
            out.append(n)
    return out[:4]


def commit_data(pv: dict, ctx: dict) -> dict:
    """ptsdb.commit_match uchun argumentlar. Faqat ready(pv) bo'lganda chaqiriladi."""
    if not ready(pv):
        raise ValueError("Preview tayyor emas: xatolar bor")
    roster = {}
    for t in pv["teams"]:
        names = [p["name"] for p in t["players"]]
        roster[t["slot"]] = merge_roster_names(ctx["roster"].get(t["slot"], []), names)
    return {"entries": entries(pv, ctx), "players": player_rows(pv), "roster": roster}


# ---------------------------------------------------------------------------------------------
# hisobot matni
# ---------------------------------------------------------------------------------------------

def _pre(lines: list[str]) -> str:
    return "<pre>" + escape("\n".join(lines)) + "</pre>"


def format_report(pv: dict, ctx: dict) -> list[str]:
    """Hostga preview: bir nechta xabar (har biri < 3800 belgi)."""
    n = pv["mnum"]
    msgs = []
    head = [f"📊 <b>FLOW HOST — MATCH {n:02d}</b>",
            "<i>Bu hali rasmiy natija emas: tasdiqlashdan oldingi ko'rinish.</i>", ""]
    rows = match_table(pv, ctx)
    lines = ["JAMOALAR NATIJASI", "Top Slot Kill PP KP TT"]
    for r in rows:
        lines.append(f"{r['place']:>3} {r['slot'] if r['slot'] is not None else '??':>4} {r['kills']:>4} "
                     f"{r['pp']:>2} {r['kp']:>2} {r['tt']:>2}")
    unresolved = [t for t in pv["teams"] if team_kills(t) is None or t["place"] is None]
    for t in unresolved:
        lines.append(f"{t['place'] or '??':>3} {t['slot'] if t['slot'] is not None else '??':>4}  — to'liq emas")
    stand, frag = projected(pv, ctx)
    msgs.append("\n".join(head) + _pre(lines))

    fl = ["🏆 <b>TOP 5 FRAGGERS (turnir bo'yicha)</b>"]
    for i, f in enumerate(frag, 1):
        fl.append(f"{i}. {escape(f['name'])} — {f['kills']} kill")
    if not frag:
        fl.append("Hali kill yo'q.")
    teams_txt = ["", "<b>O'YINCHILAR NATIJASI</b>"]
    for t in sorted(pv["teams"], key=lambda t: (t["place"] is None, t["place"] or 0)):
        lab = f"Slot {t['slot']:02d}" if t["slot"] is not None else "Slot ❓"
        pl = f"Top {t['place']}" if t["place"] else "Top ❓"
        teams_txt.append(f"\n<b>{pl} · {lab}</b>")
        for p in t["players"]:
            k = "❓" if p["kills"] is None else str(p["kills"])
            mark = " ⚠️" if (p["kills"] is None or not p["ok"]) else ""
            teams_txt.append(f"• {escape(p['name'])} — {k}{mark}")
    body = "\n".join(fl)
    chunk = body
    for line in teams_txt:
        if len(chunk) + len(line) + 1 > 3700:
            msgs.append(chunk)
            chunk = ""
        chunk += ("\n" if chunk else "") + line
    msgs.append(chunk)

    st = pv["stats"]
    sl = ["OVERALL STANDINGS (shu match bilan)", "POS TEAM            MP CD PP KP TT"]
    for r in stand[:25]:
        sl.append(f"{r['pos']:>3} {r['name'][:15]:<15} {r['mp']:>3} {r['cd']:>2} {r['pp']:>2} {r['kp']:>2} {r['tt']:>2}")
    ocr = [
        "", "<b>OCR TEKSHIRUVI</b>",
        f"• Screenshotlar: {st['screens']} ta (roster {st['rosters']}, natija {st['results']})",
        f"• Aniqlangan jamoalar: {st['teams']}",
        f"• Aniqlangan o'yinchilar: {st['players']}",
        f"• Shubhali niklar: {st['bad_names']}",
        f"• Shubhali kill qiymatlari: {st['bad_kills']}",
        f"• Takrorlangan screenshotlar: {st['duplicates']}",
    ]
    iss = pv.get("issues", [])
    if iss:
        ocr.append("\n<b>Tekshirish kerak:</b>")
        for x in iss[:14]:
            ocr.append(("⛔ " if x["sev"] == "err" else "⚠️ ") + escape(x["msg"], quote=False))
        if len(iss) > 14:
            ocr.append(f"… yana {len(iss) - 14} ta")
    for w in pv.get("warnings", [])[:6]:
        ocr.append("⚠️ " + escape(w, quote=False))
    ocr.append("\n" + ("✅ Hammasi tayyor — tasdiqlashingiz mumkin." if ready(pv)
                       else "⛔ Xatolar tuzatilmaguncha tasdiqlab bo'lmaydi."))
    msgs.append(_pre(sl) + "\n".join(ocr))
    return msgs


def clone(pv: dict) -> dict:
    return copy.deepcopy(pv)
