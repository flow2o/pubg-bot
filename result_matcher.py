"""Nik va slotlarni moslashtirish (aiogram/OpenCV'ga bog'liq emas, alohida sinash mumkin).

Tamoyillar:
  * moslashtirish uchun nik NFKC + casefold + belgilarni normalizatsiya qilib solishtiriladi, lekin
    original nik hech qachon o'zgartirilmaydi (bazada va posterda original saqlanadi);
  * PUBG shriftida OCR doim chalkashtiradigan harflar (O/D/0/U, I/l/1 ...) ikkinchi darajali "fold"
    orqali yumshoq solishtiriladi;
  * jamoa darajasida yig'indi ball: bitta nik noto'g'ri o'qilsa ham jamoa to'g'ri topiladi;
  * ball past yoki ikkita slot bir-biriga yaqin bo'lsa avtomatik tanlanmaydi (host tanlaydi).
"""
from __future__ import annotations

import difflib
import re
import unicodedata

try:  # RapidFuzz bo'lsa tezroq; bo'lmasa difflib (natija o'xshash)
    from rapidfuzz import fuzz as _fuzz

    def _ratio(a: str, b: str) -> float:
        return _fuzz.ratio(a, b) / 100.0
except ImportError:  # pragma: no cover
    def _ratio(a: str, b: str) -> float:
        return difflib.SequenceMatcher(None, a, b).ratio()

# Bir xil ko'rinadigan (OCR chalkashtiradigan) belgilar guruhlari -> bitta vakil
_CONFUSABLE_GROUPS = ["o0dqu", "il1j|!t", "s5", "z2", "b86", "rk", "xa", "cg"]
_FOLD = {ch: grp[0] for grp in _CONFUSABLE_GROUPS for ch in grp}

_CYR_LOOKALIKE = str.maketrans("аеорсухктмвнё", "aeopcyxktmbhe")   # aralash kirill/lotin niklar

HIGH = 0.62          # jamoa ballining avtomatik qabul chegarasi
MARGIN = 0.12        # birinchi va ikkinchi nomzod orasidagi minimal farq
PLAYER_MIN = 0.62    # bitta nik shu darajadan past bo'lsa "mos emas"


def normalize(s: str) -> str:
    """NFKC + casefold + harf/raqamdan boshqa hamma narsani olib tashlash (bosh harfsiz, ajratgichsiz)."""
    s = unicodedata.normalize("NFKC", s or "").casefold()
    return "".join(ch for ch in s if ch.isalnum())


def fold(s: str) -> str:
    return "".join(_FOLD.get(ch, ch) for ch in normalize(s).translate(_CYR_LOOKALIKE))


def nick_sim(a: str, b: str) -> float:
    """0..1. Aniq moslik 1.0; OCR chalkashliklari ('fold') biroz kamaytirilgan ball bilan hisoblanadi."""
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    plain = _ratio(na, nb)
    folded = _ratio(fold(a), fold(b)) * 0.96
    best = max(plain, folded)
    # juda qisqa niklar ("S", "A7", "wl") tasodifan mos kelmasin
    if min(len(na), len(nb)) <= 2 and best < 1.0:
        best *= 0.6
    return best


def same_player(a: str, b: str, thr: float = 0.82) -> bool:
    return nick_sim(a, b) >= thr


def best_in(name: str, names: list[str]) -> tuple[float, int]:
    best, idx = 0.0, -1
    for i, n in enumerate(names):
        s = nick_sim(name, n)
        if s > best:
            best, idx = s, i
    return best, idx


def team_score(players: list[str], roster_names: list[str]) -> float:
    """Natijadagi jamoa niklari va roster niklari orasidagi 0..1 ball (har nik bir marta hisoblanadi)."""
    if not players or not roster_names:
        return 0.0
    pool = list(roster_names)
    total = 0.0
    for p in players:
        s, i = best_in(p, pool)
        if s >= PLAYER_MIN and i >= 0:
            total += s
            pool.pop(i)
    return total / len(players)


def candidates(players: list[str], roster: dict[int, list[str]], exclude: set[int] | None = None
               ) -> list[tuple[int, float]]:
    ex = exclude or set()
    out = [(slot, team_score(players, names)) for slot, names in roster.items() if slot not in ex]
    out = [(s, sc) for s, sc in out if sc > 0.0]
    out.sort(key=lambda t: (-t[1], t[0]))          # teng ballda ham tartib barqaror
    return out


def assign_slots(teams_players: list[list[str]], roster: dict[int, list[str]]
                 ) -> list[tuple[int | None, list[tuple[int, float]]]]:
    """Har jamoa uchun (slot|None, nomzodlar). Bir slot faqat bitta jamoaga beriladi.

    Avtomatik tanlash faqat: ball >= HIGH va ikkinchi nomzoddan MARGIN ga yaxshi bo'lsa.
    Aks holda slot=None va nomzodlar ro'yxati hostga ko'rsatiladi.
    """
    cands = [candidates(p, roster) for p in teams_players]
    chosen: list[int | None] = [None] * len(cands)
    # eng ishonchli juftliklardan boshlab
    order = sorted(range(len(cands)), key=lambda i: -(cands[i][0][1] if cands[i] else 0))
    taken: set[int] = set()
    for i in order:
        cs = [(s, sc) for s, sc in cands[i] if s not in taken]
        if not cs:
            continue
        top = cs[0]
        second = cs[1][1] if len(cs) > 1 else 0.0
        if top[1] >= HIGH and top[1] - second >= MARGIN:
            chosen[i] = top[0]
            taken.add(top[0])
    return [(chosen[i], cands[i][:4]) for i in range(len(cands))]


def dedupe_names(names: list[str], thr: float = 0.9) -> list[str]:
    """Bir jamoa ichida deyarli bir xil takrorlangan niklarni (OCR ikki marta o'qigan) bittaga keltiradi."""
    out: list[str] = []
    for n in names:
        if not any(nick_sim(n, o) >= thr for o in out):
            out.append(n)
    return out


def clean_nick(s: str) -> str:
    """Original nikni saqlagan holda faqat ortiqcha bo'shliqlarni tozalaydi."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", s or "")).strip()
