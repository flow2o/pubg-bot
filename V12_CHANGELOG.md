# V12 — Core, Database & Security (V11 ustiga)

## Xavfsizlik
- Bazani tiklash faqat bosh admin (ADMIN_IDS) uchun. Oldin istalgan admin butun bazani almashtira olardi.
- Baza nusxasini olish `db` huquqini server tomonda tekshiradi (/backup va admin panel orqali ham).
- `perms.has_perm` noma'lum huquq nomiga adminga ruxsat bermaydi.
- Loglar, xato jurnali va adminlarga yuboriladigan xato matnida token/kalit/telefon/sessiya yashiriladi (`logsafe.py`).
- Flood cheklovi: shaxsiy chatda 30 amal / 10 soniya, adminlarga ta'sir qilmaydi (`ratelimit.py`).
- `.session_key` 0600 va atomik yaratiladi; zaxira fayllari 0600, yuborilgach o'chiriladi.
- Buzilgan `st:` callback'lari rad etiladi.

## Baza
- Migratsiya 6: indekslar, `notifications.next_attempt`, `notifications.dedup_key`.
- `set_role`, `clear_session` atomik; `add_target` bitta so'rov; `db.tx()` qo'shildi.
- Migratsiya oldi zaxirasi `quick_check` dan o'tadi.
- Yangiroq versiyadan olingan zaxira tiklanmaydi.

## Ishonchlilik
- Parallel zaxiralar bitta vaqtinchalik faylni buzishi mumkin edi: endi har biriga alohida fayl.
- Zaxira 3 marta ketma-ket bajarilmasa bosh admin ogohlantiriladi.
- Xabarnomalar: backoff (30s, 60s, 120s, 240s), dedup kaliti, parallel yuborishdan qulf.
- `/health` baza javob bermasa 503 qaytaradi.
- Noto'g'ri ADMIN_IDS, TZ_NAME, BACKUP_HOURS botni yiqitmaydi.
- Ishga tushishda baza `quick_check` / foreign key diagnostikasi.
- Admin matn kiritishida faqat `broadcast`, `channels` kabi huquqi bor admin jimgina rad etilmaydi.

## O'zgargan xatti-harakat
- Oddiy admin endi bazani tiklay olmaydi.
- Flood qilgan foydalanuvchining ortiqcha xabarlari e'tiborsiz qoladi.

## Fayllar
- o‘zgargan: .dockerignore
- o‘zgargan: .env.example
- o‘zgargan: .gitignore
- o‘zgargan: Dockerfile
- o‘zgargan: adm_common.py
- o‘zgargan: backup.py
- o‘zgargan: bot.py
- o‘zgargan: common.py
- o‘zgargan: db.py
- o‘zgargan: i18n.py
- o‘zgargan: keepalive.py
- yangi: logsafe.py
- o‘zgargan: migrations.py
- o‘zgargan: notifier.py
- o‘zgargan: perms.py
- yangi: ratelimit.py
- o‘zgargan: render.yaml
- o‘zgargan: requirements.txt
- o‘zgargan: secure.py
- o‘zgargan: settings.py
- o‘zgargan: tests/aiogram_stub.py
- o‘zgargan: tests/test_community.py
- yangi: tests/test_v12.py
- yangi: V12_*.md (6 ta hisobot). O'chirilgan fayl yo'q.
