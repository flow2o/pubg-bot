# Integratsiya shartnomalari

V12, V13, V15 kodlari menga berilmagan: quyidagisi V11 interfeyslariga tayanadi, ular bilan sinalmagan.

## V12 (umumiy DB va security)
- `db.conn` (LockedConnection) ishlatiladi; alohida ulanish ochilmaydi.
- `migrations.py` **o'zgartirilmadi** (versiya raqamlari to'qnashmasin). Yangi jadvallar `ptsdb.init()` da: `pts_v14_match_log`, `pts_v14_shot_src`.
- Audit uchun mavjud `esports_db.record_result_edit`.
- Ruxsat: turnir egasi yoki `common.is_admin`.

## V13 (turnir va jamoa)
```python
ptsdb.export_standings(tid) -> dict
# {schema:1, tournament_id, owner_id, title, matches, rules_version, rules, fingerprint,
#  standings:[{pos,slot,name,mp,cd,pp,kp,bonus,tt}]}
# Ruxsat tekshirmaydi: chaqiruvchi owner_id ni tekshirsin.

ptsdb.import_teams(tid, actor_id, [(slot, nom)]) -> int
# faqat egasi (PermissionError); slot 1..25, takrorsiz (ValueError)

ptsdb.save_match(tid, num, [(team_id, place, kills)], replace_mid=None, actor_id=0) -> match_id
ptsdb.commit_match(tid, num, entries, players, roster, shas, replace_mid=None, actor_id=0, sources=None) -> match_id
# tekshiruv xatosi: ValueError, hech narsa yozilmaydi
```
`team_id` — `t_teams.id` (V11 `es_*` jamoa ID si emas). Bog'lash jadvali V13 tomonida bo'lsin.

## Handler ulanishlari
`bot.py`: `confirm_text` ga ogohlantirish, `flow_got_id` ga `ocr_low` (diff CHANGELOG da). Router tartibi o'zgarmadi.
