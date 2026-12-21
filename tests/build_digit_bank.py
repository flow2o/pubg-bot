"""Raqam shablonlari bankini (ocr_assets/digit_bank.npz) tests/fixtures dagi screenshotlardan quradi.

Ishga tushirish:  python tests/build_digit_bank.py [--exclude res3]
`--exclude` - sinov uchun: shu rasm bankka kiritilmaydi (leave-one-out tekshiruv).
Bank kalitlari: "<raqam>_<shrift>" (c = hisoblagich, p = placement, s = roster slot).
"""
import os
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import result_ocr as R  # noqa: E402
from truth import RESULT, ROSTER_PAGES  # noqa: E402


def grid_order(blocks):
    """Roster slotlari chapdan o'ngga, keyin keyingi qatorga: (qator, ustun) tartibi."""
    bl = sorted(blocks, key=lambda b: b.y0)
    rows, cur = [], []
    for b in bl:
        if cur and b.y0 - cur[0].y0 > 60:
            rows.append(cur)
            cur = []
        cur.append(b)
    if cur:
        rows.append(cur)
    return [b for r in rows for b in sorted(r, key=lambda b: b.col)]


def collect(exclude=()):
    bank = defaultdict(list)
    R._bank = {}                                   # bankni bo'sh qilib o'qiymiz (faqat geometriya kerak)
    for name, blocks in RESULT.items():
        if name in exclude:
            continue
        page = R.read_screenshot(open(os.path.join(HERE, "fixtures", name + ".jpg"), "rb").read())
        got = sorted(page.blocks, key=lambda b: (b.col, b.y0))
        if len(got) != len(blocks):
            print("OGOHLANTIRISH: bloklar soni mos emas", name, len(got), len(blocks))
            continue
        for b, (place, players) in zip(got, blocks):
            if place and place > 1 and b.num_glyphs:
                digs = [int(c) for c in str(place)]
                if len(digs) == len(b.num_glyphs):
                    for d, g in zip(digs, b.num_glyphs):
                        bank[f"{d}_p"].append(R._norm_glyph(g))
            for row, (_, k) in zip(b.rows, players):
                digs = [int(c) for c in str(k)]
                if len(digs) == len(row.kill_glyphs):
                    for d, g in zip(digs, row.kill_glyphs):
                        bank[f"{d}_c"].append(R._norm_glyph(g))
    for name, slots in ROSTER_PAGES.items():
        if name in exclude:
            continue
        page = R.read_screenshot(open(os.path.join(HERE, "fixtures", name + ".jpg"), "rb").read())
        got = grid_order(page.blocks)
        order = sorted(slots)
        if len(got) != len(order):
            print("OGOHLANTIRISH: roster bloklari soni mos emas", name, len(got), len(order))
            continue
        for b, slot in zip(got, order):
            digs = [int(c) for c in f"{slot:02d}"]
            if len(b.num_glyphs) == len(digs):
                for d, g in zip(digs, b.num_glyphs):
                    bank[f"{d}_s"].append(R._norm_glyph(g))
    return bank


def main():
    ex = []
    if "--exclude" in sys.argv:
        ex = sys.argv[sys.argv.index("--exclude") + 1].split(",")
    bank = collect(ex)
    out = {k: np.stack(v) for k, v in bank.items()}
    path = os.path.join(os.path.dirname(HERE), "ocr_assets", "digit_bank.npz")
    if ex:
        path = path.replace("digit_bank", "digit_bank_loo_" + "_".join(ex))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    np.savez_compressed(path, **out)
    print("saqlandi:", path, {k: len(v) for k, v in sorted(out.items())})


if __name__ == "__main__":
    main()
