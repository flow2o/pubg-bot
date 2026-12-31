"""Shaxsiy chatdagi flood'dan himoya: foydalanuvchi boshiga oynada LIMIT ta amal."""
import time
from collections import deque

from aiogram import BaseMiddleware

from common import is_admin

LIMIT, WINDOW = 30, 10.0


class RateLimitMiddleware(BaseMiddleware):
    def __init__(self, limit: int = LIMIT, window: float = WINDOW) -> None:
        self.limit, self.window = limit, window
        self._hits: dict[int, deque] = {}
        self._warned: dict[int, float] = {}

    def allow(self, uid: int, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if len(self._hits) > 10000:
            self._hits = {u: q for u, q in self._hits.items() if q and now - q[-1] < self.window}
            self._warned.clear()
        q = self._hits.setdefault(uid, deque())
        while q and now - q[0] >= self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        chat = getattr(event, "chat", None)
        if (user is None or (chat is not None and chat.type != "private")
                or getattr(event, "successful_payment", None) is not None
                or is_admin(user.id) or self.allow(user.id)):
            return await handler(event, data)
        now = time.monotonic()
        is_callback = hasattr(event, "data")
        if is_callback or now - self._warned.get(user.id, -1e9) >= self.window:
            self._warned[user.id] = now
            try:
                await event.answer("⏳ Juda tez. Bir necha soniya kuting.")
            except Exception:
                pass
        return None
