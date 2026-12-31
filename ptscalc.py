"""Pts hisoblash (aiogram'ga bog'liq emas, alohida sinash mumkin).

Reglament bo'yicha:
  Top1=10, Top2=6, Top3=5, Top4=4, Top5=3, Top6=2, Top7-8=1, qolganlari=0; 1 kill = 1 pts.
Teng ochko bo'lsa: jami ochko > Top 1 soni (CD) > joy ochkosi (PP) > oxirgi o'yindagi o'rin.
"""

PLACE_POINTS = (10, 6, 5, 4, 3, 2, 1, 1)
KILL_POINT = 1
MAX_SLOT = 25
DEFAULT_TIE_BREAK = ("total", "wins", "placement", "last_match")
_TIE_KEYS = {
    "total": lambda r: -r["tt"],
    "wins": lambda r: -r["cd"],
    "placement": lambda r: -r["pp"],
    "last_match": lambda r: r["last"],
    "slot": lambda r: r["slot"],
}
TIE_NAMES = tuple(_TIE_KEYS)


def tie_break(rules: dict | None = None) -> tuple[str, ...]:
    """Reglamentdagi tie-break tartibi. Jami ochko har doim birinchi mezon."""
    chosen = [k for k in ((rules or {}).get("tie_break") or DEFAULT_TIE_BREAK) if k in _TIE_KEYS]
    return ("total",) + tuple(dict.fromkeys(k for k in chosen if k != "total"))


def normalize_rules(rules: dict | None = None) -> dict:
    """Amaldagi reglamentning to'liq ko'rinishi (auditga yozish va solishtirish uchun)."""
    return {"place": list((rules or {}).get("place") or PLACE_POINTS), "kill": kill_point(rules),
            "tie_break": list(tie_break(rules))}


def place_points(place: int, rules: dict | None = None) -> int:
    pp = tuple(rules["place"]) if rules and rules.get("place") else PLACE_POINTS
    return pp[place - 1] if 1 <= place <= len(pp) else 0


def kill_point(rules: dict | None = None) -> int:
    return int(rules["kill"]) if rules and rules.get("kill") is not None else KILL_POINT


def standings(teams, results, adjusts, rules: dict | None = None):
    """teams: [{id, slot, name}], results: [{num, team_id, place, kills}], adjusts: [{team_id, delta}].

    Qaytaradi: tartiblangan qatorlar [{pos, id, slot, name, mp, cd, pp, kp, bonus, tt, last}].
    """
    rows = {
        t["id"]: {"id": t["id"], "slot": t["slot"], "name": t["name"],
                  "mp": 0, "cd": 0, "pp": 0, "kp": 0, "bonus": 0, "last": 999}
        for t in teams
    }
    last_num = max((r["num"] for r in results), default=0)
    for r in results:
        row = rows.get(r["team_id"])
        if row is None:
            continue
        row["mp"] += 1
        row["pp"] += place_points(r["place"], rules)
        row["kp"] += r["kills"] * kill_point(rules)
        if r["place"] == 1:
            row["cd"] += 1
        if r["num"] == last_num:
            row["last"] = r["place"]
    for a in adjusts:
        row = rows.get(a["team_id"])
        if row is not None:
            row["bonus"] += a["delta"]
    out = list(rows.values())
    for row in out:
        row["tt"] = row["pp"] + row["kp"] + row["bonus"]
    order = tie_break(rules)
    # oxirida slot va id: teng holatda ham natija kirish tartibiga bog'liq bo'lmaydi
    out.sort(key=lambda r: tuple(_TIE_KEYS[k](r) for k in order) + (r["slot"], r["id"]))
    for i, row in enumerate(out, 1):
        row["pos"] = i
    return out


def match_rows(teams, entries, rules: dict | None = None):
    """Bitta o'yin natijasi: entries [{team_id, place, kills}] -> [{place, slot, name, kills, pts}]."""
    by = {t["id"]: t for t in teams}
    out = []
    for e in sorted(entries, key=lambda e: e["place"]):
        t = by.get(e["team_id"])
        if t is None:
            continue
        out.append({
            "place": e["place"], "slot": t["slot"], "name": t["name"], "kills": e["kills"],
            "pts": place_points(e["place"], rules) + e["kills"] * kill_point(rules),
        })
    return out


def unique_name(name: str, taken_lower: set) -> str:
    """Bir xil nom bo'lsa oxiriga 2, 3 ... qo'shadi."""
    if name.lower() not in taken_lower:
        return name
    n = 2
    while f"{name} {n}".lower() in taken_lower:
        n += 1
    return f"{name} {n}"


def text_table(title: str, host: str, rows) -> str:
    """Nusxalanadigan matn jadvali (monospace)."""
    show_bonus = any(r["bonus"] for r in rows)
    head = f"{'#':>2} {'JAMOA':<16} MP CD PP KP " + ("BN " if show_bonus else "") + "TT"
    lines = [head]
    for r in rows:
        line = (f"{r['pos']:>2} {r['name'][:16]:<16} {r['mp']:>2} {r['cd']:>2} "
                f"{r['pp']:>2} {r['kp']:>2} ")
        if show_bonus:
            line += f"{r['bonus']:>+3} "
        line += f"{r['tt']:>2}"
        lines.append(line)
    return "\n".join(lines)


def rank_fraggers(players, pos_by_slot: dict | None = None, limit: int = 5):
    """Top Fraggers tartibi.

    players: [(slot, ism, kill)] - barcha tasdiqlangan o'yinlar. O'yinchi = (slot, ism) kombinatsiyasi
    (bir xil nik boshqa slotda boshqa o'yinchi bo'lishi mumkin; qo'lda kiritilganlar slot=0).
    Teng kill: jamoasi Overall Standings da yuqoriroq o'rindagi o'yinchi oldinda; u ham teng bo'lsa
    barqaror tartib (slot, keyin nik).  Qaytaradi: [{name, slot, kills, pos}].
    """
    pos_by_slot = pos_by_slot or {}
    tot: dict[tuple[int, str], int] = {}
    for slot, name, kills in players:
        tot[(slot, name)] = tot.get((slot, name), 0) + int(kills)
    rows = [{"name": n, "slot": s, "kills": k, "pos": pos_by_slot.get(s, 9999)}
            for (s, n), k in tot.items() if k > 0]
    rows.sort(key=lambda r: (-r["kills"], r["pos"], r["slot"], r["name"].casefold(), r["name"]))
    return rows[:limit] if limit else rows
