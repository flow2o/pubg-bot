# TOURNAMENT COMMUNITY — yangilanish hisoboti (v17.3 + Community)


## 0. 2-yangilanish: yangi host bot (v17.2/v17.3) bilan birlashtirish
Yuklagan yangi ZIP (v17.2 / v17.3) ustiga Community qatlami qayta birlashtirildi. Yangi host funksiyalari saqlandi:
`cmds.py` («/» buyruqlar menyusi rol bo'yicha), `/tugma` (tugma rangi va premium emoji), Week/Day `0 0`, yangi Top 5 Fraggers qolip dizayni
(`fonts/`, `ocr_assets/top5-template.jpg`), OCR/lobby slot aniqlash yaxshilanishlari, parallel OCR, tarmoq xatolarini yashirish.

**Nima o'zgardi (sodda va aniq qilish uchun):**
1. **🎮 FOR HOST endi hammaga ochiq**: ro'yxatdan o'tgan har bir foydalanuvchi kira oladi (ro'yxatdan o'tmagan va bloklangan kira olmaydi). Admin panel > HOST boshqaruvi > «Hammaga ochish / Faqat tasdiqlanganlarga yopish» tugmasi bilan o'zgartiriladi (audit logga yoziladi). Yopilsa eski tartib: faqat host roli borlar.
2. **FOR HOST menyusi soddalashtirildi** (eski tugma nomlari va handlerlar o'zgarmadi, shuning uchun post/PTS/OCR oqimlari buzilmadi):
   - 1-qator: Post yaratish · Natija hisoblash
   - 2-qator: Slot nomlari · Postni tuzatish · Sozlamalar
   - Vaqt tugmalari (+4…+11) · Qo'llanma · 🏠 Asosiy menyu
   - Admin panel, AI chat, Aloqa, Turnir kanallar bu menyudan olib tashlandi (ular asosiy menyuda / YORDAM / SCRIMS ichida).
3. **Bitta bloklash tizimi**: `/ban`, `/unban` va admin paneldagi bloklash endi bitta joyga (`users.banned`) yozadi; eski `/ban` ro'yxati migratsiya (v2) bilan ko'chirildi. Bloklangan foydalanuvchiga tushunarli xabar chiqadi.
4. **Bitta profil**: `/profil` buyrug'i va 👤 PROFIL tugmasi bir xil ekranni ochadi.
5. `/menu` buyrug'i qo'shildi (asosiy menyuga qaytish); host buyruqlari FOR HOST ochiq bo'lsa hamma uchun «/» menyusida ko'rinadi.
6. Bot Editor ichida «🎨 Tugma rangi / premium emoji» tugmasi (v17.2 `/tugma` tahrirlagichiga yo'l). Premium emoji tugmalarda **qo'llab-quvvatlanadi** (Telegram talabi: bot egasida Premium; ishlamasa tugma oddiy ko'rinadi).

**Eslatma (yuklama):** FOR HOST hammaga ochiq bo'lgani uchun OCR/PTS yuklamasi oshadi. Render bepul CPU sekin: yuklama oshsa admin paneldan «Faqat tasdiqlanganlarga yopish» mumkin. Screenshot (OCR) funksiyasining «PRO ruxsatlari» (`/pro add`) tizimi o'zgarmagan.

## 1. Asosiy qoidalar bajarildi
- Eski funksiyalar olib tashlanmadi, ishlayotgan eski kod qayta yozilmadi (faqat kichik ulash nuqtalari qo'shildi, pastda).
- Eski `bot.db` o'chirilmaydi: yangi jadval/ustunlar migratsiya orqali qo'shiladi, migratsiyadan **oldin** `DATA_DIR/backups/` ga to'liq nusxa olinadi.
- Eski admin huquqlari saqlandi (oddiy adminga eski panelning hamma imkoniyati standart bo'yicha ochiq).
- Maxfiy token ZIP ichida yo'q; hammasi muhit o'zgaruvchilarida.

## 2. Yangi asosiy menyu (Bot Editor orqali o'zgaradi)
🎮 FOR HOST · 🌐 SCRIMS KANALLAR & FREE AGENTS · 👤 PROFIL · 💎 PRO + 📞 YORDAM (yonma-yon) · 👥 REFERAL + 🎁 GIVEAWAY (yonma-yon, pastda).
Admin uchun alohida «Admin panel» tugmasi (oddiy foydalanuvchiga ko'rinmaydi va server tomonida ham tekshiriladi).

**⭐ STARS & PREMIUM olib tashlandi** (so'rovingiz bo'yicha), o'rniga **💎 PRO** qo'shildi: hozircha faqat «tez orada ishga tushadi» xabari, ichida boshqa hech narsa yo'q.
Matnini Bot Editor'dan o'zgartirish mumkin. (Eslatma: eski kodda ichki «PRO» deb nomlangan rez-yuklash vositasi bor, u FOR HOST ichida o'zgarmagan, yangi 💎 PRO bo'limi bilan aloqasi yo'q.)

## 3. FOR HOST: eski va yangi menyu farqi
| | Eski (v17) | Yangi |
|---|---|---|
| Qayerda | Botning asosiy menyusi | Asosiy menyudagi 🎮 FOR HOST ichida |
| Tugmalar | Post yaratish, Sozlamalar, Slot nomlari, Xato tuzatish, PTS hisoblash, Turnir kanallar, Qo'llanma, Aloqa, AI chat, Admin, +4…+11 vaqt tugmalari | **Aynan shu tugmalar** + «🏠 Asosiy menyu» |
| Host bo'lmaganlar | Faqat umumiy tugmalar | FOR HOST ga kirganda host bo'lish yo'li tushuntiriladi |
| Turnir kanallar | Asosiy menyuda | SCRIMS KANALLAR bo'limida ham ko'rinadi (eski ro'yxat saqlangan) |

(Bu jadval 1-versiya holati. 2-yangilanishda FOR HOST menyusi soddalashtirildi: yuqoridagi 0-bo'limga qarang.)

## 4. Yangi tizimlar
- **Telefon raqami bilan ro'yxatdan o'tish**: Telegram «Contact» tugmasi; faqat o'z raqami (`contact.user_id == from_user.id`), forward va tayyor vizitka rad etiladi, matn bilan yozilgan raqam qabul qilinmaydi. Raqam shifrlanadi (Fernet), bitta raqam bitta akkauntga bog'lanadi. Admin raqamni faqat `phone_view` huquqi bilan ko'radi (har ko'rish audit logga yoziladi). Profilda faqat maskalangan ko'rinish.
  - **Eski foydalanuvchilar**: ma'lumotlari (PTS, host, postlar) saqlanadi. 7 kunlik grace davrida «⏭ Keyinroq» bilan davom etadi, so'ng raqam ulaguncha cheklanadi (ma'lumot yo'qolmaydi). Grace muddati `bot_settings.reg_grace_until`.
- **Profil**: ma'lumotlar, rollar, referal, slot, konkurs statistikasi, host faoliyati, sahifalangan faoliyat tarixi (keyset sahifalash).
- **Referal**: haqiqiy referal = yangi, ro'yxatdan o'tgan, majburiy kanallarda **tekshirilgan** obunali. Kanaldan chiqsa bekor qilinadi (yozuv saqlanadi), egasiga xabar boradi, admin ko'radi, qayta obunada tiklanadi (admin yoqib/o'chiradi). Mukofot: standart 20 ta = 1 HOST SLOT; admin sonni/nomini/slotni/shartini o'zgartiradi, o'chiradi, yangi daraja qo'shadi. Mukofot **atomik** beriladi (bir referal ikki marta sanalmaydi).
- **Giveaway**: 12 bosqichli yaratish ustasi (orqaga/bekor/preview/qoidalarni tasdiqlash), haftalik 7 ta limit (Toshkent, dushanba 00:00), kanal/guruh tekshiruvi, majburiy obuna, bir user_id = bir qatnashish, avtomatik yakunlash, tasodifiy (SystemRandom) g'olib, natija asl postga, g'oliblar va tashkilotchiga xabar, shikoyat, admin to'xtatishi/almashtirishi (audit log).
- **Bot Editor**: matnlar (uz/ru/en), tugma nomlari, joylashuv (yuqori/past/yonma-yon/yashirish), maxsus tugma (faqat matn yoki havola), media, preview → tasdiqlash, o'zgarishlar tarixi, avvalgi versiyaga qaytarish. Kod bajarilmaydi, tugma funksiyalari faqat ruxsat etilgan ro'yxatdan.
- **Admin panel**: Dashboard, foydalanuvchilar + qidiruv + to'liq tarix, HOST, Giveaway, Referal, Majburiy obuna (yangi: vaqtincha o'chirish), Bot Editor, Xabarnomalar, Statistika, Adminlar va huquqlar (13 ta alohida huquq), Database/backup, Audit log, Scrims, 🗂 Eski panel.
- **Scrims & Free Agents**: admin bo'lim/havola qo'shadi, nomini/tartibini o'zgartiradi, yashiradi; foydalanuvchi ko'radi.

## 5. Eski kodga qilingan o'zgarishlar (ulash nuqtalari)
`db.py` (migratsiya chaqiruvi, `list_required(only_active)`, user_roles ko'zgusi) · `common.py` (`main_kb` → bo'limga qarab `host_kb`/`community_kb`) · `bot.py` (yangi /start, routerlar, middleware, fon vazifalari, `allowed_updates`) · `sub.py` (referal nazorati, kanalni vaqtincha o'chirish) · `guide.py` (til tanlagach) · `admin.py` (yangi panel, eski panel `adm:legacy` ga ko'chdi, audit) · `pts.py`/`pro.py` (faoliyat tarixiga bitta qator).
Yangi modullar: migrations, secure, perms, activity, notifier, botcfg, botinfo, reg, reg_ui, menu_ui, referral, referral_ui, hslots, giveaway, giveaway_ui, adminsvc, adm_common, admin_ui, admin_ui2.

## 6. Telegram cheklovlari (yashirmayman)
1. **Kanaldan chiqish** hodisasini (`chat_member`) Telegram faqat bot kanalda administrator bo'lsa va `allowed_updates` da so'ralsa yuboradi; katta kanallarda kafolatlanmaydi. Shuning uchun qo'shimcha tekshiruvlar bor: har tekshiruvda middleware, mukofotdan oldin, admin «qayta tekshirish», har 6 soatda davriy tekshiruv. Tekshirib bo'lmasa referal «tasdiqlangan» deb sanalmaydi.
2. **Telefon**: Bot API manual yuborilgan vizitka raqamining haqiqiyligini 100% kafolatlay olmaydi. Qo'llanilgan himoya: `user_id` mosligi, forward va vizitka rad etilishi, bitta raqam = bitta akkaunt. Haqiqiy SMS-tasdiq Bot API'da yo'q.
3. **Custom (Premium) emoji**: matnlarda `<tg-emoji>` orqali saqlanadi; tugmalarda `/tugma` orqali qo'yiladi. Ikkalasi ham Telegram qoidasiga ko'ra bot egasida Premium bo'lishiga bog'liq; ishlamasa oddiy emoji ko'rinadi.
4. **Stars/Premium**: so'rovingiz bilan qo'shilmadi.
5. Giveaway uchun tashkilotchi ham kanalning administratori bo'lishi shart (boshqalarning kanaliga post yuborilmasligi uchun). Obunani tekshirib bo'lmasa qatnashish tasdiqlanmaydi.

## 7. Test holati (halol)
- Yangi: 44 ta test (v17.2 `test_cmds` ham kiradi) (`python tests/run_all.py` yoki `python -m pytest -q`), hammasi o'tdi: migratsiya (haqiqiy v17 bazasi fixture'da), ro'yxatdan o'tish, middleware, profil, referal (kanaldan chiqish, 20 chegara, atomiklik), giveaway (limit, qatnashish, yakunlash, g'olib), huquqlar, Bot Editor, PRO placeholder.
- Mening muhitimda `aiogram`, `pytest`, `rapidfuzz`, `cv2` o'rnatilmagan va tarmoq yo'q edi, shuning uchun: (a) Telegram qatlami soxta Message/Bot bilan sinaldi, **haqiqiy Telegram serverida sinalmadi**; (b) eski `test_pipeline.py` va `test_pro_flow.py` (OCR/PTS) bu yerda **ishga tushirib bo'lmadi** (ular v17 da ham shu sababli ishlamaydi). Ularning kodiga tegmadim (faqat `pts.py`/`pro.py` ga bitta `activity.log` qatori). Deploydan oldin o'zingizda: `pip install -r requirements.txt pytest && python -m pytest -q`.


## community-9 — PUBG Esports Manager
- `/esports`: yangi turnir va jamoa boshqaruvi.
- Tournament Manager: Solo/Duo/Squad, map/schedule, registration/check-in/live/review/completed, waitlist, rounds/matches, room assignment.
- Team Management: captain, asosiy tarkib va zaxira, taklif kodi, roster snapshot/lock, Free Agent qidiruvi.
- OCR/PTS: sifat bahosi, source tracking, tasdiqlangan natija auditi va versiyalangan reglament.
- Alohida Player Statistics moduli qo'shilmadi; o'yinchilar jamoa rosteri ichida boshqariladi.
- Eski PTS/OCR/Top Fraggers va boshqa bot modullari saqlab qolindi.

## Slot parser va Giveaway soddalashtirish
- Slot parser `1•TEAM`, `2•TEAM`, `3•TEAM @username` kabi bullet formatlarini taniydi; bo'sh slotlar nomlar ro'yxatiga kiritilmaydi.
- Slot natijasi bitta nusxalanadigan `<pre>` blokda, undan keyin nomlar soni, jami raqamlangan slotlar va bo'sh slotlar hisoboti bilan chiqadi.
- Giveaway yaratish ustasi qisqartirildi: konkurs matni, majburiy obuna kanallari va tugash vaqti. Sovrin alohida so'ralmaydi, g'oliblar soni default 1.
- Giveaway egasi boshqaruv menyusidan qo'lda yakunlashi mumkin; belgilangan vaqtda avtomatik yakunlash saqlanadi.

## Video yuklash tizimi qayta yozildi (community-11)
- Modullar: `dl.py` (dvigatel), `dl_meta.py` (link/sifat/caption/xato), `dl_queue.py` (navbat/cache/limit), `dl_ui.py` (Telegram).
- Manbadagi eng yuqori sifat avtomatik; sifat tugmalari faqat haqiqiy formatlardan; jimgina pastga tushmaydi.
- Asl caption (tarjimon unga tegmaydi), «📝 To'liq matn», MP3 audio, original musiqa nomi.
- Navbat, bekor qilish, jonli progress, file_id cache, cooldown, SSRF himoyasi, tmp tozalash.
- **Cheklov:** platformaning original musiqa FAYLINI alohida yuklab bo'lmaydi (faqat nomi/ijrochisi, agar berilsa).
- **Sinalmagan:** haqiqiy yt-dlp, Telegram va Telethon bilan (testlar soxta ob'ektlarda).
