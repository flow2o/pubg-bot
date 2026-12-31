"""Mini App: sahifa va API. Har bir API so'rovida initData va adminlik server tomonida tekshiriladi."""
import logging
import os
import time
from datetime import datetime
from pathlib import Path

from aiohttp import web

import ai
import db
import mn_core
from common import TZ, is_admin

PAGE = Path(__file__).with_name("mn_app.html")
_hits: dict[int, list[float]] = {}


def _fail(text: str, status: int) -> web.Response:
    return web.json_response({"error": text}, status=status)


async def _page(request: web.Request) -> web.Response:
    # sahifaning o'zida maxfiy ma'lumot yo'q; hamma ma'lumot API orqali, faqat adminga
    return web.Response(text=PAGE.read_text(encoding="utf-8"), content_type="text/html",
                        headers={"Cache-Control": "no-store"})


async def _api(request: web.Request) -> web.Response:
    uid = mn_core.check_init_data(request.headers.get("X-Init-Data", ""), os.getenv("BOT_TOKEN", ""))
    if uid is None:
        return _fail("Telegram orqali qayta oching.", 401)
    if not is_admin(uid):
        return _fail("Bu ilova faqat adminlar uchun.", 403)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("So'rov noto'g'ri")
        today = datetime.now(TZ).date()
        if body.get("action") == "chat":
            return await _chat(uid, today, body)
        with db.conn.lock:
            if body.get("action") != "state":
                mn_core.act(db.conn, uid, today, body)
            return web.json_response(mn_core.state(db.conn, uid, today))
    except ValueError as e:
        return _fail(str(e), 400)
    except Exception:
        logging.exception("mini app xatosi")
        return _fail("Serverda xato. Birozdan so'ng urinib ko'ring.", 500)


async def _chat(uid: int, today, body: dict) -> web.Response:
    now = time.time()
    hits = [t for t in _hits.get(uid, []) if now - t < 60]
    if len(hits) >= 8:
        return _fail("Juda tez yozyapsiz, bir daqiqa kuting.", 429)
    _hits[uid] = hits + [now]
    history = [{"role": m["role"], "content": str(m.get("content", ""))[:1000]}
               for m in body.get("history", [])[-9:]
               if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    while history and history[0]["role"] != "user":
        history.pop(0)
    if not history or history[-1]["role"] != "user":
        raise ValueError("Xabar yozing")
    with db.conn.lock:
        st = mn_core.state(db.conn, uid, today)
    try:
        reply = await ai.ask_ai(history, system=mn_core.coach_prompt(st, today), max_tokens=700)
    except ai.AIError as e:
        logging.warning("murabbiy AI: %s", e)
        return _fail("AI javob bermadi. Admin panelda AI kalitini tekshiring.", 502)
    return web.json_response({"reply": reply})


def register(app: web.Application) -> None:
    app.router.add_get("/app", _page)
    app.router.add_post("/api/mn", _api)
