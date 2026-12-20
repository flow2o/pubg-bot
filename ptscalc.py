"""Pts hisoblash (aiogram'ga bog'liq emas, alohida sinash mumkin).

Reglament bo'yicha:
  Top1=10, Top2=6, Top3=5, Top4=4, Top5=3, Top6=2, Top7-8=1, qolganlari=0; 1 kill = 1 pts.
Teng ochko bo'lsa: jami ochko > Top 1 soni (CD) > joy ochkosi (PP) > oxirgi o'yindagi o'rin.
"""

PLACE_POINTS = (10, 6, 5, 4, 3, 2, 1, 1)
KILL_POINT = 1
MAX_SLOT = 25


def place_points(place: int) -> int:
    return PLACE_POINTS[place - 1] if 1 <= place <= len(PLACE_POINTS) else 0


def standings(teams, results, adjusts):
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
        row["pp"] += place_points(r["place"])
        row["kp"] += r["kills"] * KILL_POINT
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
    out.sort(key=lambda r: (-r["tt"], -r["cd"], -r["pp"], r["last"], r["slot"]))
    for i, row in enumerate(out, 1):
        row["pos"] = i
    return out


def match_rows(teams, entries):
    """Bitta o'yin natijasi: entries [{team_id, place, kills}] -> [{place, slot, name, kills, pts}]."""
    by = {t["id"]: t for t in teams}
    out = []
    for e in sorted(entries, key=lambda e: e["place"]):
        t = by.get(e["team_id"])
        if t is None:
            continue
        out.append({
            "place": e["place"], "slot": t["slot"], "name": t["name"], "kills": e["kills"],
            "pts": place_points(e["place"]) + e["kills"] * KILL_POINT,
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
