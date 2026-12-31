# Test hisoboti

Muhit: Python 3.12. aiogram, telethon, aiohttp, pytest O'RNATILMAGAN (tarmoq yo'q).
Testlar loyihadagi aiogram stub va vaqtinchalik pytest o'rnini bosuvchi skript bilan yurgizildi —
bu haqiqiy pytest emas. Real Telegram testi BAJARILMAGAN. Docker build BAJARILMAGAN.

- `python -m compileall -q .` — o'tdi
- Testlar: 157 o'tdi, 6 xato:
  - 3 ta `test_chatcleaner_slots` — V11 da ham yiqilgan
  - `test_auto_message` — telethon yo'q
  - `test_guard`, `test_restore_pause` — haqiqiy aiogram kerak (skip)
- `test_restore_pause` stub ostida alohida: 5 o'tdi, 2 yiqildi (stubda `ErrorEvent` yo'q)
- `tests/test_v12.py`: hammasi o'tdi (eski v17 baza, 5→6 migratsiya, backup/restore, huquqlar, redaksiya, rate limit, navbat)
- Qo'lda: V11 kodi baza yaratdi → V12 ochdi (ma'lumot saqlandi) → V11 qayta ochib yozdi

Haqiqiy muhitda: `pip install -r requirements.txt pytest && python -m pytest -q`
