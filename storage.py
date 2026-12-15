"""FSM holatini SQLite'da saqlash: bot qayta ishga tushsa ham post oqimi yo'qolmaydi."""
import json
from typing import Any, Dict, Optional

from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey

import db


def _key(key: StorageKey) -> str:
    return ":".join(
        str(getattr(key, name, None))
        for name in ("bot_id", "chat_id", "user_id", "thread_id", "business_connection_id", "destiny")
    )


class SqliteStorage(BaseStorage):
    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        value = getattr(state, "state", state)  # State obyekti yoki matn
        db.fsm_set_state(_key(key), value)

    async def get_state(self, key: StorageKey) -> Optional[str]:
        return db.fsm_get(_key(key))[0]

    async def set_data(self, key: StorageKey, data: Dict[str, Any]) -> None:
        db.fsm_set_data(_key(key), json.dumps(dict(data), ensure_ascii=False, default=str))

    async def get_data(self, key: StorageKey) -> Dict[str, Any]:
        try:
            return dict(json.loads(db.fsm_get(_key(key))[1] or "{}"))
        except ValueError:
            return {}

    async def close(self) -> None:
        return None
