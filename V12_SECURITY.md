# Xavfsizlik

- Huquqlar: faqat Telegram user_id bo'yicha, server tomonda. Bosh admin = ADMIN_IDS.
- Baza eksporti: `db` huquqi (standart bo'yicha adminlarda bor; kerak bo'lsa bosh admin olib qo'yadi). Tiklash: faqat bosh admin. Ikkalasi audit logga yoziladi.
- Shifrlash: telefon va sessiyalar Fernet bilan. Zaxira faylining o'zi shifrlanmagan (ism, username ochiq): uni ulashmang.
- Loglar: `logsafe` naqsh bo'yicha yashiradi; bu kafolat emas, maxfiy qiymatni logga ataylab yozmang.
- SQL: qiymatlar parametr bilan; ustun/jadval nomi faqat oq ro'yxatdan.
- Path traversal: V12 modullarida foydalanuvchi fayl nomi yo'l sifatida ishlatilmaydi.
- Flood: 30/10s (shaxsiy chat). Guruhlar guard moduli ixtiyorida.
- ZIP ichida .env, baza, sessiya, token yo'q.
