"""OCR sahifalarini bitta matchga BIRLASHTIRISH (OpenCV/aiogram'ga bog'liq emas).

PUBG'da jamoalar ro'yxati (roster) va kill jadvali alohida ekranlarda, natijalar esa bir nechta
screenshotga bo'lingan bo'ladi (Top 1-2 har safar qayta ko'rinadi, chetdagi bloklar kesilgan bo'ladi).
Shuning uchun bu yerda:
  * bir jamoa ikki marta hisoblanmaydi (o'yinchilar nikining ustma-ustligi + placement bo'yicha);
  * kesilgan (raqamsiz) blok to'liq blokka qo'shiladi;
  * bir xil jamoa uchun ikki xil kill chiqsa - ogohlantirish (qiymat o'zgartirilmaydi, tekshirish talab qilinadi);
  * roster sahifalari slot bo'yicha birlashtiriladi.
Hamma ma'lumot oddiy dict/list (JSON'ga yoziladi: bot qayta ishga tushganda tiklanadi).
"""
from __future__ import annotations

from result_matcher import clean_nick, nick_sim

LOW_NAME_CONF = 55.0
MAX_PLACE = 25
MAX_SLOT = 25


def page_to_dict(page) -> dict:
    """result_ocr.Page -> JSON'ga mos dict."""
    blocks = []
    for b in page.blocks:
        blocks.append({
            "number": b.number, "number_ok": bool(b.number_ok), "crown": bool(b.crown),
            "partial": bool(b.partial), "col": b.col, "y0": b.y0,
            "rows": [{"name": clean_nick(r.name), "conf": round(float(r.name_conf), 1), "kills": r.kills,
                      "ok": bool(r.kills_ok), "note": r.kill_note, "clipped": bool(r.clipped)}
                     for r in b.rows],
        })
    return {"sha": page.sha, "kind": page.kind, "blocks": blocks, "warnings": list(page.warnings),
            "seconds": round(page.seconds, 2)}


# ---------------------------------------------------------------------------------------------
# yordamchilar
# ---------------------------------------------------------------------------------------------

def _named(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("name", "").strip()]


def _new_player(r: dict) -> dict:
    kills = r.get("kills")
    ok = bool(r.get("ok")) and kills is not None and not r.get("clipped")
    note = r.get("note") or ("" if ok else ("qator kesilgan" if r.get("clipped") else "kill o'qilmadi"))
    return {"name": r["name"], "kills": kills, "ok": ok, "note": "" if ok else note, "conf": r.get("conf", 0.0),
            "clipped": bool(r.get("clipped"))}


def _pair_players(existing: list[dict], incoming: list[dict]) -> list[tuple[dict | None, dict]]:
    """Kelayotgan o'yinchilarni mavjudlariga bir-birga juftlash: avval aynan bir xil matn,
    keyin yaqinligi bo'yicha (har mavjud o'yinchi faqat bir marta ishlatiladi)."""
    used: set[int] = set()
    pairs: list[tuple[dict | None, dict]] = [(None, p) for p in incoming]
    for k, p in enumerate(incoming):                      # 1) aynan bir xil
        for i, ex in enumerate(existing):
            if i not in used and ex["name"] == p["name"]:
                pairs[k] = (ex, p)
                used.add(i)
                break
    for k, p in enumerate(incoming):                      # 2) yaqin
        if pairs[k][0] is not None:
            continue
        best, bi = 0.0, -1
        for i, ex in enumerate(existing):
            if i in used:
                continue
            s = nick_sim(ex["name"], p["name"])
            if s > best:
                best, bi = s, i
        if best >= 0.82:
            pairs[k] = (existing[bi], p)
            used.add(bi)
    return pairs


def _overlap(team_players: list[dict], rows: list[dict]) -> int:
    pairs = _pair_players(team_players, rows)
    return sum(1 for a, _ in pairs if a is not None)


def _merge_into(team: dict, block: dict, warnings: list[str]) -> None:
    rows = [_new_player(r) for r in _named(block["rows"])]
    for ex, p in _pair_players(team["players"], rows):
        if ex is None:
            if p["clipped"]:       # kesilgan, boshqa joyda ko'rinmagan qator: tekshirish talab qiladi
                p["ok"], p["note"] = False, "qator ekran chetida kesilgan"
            team["players"].append(p)
            continue
        if p["kills"] is None or not p["ok"]:
            continue
        if ex["kills"] is None or not ex["ok"]:
            ex["kills"], ex["ok"], ex["note"] = p["kills"], True, ""
        elif ex["kills"] != p["kills"]:
            msg = f"«{ex['name']}»: ikki xil kill ({ex['kills']} va {p['kills']})"
            warnings.append(msg)
            ex["ok"], ex["note"] = False, f"ikki xil qiymat: {ex['kills']} / {p['kills']}"
    # placement
    num = block.get("number")
    if num is not None:
        if team["place"] is None:
            team["place"], team["place_ok"] = num, bool(block.get("number_ok"))
            team["crown"] = bool(block.get("crown"))
        elif team["place"] != num:
            warnings.append(f"Bir jamoa turli o'rinda ko'rindi: Top {team['place']} va Top {num}")
            if block.get("number_ok") and not team["place_ok"]:
                team["place"], team["place_ok"] = num, True
            else:
                team["place_ok"] = False


# ---------------------------------------------------------------------------------------------
# natija sahifalari
# ---------------------------------------------------------------------------------------------

def merge_results(pages: list[dict]) -> tuple[list[dict], list[str]]:
    teams: list[dict] = []
    warnings: list[str] = []
    stats = {"blocks": 0}
    for pg in pages:
        if pg["kind"] != "result":
            continue
        for b in pg["blocks"]:
            rows = _named(b["rows"])
            if not rows:
                continue
            stats["blocks"] += 1
            target = None
            best_ov = 0
            conflicting = None
            for t in teams:
                ov = _overlap(t["players"], [_new_player(r) for r in rows])
                if ov > best_ov:
                    best_ov, target = ov, t
            if target is None and b.get("number") is not None:
                # ustma-ust o'yinchi yo'q, lekin shu o'rin allaqachon band: bu boshqa jamoa bo'lishi mumkin
                same_place = [t for t in teams if t["place"] == b["number"]]
                conflicting = same_place[0] if same_place else None
            if target is not None:
                _merge_into(target, b, warnings)
                continue
            t = {"place": b.get("number"), "place_ok": bool(b.get("number_ok")), "crown": bool(b.get("crown")),
                 "players": [_new_player(r) for r in rows], "partial": b.get("number") is None, "flags": []}
            if conflicting is not None:
                warnings.append(f"Top {b['number']} uchun ikki xil jamoa ko'rindi - tekshiring.")
                t["place_ok"] = False
                conflicting["place_ok"] = False
            teams.append(t)
    # raqamsiz (kesilgan) blok to'liq blok bilan birlashmagan bo'lsa
    for t in teams:
        if t["place"] is None:
            t["flags"].append("o'rin aniqlanmadi")
            warnings.append("Raqamsiz blok: " + ", ".join(p["name"] for p in t["players"][:2]) + " - o'rinni tanlang.")
    for t in teams:
        t["partial"] = False
        t["players"] = [p for p in t["players"] if p["name"].strip()]
    teams.sort(key=lambda t: (t["place"] is None, t["place"] or 0))
    return teams, warnings


# ---------------------------------------------------------------------------------------------
# roster sahifalari
# ---------------------------------------------------------------------------------------------

def merge_roster(pages: list[dict]) -> tuple[list[dict], list[str]]:
    blocks: list[dict] = []
    warnings: list[str] = []
    for pg in pages:
        if pg["kind"] != "roster":
            continue
        for b in pg["blocks"]:
            rows = _named(b["rows"])
            if not rows:
                continue
            players = [{"name": r["name"], "conf": r.get("conf", 0.0)} for r in rows]
            slot = b.get("number") if b.get("number_ok") else None
            if slot is not None and not (1 <= slot <= MAX_SLOT):
                slot = None
            target = None
            if slot is not None:
                target = next((x for x in blocks if x["slot"] == slot), None)
            if target is None:
                for x in blocks:
                    if x["slot"] is not None and slot is not None and x["slot"] != slot:
                        continue
                    ov = sum(1 for p in players if any(nick_sim(p["name"], q["name"]) >= 0.82 for q in x["players"]))
                    if ov >= 1 and ov * 2 >= min(len(players), len(x["players"])):
                        target = x
                        break
            if target is None:
                blocks.append({"slot": slot, "players": players})
                continue
            if slot is not None and target["slot"] is None:
                target["slot"] = slot
            for p in players:
                if not any(p["name"] == q["name"] or nick_sim(p["name"], q["name"]) >= 0.75 for q in target["players"]):
                    target["players"].append(p)
            target["players"] = target["players"][:4]      # PUBG jamoasi 4 tadan oshmaydi
    blocks.sort(key=lambda b: (b["slot"] is None, b["slot"] or 0))
    slots = [b["slot"] for b in blocks if b["slot"] is not None]
    for s in set(slots):
        if slots.count(s) > 1:
            warnings.append(f"Roster: {s}-slot ikki marta uchradi.")
    return blocks, warnings


def merge_pages(pages: list[dict]) -> dict:
    """Barcha sahifalar -> {'roster': [...], 'teams': [...], 'warnings': [...], 'stats': {...}}."""
    warnings: list[str] = []
    for pg in pages:
        warnings.extend(pg.get("warnings") or [])
    teams, w1 = merge_results(pages)
    roster, w2 = merge_roster(pages)
    warnings += w1 + w2
    stats = {
        "screens": len(pages),
        "rosters": sum(1 for p in pages if p["kind"] == "roster"),
        "results": sum(1 for p in pages if p["kind"] == "result"),
        "teams": len(teams),
        "players": sum(len(t["players"]) for t in teams),
        "bad_names": sum(1 for t in teams for p in t["players"] if p.get("conf", 100) < LOW_NAME_CONF),
        "bad_kills": sum(1 for t in teams for p in t["players"] if p["kills"] is None or not p["ok"]),
        "duplicates": 0,
    }
    return {"roster": roster, "teams": teams, "warnings": list(dict.fromkeys(warnings)), "stats": stats}
