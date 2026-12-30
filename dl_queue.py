"""Navbat, limitlar, cache va sovish (cooldown). Faqat standart kutubxona."""
import asyncio
import os
import time
from collections import OrderedDict, deque


class TTLCache:
    def __init__(self, ttl: float, size: int = 200) -> None:
        self.ttl, self.size = ttl, size
        self._d: OrderedDict = OrderedDict()

    def get(self, key):
        item = self._d.get(key)
        if item is None:
            return None
        if time.monotonic() - item[1] > self.ttl:
            self._d.pop(key, None)
            return None
        self._d.move_to_end(key)
        return item[0]

    def put(self, key, value) -> None:
        self._d[key] = (value, time.monotonic())
        self._d.move_to_end(key)
        while len(self._d) > self.size:
            self._d.popitem(last=False)

    def pop(self, key) -> None:
        self._d.pop(key, None)


class KeyLocks:
    """Bir xil video+sifat parallel ikki marta yuklanmasin."""

    def __init__(self) -> None:
        self._d: dict = {}

    class _Ctx:
        def __init__(self, owner, key):
            self.owner, self.key = owner, key

        async def __aenter__(self):
            entry = self.owner._d.setdefault(self.key, [asyncio.Lock(), 0])
            entry[1] += 1
            try:
                await entry[0].acquire()
            except BaseException:
                self._release(entry)
                raise

        def _release(self, entry):
            entry[1] -= 1
            if not entry[1]:
                self.owner._d.pop(self.key, None)

        async def __aexit__(self, *a):
            entry = self.owner._d[self.key]
            entry[0].release()
            self._release(entry)

    def __call__(self, key):
        return self._Ctx(self, key)


class UserRate:
    """Foydalanuvchi boshiga `per_minute` so'rov."""

    def __init__(self, per_minute: int) -> None:
        self.n = per_minute
        self._d: dict[int, deque] = {}

    def allow(self, uid: int) -> bool:
        now = time.monotonic()
        q = self._d.setdefault(uid, deque())
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.n:
            return False
        q.append(now)
        if len(self._d) > 5000:
            self._d = {u: d for u, d in self._d.items() if d and now - d[-1] < 60}
        return True


class Cooldown:
    """Platforma 429/403 bersa eksponensial tanaffus."""

    def __init__(self, base: float = 60.0, cap: float = 900.0) -> None:
        self.base, self.cap = base, cap
        self._d: dict[str, tuple[int, float]] = {}

    def hit(self, key: str) -> None:
        n = self._d.get(key, (0, 0))[0] + 1
        self._d[key] = (n, time.monotonic() + min(self.base * 2 ** (n - 1), self.cap))

    def ok(self, key: str) -> None:
        self._d.pop(key, None)

    def left(self, key: str) -> int:
        return max(0, int(self._d.get(key, (0, 0))[1] - time.monotonic()))


def low_resources(min_ram_mb: int) -> bool:
    """RAM kam yoki CPU band bo'lsa True (Linux; aniqlab bo'lmasa False)."""
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:") and int(line.split()[1]) < min_ram_mb * 1024:
                    return True
    except OSError:
        pass
    try:
        return os.getloadavg()[0] > 2 * (os.cpu_count() or 1)
    except (OSError, AttributeError):
        return False


class QueueFull(Exception):
    pass


class JobQueue:
    """Umumiy va foydalanuvchi limiti bor navbat. Katta ishlar bir vaqtda bittadan."""

    def __init__(self, total: int, per_user: int, max_wait: int = 30, min_ram_mb: int = 0) -> None:
        self.total, self.per_user, self.max_wait, self.min_ram_mb = max(total, 1), max(per_user, 1), max_wait, min_ram_mb
        self.waiting: list = []
        self.running: list = []
        self._users: dict[int, int] = {}
        self._cond = asyncio.Condition()
        self.heavy = asyncio.Semaphore(1)

    def _limit(self) -> int:
        return 1 if self.min_ram_mb and low_resources(self.min_ram_mb) else self.total

    async def acquire(self, ticket, uid: int, on_position=None, check=None) -> None:
        if self._users.get(uid, 0) >= self.per_user:
            raise QueueFull("Oldingi yuklashingiz tugashini kuting.")
        if len(self.waiting) >= self.max_wait:
            raise QueueFull("Navbat to'lgan. Birozdan keyin urinib ko'ring.")
        self._users[uid] = self._users.get(uid, 0) + 1
        self.waiting.append(ticket)
        last = None
        try:
            while not (self.waiting[0] is ticket and len(self.running) < self._limit()):
                if check:
                    check()     # navbatda turib bekor qilish
                pos = self.waiting.index(ticket) + 1
                if on_position and pos != last:
                    last = pos
                    await on_position(pos)
                    continue
                async with self._cond:
                    try:
                        await asyncio.wait_for(self._cond.wait(), timeout=1)
                    except asyncio.TimeoutError:
                        pass
            self.waiting.pop(0)
            self.running.append(ticket)
        except BaseException:
            if ticket in self.waiting:
                self.waiting.remove(ticket)
            self._drop_user(uid)
            raise

    def _drop_user(self, uid: int) -> None:
        self._users[uid] = self._users.get(uid, 1) - 1
        if self._users[uid] <= 0:
            self._users.pop(uid, None)

    async def release(self, ticket, uid: int) -> None:
        if ticket in self.running:
            self.running.remove(ticket)
            self._drop_user(uid)
        async with self._cond:
            self._cond.notify_all()
