"""Fragment API (fragment-api.uz) klienti — do'stga Stars sotib berish uchun.

Uchinchi tomon xizmati, rasmiy Fragment emas. Kalit FRAGMENT_API_KEY muhit o'zgaruvchisidan olinadi, kodda saqlanmaydi.

Xatolik turlari:
- DEFINITE (xarid bo'lmagan): 400, 401, 403, 404, 405 — to'lovni qaytarish mumkin.
- AMBIGUOUS (xarid bo'lgan bo'lishi mumkin): 409, 500, 502, 503 yoki tarmoq xatosi — QAYTA YUBORMANG, order/status bilan tekshiring.
"""
import logging
import os

import aiohttp

log = logging.getLogger(__name__)

BASE = os.getenv("FRAGMENT_API_BASE", "https://fragment-api.uz/api/v1").rstrip("/")
DEFINITE_CODES = {400, 401, 403, 404, 405}
TIMEOUT = aiohttp.ClientTimeout(total=25)


class FragmentError(Exception):
    def __init__(self, status: int | None, code: str, message: str, ambiguous: bool):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.ambiguous = ambiguous


def configured() -> bool:
    return bool(os.getenv("FRAGMENT_API_KEY", "").strip())


async def _post(path: str, body: dict | None = None) -> dict:
    key = os.getenv("FRAGMENT_API_KEY", "").strip()
    if not key:
        raise FragmentError(None, "NOT_CONFIGURED", "FRAGMENT_API_KEY o'rnatilmagan", ambiguous=False)
    headers = {"Content-Type": "application/json", "X-API-Key": key}
    try:
        async with aiohttp.ClientSession(timeout=TIMEOUT) as s:
            async with s.post(f"{BASE}/{path}", json=body or {}, headers=headers) as r:
                try:
                    data = await r.json(content_type=None)
                except Exception:
                    data = {}
                if r.status == 200 and data.get("ok") is True:
                    return data.get("result") or {}
                code = str(data.get("code") or f"HTTP_{r.status}")
                msg = str(data.get("message") or r.reason or "")
                ambiguous = r.status not in DEFINITE_CODES
                raise FragmentError(r.status, code, msg, ambiguous=ambiguous)
    except aiohttp.ClientError as e:
        # so'rov yetib borgan-bormaganini bilib bo'lmaydi — ambiguous
        raise FragmentError(None, "NETWORK", str(e), ambiguous=True) from e
    except TimeoutError as e:
        raise FragmentError(None, "TIMEOUT", "so'rov vaqti tugadi", ambiguous=True) from e


async def get_info(username: str) -> dict:
    """username tekshiruvi: name, photo, is_premium."""
    return await _post("getInfo", {"username": username.lstrip("@")})


async def stars_buy(username: str, amount: int) -> dict:
    """Stars sotib olib username ga yuboradi. Javob: order_id, username, amount, payment_method, cost."""
    return await _post("stars/buy", {"username": username.lstrip("@"), "amount": int(amount)})


async def order_status(order_id: int) -> dict:
    """Buyurtma holati: status, completed_at va boshqalar."""
    return await _post("order/status", {"order_id": int(order_id)})


async def wallet_balance() -> dict:
    """Loyiha hamyoni: address, balance_ton, balance_usdt."""
    return await _post("wallet/balance", {})
