# Baza

- Fayl: `DATA_DIR/bot.db` (SQLite). Sxema: `db.init()` + `migrations.py` (1–6); ayrim modullar o'z `init()` ida jadval yaratadi.
- V12 o'zgarishi: faqat migratsiya 6 (qo'shimcha). Ustun yoki jadval o'chirilmaydi.
  - `notifications.next_attempt`, `notifications.dedup_key` (unique, NULL bo'lmaganda)
  - indekslar: posts(user_id,id), posts(created), users(role,active), users(lower(username)), errors(created), ocr_events(created,kind)
- Migratsiyadan oldin `DATA_DIR/backups/` ga nusxa (oxirgi 5 ta). Har migratsiya bitta tranzaksiya.
- `PRAGMA foreign_keys=ON` migratsiyadan keyin yoqiladi.
- Orqaga qaytish: V11 kodi 6-versiyadagi bazani ochib yoza oldi (sinovdan o'tdi).

## Tiklash
Bosh admin .db faylni botga yuboradi (20 MB gacha). Fayl turi, integrity va sxema versiyasi tekshiriladi;
sxema mos kelmasa oldingi holat qaytariladi. Zaxiradan keyin yozilgan ma'lumotlar yo'qoladi.

## Muhim
`SESSION_KEY` bazada saqlanmaydi. Kalit yo'qolsa, shifrlangan telefon va sessiyalar o'qilmaydi.
