# Boshqa yo'nalishlar uchun shartnomalar

## Baza
- O'qish/yozish: `db.conn` yoki `db.py` funksiyalari. Yozgandan keyin `db.conn.commit()`.
- Bir nechta bog'liq yozuv: `with db.tx() as c:` (ichida `await` qilmang, `commit` chaqiradigan db funksiyalarini chaqirmang).
- Sxema o'zgarishi: faqat `migrations.MIGRATIONS` oxiriga yangi raqam. 6 band; 4 yo'nalish raqamlarni kelishib olsin (V13 → 7, V14 → 8, V15 → 9) va ro'yxat tartibli bo'lsin. Past raqam keyin qo'shilsa ham bajariladi, lekin tiklash tekshiruvi oxirgi elementni eng katta deb hisoblaydi.
- O'z `init()` jadvalingiz bo'lsa, `backup.restore_from` ichiga ham qo'shilishi kerak.

## Huquqlar
- Har bir handler va callback ichida `perms.has_perm(uid, "<perm>")` yoki `adm_common.need`.
- Yangi huquq nomi `perms.PERMS` ga qo'shilmasa, oddiy adminga ruxsat berilmaydi.

## Xabarnoma
- `notifier.enqueue(uid, html, kind, dedup="gw:12:win:55")` — bir kalit bir marta. Qaytaradi: id yoki 0.
- Foydalanuvchi matnini `html.escape` qiling.

## Xavfsizlik va maxfiylik
- Xato matnini saqlash/yuborishdan oldin `logsafe.redact(text)`.
- Shifrlash uchun `secure.encrypt/decrypt`; yangi `_fernet` yozmang.
- Callback ma'lumotini ishonchsiz deb hisoblang.

## bot.py
- V12 3 joyga tegdi: import, `on_error` da redact, `RateLimitMiddleware` (PauseMiddleware dan keyin). Birlashtirishda saqlang.
