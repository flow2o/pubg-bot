# V13 test hisoboti (2026-12-31, Python 3.13)

Ikki muhit: **A** haqiqiy aiogram 3.34; **B** aiogram/aiohttp o'rnatilmagan (loyihaning `tests/aiogram_stub.py`).

| Tekshiruv | V11 (asl) | V13 |
|---|---|---|
| compileall | — | o'tdi |
| pytest A | 213 o'tdi, 29 yiqildi | 238 o'tdi, 29 yiqildi |
| pytest B | 168 o'tdi, 20 yiqildi, 2 skip | 186 o'tdi, 20 yiqildi, 3 skip |
| run_all.py A | 33 / 11 | 33 / 11 |
| run_all.py B | 43 / 1 | 43 / 1 |
| V13 + esports testlari A | — | 34 / 34 |
| V13 + esports testlari B | — | 27 o'tdi, 1 skip (UI moduli) |

pytest'da yiqilgan testlar nomlari V11 va V13 da **bir xil** (A va B alohida solishtirildi).

## Avvaldan yiqilayotganlar (tuzatilmagan)
- `test_auto_message.py` — V13 qamrovidan tashqari.
- `test_chatcleaner_slots.py` (3) — slot parser; qamrovdan tashqari, lekin tekshirishga arziydi.
- A muhitida `test_community_ui`, `test_menu_back`, `test_audit_fixes`: ko'rilgan namunada sabab soxta `Message` obyektining aiogram 3.34 da "frozen" bo'lishi; har biri alohida tahlil qilinmagan. B da `test_community_ui` ning bittasigina `run_all.py` rejimida yiqiladi (V11 da ham).

## Qamrov
Turnir hayot sikli, tie-break, natija validatsiyasi, qayta hisoblash, roster/takroriy yozilish, solo/duo, taklif, ruxsatlar, referal ledger va anti-fraud, konkurs sharti/qayta tanlash/tasdiq, sxema qayta tiklanishi, haqiqiy Dispatcher orqali tugmalarni bosib chiqish.

Tugma aylanmasi qaytarilmaydigan amallarni (`status`, `rm`, `leave_ok`, `withdraw`, `noshow`, `reject`) avtomatik bosmaydi; ularning logikasi ma'lumot qatlamida sinalgan (`reject` tugmasi alohida sinalmagan).

## Yangilash sinovi
V11 kodi bilan to'ldirilgan baza V13 da ochildi: `integrity_check=ok`, FK xato 0, backup yaratildi, backfill to'g'ri, `import bot` o'tdi.

## Sinalmagan
Haqiqiy Telegram, bot to'liq ishga tushirilishi (token yo'q), yuklama/parallel so'rovlar, V12 bilan birlashtirish.

## Ishga tushirish
`pip install -r requirements.txt pytest && python -m pytest -q`
