# V13 audit

## Qamrov
V11 ning esports, registration, referral, giveaway modullari va ularga tegishli `bot.py` ulanishlari ko'rildi. Boshqa modullar (AI, OCR, avto xabar, guard, downloader) to'liq audit qilinmagan. Mustaqil (ikkinchi) reviewer o'tkazilmagan. Haqiqiy Telegram'da sinalmagan.

## Ruxsatlar
| Amal | Kim |
|---|---|
| Turnir holati, jadval, reglament, natija, room, slot | turnir egasi yoki bot admini |
| Jamoa tahriri, taklif, a'zolar | jamoa egasi yoki bot admini |
| Ro'yxatga yozish, waitlist, chiqish | faqat jamoa egasi |
| Check-in | jamoa egasi yoki kapitani |
| Room ma'lumoti | biriktirilgan jamoa a'zosi/egasi, tashkilotchi |
| Referal mukofoti/tasdiq | `perms: referral` |
| Konkurs boshqaruvi | egasi yoki `perms: giveaway` |

## Audit izlari
- Esports: `es_events` (admin boshqaning obyektida holat/natija o'zgartirsa `admin_audit_logs` ham).
- Natijalar: `v13_result_revisions`.
- Referral: `referral_events`, `v13_bonus_ledger` (UPDATE/DELETE trigger bilan taqiqlangan).
- Giveaway: `giveaway_events`.

## Ma'lum cheklovlar
1. **PTS/OCR (`pro.py`) natijalari esports leaderboardga o'tmaydi.** Esports natijasi qo'lda kiritiladi.
2. O'yinchi statistikasi profilga faqat taklif havolasi yoki "Men kapitanman" orqali qo'shilgan a'zoga bog'lanadi. Qo'lda yozilgan nickname faqat reytingda ko'rinadi.
3. O'yinchi takrorlanishi nickname va Telegram ID bo'yicha tekshiriladi; boshqa akkaunt + boshqa nickname aniqlanmaydi.
4. Anti-fraud telefon, o'zaro taklif va soatlik limitga (30) asoslangan. IP/qurilma tekshiruvi yo'q (Telegram bermaydi).
5. Konkursda obunani tekshirib bo'lmasa (bot admin emas), V11 kabi ishtirokchi g'olib bo'lishi mumkin.
6. Majburiy obuna qilinmagan yangi foydalanuvchining `ga_` / `tm_` havolasi obunadan keyin o'zi ochilmaydi: havolani qayta bosish kerak (`sub.py` o'zgartirilmadi).
7. Har kim turnir yarata oladi (V11 kabi). Umumiy reytingga faqat admin turnirlari kiradi.
8. Solo yozilish o'yinchi uchun 1 kishilik jamoa yaratadi; u "Jamoalarim" ro'yxatida ko'rinadi.
9. Uzun ro'yxatlar sahifalanmaydi, oxirgi/birinchi 20–40 ta yozuv ko'rsatiladi.
10. Yangi esports matnlari faqat o'zbekcha (V11 kabi).
