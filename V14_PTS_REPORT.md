# PTS hisoboti

## Formula (V11 bilan bir xil)
- O'rin: 10, 6, 5, 4, 3, 2, 1, 1; qolgani 0. 1 kill = 1.
- Jami = o'rin + kill + bonus/jarima.
- Tie-break: jami → Top1 soni → o'rin ochkosi → oxirgi match o'rni → slot.

## Sozlash
📜 Reglament → Ochkolarni o'zgartirish:
```
10 6 5 4 3 2 1 1
1
total wins placement last_match
```
2-qator kill ochkosi, 3-qator (ixtiyoriy) tie-break. Har saqlash yangi versiya. O'zgartirilsa butun jadval joriy reglament bilan qayta hisoblanadi (V11 kabi); har match yozilgan paytdagi reglament `pts_v14_match_log` da qoladi.

## Moslik (haqiqiy natija)
- V11 kodi bilan yaratilgan baza (50 turnir, 600 jamoa qatori, bonus va maxsus reglamentlar) V14 da o'qildi: jadvallar **aynan bir xil**.
- 1000 tasodifiy holatda V14 `standings` = V11 `standings`.
- 200 holatda kirish tartibi aralashtirilganda natija o'zgarmadi.

## Audit (🔍 tugma)
Takror match/o'rin, oraliqdan tashqari o'rin, manfiy kill, o'chirilgan jamoa, jamoa killi ≠ o'yinchilar yig'indisi. Audit hech narsani o'zgartirmaydi.
