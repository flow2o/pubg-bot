"""AVTO XABAR: asosiy mantiq (kirish huquqi, vaqt/interval parsing, xabar mazmunini olish,
vazifani boshqarish). Telegramga yuborish `auto_message_sender.py` da, jadval
`auto_message_scheduler.py` da, tugmalar va menyular `auto_message_ui.py` da.
"""
import json
import re
from datetime import datetime, timedelta
from html import escape

import auto_message_db as adb
from auto_message_db import DONE, DRAFT, PAUSED, RUNNING, STOPPED
from common import TZ

CAPTION_MAX = 1024
TEXT_MAX = 4096
MEDIA_MAX_BYTES = 20 * 1024 * 1024  # Bot API orqali yuklab olish chegarasi


# ---------------------------------------------------------------- vaqt va interval

def fmt_ts(ts: int) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts, TZ).strftime("%d.%m.%Y %H:%M")


def fmt_short(ts: int) -> str:
    if not ts:
        return "—"
    d = datetime.fromtimestamp(ts, TZ)
    today = datetime.now(TZ).date()
    if d.date() == today:
        return d.strftime("bugun %H:%M")
    if d.date() == today + timedelta(days=1):
        return d.strftime("ertaga %H:%M")
    return d.strftime("%d.%m %H:%M")


def fmt_interval(minutes: int) -> str:
    if minutes % 1440 == 0 and minutes >= 1440:
        return f"{minutes // 1440} kun"
    if minutes % 60 == 0:
        return f"{minutes // 60} soat"
    if minutes > 60:
        return f"{minutes // 60} soat {minutes % 60} daqiqa"
    return f"{minutes} daqiqa"


def fmt_gap(sec: int) -> str:
    if sec % 60 == 0 and sec >= 60:
        return f"{sec // 60} daqiqa"
    return f"{sec} soniya"


_NUM = re.compile(r"^(\d+(?:[.,]\d+)?)\s*([^\d\s]*)$")
_HOUR = {"", "h", "soat", "s", "hour", "hours", "ч", "час", "часа", "часов"}
_MIN = {"m", "min", "daq", "daqiqa", "minut", "minute", "minutes", "мин", "минут"}
_SEC = {"", "s", "sek", "soniya", "sec", "second", "seconds", "сек"}
_DAY = {"kun", "day", "days", "k", "д", "дн", "день", "дней"}


def parse_interval_min(text: str) -> int | None:
    """Interval daqiqada. Birliksiz son = SOAT (2 -> 2 soat). 90m, 1.5 soat, 1:30, 1 kun."""
    t = (text or "").strip().lower()
    m = re.match(r"^(\d{1,3}):(\d{1,2})$", t)
    if m:
        return int(m[1]) * 60 + int(m[2]) or None
    m = _NUM.match(t)
    if not m:
        return None
    num, unit = float(m[1].replace(",", ".")), m[2]
    if unit in _HOUR:
        val = num * 60
    elif unit in _MIN:
        val = num
    elif unit in _DAY:
        val = num * 1440
    else:
        return None
    val = int(round(val))
    return val if 1 <= val <= 60 * 24 * 90 else None


def parse_gap_sec(text: str) -> int | None:
    """Guruhlar orasidagi kutish soniyada. Birliksiz son = soniya (5 -> 5 soniya). 1m = 60 soniya."""
    t = (text or "").strip().lower()
    m = _NUM.match(t)
    if not m:
        return None
    num, unit = float(m[1].replace(",", ".")), m[2]
    if unit in _SEC:
        val = num
    elif unit in _MIN:
        val = num * 60
    else:
        return None
    val = int(round(val))
    return val if 0 <= val <= 3600 else None


def parse_when(text: str, end_of_day: bool = False) -> int | None:
    """'18:30' (bugun yoki ertaga), '25.12 18:30', '25.12.2026 18:30', '25.12.2026' -> UTC timestamp."""
    t = (text or "").strip()
    now = datetime.now(TZ)
    m = re.match(r"^(\d{1,2}):(\d{2})$", t)
    if m:
        h, mi = int(m[1]), int(m[2])
        if h > 23 or mi > 59:
            return None
        d = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if d <= now:
            d += timedelta(days=1)
        return int(d.timestamp())
    m = re.match(r"^(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?(?:\s+(\d{1,2}):(\d{2}))?$", t)
    if not m:
        return None
    day, mon = int(m[1]), int(m[2])
    year = int(m[3]) if m[3] else now.year
    if m[4] is not None:
        h, mi = int(m[4]), int(m[5])
    else:
        h, mi = (23, 59) if end_of_day else (0, 0)
    try:
        d = datetime(year, mon, day, h, mi, tzinfo=TZ)
    except ValueError:
        return None
    return int(d.timestamp())


# ---------------------------------------------------------------- xabar mazmuni

def _u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def entities_to_json(entities) -> str:
    out = []
    for e in entities or []:
        out.append({
            "type": e.type, "offset": e.offset, "length": e.length,
            "url": e.url, "language": e.language, "emoji": e.custom_emoji_id,
        })
    return json.dumps(out, ensure_ascii=False)


def entities_from_json(raw: str) -> list[dict]:
    try:
        return json.loads(raw or "[]")
    except ValueError:
        return []


def add_button_links(text: str, entities: list[dict], markup) -> tuple[str, list[dict], int]:
    """Telegram akkaunti inline tugma yubora olmaydi: URL tugmalar matn tagiga havola bo'lib qo'shiladi."""
    links = []
    for row in getattr(markup, "inline_keyboard", None) or []:
        for b in row:
            if getattr(b, "url", None):
                links.append((b.text, b.url))
    if not links:
        return text, entities, 0
    entities = list(entities)
    text = text.rstrip() + "\n"
    for title, url in links:
        text += "\n"
        label = f"🔗 {title}"
        entities.append({"type": "text_link", "offset": _u16(text), "length": _u16(label),
                         "url": url, "language": None, "emoji": None})
        text += label
    return text, entities, len(links)


def capture_content(message) -> tuple[dict | None, str]:
    """Adminning xabaridan mazmunni oladi. (mazmun, xato matni)."""
    origin = getattr(message, "forward_origin", None)
    if origin is not None and getattr(origin, "type", "") == "channel":
        # kanal posti nusxalanmaydi, o'zi uzatiladi: har qanday turdagi post bo'lishi mumkin
        chat = origin.chat
        text = message.text or message.caption or ""
        return {"text": text, "entities": "[]", "media_type": "forward", "media_file_id": "", "media_uid": "",
                "fwd_from": chat.username or str(chat.id), "fwd_msg": origin.message_id, "links": 0}, ""
    media_type, file_id, uid, size = "", "", "", 0
    if message.photo:
        ph = message.photo[-1]
        media_type, file_id, uid, size = "photo", ph.file_id, ph.file_unique_id, ph.file_size or 0
        text, ents = message.caption or "", message.caption_entities
    elif message.video:
        v = message.video
        media_type, file_id, uid, size = "video", v.file_id, v.file_unique_id, v.file_size or 0
        text, ents = message.caption or "", message.caption_entities
    elif message.text:
        text, ents = message.text, message.entities
    else:
        return None, "Faqat matn, rasm yoki video yuboring."
    if media_type and size > MEDIA_MAX_BYTES:
        return None, "Fayl 20 MB dan katta: bot uni yuklab ololmaydi. Kichikroq fayl yuboring."
    ent_list = json.loads(entities_to_json(ents))
    text, ent_list, n_links = add_button_links(text, ent_list, message.reply_markup)
    limit = CAPTION_MAX if media_type else TEXT_MAX
    if len(text) > limit:
        what = "Rasm/video izohi" if media_type else "Xabar matni"
        return None, f"{what} {limit} belgidan oshmasin (hozir {len(text)})."
    if not text.strip() and not media_type:
        return None, "Matn bo'sh."
    return {"text": text, "entities": json.dumps(ent_list, ensure_ascii=False),
            "media_type": media_type, "media_file_id": file_id, "media_uid": uid,
            "links": n_links}, ""


# ---------------------------------------------------------------- ko'rinish yordamchilari

def job_problems(job) -> list[str]:
    """Ishga tushirishga to'sqinlik qiladigan kamchiliklar."""
    p = []
    if not (job["text"].strip() or job["media_type"]):
        p.append("xabar yaratilmagan")
    chats = adb.job_chats(job["id"], only_enabled=True)
    if not chats:
        p.append("guruh tanlanmagan")
    import db
    if not db.get_session(job["owner_id"]):
        p.append("akkaunt ulanmagan")
    if job["end_ts"] and job["end_ts"] <= adb.now():
        p.append("tugash vaqti o'tib ketgan")
    return p


def schedule_text(job) -> str:
    kind = f"har {fmt_interval(job['interval_min'])} da takrorlanadi" if job["repeat"] else "faqat bir marta"
    start = fmt_ts(job["start_ts"]) if job["start_ts"] else "ishga tushirilishi bilan"
    end = fmt_ts(job["end_ts"]) if job["end_ts"] else "cheksiz"
    cyc = f"{job['max_cycles']} ta sikl" if job["max_cycles"] else "cheksiz"
    return (f"🔁 Yuborish: <b>{kind}</b>\n"
            f"⏳ Guruhlar orasida: <b>{fmt_gap(job['gap_sec'])}</b>\n"
            f"🕐 Boshlanishi: <b>{start}</b>\n"
            f"🏁 Tugashi: <b>{end}</b>\n"
            f"🔢 Sikllar soni: <b>{cyc}</b>")


def validate_gap(sec: int) -> str | None:
    lo = adb.get_int("min_gap_sec")
    return f"Guruhlar orasidagi kutish kamida {lo} soniya bo'lishi kerak (Telegram cheklovi uchun)." if sec < lo else None


def validate_interval(minutes: int) -> str | None:
    lo = adb.get_int("min_interval_min")
    return f"Interval kamida {fmt_interval(lo)} bo'lishi kerak." if minutes < lo else None


def job_card(job) -> str:
    chats = adb.job_chats(job["id"])
    on = sum(1 for c in chats if c["enabled"])
    st = adb.job_stats(job["id"])
    if job["media_type"] == "forward":
        msg = "✅ ↪️ kanal posti uzatiladi"
    elif job["media_type"]:
        kind = {"photo": "🖼 rasm", "video": "🎬 video"}.get(job["media_type"], job["media_type"])
        msg = f"✅ {kind} + izoh" if job["text"].strip() else f"✅ {kind}"
    elif job["text"].strip():
        msg = "✅ matn"
    else:
        msg = "❌ yo'q"
    lines = [
        f"<b>{escape(job['name'])}</b>  <code>#{job['id']:03d}</code>",
        f"Holat: <b>{adb.STATUS_LABEL.get(job['status'], job['status'])}</b>",
    ]
    if job["status"] == PAUSED and job["pause_reason"]:
        lines.append(f"⚠️ Sabab: {escape(job['pause_reason'])}")
    lines += ["", f"📝 Xabar: {msg}",
              f"👥 Guruhlar: <b>{on}</b>" + (f" (o'chirilgan: {len(chats) - on})" if len(chats) > on else ""),
              schedule_text(job), ""]
    if job["status"] in (RUNNING, PAUSED) or job["cycle_no"]:
        cyc = f"Sikl: <b>{job['cycle_no']}</b>"
        if job["cycle_active"]:
            done = len(adb.done_in_cycle(job["id"], job["cycle_no"]) & adb.chat_ids(job["id"]))
            cyc += f" — {done}/{on} guruh"
        lines.append(cyc)
    if job["status"] == RUNNING and not job["cycle_active"] and job["next_run_ts"]:
        lines.append(f"⏭ Keyingi yuborish: <b>{fmt_short(job['next_run_ts'])}</b>")
    lines.append(f"📈 Yuborilgan: <b>{st['ok']}</b> · Xato: <b>{st['err']}</b>")
    return "\n".join(lines)


# ---------------------------------------------------------------- vazifani boshqarish

def start_job(actor: int, job_id: int) -> str | None:
    """Vazifani ishga tushiradi. Xato bo'lsa matn qaytaradi."""
    job = adb.get_job(job_id)
    probs = job_problems(job)
    if probs:
        return "Ishga tushirib bo'lmaydi: " + ", ".join(probs) + "."
    now = adb.now()
    adb.update_job(job_id, status=RUNNING, pause_reason="", cycle_active=0,
                   next_run_ts=max(job["start_ts"], now))
    adb.audit(actor, "start", job_id, job["name"])
    return None


def pause_job(actor: int, job_id: int, reason: str = "") -> None:
    adb.update_job(job_id, status=PAUSED, pause_reason=reason)
    adb.audit(actor, "pause", job_id, reason)


def resume_job(actor: int, job_id: int) -> str | None:
    job = adb.get_job(job_id)
    probs = job_problems(job)
    if probs:
        return "Davom ettirib bo'lmaydi: " + ", ".join(probs) + "."
    adb.update_job(job_id, status=RUNNING, pause_reason="",
                   next_run_ts=job["next_run_ts"] if job["next_run_ts"] > 0 else adb.now())
    adb.audit(actor, "resume", job_id)
    return None


def stop_job(actor: int, job_id: int) -> None:
    adb.update_job(job_id, status=STOPPED, pause_reason="", cycle_active=0)
    adb.audit(actor, "stop", job_id)


def restart_job(actor: int, job_id: int) -> str | None:
    """Yangi siklni darhol boshlaydi (jadvalni kutmasdan)."""
    job = adb.get_job(job_id)
    probs = job_problems(job)
    if probs:
        return "Qayta boshlab bo'lmaydi: " + ", ".join(probs) + "."
    adb.update_job(job_id, status=RUNNING, pause_reason="", cycle_active=0, next_run_ts=adb.now())
    adb.audit(actor, "restart", job_id)
    return None


def delete_job(actor: int, job_id: int) -> None:
    """Vazifa ro'yxatdan yo'qoladi, lekin yuborish tarixi saqlanadi."""
    adb.update_job(job_id, status=adb.DELETED, cycle_active=0)
    adb.audit(actor, "delete", job_id)


def set_content(actor: int, job_id: int, content: dict) -> None:
    adb.update_job(job_id, text=content["text"], entities=content["entities"],
                   media_type=content["media_type"], media_file_id=content["media_file_id"],
                   media_uid=content["media_uid"], fwd_from=content.get("fwd_from", ""),
                   fwd_msg=content.get("fwd_msg", 0))
    adb.audit(actor, "message", job_id, (content["text"] or content["media_type"])[:60])


def can_manage(uid: int, job) -> bool:
    from common import is_super
    return bool(job) and job["status"] != adb.DELETED and (job["owner_id"] == uid or is_super(uid))


def emergency_pause(actor: int, scope_uid: int | None = None) -> int:
    """FAVQULODDA PAUZA: hamma ishlayotgan vazifa darhol pauzaga qo'yiladi (sender har yuborishdan oldin holatni tekshiradi,
    shuning uchun yuborish keyingi xabardan oldin to'xtaydi). scope_uid=None: hamma vazifalar (bosh admin)."""
    n = 0
    for j in adb.list_jobs(scope_uid, statuses=(RUNNING,)):
        pause_job(actor, j["id"], "Favqulodda pauza")
        n += 1
    adb.audit(actor, "panic", 0, f"{n} ta vazifa pauzaga qo'yildi")
    return n
