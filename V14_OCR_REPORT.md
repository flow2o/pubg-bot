# OCR hisoboti

## Oqim
Screenshot → tekshiruv/EXIF/1080p → matn maskasi → Tesseract → parser → moslash → preview → host tasdig'i → baza.
Tasdiqlanmaguncha natija reytingga qo'shilmaydi. OCR 100% aniq emas.

## O'lchov
Bitta matchning 5 ta fixture rasmi (haqiqat: `tests/truth.py`), lokal OCR. Buzilgan variantlar sun'iy yasalgan.

| Variant | Jamoa | Slot to'g'ri (V11→V14) | Kill to'g'ri | Jimgina xato kill | Aniq nik |
|---|---|---|---|---|---|
| asl | 11/11 | 11→11 | 11/11 | 0 | 12/40 |
| JPEG 60 | 11/11 | 5→5 | 11/11 | 0 | 10/40 |
| eni 1600 | 9/11 | 3→3 | 5/11 | 0 | 10/29 |
| eni 1280 | 11/11 | 0→0 | 11/11 | 0 | 10/40 |
| 50% qorong'i | **0→11** | 0→8 | 0→11 | 0 | 0→11/40 |

Barcha buzilgan variantlarda preview bloklanadi (slotni host tanlaydi).

## Xulosa
- Siqilgan yoki kichik rasmda **slot raqami** yomon o'qiladi: hostlar rasmni «Fayl» qilib yuborsin.
- Lokal OCR'da **nik aniqligi past** (40 tadan 12 tasi aynan mos). Asl rasmda slot moslash baribir 11/11. Nik muhim bo'lsa AI rejimi (Gemini) kerak; u bu yerda sinalmadi.
- Eni 1600 variantida 2 jamoa tushib qoladi: «Topilmagan o'rinlar» ogohlantirishi va qo'lda kiritish bor.

## Ishonch bahosi
- Natija preview: `pts_quality.confidence` (0–100), ko'rsatkich, kafolat emas.
- Lobby ID: `OcrResult.confidence` (0–1); 0.6 dan past yoki 7 xonali bo'lmasa ogohlantiriladi. Faqat sun'iy rasmlarda sinalgan.

## Dublikat
- Bir xil fayl: sha256 (yuklashda va saqlashda).
- Qayta siqilgan rasm: sha boshqa bo'ladi, shuning uchun **natija bir xilligi** (jamoa+o'rin+kill) tekshiriladi.

## Original va tarix
Original rasmlar Telegram `file_id` sifatida saqlanadi (diskka emas; faqat shu bot tokeni bilan ochiladi). Tuzatishlar `pts_result_audit` da.
