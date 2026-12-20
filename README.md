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
- PRO (beta 20–27 dekabr): rasmlardan avtomatik o'qish (AI ko'rish kerak).
- Baza Telegramdagi qadalgan zaxiradan avtomatik tiklanadi (Render qayta ishga tushsa ham hostlar/turnirlar saqlanadi).
- Admin panel: «Botni vaqtincha to'xtatish».

### v15
- Zaddeshka tugmalari +4…+10 (4, 5, 6, 10 alohida rangda), «Boshqa vaqt» 0–600 daqiqa.
- Host lichkasi: avtomatik (tugmani bosgan hostning Telegrami) yoki @username.
- Parol: carta bo'yicha (g1, g2…) yoki doim bir xil.
- Yangi hostga sozlamalarni o'zgartirish eslatmasi.
