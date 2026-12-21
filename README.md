# PUBG host boti (3-bosqich)

## Ishga tushirish

1. Python 3.10+ kerak.
2. `pip install -r requirements.txt`
3. Skrinshotdan ID o'qish uchun serverda Tesseract o'rnating:
   `sudo apt install tesseract-ocr` (Windows/Mac uchun alohida o'rnatiladi).
   Tesseract bo'lmasa bot ishlaydi, faqat skrinshot o'rniga ID ni matn qilib yuborish kerak bo'ladi.
4. `.env.example` ni `.env` ga nusxalab to'ldiring:
   - `BOT_TOKEN`, `ADMIN_IDS` (bosh admin ID si) majburiy.
   - `API_ID`, `API_HASH`: akkaunt ulash uchun. https://my.telegram.org > API development tools
     orqali bir marta olinadi, bitta juft hamma hostlarga yetadi. Bo'sh qolsa, akkaunt ulash o'chiq bo'ladi.
5. `python bot.py`

Eski `bot.db` bo'lsa o'chirmang: yangi ustun va jadvallar o'zi qo'shiladi.

## Hostlar uchun

**Post yaratish:** 3 / 4 / 5 ta karta tanlanadi, har karta uchun ID matn yoki skrinshot bilan yuboriladi.
- Matn bilan yozilgan ID darhol postga aylanadi.
- Skrinshot OCR bilan o'qiladi va avval tasdiqlashga chiqadi: **✅ To'g'ri** / **✏️ Tahrirlash** / **⬅️ Orqaga**.
  OCR bir nechta variant topsa, qolganlari alohida tugma bo'lib chiqadi. Aniqroq natija uchun skrinshotni "fayl" sifatida yuborish ham mumkin.
- Pastdagi **+4 ... +11** tugmalari: Start time = ID yuborilgan vaqt + tanlangan daqiqa (tanlangani ✅ bilan, saqlanib qoladi).
  Masalan +5 tanlangan va ID 20:00 da yuborilsa, Start time 20:05.
- Post 1-kartadan avto boshlanadi. Boshqa kartadan boshlash uchun karta soni tanlangach chiqadigan tugmalardan yoki pastdagi **Kartani tanlash** tugmasidan foydalaning.
- "Oldingisini qayta" tugmasi oldingi karta ID sini qayta kiritish uchun.

**Post tugmalari:** post tagida faqat 2 ta rangli tugma: yashil «Lobby ID ni nusxalash» va ko'k «Host bilan bog'lanish».
Lobby ID postda avtomatik mono (`<code>`) bo'ladi, ustiga bosilsa nusxalanadi.

**Postni tuzatish:** menyudagi "Postni tuzatish" tugmasi oxirgi 5 ta postni ko'rsatadi. Tanlab, to'g'ri ID ni yozasiz:
post botda tahrirlanadi, akkaunt orqali yuborilgan bo'lsa chatlardagi xabarlar ham tahrirlanadi (Start time o'zgarmaydi).
"Chatlarga qayta yuborish" tugmasi postni chatlarga yangidan yuboradi.

**Slot nomlari:** asosiy menyudagi "Slot nomlari" tugmasi. Slotlar yozilgan matnni yuborasiz, bot faqat jamoa nomlarini
qatorma-qator qaytaradi ("вход" va bo'sh slotlar tashlab yuboriladi, emoji va bezak belgilar olib tashlanadi). Natija nusxalanadigan blok ichida keladi.

**Sozlamalar** (har host uchun alohida): vaqt farqi (+4 ... +11 yoki istalgan son), parol boshlanishi,
kik/zaddeshka username, ogohlantirish matni, kartalar tartibi, post qolipi (`{n} {map} {id} {pw} {time} {contact} {note}`).
Har maydonda "Standartga qaytarish" bor. Tezkor buyruq: `/vaqt 5`.

**Akkaunt va chatlar** (Sozlamalar ichida):
1. "Akkauntni ulash": telefon raqam, Telegram yuborgan kod, kerak bo'lsa 2FA parol.
   Kodni **bo'shliq bilan** yozing (1 2 3 4 5), aks holda Telegram uni bekor qiladi.
   Kod va parol xabarlari botdan keyin o'chiriladi.
2. "Chatlarni tanlash": akkauntdagi guruh, kanal va lichkalardan belgilang (eng ko'pi 20 ta),
   yoki "Chat qo'shish" orqali @username / havola bilan qo'shing.
3. "Avto yuborish" yoqilsa, post yaratilishi bilan u host akkauntidan tanlangan chatlarga fonda ketadi
   (chatlar orasida 1.5-3 soniya pauza). Oxirida "Chatlarga yuborildi: 3/3" hisoboti keladi.
4. "Akkauntni uzish" sessiyani va chatlar ro'yxatini o'chiradi.

Cheklovlar va xavfsizlik:
- Akkaunt orqali yuborilgan xabarlarda **nusxalash / ulashish / bog'lanish tugmalari bo'lmaydi**
  (Telegram akkauntlarga inline tugma qo'yishga ruxsat bermaydi). Tugmalar faqat botning o'z postida chiqadi.
- Faqat botda yaratilgan postlar yuboriladi, erkin matn yuborish yo'q. Xabarlar o'qilmaydi.
- Sessiya bazada Fernet bilan shifrlangan. Kalit `SESSION_KEY` yoki `.session_key` faylida,
  uni va `bot.db` ni zaxiralab, begonaga bermang.
- Telegram akkauntni spam deb cheklashi mumkin. Faqat o'z turnir chatlaringizga yuboring.
- Host istalgan payt Telegram > Sozlamalar > Qurilmalar orqali "PUBG Host Bot" seansini tugatishi mumkin.

## Admin panel

"Admin panel" tugmasi (faqat adminlarga ko'rinadi):
- **Statistika:** foydalanuvchilar, hostlar, ulangan akkauntlar, bugun / 7 kun / jami postlar, eng faol hostlar
- **Hostlar:** qo'shish (ID yoki @username), olib tashlash
- **Adminlar:** qo'shish va olib tashlash faqat bosh admin (`ADMIN_IDS`) uchun
- **Kanallar:** "Turnir kanallar" tugmasida chiqadigan kanallar ro'yxati
- **Xabar yuborish:** hammaga yoki faqat hostlarga (matn, rasm, video, formatlash bilan)
- **Matnlar:** salomlashuv, kanallar sarlavhasi, hostlar uchun qo'llanma, bog'lanish matni
- **Menyu tugmalari:** oddiy foydalanuvchi tugmalarini va akkaunt ulash funksiyasini yoqish / o'chirish

### Majburiy obuna
Admin panel > **Majburiy obuna**. Qadamlar (botning o'zida ham "Qanday ulanadi?" tugmasi bor):
1. Botni kanal/guruhga **administrator** qiling (yopiq kanalda "taklif havolasini yaratish" huquqi bilan).
2. Ochiq kanal/guruh: `@username` yuboring. Yopiq kanal: undan istalgan postni botga **forward** qiling.
   Yopiq guruh: guruhda `/id` yozing (faqat adminlarga javob beradi), chiqqan `-100...` ID ni botga yuboring.
3. Bot admin ekanini tekshiradi, yopiq bo'lsa taklif havolasini o'zi yaratadi va ro'yxatga qo'shadi.

Foydalanuvchi (adminlardan tashqari) obuna bo'lmaguncha botdan foydalana olmaydi: ko'k kanal tugmalari va yashil "✅ Tekshirish" tugmasi chiqadi.
Agar bot kanalda admin bo'lmay qolsa, to'sish o'chadi va adminga ogohlantirish keladi. "🔄 Holatni tekshirish" har bir kanal uchun ✅/⚠️ ko'rsatadi.
Rangli tugmalar Bot API 9.4+ talab qiladi: `pip install -U aiogram` va yangi Telegram ilovasi. Eski versiyada tugmalar rangsiz ishlayveradi.

### Statistika, OCR va xatolar
- **Statistika:** foydalanuvchilar, bloklaganlar, kunlar bo'yicha postlar grafigi, eng faol hostlar (7 kun va butun vaqt), OCR aniqligi.
- **OCR va xatolar:** OCR natijalari hisobi (to'g'ri / tuzatilgan / o'qilmagan) va "Muammoli rasmlar" tugmasi: o'qilmagan yoki qo'lda tuzatilgan skrinshotlar adminga yuboriladi, OCR ni sozlash uchun ishlatiladi.
- Kutilmagan xatolar jurnalga yoziladi va adminlarga yuboriladi (bir xil xato 10 daqiqada bir marta).
- Post oqimi holati bazada saqlanadi: bot qayta ishga tushsa ham jarayon yo'qolmaydi.

Buyruqlar: `/addhost`, `/delhost`, `/addadmin`, `/deladmin`, `/hosts`, `/settext`.
Host Telegram ID sini @userinfobot orqali bilish mumkin. Host avval botga /start bosishi kerak.

## AI chat
Admin panel > **AI chat** > «🔑 API kalit kiritish». Kalit boshlanishidan provayder o'zi aniqlanadi
(OpenAI, Anthropic/Claude `sk-ant-`, Gemini `AIza`, Groq `gsk_`, OpenRouter `sk-or-`).
Boshqa OpenAI-mos xizmat uchun «Base URL», kerak bo'lsa «Model» va «Ko'rsatma» (prompt) ni kiriting.
Kalit kiritilgach, hamma foydalanuvchining menyusida **🤖 AI chat** tugmasi chiqadi (Yoqish/O'chirish tugmasi bor).
Kalit shifrlangan holda bazada saqlanadi, kiritilgan xabar chatdan o'chiriladi.
Oddiy foydalanuvchi uchun soatiga 40 ta xabar limiti bor (`ai.py` ichida `USER_LIMIT_PER_HOUR`).

## Fayllar

- `ai.py`: AI chat va uning admin sozlamalari

- `bot.py`: ishga tushirish, menyu, post yaratish oqimi, OCR tasdiqlash
- `ocr.py`: skrinshotdan ID o'qish
- `slots.py`, `slotparse.py`: slot nomlari bo'limi
- `fix.py`: postni tuzatish
- `sub.py`: majburiy obuna
- `storage.py`: FSM holatini bazada saqlash
- `settings.py`: host sozlamalari
- `userbot.py`: akkaunt ulash (Telethon), chat tanlash, avto yuborish
- `admin.py`: admin panel
- `common.py`: umumiy sozlamalar, tugma matnlari, post qolipi
- `db.py`: SQLite baza

## Render bepul Web Service (diskssiz)
1. Render > New > Web Service > GitHub repo > Runtime: Docker > Instance Type: Free.
2. Environment: `BOT_TOKEN`, `ADMIN_IDS`, `TZ_NAME=Asia/Tashkent`, **`SESSION_KEY`** (bir marta yaratiladi:
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`; bir xil qolsin, aks holda ulangan akkauntlar qayta ulanadi).
3. Render uxlamasligi uchun https://uptimerobot.com da HTTP monitor yarating: manzil `https://<xizmat>.onrender.com/health`, har 5 daqiqada.
4. Baza zaxirasi: bot `bot.db` ni adminlarga har 6 soatda (`BACKUP_HOURS`) fayl qilib yuboradi, `/backup` buyrug'i hozir yuboradi.
   Baza o'chib ketsa (Render qayta ishga tushganda), oxirgi `bot-....db` faylni botga yuboring va "Ha, tiklash" ni bosing.

## 📊 Natija hisoblash (pts)
Hostlar uchun: asosiy menyudagi **📊 Natija hisoblash** tugmasi. Turnir ochish (kanal nomi + host nomi), jamoalar (1–25 slot, bittalab yoki hammasini birdan), har o'yin uchun Top1, Top2… bo'yicha jamoa va kill kiritish (tugmalar bilan), bonus/jarima ±1–20, tezkor jarimalar (parashyut −10, samares −10, samares ob yurish −5), umumiy jadval rasmi va matn ko'rinishi. Reglament: 10/6/5/4/3/2/1/1, 1 kill = 1 pts; tenglikda Top1 soni → PP → oxirgi o'yin o'rni.

### v14
- Pastki menyu: PTS CALCULATOR, Rezni yuklab olish, Top Fraggers, Dizaynlar; Match N tugmalari, kill 0–30.
- (eski) PRO AI-ko'rish bilan edi; v17 da lokal OCR bilan almashtirildi (pastga qarang).
- Baza Telegramdagi qadalgan zaxiradan avtomatik tiklanadi (Render qayta ishga tushsa ham hostlar/turnirlar saqlanadi).
- Admin panel: «Botni vaqtincha to'xtatish».

### v15
- Zaddeshka tugmalari +4…+10 (4, 5, 6, 10 alohida rangda), «Boshqa vaqt» 0–600 daqiqa.
- Host lichkasi: avtomatik (tugmani bosgan hostning Telegrami) yoki @username.
- Parol: carta bo'yicha (g1, g2…) yoki doim bir xil.
- Yangi hostga sozlamalarni o'zgartirish eslatmasi.

### v16
- Admin: «Zaxira», «Render soati» (oylik 750 soat hisobi), «Hostlar faoliyati», «Xatolar tarixi».
- Natija: jarima/bonus sabablari jadval tagida, bonus tugmalari +1/+2/+5/+8/+10, bitta qatorni tahrirlash,
  «Fayl sifatida» (asl sifat), shrift botning o'zida (`fonts/`).
- Reglament: kanal havolasi va turnir bo'yicha ochkolarni o'zgartirish.
- Uch til: o'zbek, rus, ingliz (`/lang`). Tarjimalar `i18n_data.py` da; yetishmagan matn o'zbekcha qoladi.
- Yagona «Qo'llanma» (`guide.py`).

### v17 — «📸 Screenshot orqali rez va fraggers»

Host o'yin screenshotlarini (jamoalar ro'yxati + natija sahifalari, 25 tagacha; **«Fayl» sifatida yuborish tavsiya etiladi**)
yuboradi → **📊 HISOBLASH** → preview → (✏️ tahrir) → **✅ TASDIQLASH** → Overall Standings va Top 5 Fraggers postlari.
**Hech qanday AI/Vision API ishlatilmaydi** — hammasi lokal OCR (Tesseract + OpenCV). `ai.py` (chat) o'zgarmagan.

Fayllar: `result_ocr.py` (rasm → bloklar), `result_parser.py` (sahifalarni bitta matchga birlashtirish),
`result_matcher.py` (nik → slot), `result_service.py` (preview, tekshiruv, tahrir, hisobot), `pro.py` (faqat Telegram),
`ptsdb.py` (`t_pending`, `t_shots`, atomik `commit_match`), `ptsrender.py` (yangi 2 poster, shrift zaxirasi),
`ocr_assets/digit_bank.npz` (raqam shablonlari), `tests/` (12 ta qabul testi: `python -m pytest tests`).

Xavfsizlik: tasdiqlashgacha bazaga hech narsa yozilmaydi; pending bazada (restartdan keyin tiklanadi);
bir xil rasm (SHA256) ikki marta hisoblanmaydi; bir match raqami ikki marta tasdiqlanmaydi;
tasdiqlangan matchni qayta tahrirlash eski natija/killni to'liq almashtiradi; boshqa hostning turniriga kirib bo'lmaydi.

Cheklovlar (halol):
- Nik OCR si PUBG ning stilizatsiyalangan shriftida ~50% aniq (D/O, R/K kabi xatolar). Shubhali nik belgilanadi,
  slot avtomatik faqat ishonchli bo'lsa qo'yiladi; aks holda «❓ Aniqlanmadi — qo'lda tanlang». Tasdiqlangan rosterdan keyin
  nik tuzatiladi. Top 5 postiga chiqishdan oldin nikni ✏️ orqali tekshiring.
- Rasm Telegram'da siqilsa (≤1280 px) OCR buzilishi mumkin (testda 2 sahifa to'liq o'qilmadi) — bot ogohlantiradi.
- Raqam shablonlari (`digit_bank.npz`) berilgan 5 ta screenshotdan qurilgan; 5–9 va ikki xonali killar namunada yo'q edi.
  Boshqa ko'rinishda xato bo'lsa: `python tests/build_digit_bank.py` bilan qayta quring. Noaniq kill hech qachon 0 deb olinmaydi.
- Bepul Render CPU sekin: sahifa boshiga 2–6 soniya (log: o'rtacha/maksimal vaqt).
- Docker: tesseract eng/rus/fra/chi-sim, `fonts-noto-cjk`, OpenCV, rapidfuzz.

### v17.1 — tezlik va qulaylik
- OCR: nik qatorlari bitta Tesseract chaqiruvida o'qiladi (sahifa boshiga ~2× tez; sekin CPU'da farq kattaroq).
- Har rasm yuborilishi bilan fonda o'qiladi; hamma rasm uchun BITTA yangilanuvchi xabar («✅ O'qildi: 5/6, ❌ qabul qilinmadi: 1,
  📭 rasmda yo'q slotlar: …»). «📊 HISOBLASH» endi tezkor (OCR allaqachon bajarilgan). Yetishmayotgan rasmni keyin ham yuborish yoki
  previewdan «➕ Yana rasm qo'shish» mumkin; xato rasm qayta yuborilsa qayta o'qiladi.
- Ixcham preview: jamoa nomi/kill/PP/KP/TT, shu matchning eng ko'p kill qilganlari (jamoasi bilan), muammolar guruhlangan;
  «👥 O'yinchilar» va «🏆 Overall» alohida tugmalarda. Qo'lda jamoa qo'shish («➕ Jamoa»: `slot o'rin kill`).
- Turnir yaratilganda 3/4/5 carta so'raladi; «Rezni yuklab olish» match tugmalari shunga qarab; posterlarda «3/5» yoziladi;
  ikkala poster bir vaqtda (albom) yuboriladi.
- Matn kutish holati menyu tugmalari va buyruqlarni yutmaydi; Week/Day erkin formatda («Week 1, Day 3»).
- `/lang`, `/language`, `/til` — til tanlash.
- Testlar: `tests/test_pro_flow.py` Telegram oqimini aiogram **soxta (stub)** moduli bilan sinaydi (haqiqiy aiogram bo'lsa u ishlatiladi).

### v17.2
- Week/Day standart `0 0` (postda «Week 00 · Day 00»), `/weekday` yoki ✏️ Tahrirlash → 📅 orqali o'zgartiriladi.
- «Save lobby» (oldingi matchlar rosteri) moslashda ENDI ISHLATILMAYDI: o'yinchilar almashadi, shuning uchun slot faqat shu match
  rasmlaridagi lobby (jamoalar ro'yxati) sahifalaridan aniqlanadi. Slotsiz jamoa qolsa, bot qaysi slotlar lobby rasmida
  ko'rinmaganini aytadi — o'sha lobby rasmini qo'shing.
- Buyruqlar (`cmds.py`, «/» menyusida rol bo'yicha): ommaviy `/profil /lang /cancel /dizayn /id`; host `/turnirlar /natija /fraggers
  /match /screenshot /weekday /vaqt`; admin `/stats /broadcast /ban /unban /pro /logs /ping /tugma` + eski admin buyruqlari.
- `/tugma` (bosh admin): tugma rangi, xabar ostidagi tugma matni va premium emoji (pastki menyu matni o'zgarmaydi — handlerlar
  matn bo'yicha ishlaydi). Premium emoji Telegram talabiga ko'ra bot egasida Premium bo'lganda ko'rinadi.
- Admin'ga «Tugmada xabar kelmadi» va vaqtinchalik tarmoq (Connection reset) xatolari endi yuborilmaydi / tarixga yozilmaydi.

### v17.3 — Top 5 Fraggers qolip dizayni
`ptsrender.render_fraggers_poster` endi `ocr_assets/top5-template.jpg` qolipi ustiga yozadi (veb-generatordagi koordinatalar bilan):
tashkilotchi (host), 2 qatorli gradient sarlavha (turnir nomi), Week/Day, 5 ta nik + kill, pastda «MATCH 3/5».
Shriftlar: `fonts/Anton-Regular.ttf`, `fonts/Montserrat-VF.ttf` (OFL) + rus/xitoy/fransuz uchun zaxira shriftlar. Eski navy dizayn: `style="navy"`.
Qolipni almashtirish uchun shu nomdagi rasmni (2400×2455) almashtiring; koordinatalar `render_fraggers_poster` ichida.

### v17.4 — AI ko'rish (Gemini) bilan o'qish
`ai_vision.py`: har screenshot Gemini'ga yuboriladi (rasmlar PARALLEL, bir match ~5–15 soniya) va `result_ocr.Page` ko'rinishida
qaytadi — parser, preview, tahrir, tasdiqlash o'zgarmagan. Model tartibi: `gemini-3.1-flash-lite` → `gemini-3-flash-preview` → `gemini-2.5-flash`
(429/503 da qayta urinish, so'ng keyingi model). AI ishlamasa yoki kalit bo'lmasa avtomatik lokal OCR (Tesseract).
- Sozlash: Render → Environment → `GEMINI_API_KEY` (aistudio.google.com/apikey). Kalit GitHub'ga yozilmaydi. `AI_VISION=0` — o'chirish.
- Modelga qat'iy qoida: nikni aynan ko'chirish, kill o'qilmasa `null` (hech qachon 0 emas), shubhali qatorlarga `unsure` — bot ularni «shubhali» deb belgilaydi.
- `/ping` (admin) AI holatini ko'rsatadi. Testlar soxta javoblar bilan (`tests/test_ai_vision.py`); haqiqiy API sandbox'da sinalmagan.
- Slotlar baribir lobby (jamoalar ro'yxati) rasmidan aniqlanadi.

### v18 — 📢 AVTO XABAR (yangi modul)

**Admin panel → 📢 AVTO XABAR** (yoki `/avto`). Bitta e'lonni (matn / rasm+izoh / video+izoh) tanlangan guruhlarga jadval
bo'yicha ketma-ket yuboradi: guruhlar orasida N soniya, hamma guruh tugagach M soat kutadi va sikl takrorlanadi
(interval sikl **tugaganidan** keyin boshlanadi). Xabar host/admin akkauntidan yuboriladi, shuning uchun avval
Sozlamalar → Akkaunt orqali akkaunt ulangan bo'lishi kerak.

**Menyu:** ➕ Yangi xabar · 📋 Boshqaruv · 👥 Guruhlar · ⏱ Jadval · 📊 Statistika · 📑 Shablonlar · 🕘 Admin tarixi · ⚙️ Sozlamalar.

**Vazifa oqimi:** nom → xabar (formatlash, havola, emoji, spoyler saqlanadi; forward qilsa bo'ladi) → guruhlar (faqat akkaunt yoza
oladiganlari tanlanadi, 🚫 belgilanganini tanlab bo'lmaydi) → jadval → preview → 🚀 Ishga tushirish.

**Admin hamma narsani o'zi sozlaydi** (har vazifa uchun alohida):
- ⏱ interval: 30 daq … 24 soat tugmalari yoki o'zi (`2`, `90m`, `1.5 soat`, `1:30`, `1 kun`);
- ⏳ guruhlar orasidagi kutish («zaddeshka»): 3 … 60 soniya yoki o'zi (`12`, `1m`);
- 🔁 takrorlash yoki bir marta; 🕐 boshlanish vaqti (`18:30`, `25.12 20:00`); 🏁 tugash sanasi; 🔢 sikllar soni;
- ⚙️ Sozlamalar: yangi vazifalar uchun standart interval/kutish.
- Bosh admin xavfsizlik chegaralarini belgilaydi: eng kam kutish (2 s), eng kam interval (5 daq), vazifadagi eng ko'p guruh (50),
  akkaunt uchun kunlik limit (500), ketma-ket nechta xatodan keyin guruh o'chiriladi (3), kirish huquqi (barcha adminlar yoki ro'yxat).

**Boshqaruv:** ⏸ Pauza · ▶️ Davom ettirish · ⏹ To'xtatish · 🔁 Qayta boshlash (yangi sikl darhol) · 📝 xabarni almashtirish ·
👥 guruhlarni o'zgartirish (yuborilayotgan vazifada ham) · 🗑 o'chirish (tarix saqlanadi).

**Himoya:** FloodWait (kutadi, uzun bo'lsa shu vaqtgacha to'xtab turadi) · restartdan keyin bazadan tiklanadi, sikl o'rtasidan davom etadi ·
bir siklda bir guruhga ikki marta yuborilmaydi (yuborishdan oldin bazaga yoziladi, noaniq holat qayta yuborilmaydi) ·
chiqarilgan / yozish huquqi yo'qolgan guruh tarixga yoziladi va ketma-ket xatodan keyin o'chiriladi · akkaunt uzilsa vazifa pauzaga o'tadi ·
admin ruxsati bekor qilinsa yangi yuborishlar to'xtaydi · bitta akkauntdan bir vaqtda bitta yuborish jarayoni.

**Qo'shimchalar (tavsiyalar):** bir nechta vazifa · 📑 shablonlar · 🧪 sinov (faqat bitta guruhga) · bugungi hisobot (statistika) ·
vazifa nomi · avtomatik tiklash · 🕘 adminlar tarixi (kim yaratdi/o'zgartirdi/to'xtatdi) · 📄 tarixni CSV fayl qilish ·
sikl tugaganda egasiga hisobot.

**Cheklovlar (halol):** akkaunt xabarida inline tugma bo'lmaydi (forward qilingan postdagi URL tugmalar matn tagiga havola qilib qo'shiladi);
rasm/video 20 MB gacha, izoh 1024 belgigacha; Render diskisiz bo'lsa rasm/video fayli qayta ishga tushganda botdan qayta yuklanadi.
Haqiqiy Telegram akkaunti bilan sandbox'da sinalmagan: yuborish qatlami soxta Telethon klienti bilan sinalgan (`tests/test_auto_message.py`).
Birinchi ishga tushirishda avval 🧪 Sinov tugmasi bilan bitta guruhda tekshirib ko'ring.

Fayllar: `auto_message.py` (mantiq), `auto_message_db.py` (4 ta jadval + shablon va tarix jadvallari; migratsiya `init()` da),
`auto_message_scheduler.py` (jadval), `auto_message_sender.py` (yuborish), `auto_message_ui.py` (tugmalar).
Mavjud V17 bazasi o'chirilmaydi: yangi jadvallar `CREATE TABLE IF NOT EXISTS` bilan qo'shiladi.
