"""Render (bepul Web Service) uchun kichik veb-manzil: UptimeRobot shuni chaqirib, xizmatni uyg'oq tutadi.

Faqat PORT o'zgaruvchisi berilgan bo'lsa ishga tushadi (Render o'zi beradi). Termux/VPS'da ishlamaydi.
"""
import logging
import os

from aiohttp import web


async def _ok(request: web.Request) -> web.Response:
    return web.Response(text="OK")


async def start():
    port = int(os.getenv("PORT") or 0)
    if not port:
        return None
    app = web.Application()
    app.router.add_get("/", _ok)
    app.router.add_get("/health", _ok)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    logging.info("Keep-alive manzili ishga tushdi, port %s", port)
    return runner
