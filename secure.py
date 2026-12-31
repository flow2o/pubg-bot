"""Telefon raqamlarini xavfsiz saqlash: shifrlash (Fernet) va qaytarib bo'lmaydigan hash.

Kalit: SESSION_KEY muhit o'zgaruvchisi yoki DATA_DIR/.session_key fayli (akkaunt sessiyalari bilan bir xil kalit).
Raqam bazada ochiq holda saqlanmaydi. Hash faqat "bir raqam - bir akkaunt" tekshiruvi uchun.
"""
import hashlib
import hmac
import os
import re

import db


def _key() -> str:
    from cryptography.fernet import Fernet
    key = os.getenv("SESSION_KEY")
    if key:
        return key
    path = db.DATA_DIR / ".session_key"
    if path.exists():
        return path.read_text().strip()
    key = Fernet.generate_key().decode()
    try:
        # boshidan 0600 va faqat bir marta: ikki oqim/jarayon turli kalit yozib yubormaydi
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path.read_text().strip()
    with os.fdopen(fd, "w") as f:
        f.write(key)
    return key


def health() -> list[str]:
    """Ishga tushganda kalit/disk xavfini ko'rsatadi (ogohlantirishlar ro'yxati; bo'sh bo'lsa hammasi joyida)."""
    warns: list[str] = []
    path = db.DATA_DIR / ".session_key"
    if not os.getenv("SESSION_KEY"):
        if path.exists() and not path.read_text().strip():
            warns.append(".session_key fayli bo'sh: shifrlangan raqam/sessiyalar o'qilmaydi. SESSION_KEY ni Environment'ga qo'ying.")
        if os.getenv("PORT"):
            warns.append("SESSION_KEY Environment'da yo'q: disk doimiy bo'lmasa kalit qayta ishga tushganda yo'qoladi.")
    try:
        _fernet()
    except Exception:
        warns.append("Shifrlash kaliti yaroqsiz (Fernet kaliti 44 belgi bo'lishi kerak).")
    if os.getenv("PORT") and str(db.DATA_DIR) == "/data" and not os.path.ismount("/data"):
        warns.append("DATA_DIR=/data doimiy disk emas: baza va kalit har deployda o'chishi mumkin. Render'da Disk ulang (mount: /data) "
                     "yoki zaxirani muntazam saqlang.")
    return warns + diagnostics()


def diagnostics() -> list[str]:
    """Baza va sozlama holati. Maxfiy qiymatlar chiqmaydi."""
    warns: list[str] = []
    if not os.getenv("ADMIN_IDS", "").strip():
        warns.append("ADMIN_IDS berilmagan: bosh admin yo'q.")
    try:
        state = db.conn.execute("PRAGMA quick_check(1)").fetchone()[0]
        if state != "ok":
            warns.append("Baza tekshiruvi xato berdi (quick_check). Zaxiradan tiklang.")
        broken = len(db.conn.execute("PRAGMA foreign_key_check").fetchall())
        if broken:
            warns.append(f"Bazada {broken} ta bog'lanishi uzilgan yozuv bor (o'chirilmadi).")
    except Exception:
        warns.append("Bazani tekshirib bo'lmadi.")
    return warns


def _fernet():
    from cryptography.fernet import Fernet
    return Fernet(_key().encode())


def normalize_phone(raw: str) -> str | None:
    """'+998 90 123-45-67' -> '+998901234567'. Yaroqsiz bo'lsa None (9-15 raqam)."""
    digits = re.sub(r"\D", "", raw or "")
    if not 9 <= len(digits) <= 15:
        return None
    return "+" + digits


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def phone_hash(phone: str) -> str:
    return hmac.new(_key().encode(), phone.encode(), hashlib.sha256).hexdigest()


def mask(phone: str) -> str:
    """+998901234567 -> +998•••••4567 (oddiy ko'rinish uchun)."""
    if len(phone) <= 8:
        return "•" * len(phone)
    return phone[:4] + "•" * (len(phone) - 8) + phone[-4:]
