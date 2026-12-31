"""Screenshotni AI (Gemini, bulutda) bilan o'qish: tez (rasmlar parallel) va nikni lokal OCR'dan ancha aniq o'qiydi.

Natija result_ocr.Page ko'rinishida qaytadi, shuning uchun parser / preview / tahrir / tasdiqlash o'zgarmaydi.
Kalit faqat muhit o'zgaruvchisida: GEMINI_API_KEY (Render -> Environment). Kalit yo'q yoki AI ishlamasa, pro.py lokal OCR'ga o'tadi.
"""
import asyncio
import base64
import hashlib
import json
import logging
import os
import time

import aiohttp
import cv2

import result_ocr as R

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODELS = ("gemini-3.1-flash-lite", "gemini-3-flash-preview", "gemini-2.5-flash")
MAX_SIDE = 2000                   # uzun tomon (matn o'qilishi uchun yetarli, tokenni tejaydi)
TIMEOUT = 45
_sem = asyncio.Semaphore(6)       # bir vaqtda ko'pi bilan 6 ta so'rov

PROMPT = """You read ONE screenshot from a PUBG Mobile tournament match. Reply with JSON only.

Screen types:
1) "roster": lobby / team list. Each team block has a BIG slot number on the left (like 04, 09, 12) and up to 4 player nicknames, each with a counter like "/0 Eliminations". Ignore the counters (kills = null).
2) "result": final standings. Each team block has a BIG placement number on the left (the first team shows a crown/medal instead of a number = placement 1) and up to 4 player nicknames, each with "N eliminations" on the right ("1 elimination" = 1, "0 eliminations" = 0).
3) "other": anything else.

JSON format:
{"kind": "roster" | "result" | "other",
 "teams": [ {"number": <slot or placement integer or null>, "crown": <true if a crown/medal marks placement 1>,
             "partial": <true if the block is cut off by the screen edge or its number is not visible>,
             "players": [ {"name": "<nickname>", "kills": <integer or null>, "unsure": <true if blurry/cut/guessed>} ] } ] }

Rules:
- Copy every nickname EXACTLY as shown: keep clan tags, symbols, spaces, upper/lower case, Cyrillic/Chinese/French letters. Never correct, translate or guess.
- List teams top to bottom, left column first, then the right column if there are two columns.
- kills must be the exact integer shown. If a counter is not readable, kills = null (never guess 0).
- Skip header texts (e.g. "Remaining 40 Team 11"), buttons and overlays.
- Include players of a team even if their row is half cut; set "unsure": true for them."""


class AIError(Exception):
    pass


def api_key() -> str:
    return os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_GENERATIVE_AI_API_KEY") or ""


def admin_enabled() -> bool:
    """AI faqat admin yoqqandan keyin ishlaydi (kalit borligining o'zi yetmaydi). Standart: o'chiq."""
    try:
        import db
        return db.get_text("ai_vision_on", "0") == "1"
    except Exception:
        return False


def set_admin_enabled(on: bool) -> None:
    import db
    db.set_text("ai_vision_on", "1" if on else "0")


def status() -> str:
    if not api_key():
        return "kalit yo'q"
    if os.getenv("AI_VISION", "1") == "0":
        return "o'chirilgan (AI_VISION=0)"
    return "yoqilgan" if admin_enabled() else "admin yoqmagan"


def available() -> bool:
    return bool(api_key()) and os.getenv("AI_VISION", "1") != "0" and admin_enabled()


def models() -> list[str]:
    raw = os.getenv("GEMINI_MODELS", "")
    return [m.strip() for m in raw.split(",") if m.strip()] or list(DEFAULT_MODELS)


def _prepare(raw: bytes):
    """Tekshiradi (format/hajm/EXIF) va yuborish uchun siqilgan JPEG qaytaradi."""
    img = R.load_image(raw)                 # balandligi 1080 ga keltirilgan BGR - AI uchun asl ko'rinish yaxshiroq
    import numpy as np
    arr = np.frombuffer(raw, np.uint8)
    orig = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if orig is None:
        orig = img
    h, w = orig.shape[:2]
    k = MAX_SIDE / max(h, w)
    if k < 1:
        orig = cv2.resize(orig, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", orig, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise AIError("rasmni tayyorlab bo'lmadi")
    return buf.tobytes(), w, h


async def _call(session: aiohttp.ClientSession, model: str, jpeg: bytes) -> dict:
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}},
                                    {"text": PROMPT}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    async with session.post(ENDPOINT.format(model=model), json=body, headers={"x-goog-api-key": api_key()},
                            timeout=aiohttp.ClientTimeout(total=TIMEOUT)) as r:
        txt = await r.text()
        if r.status != 200:
            raise AIError(f"{model}: HTTP {r.status}: {txt[:200]}")
    try:
        data = json.loads(txt)
        out = data["candidates"][0]["content"]["parts"][0]["text"]
        a, b = out.find("{"), out.rfind("}")
        return json.loads(out[a:b + 1])
    except (KeyError, IndexError, ValueError) as err:
        raise AIError(f"{model}: javob o'qilmadi ({err})")


async def _ask(jpeg: bytes) -> dict:
    last = None
    async with _sem:
        async with aiohttp.ClientSession() as session:
            for model in models():
                for attempt in (1, 2):
                    try:
                        return await _call(session, model, jpeg)
                    except AIError as err:
                        last = err
                        msg = str(err)
                        retry = any(c in msg for c in ("HTTP 429", "HTTP 500", "HTTP 503", "javob o'qilmadi"))
                        logging.warning("AI vision %s (urinish %d): %s", model, attempt, msg[:160])
                        if "HTTP 404" in msg or "HTTP 400" in msg or "HTTP 401" in msg or "HTTP 403" in msg:
                            break                     # model yo'q / kalit noto'g'ri: keyingi modelga
                        if not retry or attempt == 2:
                            break
                        await asyncio.sleep(1.5)
                    except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                        last = AIError(f"{model}: tarmoq xatosi {type(err).__name__}")
                        await asyncio.sleep(1.0)
                        break
    raise AIError(str(last) if last else "AI javob bermadi")


def _to_page(data: dict, sha: str, w: int, h: int, seconds: float) -> R.Page:
    if not isinstance(data, dict):
        raise AIError("javob formati noto'g'ri")
    kind = data.get("kind")
    if kind not in ("roster", "result"):
        return R.Page(sha=sha, kind="unknown", seconds=seconds, width=w, height=h)
    blocks = []
    for i, t in enumerate(x for x in data.get("teams") or [] if isinstance(x, dict)):
        rows = []
        for j, p in enumerate(x for x in t.get("players") or [] if isinstance(x, dict)):
            name = str(p.get("name") or "").strip()
            if not name:
                continue
            unsure = bool(p.get("unsure"))
            k = p.get("kills") if kind == "result" else None
            k = k if isinstance(k, int) and not isinstance(k, bool) and 0 <= k <= 60 else None
            rows.append(R.Row(name=name, name_conf=40.0 if unsure else 95.0, kills=k,
                              kills_ok=(k is not None and not unsure), kill_note="AI shubhalandi" if unsure and kind == "result" else "",
                              y=i * 10 + j, clipped=False, crop_hash=hashlib.sha1(name.encode()).hexdigest()[:10]))
        if not rows:
            continue
        num = t.get("number")
        num = num if isinstance(num, int) and not isinstance(num, bool) and 0 < num <= 99 else None
        crown = bool(t.get("crown"))
        if crown and kind == "result" and num is None:
            num = 1
        blocks.append(R.Block(kind=kind, number=num, number_ok=num is not None, crown=crown, rows=rows, col=0,
                              y0=i * 100, y1=i * 100 + 90, partial=bool(t.get("partial")) and num is None))
    return R.Page(sha=sha, kind=kind, blocks=blocks, seconds=seconds, width=w, height=h)


async def read_page(raw: bytes) -> R.Page:
    """Bitta screenshotni AI bilan o'qiydi. Xatoda AIError (yoki OcrError: fayl yaroqsiz)."""
    t0 = time.time()
    jpeg, w, h = await asyncio.to_thread(_prepare, raw)
    data = await _ask(jpeg)
    return _to_page(data, hashlib.sha256(raw).hexdigest(), w, h, time.time() - t0)
