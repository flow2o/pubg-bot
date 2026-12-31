# Callback xaritasi (V14 modullari)

## Yangi
| Callback | Fayl | Vazifa |
|---|---|---|
| pt:audit:{tid} | pts.py | Audit va tarix |
| pt:mshots:{match_id} | pts.py | Original rasmlar |
| pr:reocr:{tid} | pro.py | Rasmlarni qayta o'qish |
| pr:tn:{tid}:{team_i} | pro.py | Jamoa nomini tuzatish |
| pr:okf:{tid} | pro.py | Shubhalar tekshirildi, tasdiqlash |
| fx:hist:{page} | fix.py | Post tarixi |
| fx:reuse:{post_id} | fix.py | Yangi ID bilan qayta ishlatish |
| fx:time:{post_id} | fix.py | Start time tahriri |

Egalik tekshiruvi: `pt:`/`pr:` → `own()`, `fx:` → `_own()`.

## Mavjud (saqlangan)
| Prefiks | Amallar |
|---|---|
| pt: | addbulk, addone, ba, bdup, bl, bm, bok, bonus, bq, bredo, bt, bu, del, delok, dl, dlg, dlm, dzs, file, help, home, list, match, mback, mcancel, mconf, mdel, mdelok, mdone, me, medit, mfin, mk, mko, mlist, mo, mprev, mre, mrow, mt, mx, my, new, okh, okt, open, rdh, rdt, reg, regedit, regreset, ss, t1done, t1dup, t1prev, t1redo, t1skip, table, te, teams, ted, tedit, tedok, ten, text, tf, tfm, top, tot, total |
| pr: | clear, ed, go, more, mt, new, ok, p, pa, pd, pk, pks, pkt, pl, pn, ps, re, rep, rm, rv, sec, sl, ss, t, wd, x |
| fx: | list, pick, resend |
| pf: | alt, back, edit, ok, view |
| cnt: | 3, 4, 5 |
| pk: | {karta} |
