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

def make_ctx(teams, roster, results, players, adjusts, rules, mnum, replace_num=None, title="", host="",
             signatures=None):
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
        "signatures": {n: v for n, v in (signatures or {}).items() if n != replace_num},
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
                    t["title"] if t else "", t["host"] if t else "", ptsdb.match_signatures(tid))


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
    roster_db = ctx["roster"] if ctx.get("use_memory") else {}   # oldingi matchlar rosteri ishlatilmaydi (o'yinchilar almashadi)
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
    eliminate(pv, ctx)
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
                issues.append({"sev": "warn", "team": i, "ack": True,
                               "msg": f"{tag}: o'rin raqami ishonchsiz - tekshiring"})
        if len(t["players"]) > 4:
            issues.append({"sev": "err", "team": i,
                           "msg": f"{tag}: 4 tadan ko'p o'yinchi (takror o'qilgan bo'lishi mumkin) - ortiqchasini o'chiring"})
        if t.get("slot_guess") and t["slot"] is not None:
            issues.append({"sev": "warn", "team": i, "ack": True,
                           "msg": f"{tag}: {t['slot']}-slot qoldiq bo'yicha taxmin qilindi - tekshiring"})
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
                issues.append({"sev": "warn", "team": i, "ack": True,
                               "msg": f"{tag}: «{p['name']}» kill={p['kills']} shubhali ({p.get('note') or 'tekshiring'})"})
            if p.get("conf", 100) < P.LOW_NAME_CONF and not p.get("canon") and not p.get("edited"):
                issues.append({"sev": "warn", "team": i, "msg": f"{tag}: «{p['name']}» nik shubhali"})
    places = sorted(seen_place)
    if places:
        gaps = [n for n in range(1, places[-1] + 1) if n not in seen_place]
        if gaps:
            issues.append({"sev": "warn", "team": None, "ack": True,
                           "msg": "Topilmagan o'rinlar: " + ", ".join(f"Top {g}" for g in gaps)})
    if not teams:
        issues.append({"sev": "err", "team": None, "msg": "Natija jamoalari topilmadi"})
    missing = [t for t in ctx["teams"] if t["slot"] not in seen_slot]
    if teams and missing and not pv.get("no_roster"):
        issues.append({"sev": "warn", "team": None,
                       "msg": "Rasmlarda ko'rinmagan jamoalar (bu matchda hisoblanmaydi): "
                              + ", ".join(f"{t['slot']}" for t in missing[:12])})
    same = same_result(pv, ctx)
    if same is not None:
        issues.append({"sev": "warn", "team": None, "ack": True,
                       "msg": f"Bu natija Match {same} bilan aynan bir xil - takror screenshot emasmi?"})
    pv["issues"] = issues
    return pv


def same_result(pv: dict, ctx: dict) -> int | None:
    """Tasdiqlangan matchlardan biri bilan jamoa/o'rin/kill to'liq mos kelsa, uning raqami."""
    sig = []
    for t in pv["teams"]:
        team, k = ctx["by_slot"].get(t["slot"]), team_kills(t)
        if not team or t["place"] is None or k is None:
            return None
        sig.append((team["id"], t["place"], k))
    for num, other in sorted((ctx.get("signatures") or {}).items()):
        if sig and sorted(sig) == other:
            return num
    return None


def risks(pv: dict) -> list[str]:
    """Host alohida tasdiqlashi shart bo'lgan shubhali joylar."""
    return [x["msg"] for x in pv.get("issues", []) if x.get("ack")]


def risk_signature(pv: dict) -> str:
    """Tasdiq aynan ko'rilgan holatga tegishli: biror narsa o'zgarsa, qayta so'raladi."""
    import hashlib
    import json
    data = [risks(pv), [[t["slot"], t["place"], [p["kills"] for p in t["players"]]] for t in pv["teams"]]]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()[:16]


def errors(pv: dict) -> list[dict]:
    return [x for x in pv.get("issues", []) if x["sev"] == "err"]


def ready(pv: dict) -> bool:
    return not errors(pv) and bool(pv["teams"])


# ---------------------------------------------------------------------------------------------
# tahrirlash amallari (pv ni o'zgartiradi, issues qayta hisoblanadi)
# ---------------------------------------------------------------------------------------------

def set_slot(pv, ctx, ti: int, slot: int | None):
    t = pv["teams"][ti]
    t["slot"], t["slot_auto"], t["slot_guess"] = slot, False, False
    if slot is not None:                   # shu slotga tegishli tasdiqlangan nik bo'lsa moslab beramiz
        conf = ctx["roster"].get(slot) if ctx.get("use_memory") else None
        if conf:
            _canonicalize(t["players"], conf)
        for k, other in enumerate(pv["teams"]):
            if k != ti and other["slot"] == slot:
                other["slot"], other["slot_guess"] = None, False     # slot bir jamoaga: ikkinchisi qayta tanlanadi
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


def add_manual_team(pv, ctx, slot: int, place: int, kills: int):
    """Rasmdan o'qilmagan jamoani qo'lda qo'shish: faqat jamoa killi ma'lum (o'yinchilar bo'lmaydi).
    «manual» o'yinchi Top Fraggers ga kirmaydi, jamoa kiliga esa qo'shiladi."""
    pv["teams"].append({"place": int(place), "place_ok": True, "slot": int(slot), "slot_auto": False,
                        "slot_cands": [], "crown": False,
                        "players": [{"name": f"Jamoa {slot} (qo'lda)", "kills": max(0, int(kills)), "ok": True,
                                     "note": "", "conf": 100.0, "edited": True, "canon": False,
                                     "clipped": False, "manual": True}]})
    return refresh(pv, ctx)


def free_slots(pv, ctx) -> list[dict]:
    used = {t["slot"] for t in pv["teams"] if t["slot"] is not None}
    return [t for t in ctx["teams"] if t["slot"] not in used]


def eliminate(pv, ctx) -> None:
    """Bitta jamoa slotsiz va bitta slot bo'sh qolsa - ikkalasi bir-biriga tegishli."""
    un = [t for t in pv["teams"] if t["slot"] is None]
    fr = free_slots(pv, ctx)
    if len(un) == 1 and len(fr) == 1 and not pv.get("no_roster"):
        un[0]["slot"], un[0]["slot_auto"], un[0]["slot_guess"] = fr[0]["slot"], True, True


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
    return [(t["slot"], p["name"], p["kills"]) for t in pv["teams"] for p in t["players"] if not p.get("manual")]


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
        names = [p["name"] for p in t["players"] if not p.get("manual")]   # "Jamoa 5 (qo'lda)" rosterga tushmasin
        if names:
            roster[t["slot"]] = names
    return {"entries": entries(pv, ctx), "players": player_rows(pv), "roster": roster}


# ---------------------------------------------------------------------------------------------
# hisobot matni
# ---------------------------------------------------------------------------------------------

def _pre(lines: list[str]) -> str:
    return "<pre>" + escape("\n".join(lines)) + "</pre>"


def _team_name(ctx, slot):
    t = ctx["by_slot"].get(slot) if slot is not None else None
    return t["name"] if t else None


def problems(pv: dict, ctx: dict) -> list[str]:
    """Qisqa muammolar ro'yxati (guruhlangan)."""
    out = []
    no_slot = [t for t in pv["teams"] if t["slot"] is None]
    if no_slot:
        out.append("⛔ Slot aniqlanmagan: " + ", ".join(f"Top {t['place'] or '?'}" for t in no_slot))
    for x in pv.get("issues", []):
        if x["sev"] == "err" and "Aniqlanmadi" not in x["msg"]:
            out.append("⛔ " + escape(x["msg"]))
    bad_n = sum(1 for x in pv.get("issues", []) if "nik shubhali" in x["msg"])
    bad_k = sum(1 for x in pv.get("issues", []) if "shubhali (" in x["msg"])
    if bad_k:
        out.append(f"⚠️ Shubhali kill: {bad_k} ta")
    if bad_n:
        out.append(f"⚠️ Shubhali nik: {bad_n} ta (kill va jamoa to'g'ri bo'lsa, tasdiqlash mumkin)")
    gaps = [x["msg"] for x in pv.get("issues", []) if x["msg"].startswith("Topilmagan o'rinlar")]
    out += ["⚠️ " + escape(g) for g in gaps]
    for x in pv.get("issues", []):
        if x.get("ack") and x["sev"] == "warn" and "shubhali (" not in x["msg"] and x["msg"] not in gaps:
            out.append("⚠️ " + escape(x["msg"]))
    for w in pv.get("warnings", [])[:4]:
        out.append("⚠️ " + escape(w))
    return out[:12]


def format_report(pv: dict, ctx: dict, section: str = "main", total: int | None = None) -> list[str]:
    """Hostga preview. section: main (jamoalar + fraggerlar + muammolar) | players | overall."""
    n = pv["mnum"]
    mlab = f"{n}/{total}" if total else f"{n:02d}"
    head = f"📊 <b>MATCH {mlab} — PREVIEW</b>\n<i>Hali rasmiy emas: tasdiqlagandan keyin yoziladi.</i>\n\n"
    if section == "players":
        lines = []
        for t in sorted(pv["teams"], key=lambda t: (t["place"] is None, t["place"] or 0)):
            nm = _team_name(ctx, t["slot"]) or "❓ slot yo'q"
            lines.append(f"\n<b>Top {t['place'] or '?'} · {escape(nm)}</b>")
            for p in t["players"]:
                k = "❓" if p["kills"] is None else str(p["kills"])
                lines.append(f"• {escape(p['name'])} — {k}{' ⚠️' if (p['kills'] is None or not p['ok']) else ''}")
        return _chunks(head + "<b>O'YINCHILAR</b>", lines)
    stand, frag = projected(pv, ctx)
    if section == "overall":
        sl = ["POS TEAM            MP CD PP KP TT"]
        for r in stand[:25]:
            sl.append(f"{r['pos']:>3} {r['name'][:15]:<15} {r['mp']:>3} {r['cd']:>2} {r['pp']:>2} {r['kp']:>2} {r['tt']:>2}")
        return [head + "🏆 <b>OVERALL (shu match bilan)</b>" + _pre(sl)]

    st = pv["stats"]
    rows = match_table(pv, ctx)
    lines = ["Top Jamoa              Kill PP KP TT"]
    for r in rows:
        nm = r["name"] if r["slot"] is not None and r["name"] != "?" else "❓ slot yo'q"
        lines.append(f"{r['place']:>3} {nm[:18]:<18} {r['kills']:>4} {r['pp']:>2} {r['kp']:>2} {r['tt']:>2}")
    for t in pv["teams"]:
        if team_kills(t) is None or t["place"] is None:
            lines.append(f"{t['place'] or '??':>3} {'❓ to`liq emas':<18}")
    txt = head
    txt += f"📷 Rasmlar: <b>{st['screens']}</b> ta (jamoa ro'yxati {st['rosters']}, natija {st['results']}) · " \
           f"jamoa: <b>{st['teams']}</b> · o'yinchi: <b>{st['players']}</b>\n"
    txt += "\n<b>JAMOALAR</b>" + _pre(lines)

    # shu matchning eng ko'p kill qilganlari
    pl = []
    for t in pv["teams"]:
        for p in t["players"]:
            if p["kills"] and not p.get("manual"):
                pl.append((p["kills"], t["place"] or 99, p["name"], _team_name(ctx, t["slot"]) or "❓"))
    pl.sort(key=lambda x: (-x[0], x[1], x[2].casefold()))
    txt += "\n🔫 <b>Eng ko'p kill (shu match)</b>\n"
    for i, (k, _, nm, tm) in enumerate(pl[:5], 1):
        txt += f"{i}. {escape(nm)} — <b>{k}</b> kill · {escape(tm)}\n"
    if not pl:
        txt += "Hali kill yo'q.\n"
    if ctx["results"] or ctx["players"]:
        txt += "\n🏆 <b>Turnir bo'yicha Top 5</b> (shu match bilan)\n"
        for i, f in enumerate(frag, 1):
            txt += f"{i}. {escape(f['name'])} — {f['kills']}\n"

    miss = [t for t in ctx["teams"] if t["slot"] not in {x["slot"] for x in pv["teams"] if x["slot"] is not None}]
    if miss and not pv.get("no_roster"):
        txt += "\n📭 <b>Rasmda topilmagan slotlar:</b> " + ", ".join(
            f"{t['slot']}" for t in miss[:30]) + "\n<i>Rasmini qo'shing yoki «✏️ Tahrirlash → ➕ Jamoa» bilan qo'lda kiriting.</i>\n"
    pr = problems(pv, ctx)
    txt += "\n" + ("\n".join(pr) if pr else "") 
    txt += "\n\n" + ("✅ <b>Hammasi tayyor — tasdiqlashingiz mumkin.</b>" if ready(pv)
                       else "⛔ <b>Xatolar tuzatilmaguncha tasdiqlab bo'lmaydi.</b>")
    if len(txt) > 3900:            # HTML teg o'rtasidan kesilmasin (ustiga sifat bahosi ham qo'shiladi)
        txt = txt[:txt.rfind("\n", 0, 3900)] + "\n…"
    return [txt]


def _chunks(head: str, lines: list[str]) -> list[str]:
    msgs, chunk = [], head
    for line in lines:
        if len(chunk) + len(line) + 1 > 3700:
            msgs.append(chunk)
            chunk = ""
        chunk += "\n" + line
    msgs.append(chunk)
    return msgs


def clone(pv: dict) -> dict:
    return copy.deepcopy(pv)


def confidence_score(pv: dict, pages: list[dict] | None = None) -> float:
    """0..100 review quality indicator; not a guarantee that OCR is correct."""
    import pts_quality
    return pts_quality.confidence(pv, pages)
