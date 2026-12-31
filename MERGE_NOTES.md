# PUBG COMMUNITY — birlashtirish (V11 + V12 + V13 + V14)

Asos: V11. Qo'shilgan: V12 (xavfsizlik, baza, ishonchlilik), V13 (turnir/jamoa/giveaway/referral), V14 (FOR HOST, OCR, PTS, natija).
Hali kiritilmagan: V15 (keyinroq).

## Fayl konfliktlari
- V12, V13 va V14 o'zgartirgan fayllar bir-biriga tegmaydi, faqat bot.py bundan mustasno.
- bot.py: uch tomonlama birlashtirish (base V11, V12, V14). Konflikt yo'q. Natijada V14 ning 3 ta va V12 ning 4 ta o'zgarishi bor.
- Middleware tartibi: PauseMiddleware → RateLimitMiddleware → RegistrationMiddleware → SubscriptionMiddleware (V12 talabi bajarilgan).
- migrations.py: V12 migratsiya 6 (core_hardening) qo'shgan. V13 va V14 migratsiya ro'yxatiga kirmaydi (v13_schema.py va ptsdb.init() orqali). Kontraktdagi 7 va 8 raqamlari hali band emas.
- Huquq nomlari (perms.PERMS) V13 va V14 ishlatgan nomlarni o'z ichiga oladi. DB funksiyalari V12 da o'chirilmagan.

## Testlar (venv: requirements.txt + pytest)
- V12 alohida: 12 o'tdi (test_v12.py), umumiy 225 o'tdi, 29 yiqildi
- Birlashtirilgan: 285 o'tdi, 27 yiqildi

Yiqilgan testlar sabab: tests/aiogram_stub.py dagi FM klassi pydantic 2.14 da frozen bo'lib qolgan.
Bu V11 dan beri bor, birlashtirish bilan bog'liq emas.

## Hali tekshirilmagan
- Telegram jonli test (bot ishga tushishi, tugmalar, OCR, flood cheklovi) bajarilmagan.
- backup.restore_from V12 da ptsdb.init() ni chaqiradi. V13 sxemasi (v13_schema) esa birinchi ishlatilganda yaratiladi, tiklashdan keyin ham shunday.
