# V13 integratsiya shartlari

V12 kodi ko'rilmagan: V12 bilan moslik tekshirilmagan, quyidagilar birlashtirishda bajarilishi kerak bo'lgan shartlar.

## bot.py
O'zgartirish **kerak emas**. Mavjud ulanishlar saqlanishi shart:
- `esports_db.init()` (`db.init()` dan keyin)
- `dp.include_router(esports.router)`, `referral_ui.router`, `giveaway_ui.router`, `reg_ui.router`
- `pro.router` esports'dan oldin turadi va PRO rejimida bo'lmagan rasmni `SkipHandler` bilan o'tkazadi (logo yuklash shunga tayanadi)
- `reg_ui.RegistrationMiddleware` **`sub.SubscriptionMiddleware` dan oldin** (referal havolasi shunga bog'liq)
- `/start` → `reg_ui.handle_start`

## Ixtiyoriy (egasi boshqa modullar, V13 tegmagan)
- `cmds.py`: buyruqlar menyusiga `/esports`; `menu_ui`/`botcfg`: asosiy menyuga Esports tugmasi. Hozir kirish faqat `/esports`.
- `backup.py`: tiklashdan keyin `esports_db.init()` (bo'lmasa ham jadvallar o'zi yaratiladi).

## V12 uchun qoidalar
1. `v13_` prefiksi va `v13_*` trigger nomlari band.
2. `es:` callback prefiksi va `tm_` start payload band.
3. `migrations.py` ga yangi versiya (6+) qo'shish mumkin: V13 undan mustaqil. Lekin `es_team_members`, `referrals`, `referral_rewards` qayta yaratilsa triggerlar tiklansin.
4. Ro'yxat/roster/natija `es_*` va `v13_*` ga to'g'ridan-to'g'ri SQL bilan yozilmasin; `esports_db` / `esports_results` funksiyalari ishlatilsin.
5. Referral holati `referral` funksiyalari orqali o'zgartirilsin.
6. Ikkala versiya bir faylni o'zgartirgan bo'lsa, qo'lda merge qiling. V13 o'zgartirganlari `V13_CHANGELOG.md` da.

## Saqlangan interfeyslar
`db`, `common`, `perms`, `migrations` o'zgarmagan. `esports_db` ning V11 funksiya nomlari va argumentlari saqlangan. `giveaway.join` yangi `'referrals'` natijasini qaytarishi mumkin; `giveaway.complain` `'missing'` qaytarishi mumkin.
