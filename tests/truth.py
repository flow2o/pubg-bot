"""Test uchun 'haqiqat' (ground truth): foydalanuvchi yuborgan 5 ta screenshotdan qo'lda yozilgan.

RESULT[fayl] = [(placement, [(nik, kill), ...]), ...]   (ustun, y bo'yicha tartiblangan)
ROSTER[slot] = [nik, ...]
Placement None = ekran chetida kesilgan blok (raqami ko'rinmaydi).
"""

RESULT = {
    "res1": [
        (1, [("shoxkalashnik", 3), ("hojikalashnik", 3), ("roninkalashnik", 2), ("Nerokalashnik", 1)]),
        (2, [("znt TEDDYx77", 0), ("GADZAYxotni", 0), ("ue wante 77", 2), ("PMGHASAN", 1)]),
        (3, [("WD XAMIDOV", 0), ("Rich SOLOI", 0), ("Rich FeezYT", 2), ("Rich BONT", 1)]),
        (4, [("Aura chetto", 0), ("S", 2), ("re DIYOR", 0), ("A7", 2)]),
        (5, [("KHOJA", 0), ("ultiRAYZEN", 0), ("ZXC NOXY", 4), ("ultiMATSONE", 2)]),
    ],
    "res2": [
        (1, [("shoxkalashnik", 3), ("hojikalashnik", 3), ("roninkalashnik", 2), ("Nerokalashnik", 1)]),
        (2, [("znt TEDDYx77", 0), ("GADZAYxotni", 0), ("ue wante 77", 2), ("PMGHASAN", 1)]),
        (6, [("ADVDONIK", 2), ("ADVrelaxCNY", 1), ("ADVRELAX CNY", 0), ("BACKSouL", 0)]),
        (7, [("MARU PUBG", 1), ("YAXYOBEK", 2), ("Mexmetcmbc", 1), ("Re2 TEROR", 1)]),
        (8, [("boyzoqov", 0), ("new CLUTCH", 0), ("wl", 0), ("ggFLUXqori", 0)]),
    ],
    "res3": [
        (1, [("shoxkalashnik", 3), ("hojikalashnik", 3), ("roninkalashnik", 2), ("Nerokalashnik", 1)]),
        (2, [("znt TEDDYx77", 0), ("GADZAYxotni", 0), ("ue wante 77", 2), ("PMGHASAN", 1)]),
        (None, [("ggFLUXqori", 0)]),
        (9, [("REC SOFT", 1), ("Flowwwwwwww", 0), ("EVE UZOQOV", 2)]),
        (10, [("Re2 INSANE", 1), ("arc EG077", 0), ("MG A S A L", 0), ("Re2 ALI77", 0)]),
        (11, [("NameitB", 0)]),
    ],
}

ROSTER_PAGES = {
    "roster1": {
        8: ["ZXC NOXY", "ultiMATSONE", "KHOJA", "ultiRAYZEN"],
        9: ["roninkalashnik", "shoxkalashnik", "Nerokalashnik", "hojikalashnik"],
        10: ["NameitB"],
        11: ["ue wante 77", "GADZAYxotni", "PMGHASAN", "znt TEDDYx77"],
        12: ["BACKSouL", "ADVrelaxCNY", "ADVRELAX CNY", "ADVDONIK"],
        14: ["boyzoqov", "new CLUTCH", "wl", "ggFLUXqori"],
        15: ["MG A S A L", "Re2 INSANE", "Re2 ALI77", "arc EG077"],
        17: ["REC SOFT", "Flowwwwwwww", "EVE UZOQOV"],
    },
    "roster2": {
        4: ["WD XAMIDOV", "Rich FeezYT", "Rich BONT", "Rich SOLOI"],
        5: ["Re2 TEROR", "MARU PUBG", "YAXYOBEK", "Mexmetcmbc"],
        7: ["Aura chetto", "S", "A7", "re DIYOR"],
        8: ["ZXC NOXY", "ultiMATSONE", "KHOJA", "ultiRAYZEN"],
        9: ["roninkalashnik", "shoxkalashnik", "Nerokalashnik", "hojikalashnik"],
        10: ["NameitB"],
        11: ["ue wante 77", "GADZAYxotni", "PMGHASAN", "znt TEDDYx77"],
        12: ["BACKSouL", "ADVrelaxCNY", "ADVRELAX CNY", "ADVDONIK"],
        14: ["boyzoqov", "new CLUTCH", "wl", "ggFLUXqori"],
    },
}

# Roster (barcha ko'ringan slotlar birlashmasi) va to'g'ri placement -> slot xaritasi
FULL_ROSTER = {}
for _p in ROSTER_PAGES.values():
    FULL_ROSTER.update(_p)

# Match 1: placement -> slot  (rasmlardagi nikdan qo'lda aniqlangan)
PLACE_TO_SLOT = {1: 9, 2: 11, 3: 4, 4: 7, 5: 8, 6: 12, 7: 5, 8: 14, 9: 17, 10: 15, 11: 10}

# Kutilgan umumiy kill (jamoa bo'yicha) va PTS
TEAM_KILLS = {9: 9, 11: 3, 4: 3, 7: 4, 8: 6, 12: 3, 5: 5, 14: 0, 17: 3, 15: 1, 10: 0}
PLACE_POINTS = (10, 6, 5, 4, 3, 2, 1, 1)
