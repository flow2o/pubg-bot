# PUBG ESPORTS PLATFORM — PROFESSIONAL ROADMAP

## Maqsad
Mavjud PUBG Telegram botni qayta yozmasdan, uning ishlayotgan funksiyalari va foydalanuvchi ma'lumotlarini saqlagan holda turnirlar, jamoalar, o'yinchilar, reyting, moderatsiya, mukofotlar va keyinchalik web/API bilan ishlaydigan platformaga bosqichma-bosqich kengaytirish.

## O'zgarmas muhandislik qoidalari
1. Ishlayotgan handler, callback, buyruq, jadval va eski post formatlari sababsiz olib tashlanmaydi.
2. Har bir DB o'zgarishi versiyalangan migratsiya, migratsiyadan oldingi backup va rollback/recovery rejasi bilan keladi.
3. Yangi modullar eski moduldan aniq interfeys orqali foydalanadi; `bot.py` faqat composition/ishga tushirish nuqtasi bo'lib qoladi.
4. Har bir bosqichda unit/integration testlar, `compileall`, mavjud testlar va regressiya tekshiruvi bajariladi.
5. Telegram/Gemini/Telethon bilan jonli testlar faqat test bot va ruxsat etilgan test guruhlarida, foydalanuvchi roziligi bilan bajariladi.
6. Token, API key, session, telefon raqami va shaxsiy ma'lumotlar repozitoriyga yoki loglarga yozilmaydi.
7. PUBG o'yinidan rasmiy real-time API mavjud deb taxmin qilinmaydi. Statistikalar tasdiqlangan screenshot/OCR yoki admin kiritgan natijadan olinadi; manba va tasdiq holati saqlanadi.

## 0-bosqich — Audit va xavfsiz boshlang'ich nuqta
**Vazifa:** arxitektura, DB sxemasi, routerlar, callbacklar, schedulerlar, ruxsatlar va testlarni xaritalash.

**Qabul mezonlari:**
- Modul/handler/callback inventari.
- DB jadval va migratsiya xaritasi.
- Eski funksiyalar uchun regressiya ro'yxati.
- Xavfsizlik va deploy risklari ro'yxati.
- Toza muhitda test natijalari qayd etilgan.

## 1-bosqich — Barqarorlik, observability va OCR/PTS ishonchliligi
- `request_id`, `match_id`, `tournament_id` kontekstli structured logging.
- OCR natijasiga confidence, noaniq maydonlar va tasdiqlash holati.
- Faqat shubhali maydonni qayta o'qish; xom OCR va tuzatilgan qiymat audit tarixi.
- PTS reglamentini konfiguratsiyalash: placement, kill, bonus, tie-break va versiya.
- Natijani tasdiqlashdan oldin preview; dublikat screenshot/match aniqlash.
- Xatoliklar, navbatlar va scheduler holati uchun admin health panel.

**Qabul mezonlari:** bir xil kirish ma'lumoti bir xil natija beradi; har bir qo'lda tuzatish kim/tomonidan/qachon o'zgartirilgani bilan saqlanadi; eski PTS oqimi regressiyasiz qoladi.

## 2-bosqich — Tournament Manager
- Turnir yaratish: nom, format, xarita, sana/vaqt, slot, qoidalar, ro'yxatdan o'tish muddati.
- Solo/Duo/Squad va round/match modeli.
- Slot/room assignment, kutish ro'yxati, check-in va no-show holati.
- Turnir statuslari: draft, registration, check-in, live, review, completed, cancelled.
- Turnir shablonlari va avtomatik eslatmalar.

**Qabul mezonlari:** bir turnirda bir xil jamoa/roster takroriy yozilmaydi; vaqt zonasi Asia/Tashkent; barcha status o'tishlari audit qilinadi.

## 3-bosqich — Team Management
- Jamoa profili, tag, logo, captain, roster va zaxira o'yinchilar.
- Taklif havolasi/kodi, qabul qilish va tarkibni tasdiqlash.
- Turnir uchun roster lock; lockdan keyingi almashtirish admin tasdig'i bilan.
- Free Agent qidiruvi, pozitsiya/rol, til va aloqa roziligi.
- Jamoa tarixi va transferlar jurnali.

**Qabul mezonlari:** bitta turnir matchida o'yinchi faqat bitta rosterda; roster lock qoidalari server tomonda tekshiriladi.

## 4-bosqich — Player Profile & Statistics
- PUBG nickname va platforma identifikatori (ixtiyoriy, maxfiylikka mos).
- Match, kill, placement, MVP, qatnashuv va natija tarixi.
- K/D yoki boshqa ko'rsatkichlar faqat hisoblash uchun yetarli ma'lumot bo'lsa ko'rsatiladi.
- O'yinchi statistikasi manbasi: OCR, admin tasdig'i yoki import.
- Profilni birlashtirish/nik almashtirish uchun tasdiqlangan jarayon.

**Qabul mezonlari:** statistikalar faqat tasdiqlangan matchlardan; qayta hisoblash imkoniyati; foydalanuvchi ma'lumotini tuzatish va o'chirish siyosati.

## 5-bosqich — Live Leaderboard
- Turnir, mavsum, jamoa va individual reytinglar.
- Placement/kill/bonus bo'yicha ochiq breakdown.
- Tie-break reglamenti va reglament versiyasi.
- Yangilanish vaqti va natija tasdiqlangan/tasdiqlanmagan belgisi.
- Telegram post kartalari va keyinchalik web leaderboard.

**Qabul mezonlari:** leaderboard faqat tasdiqlangan natijadan tuziladi; natija tahrirlanganda reyting atomik qayta hisoblanadi.

## 6-bosqich — Anti-Cheat, dispute va referee workflow
- Shikoyat yuborish, sabab turi, dalil fayli va muddat.
- Referee navbati, ko'rib chiqish, qaror va apellyatsiya.
- Shubhali natija/duplikat/nomuvofiqlik flaglari.
- Admin amallari uchun audit log va vakolatlar.
- Dalillarni saqlash muddati va maxfiylik cheklovi.

**Qabul mezonlari:** shikoyat natijani o'z-o'zidan o'zgartirmaydi; qaror vakolatli referee/admin tomonidan tasdiqlanadi.

## 7-bosqich — Prize Pool & Finance Ledger
- Sovrin jamg'armasi, taqsimot qoidalari va g'oliblar.
- To'lov/berish holati: pending, approved, paid, rejected, disputed.
- Har bir moliyaviy yozuvga reference, operator va vaqt.
- Telegram Stars yoki qonuniy to'lov provayderi integratsiyasi alohida tekshiruvdan keyin.
- Refund, chargeback va qo'lda berilgan sovrin uchun audit.

**Qabul mezonlari:** balansni faqat log yozuvlaridan qayta tiklash mumkin; admin tasdig'isiz payout bajarilmaydi; real pul oqimlari uchun yuridik va provayder talablari tekshiriladi.

## 8-bosqich — Premium, referral va community growth
- Premium tariflar, feature flags, limitlar va obuna muddati.
- Telegram Stars invoice/payment tekshiruvi (mavjud tgsvc imkoniyatlari bilan moslashtirish).
- Referal darajalari, bonus ledger, fraud limitlari.
- Giveaway javob muddati, avtomatik qayta tanlash va topshirish tasdig'i.
- Promo kodlar, host reputatsiyasi va hamkorlik.

**Qabul mezonlari:** to'lov holati Telegram/provider update orqali serverda tasdiqlanadi; takroriy payment update ikki marta hisoblanmaydi.

## 9-bosqich — Web Dashboard & API
- Avval read-only dashboard: turnirlar, jamoalar, reyting, statistika.
- Keyin autentifikatsiya, RBAC, rate limit va API versioning.
- Telegram ID bilan xavfsiz account linking.
- Webhook signature, idempotency key va audit.
- API hujjatlari va test muhiti.

**Qabul mezonlari:** API faqat ruxsat etilgan ma'lumotni chiqaradi; admin/host/participant rollari alohida tekshiriladi.

## 10-bosqich — Database va deploy evolyutsiyasi
- Hozirgi SQLite uchun backup/restore, migratsiya va integrity monitoringni mustahkamlash.
- SQLite'dan PostgreSQL'ga o'tish faqat schema/repository qatlamini tayyorlab, data migration rehearsal va rollback sinovidan keyin.
- OCR/AI va xabar yuborish kabi og'ir ishlar uchun task queue/worker ajratish.
- Scheduler lease, retry/backoff, dead-letter va idempotency.
- CI: lint, type checks, unit tests, integration tests, dependency audit.
- Staging/test bot va production deployni ajratish.

**Qabul mezonlari:** backup tiklanishi amalda sinovdan o'tgan; deploy rollback rejasi bor; production secretlari faqat environment/secret managerda.

## Birinchi sprint — hozir boshlanadigan ishlar
1. Repo inventari: barcha router, callback prefix, scheduler, DB jadval va admin permission xaritasi.
2. Test bazasi: `compileall` va mavjud pytest regressiya suite.
3. P0 risklar: doimiy DB saqlanishi, backup restore sinovi, secret scanning, dependency pinning.
4. OCR/PTS pipeline uchun test fixturelar va golden screenshotlar to'plami.
5. Tournament/Team/Match/Player uchun DB modeli — hali production jadvalga tegmasdan, schema design va migratsiya rejasini tayyorlash.

## Joriy tekshiruv qaydi (2026-12-28)
- `python -m compileall -q .`: muvaffaqiyatli.
- `python -m pytest -q --ignore=tests/test_auto_message.py`: 119 passed, 2 skipped.
- To'liq pytest yig'ish `telethon` paketi muhitda yo'qligi sabab `tests/test_auto_message.py` import bosqichida to'xtadi. Bu test yiqildi degani emas; dependency o'rnatilgach qayta ishga tushirilishi kerak.
- `AUDIT.md`da Telegram/Telethon/Gemini bilan jonli sinov o'tkazilmagani qayd etilgan. Ushbu ZIP asosida production Telegram xatti-harakati tasdiqlangan deb hisoblanmaydi.
- Render konfiguratsiyasida hozir `plan: free`; izohga ko'ra bu rejada doimiy disk yo'q. Production uchun persistent disk yoki tashqi PostgreSQL strategiyasi talab qilinadi.

## Hozircha scope tashqarisida
- PUBG o'yin serveridan rasmiy real-time statistikani olish — rasmiy va ruxsatli API mavjudligi tasdiqlanmaguncha va'da qilinmaydi.
- Avtomatik cheat-ban — faqat OCR yoki AI taxminiga asoslanib amalga oshirilmaydi; referee tekshiruvi shart.
- Real pul payout — to'lov provayderi, qonuniy talablar va foydalanuvchi tasdig'isiz avtomatlashtirilmaydi.


## Amalga oshirish holati — 2026-12-28

- **1-bosqich:** OCR preview sifat bahosi (0-100), AI/local/mixed source belgisi, tasdiqlangan OCR run jurnali, request ID, match ID bilan log, maydon tahrirlari auditi va PTS reglament versiyalari qo'shildi. Sifat bahosi OCR haqiqatining kafolati emas; host tasdig'i majburiy qoladi.
- **2-bosqich:** alohida Tournament Manager data/API va Telegram `/esports` interfeysi qo'shildi: status lifecycle, schedule, format/map/slot, waitlist, check-in/no-show, round/match, room slot assignment.
- **3-bosqich:** Team Management qo'shildi: captain, 4 asosiy + 2 zaxira, taklif kodi, roster snapshot/lock, turnirga yozilish, Free Agent katalogi va consent flag.
- **Player Statistics alohida modul sifatida bekor qilindi**; o'yinchi ma'lumotlari jamoa tarkibi ichida saqlanadi. Mavjud OCR Top Fraggers funksiyasi o'zgarmagan.
- **Sinov:** `compileall` o'tdi; `pytest --ignore=tests/test_auto_message.py` — 128 passed, 2 skipped. To'liq suite Telethon paketi sandbox'da yo'qligi sabab test collection bosqichida to'xtadi; tarmoq cheklovi sabab dependency o'rnatilmadi. Telegram bilan jonli sinov o'tkazilmadi.
- **Ishga tushirish:** deploydan keyin bot `db.init()` orqali v5 migratsiyasini backup bilan qo'llaydi. Test/staging botda `/esports` va yangi buyruqlarni smoke-test qilish productiondan oldin shart.
