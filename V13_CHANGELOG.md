# COMMUNITY V13 — o'zgarishlar (V11 asosida)

## Fayllar
**O'zgartirilgan (9):** `esports.py`, `esports_db.py`, `giveaway.py`, `giveaway_ui.py`, `referral.py`, `referral_ui.py`, `reg.py`, `reg_ui.py`, `tests/test_esports_platform.py`

**Yangi kod (4):** `v13_schema.py`, `esports_results.py`, `tests/test_v13.py`, `tests/test_v13_ui.py`

**Yangi hujjatlar:** `V13_CHANGELOG.md`, `V13_AUDIT.md`, `V13_DATABASE.md`, `V13_CALLBACK_MAP.md`, `V13_INTEGRATION_CONTRACTS.md`, `V13_TEST_REPORT.md`, `V13_PROGRESS.md`

`pro.py`, `bot.py`, `db.py`, `common.py`, `perms.py`, `migrations.py` o'zgartirilmagan.

## Yangi imkoniyatlar
- Turnir: tugmali boshqaruv, Toshkent vaqtida jadval, reglament, ochiq turnirlar ro'yxati, check-in, waitlist, no-show, round/match, slotlarni avtomatik biriktirish, Room ID, tarix.
- Jamoa: tag, logo, taklif havolasi (`/start tm_<kod>`) va qabul/rad, chiqish, a'zo chiqarish, kapitan almashtirish, roster lock, transfer tarixi.
- O'yinchi: nickname profili, match va jamoa tarixi, kill / o'rin / MVP. O'lim soni yig'ilmaydi, shuning uchun K/D ko'rsatilmaydi.
- Natija: kiritish → tasdiqlash/rad etish, reviziyalar tarixi.
- Leaderboard: turnir (jamoa, o'yinchi) va umumiy (faqat admin turnirlari), tie-break.
- Giveaway: g'oliblar soni va referal sharti, g'olib tasdig'i, tarix ekrani.
- Referral: o'zgarmas bonus ledger, takroriy telefon, o'zaro taklif va tezlik himoyasi.

## Tuzatilgan V11 xatolari
1. Majburiy obuna yoqilganda yangi foydalanuvchining `ref_` havolasi yo'qolardi.
2. Ro'yxat muddati o'tgandan keyin ham jamoa yozilardi.
3. Turnirdan chiqqan jamoa check-in qila olardi va qayta yozila olmasdi.
4. Bir o'yinchi bir turnirda ikki rosterga kira olardi.
5. Room slot berilganda bo'sh qiymat mavjud Room ID/parolni o'chirardi.
6. Esports buyruqlari guruhda ham ishlardi.
7. `/buyruq` turnir yoki jamoa nomi sifatida qabul qilinardi.
8. Bitta foydalanuvchi taklif orqali jamoaga ikki nickname bilan kira olardi.
9. `replace_winner` ishtirokchi bo'lmagan yoki avvalgi g'olibni ham qabul qilardi.
10. Yakunlash paytida xato bo'lsa konkurs qayta ishga tushguncha "yakunlanmoqda" holatida qolardi.
11. E'lon tugmasini ikki marta bosishga qarshi himoya qo'shildi.
12. Eski test 2027-01-10 dan keyin yiqiladigan sanalarga ega edi (2099 ga o'zgartirildi).

## Xulq-atvor o'zgarishlari (diqqat)
- `check_in → live`: kamida bitta check-in shart. Check-in qilmaganlar `no_show`, qolganlar roster lock bo'ladi.
- `review → completed`: kamida bitta tasdiqlangan natija va 0 ta kutilayotgan natija shart.
- Solo/duo jamoasida asosiy o'yinchilar soni aynan 1/2 bo'lishi kerak.
- Waitlist faqat slotlar to'lganda ishlaydi; navbat bor paytda to'g'ridan-to'g'ri yozilib bo'lmaydi.
- Bot adminlari boshqalarning turnir/jamoasini boshqara oladi (auditga yoziladi).
- Begona odam turnir ekranini ochsa, ruxsat xatosi o'rniga ochiq ko'rinish chiqadi (draft bundan mustasno).
- Taklif kodi standart 7 kun amal qiladi.
- `referral.grant/admin_confirm/admin_cancel` endi `referral` huquqini o'zi ham tekshiradi.
