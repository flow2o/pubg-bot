# AUDIT (community-4) — nima tuzatildi, nima qoldi

Faqat shu zipdagi kodda ko'rilgan va testlangan narsalar yozilgan. Telegram/Telethon/Gemini bilan jonli sinov bu yerda o'tkazilmagan.

## 1. Tuzatildi
| Fayl | Daraja | Muammo | Yechim |
|---|---|---|---|
| `db.py`, `migrations.py`, `ptsdb.py` | P0 | Bitta umumiy SQLite ulanishida oqimlar bir-birining tranzaksiyasiga kirib, "cannot start a transaction within a transaction" / "API misuse" chiqardi (referal, giveaway parallel testlari tasodifan yiqilardi) | `LockedConnection` (RLock), `migrations.tx` va `commit_match` butun blok davomida qulfni ushlaydi, `busy_timeout=30s`. 12 oqimli stress-test qo'shildi, 78 testning hammasi ketma-ket 4 marta o'tdi |
| `auto_message_scheduler.py`, `auto_message_db.py` | High | Deployda eski va yangi nusxa bir vaqtda ishlasa, xabar ikki marta ketishi mumkin edi | DB ijarasi (lease, 30 s, har tickda uzaytiriladi); ijarani yo'qotgan nusxa o'z vazifalarini to'xtatadi |
| `auto_message_ui.py`, `auto_message.py` | High | Favqulodda to'xtatish yo'q edi | «🚨 FAVQULODDA PAUZA» tugmasi (bir bosishda; bosh admin hammasini, oddiy admin faqat o'zinikini). Sender har xabardan oldin holatni tekshiradi, shuning uchun keyingi xabar ketmaydi |
| `ai_vision.py`, `admin_ui.py`, `cmds.py`, `pro.py` | High | `GEMINI_API_KEY` borligining o'zi AI ni yoqardi | AI faqat admin yoqsa ishlaydi: admin panel «AI o'qish» tugmasi yoki `/ai on` · `/ai off`. Standart: o'chiq (lokal OCR). `/ping` holatni ko'rsatadi |
| `common.py` | Medium | Deyarli hamma tugma rangli edi | Rang faqat tasdiqlash, bekor qilish, pauza, g'olib, o'chirish, yakunlash tugmalarida; admin «Bot muharriri»da qo'lda bergan rang saqlanadi |
| `botcfg.py` | Medium | Asosiy menyu emojiga to'la edi; PRO tugmasi «tez orada» deydi, aslida screenshot rez FOR HOST ichida | Yangi menyu: FOR HOST · SCRIMS & FREE AGENTS · PROFIL + GIVEAWAY · REFERAL + YORDAM (+ AVTO XABAR adminga). PRO menyudan olindi (bir martalik), uning matni FOR HOST ichidagi tugmaga yo'naltiradi. Eski emojili nomlar ham ishlaydi (telefonda eski klaviatura qotib qolmasin) |
| `bot.py` | Medium | `menu_loop` fon vazifasi to'xtatilmasdi; to'xtashda vazifalar kutilmasdi | Barcha fon vazifalar bekor qilinib `gather` bilan kutiladi, scheduler ijarasi bo'shatiladi |
| `secure.py`, `bot.py` | High | Kalit/disk muammosi indamay o'tardi | Ishga tushganda tekshiradi (bo'sh `.session_key`, yaroqsiz kalit, `SESSION_KEY` yo'qligi, `/data` doimiy disk emasligi) va birinchi adminga ogohlantirish yuboradi |
| `backup.py` | Medium | Buzilgan yoki bo'sh zaxira yuborilishi mumkin edi | `PRAGMA integrity_check` va hajm tekshiruvi; yomon nusxa yuborilmaydi |
| `userbot.py` | Medium | Rozilik matnida xabarni qaytarib bo'lmasligi va ishchi akkaunt tavsiyasi yo'q | Ikki qator qo'shildi |
| `render.yaml`, `.dockerignore`, `.gitignore` | Medium | Bepul tarifda disk yo'q, Dockerfile esa `/data` ishlatadi | Izoh va tayyor `disk:` bloki qo'shildi (pullik tarif kerak); testlar va vaqtinchalik fayllar image va gitdan chiqarildi |
| `tests/` | — | i18n va yangi funksiyalar testsiz | `tests/test_audit_fixes.py`: tx stress, lease, favqulodda pauza, AI ruxsati, rang siyosati, eski nomlar, i18n (tuzilma, o'rin belgilari, zid tarjima) |

## 2. Hali qilinmagan (ochiq)
- **Render'da doimiy saqlash**: bepul tarifda baza har deployda o'chadi. Haqiqiy yechim: pullik tarif + disk, yoki tashqi PostgreSQL (kodni o'zgartirish kerak, bu bosqichda qilinmadi). Hozircha ogohlantirish va zaxira bor.
- **Kod parchalash** (`pts.py` 1559, `auto_message_ui.py`, `admin_ui2.py`, `pro.py`): xavfli katta o'zgarish, jonli sinovsiz boshlanmadi. Tartib: avval `pts.py` ni (turnir yaratish / jamoalar / natijalar / render) alohida modullarga, har bosqichda testlar bilan.
- **`admin*.py` dublikatlari**, SUPER ADMIN / oddiy admin ajratishni `perms.py` ga yig'ish: ko'rilmadi (faqat `admin_ui.py` ga tegildi).
- **Avto xabar**: guruh/kanalni ajratish, "faqat a'zo bo'lingan chatlar" tekshiruvi, idempotent yuborish: mavjud kodda qisman bor (preview, pauza, limitlar 50 guruh / 500 kun / 5 s / min 5 daqiqa / 120 daqiqa, restartdan keyin tiklash), lekin jonli Telethon bilan tekshirilmagan.
- **OCR/PTS**: ishonchlilik foizi, faqat bitta xato rasmni qayta o'qish, audit tarixi: qisman bor (shubhali kill belgisi, tahrirlash, atomik tasdiqlash). `ptscalc.py` ni turnir reglamentiga moslash uchun reglamentning o'zi kerak.
- **Referal hisoboti, giveaway javob muddati / qayta tanlash / topshirish tasdig'i**: yozilmadi.
- **`request_id` / `match_id` loglari**, `requirements.txt` versiyalarini mahkamlash (tarmoq bo'lmagani uchun mavjud versiyalarni tekshirib bo'lmadi).
- **Host menyusidagi** (`FOR HOST` ichidagi) tugmalar hali emojili.
- `tests/test_auto_message.py` sandbox'da `telethon` yo'qligi uchun ishga tushmadi; o'zingizda `pip install telethon pytest && python -m pytest -q` bilan ishga tushiring.

## 3. Tekshiruv buyruqlari
```
python -m compileall -q .
python -m pytest -q                       # telethon o'rnatilgan bo'lsa test_auto_message ham ishlaydi
python -m pytest -q tests/test_audit_fixes.py
```
Jonli smoke-test: `/ping` (AI holati), `/start`, menyuda tugmalar, `/back`, admin panel → «AI o'qish» va «Screenshot rez», AVTO XABAR → «Sinov» (bitta guruhda).

---
# community-5: Giveaway va AVTO XABAR

## Topilgan xatolar / kamchiliklar
| Fayl | Daraja | Sabab | Yechim |
|---|---|---|---|
| `giveaway.py` `render_post` | Medium | Postda tashkilotchi, g'oliblar soni va javobgarlik izohi bor edi (uzun, media izohi 1024 belgidan oshishi mumkin) | Post: nom, sovrin, tugash vaqti, obuna sharti, «Qatnashmoqda: N». Qolgan ma'lumot boshqaruv va arxivda |
| `giveaway_ui.py` `refresh_post` | Medium | Post tahrirlanganda «Ishtirokchilar» qatori yo'qolardi, qo'shilganda son yangilanmasdi | Son doim hisoblanadi; qo'shilgandan keyin kamida 60 s oralig'ida bitta yangilash (`schedule_refresh`) |
| `giveaway_ui.py` | Tekshirildi | Forward muammosi: tugma allaqachon URL-tugma (`t.me/<bot>?start=...`), callback emas, shuning uchun forwardda ishlaydi | Yangi havola `ga_<id>`; eski postlardagi `gw_<id>` ham ishlaydi (`giveaway.parse_payload`). Test: tugmada `url` bor, `callback_data` yo'q |
| `giveaway_ui.py` | Medium | Host uchun arxiv, qayta tanlash, topshirish yo'q edi (qayta tanlash faqat adminda) | Menyu: Yangi / Faollar / Arxiv (+ Qatnashganlarim). Yakunlangan konkursda: 🔁 Qayta tanlash (faqat hech g'olib bo'lmagan va obunani saqlagan qatnashuvchidan, tasdiq bilan), 📦 Topshirildi (belgilanadi, `giveaway_events`da `delivered`), 🚩 Shikoyatlar |
| `auto_message_ui.py` | Medium | Asosiy ekranda 8 tugma, holat yo'q; guruh/kanal aralash | 4 qator holat (akkaunt, vazifalar, guruh va kanal soni, oxirgi yuborish) va 6 ta tugma: Yangi xabar, Vazifalar, Akkaunt, Guruhlar, (Favqulodda pauza), Boshqa |
| `auto_message_*`, `userbot.py` | High | Akkaunt holati ko'rinmasdi; almashtirish yo'q edi; uzishda avto-xabar vazifalari ishlashda qolardi | Akkaunt kartasi (ism, @username, ID, maskalangan raqam, holat: Ulangan / Ulanmagan / Sessiya eskirgan / FloodWait N soniya, oxirgi yuborish). Ulash, Almashtirish, Uzish (tasdiq bilan; Telegram seansi tugatiladi, shifrlangan sessiya o'chadi, vazifalar pauzaga o'tadi) |
| `auto_message.py` | High | Akkauntsiz vazifani boshlash mumkin edi | `job_problems` ga «akkaunt ulanmagan»; boshlashda to'g'ridan-to'g'ri «Akkaunt ulash» tugmasi |
| `auto_message_ui.py` | Medium | Yangi vazifa avval nom so'rardi | 3 qadam: xabar → guruhlar → interval (tezkor tugmalar) → Boshlash; nom keyin o'zgartiriladi |

## Eski ma'lumot bilan moslik
- Yangi jadval `auto_message_accounts` va ustun `auto_message_chats.kind` `init()` ichida `CREATE IF NOT EXISTS` / `ALTER ... ADD COLUMN` bilan qo'shiladi; eski bazalar buzilmaydi. `kind` bo'sh bo'lsa «guruh» hisoblanadi.
- Eski callbacklar (`nx:gwm:my`, `nx:gwm:act`, `am:newdef`, `am:menu` va boshqalar) saqlangan.
- Akkaunt kartasi mavjud ulangan akkauntlar uchun «🔄 Tekshirish» bosilganda to'ldiriladi (ism, ID, raqam avval saqlanmagan).

## Hali qilinmagan / cheklovlar
- Telethon, Telegram va Gemini bilan jonli sinov o'tkazilmagan; akkaunt almashtirish va uzish oqimi faqat mantiq darajasida (soxta klient bilan) tekshirilgan.
- «Guruh/kanal alohida» hisobi yangi qo'shilgan chatlar uchun to'liq; eski vazifalardagi chatlar «guruh» deb sanaladi, qayta qo'shilsa turi yangilanadi.
- Qayta tanlashda yangi g'olibga xabar `notifier` navbati orqali ketadi; u botni oldin ishga tushirmagan bo'lsa yetib bormasligi mumkin.
- `tests/test_auto_message.py` sandbox'da ishlamadi (telethon yo'q); o'zingizda ishga tushiring.
- Giveaway'da g'olib javob muddati (avto-qayta tanlash) yozilmadi.

## Tekshiruv
```
python -m compileall -q .
python -m pytest -q                         # 90+ test (telethon bo'lsa test_auto_message ham)
python -m pytest -q tests/test_giveaway_am_v2.py
```
Smoke-test: konkurs yarating → kanaldagi postni boshqa chatga forward qiling → «Qatnashish» ochilishini tekshiring; yakunlang → Arxiv → Topshirildi / Qayta tanlash; AVTO XABAR → Akkaunt → Tekshirish / Almashtirish / Uzish.

## community-6
- **Slot nomlari:** `/` va `|` dan keyingi qism teg hisoblanadi ("pro esports / pr" -> "pro esports"); faqat raqamdan iborat nom ("12- 701") saqlanadi, sana/vaqt qatorlari emas (`slotparse.strip_tag`).
- **CHATCLEANER** (`chatcleaner.py`, `chatcleaner_ui.py`, `chatphoto.py`): kirdi/chiqdi xizmat xabari dispatcher'ning birinchi outer middleware'ida (`FastClean`) darhol o'chiriladi (bazaga murojaatsiz); bot admin bo'lganda rasm yo'q bo'lsa nom yozilgan avatar qo'yiladi; `/newphoto` faqat chat adminlari/bot adminlari, 10 s cooldown; statistika `cc_chats`, `cc_daily` jadvallarida; admin panel: 🧹 CHATCLEANER yoki `/chatcleaner`.
- `PauseMiddleware` endi guruhlarda "ta'mirda" xabarini yubormaydi.
- Eslatma: botni guruhga admin qilishda "Xabarlarni o'chirish" va "Guruh ma'lumotlarini o'zgartirish" huquqlari kerak. Jonli Telegramda sinalmagan.

## community-7 va community-8
- **Guruh moderatsiyasi** (`guard.py`, `guard_ui.py`, `guard_db.py`): majburiy obuna, anti-spam, qo'shilish so'rovlari, CAPTCHA, xush kelibsiz, admin buyruqlari (`/mute`, `/unmute`, `/ban`, `/kick`, `/warn`, `/trust`...). Cheklangan a'zolar `gg_mutes` jadvalida saqlanadi, `/unmute` faqat shularni ko'rsatadi.
- **Mute oqimi:** muddat tugmalari (30 daqiqa, 1/2/12/24 soat) adminning lichkasiga yuboriladi; guruhda bitta xabar va "✅ Ruxsat berish" tugmasi chiqadi. Buyruq xabari darhol o'chadi.
- **Tiklash:** `backup.restore_from` tiklashdan oldin `integrity_check` qiladi, sxema mos kelmasa eski bazani qaytaradi, `ptsdb`, `guard_db`, `chatcleaner` jadvallarini qayta yaratadi.
- **Admin menyusi:** `guard.loop` ishga tushganda barcha ma'lum guruhlarda admin buyruqlarini qayta o'rnatadi.
- **PRO:** 20 MB dan katta hujjat rad etiladi.
- **Test izolyatsiyasi:** `test_community_ui` patch'ini `monkeypatch` bilan qaytariladigan qilindi.


## community-9 — PUBG Esports 1/2/3-bosqichlari (2026-12-28)

- `migrations.py` v5: esports tournament/team/member/invite/entry/waitlist/round/match/room/free-agent/event jadvallari, PTS ruleset versioning, OCR run va result audit. Faqat qo'shimcha jadvallar; eski `t_*` PTS jadvallari o'zgartirilmadi.
- `esports_db.py`: tranzaksiyali Tournament Manager va Team Management servis qatlami. Status transition, jadval, format, slot limit, waitlist, check-in, no-show, round/match, room assignment, roster lock, invitation, Free Agent consent.
- `esports.py`: `/esports` menyusi va team/tournament UI; `/jointeam`, `/join_tournament`, `/freeagent`, `/freeagents`, `/es_schedule`, `/es_checkin`, `/es_waitlist`, `/es_round`, `/es_match`, `/es_room`, `/es_noshow`.
- `pts_quality.py`, `pro.py`, `result_service.py`: preview OCR sifat bahosi, AI/local/mixed source, tasdiqlangandan keyingi OCR run va maydon auditlari; qo'lda tahrirlar oldingi/yangi qiymat bilan yoziladi.
- `ptsdb.save_ruleset`: legacy PTS reglamentlari versiyalanadi. `scope` ustuni esports tournament ID va eski PTS tournament ID to'qnashuvini oldini oladi.
- Player Statistics mustaqil modul qilib qo'shilmadi; o'yinchilar jamoa rosterida.
- Test: `python -m compileall -q .` muvaffaqiyatli; `python -m pytest -q --ignore=tests/test_auto_message.py` — 128 passed, 2 skipped. `python -m pytest -q` Telethon yo'qligi sabab `tests/test_auto_message.py` importida to'xtadi. Telethon o'rnatish internet cheklovi tufayli imkonsiz bo'ldi.
- Hali jonli Telegram, AI provider va production DB bilan sinov o'tkazilmadi. `/esports` oqimi staging botda tekshirilishi kerak. `.envx` maxfiy kalitlar saqlashi mumkinligi sabab tayyor distributiv ZIPga kiritilmaydi; `.env.example` qoladi.
