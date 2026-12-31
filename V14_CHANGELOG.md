# COMMUNITY V14 — o'zgarishlar (asos: V11)

## ⚠️ Xatti-harakati o'zgargan joylar (o'qib chiqing)
1. **1 va 2-slotlar endi o'qiladi**, agar ularda jamoa nomi bo'lsa («вход» va bo'sh qatorlar tashlanadi). V11 ularni jimgina tashlab yuborardi va 3 ta mavjud test shu sababli yiqilardi. Eski holat: `slotparse.py` → `MIN_SLOT = 3`.
2. **Shubhali natija ikki bosishda tasdiqlanadi**: ishonchsiz kill/o'rin, taxmin qilingan slot, tushib qolgan o'rin yoki oldingi match bilan bir xil natija bo'lsa, bot ro'yxatni ko'rsatib qayta so'raydi.
3. Bitta jamoada 4 tadan ko'p o'yinchi bo'lsa, tasdiqlash bloklanadi (kill ikki marta sanalmasin).
4. Jamoa o'chirilsa, uning o'yinchi killari va rosteri ham o'chadi.
5. Slot nomini qo'lda tahrirlashda `|` va `/` saqlanadi.

## Tuzatilgan V11 xatolari
| Xato | Yechim |
|---|---|
| «➕ Yana rasm qo'shish» dan keyin HISOBLASH `KeyError: 'page'` bilan yiqilardi | O'qilgan sahifalar fayllarga qaytariladi |
| Qorong'i fonli ba'zi lobby skrinshotlarida ID topilmasdi (autocontrast yozuvni o'chirardi) | Autocontrast'siz zaxira urinish |
| Qorong'i natija rasmi umuman o'qilmasdi | Yorqinlikni cho'zib qayta o'qish |
| Qo'lda «Tasdiqlash» ikki marta bosilsa bir raqamli ikki match yozilishi mumkin edi | Atomik tekshiruv |
| Reglamentdagi `tie_break` tekshirilardi, lekin hisobda ishlatilmasdi | Endi qo'llanadi |
| `1️⃣0️⃣ Jamoa` → «0 Jamoa»; `24/7` → «24»; `\| Jamoa` yo'qolardi | Parser tuzatildi |
| «Qayta hisoblash» bilan bekor bo'lgan tahrirlar auditga yozilib qolardi | Tozalanadi |
| Qo'lda qo'shilgan «Jamoa N (qo'lda)» nomi rosterga tushardi | Chiqarib tashlandi |

## Yangi imkoniyatlar
- **FOR HOST:** post tarixi (sahifali), oldingi postni yangi ID bilan qayta ishlatish, Start time tahrirlash, past OCR ishonchi va takror ID ogohlantirishi.
- **OCR:** rasmlarni qayta o'qish, preview ichida jamoa nomini tuzatish, original screenshot `file_id` sini saqlash va qayta ko'rish.
- **PTS:** audit va tuzatishlar tarixi, match jurnali (reglament versiyasi bilan), jadval barmoq izi.
- **Slotlar:** kirill/lotin o'xshash harfli takrorlarni topish, bezak shrift va belgilarni tozalash.

## O'zgargan fayllar
| Fayl | Nima |
|---|---|
| slotparse.py | MIN_SLOT, keycap/«Slot N», bezaklar, `clean_manual_name`, `team_key`, `find_duplicates` |
| slots.py | Takror nom ogohlantirishi |
| ptscalc.py | `tie_break`, `normalize_rules`, barqaror tartib |
| ptsdb.py | Qat'iy tekshiruv, 2 yangi jadval, audit, tarix, eksport/import |
| pts.py | Audit ekrani, original rasmlar, tie-break kiritish, takrorlar, qo'lda tahrir tarixi |
| pro.py | Ikki bosqichli tasdiq, qayta o'qish, jamoa nomi, «more» xatosi |
| result_service.py | Xavf belgilari, bir xil natija, >4 o'yinchi |
| result_matcher.py | Kirill/lotin o'xshashligi, teng ballda barqaror tartib |
| result_ocr.py | Kontrast zaxira varianti |
| ocr.py | `confidence`, `uncertain`, `sha`, qorong'i fon zaxirasi |
| ai_vision.py | Noto'g'ri formatdagi AI javobidan himoya |
| fix.py | Tarix, qayta ishlatish, vaqt tahriri |
| bot.py | Faqat 2 kichik qo'shimcha (pastda) |
| tests/test_v14.py, tests/v11_ptscalc_ref.py | Yangi testlar va V11 hisob nusxasi |

`ptsrender.py`, `pts_quality.py`, `result_parser.py`, `hslots.py` ko'rildi, o'zgartirilmadi.

## bot.py dagi handler ulanishlari
```diff
diff --git a/bot.py b/bot.py
index f5cd025..e9280dd 100644
--- a/bot.py
+++ b/bot.py
@@ -234,8 +234,11 @@ def confirm_text(uid: int, data: dict, editing: bool = False) -> str:
         )
     shift = db.get_settings(uid)["shift"]
     start = start_time(data["pend_ts"], shift)
+    warn = "⚠️ Ishonch past: raqamlarni rasm bilan solishtiring.\n" if data.get("ocr_low") else ""
+    if any(p["lobby_id"] == lobby_id for p in db.recent_posts(uid, 5)):
+        warn += "⚠️ Bu ID yaqinda post qilingan (eski skrinshot emasmi?).\n"
     return (
-        f"🔎 {head}: ID aniqlandi\n\n"
+        f"{warn}🔎 {head}: ID aniqlandi\n\n"
         f"<code>{escape(lobby_id)}</code>\n"
         f"Start time: <b>{start}</b> (+{shift})\n\n"
         "To'g'rimi?"
@@ -524,7 +527,7 @@ async def flow_got_id(message: Message, state: FSMContext, bot: Bot):
     await close_preview(bot, message.chat.id, state)
     ev = db.log_ocr(u.id, "found", file_id, guess=result.best or "")
     await state.set_state(PostFlow.confirming)
-    await state.update_data(cands=result.candidates, sel=0, pend_ts=sent_ts,
+    await state.update_data(cands=result.candidates, sel=0, pend_ts=sent_ts, ocr_low=result.uncertain,
                             pend_msg=wait.message_id, editing=False, ocr_ev=ev)
     data = await state.get_data()
     await safe_edit(bot, message.chat.id, wait.message_id,
```
Yangi router yo'q: yangi tugmalar mavjud `pt:`, `pr:`, `fx:` handlerlari ichida.
