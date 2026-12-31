# V11 auditi

Qamrov: common, db, migrations, secure, perms, storage, settings, backup, notifier, keepalive, uptime,
activity, i18n, botinfo, adm_common va deploy fayllari. Boshqa modullar to'liq audit QILINMAGAN.

## Topilgan va tuzatilgan
| Daraja | Muammo |
|---|---|
| Yuqori | Istalgan admin .db yuborib butun bazani almashtira olardi |
| Yuqori | /backup va admin paneldan eksport `db` huquqini tekshirmasdi |
| Yuqori | Xato matnida (token bor URL, telefon) maxfiy ma'lumot logga/adminlarga chiqishi mumkin edi |
| O'rta | Zaxira/tiklashda qat'iy fayl nomlari: parallel chaqiruvlarda to'qnashuv |
| O'rta | has_perm noma'lum huquqqa True qaytarardi (hozirgi chaqiruvlarda xato nom topilmadi) |
| O'rta | Zaxira muvaffaqiyatsizligi faqat logda qolardi |
| O'rta | set_role uch jadvalni tranzaksiyasiz o'zgartirardi |
| Past | Indekslar yetishmasdi; xabarnoma darhol 5 marta qayta urinardi |
| Past | /health baza buzilsa ham OK derdi; noto'g'ri env botni yiqitardi |

## Qolgan (tuzatilmagan)
- `userbot.py` o'zining `_fernet()` nusxasini ishlatadi (secure.py bilan takror, atomik emas).
- `tests/test_chatcleaner_slots.py` dagi 3 test V11 da ham yiqilgan (slot parser, boshqa yo'nalish).
- `admin_ui*.py` dagi `@op` funksiyalari o'z huquqini tekshirishi alohida ko'rib chiqilmagan.
- errors / activity / ocr_events jadvallari cheksiz o'sadi (ma'lumot o'chirmaslik qoidasi).
- Bitta umumiy SQLite ulanishi va sinxron so'rovlar event loopni qisqa bloklaydi; WAL yoqilmagan.
- Konteyner root bilan ishlaydi (Render /data diskiga yozish uchun).
- SESSION_KEY ham shifrlash, ham telefon hash uchun; kalit almashtirish mexanizmi yo'q.
- i18n tarjimoni foydalanuvchi matni ichidagi mos so'zlarni ham tarjima qilishi mumkin.
- Rate limit xotirada: qayta ishga tushsa nolga qaytadi.
