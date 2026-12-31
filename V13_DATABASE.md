# V13 ma'lumotlar bazasi

## Migration talabi
Qo'lda ish kerak emas. `esports_db.init()` (bot startida bor) `v13_schema.ensure()` ni chaqiradi:
1. Baza bo'sh bo'lmasa `backups/bot-pre-v13-*.db` nusxa oladi.
2. Bitta tranzaksiyada jadval/trigger yaratadi va backfill qiladi.
3. `v13_migrations` jadvaliga yozadi.

`migrations.py` va `schema_migrations` o'zgarmaydi. Eski zaxira tiklansa, birinchi V13 amalida jadvallar o'zi qayta yaratiladi.

## Yangi jadvallar
| Jadval | Vazifasi |
|---|---|
| v13_migrations | V13 sxema versiyasi |
| v13_player_profiles | PUBG nickname |
| v13_entry_players | turnirdagi o'yinchi ↔ bitta jamoa (UNIQUE) |
| v13_team_transfers | transfer tarixi |
| v13_invite_declines | rad etilgan takliflar |
| v13_match_reports | natija holati va reviziya |
| v13_team_results, v13_player_results | natijalar |
| v13_result_revisions | natija tarixi |
| v13_bonus_ledger | referal bonus ledger (append-only) |
| v13_phone_history | telefon hash ↔ akkaunt |
| v13_referral_flags | tekshiruvga ushlangan referallar |
| v13_reward_requests | kunlik mukofot so'rovi |
| v13_giveaway_rules | konkurs referal sharti |
| v13_winner_replies | g'olib tasdig'i |

## Mavjud jadvallarga qo'shilgan triggerlar
- `es_team_members`: `v13_tr_member_join`, `v13_tr_member_left`
- `referrals`: `v13_tr_ref_valid`, `v13_tr_ref_invalid`
- `referral_rewards`: `v13_tr_reward`
- ledgerning o'zida: `v13_ledger_ro_u`, `v13_ledger_ro_d`

Bu jadvallarni qayta yaratadigan (drop/rename) migratsiya triggerlarni ham qayta yaratishi shart.

## Backfill
Mavjud turnir yozuvlari rosteri, haqiqiy referallar, berilgan mukofotlar va telefon hashlari ko'chiriladi. Eski qatorlar o'zgartirilmaydi. Eski bazada bir o'yinchi ikki jamoada bo'lsa, birinchisi olinadi va logga ogohlantirish yoziladi.

## Rollback
V11 kodiga qaytish mumkin: `v13_` jadvallari e'tiborga olinmaydi, triggerlar ishlashda davom etadi.
