"""AVTO XABAR: jadval va takrorlash.

Barcha holat bazada (auto_message_jobs), shuning uchun bot yoki server qayta ishga tushsa
'ishlamoqda' vazifalar o'zi davom etadi (avtomatik tiklash). Sikl o'rtasida to'xtagan bo'lsa,
faqat hali yuborilmagan guruhlardan davom etadi.
"""
import asyncio
import logging
import os
import uuid

import auto_message_db as adb
import auto_message_sender as sender
from auto_message_db import DONE, RUNNING

TICK = 5  # soniya
OWNER = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"     # shu nusxaning ijara nomi
LEASE_TTL = 30
_running: dict[int, asyncio.Task] = {}


def _on_done(job_id: int):
    def cb(task: asyncio.Task):
        if _running.get(job_id) is task:
            _running.pop(job_id, None)
        if not task.cancelled() and task.exception():
            logging.error("avto xabar vazifasi xatosi", exc_info=task.exception())
    return cb


def running_ids() -> set[int]:
    return {j for j, t in _running.items() if not t.done()}


async def tick(bot) -> None:
    t = adb.now()
    for job in adb.list_jobs(statuses=(RUNNING,)):
        jid = job["id"]
        if jid in running_ids():
            continue
        if job["end_ts"] and t >= job["end_ts"]:
            adb.update_job(jid, status=DONE, cycle_active=0, next_run_ts=0)
            adb.audit(0, "done", jid, "tugash vaqti keldi")
            continue
        if job["start_ts"] and t < job["start_ts"]:
            continue
        if t < job["next_run_ts"]:
            continue
        task = asyncio.create_task(sender.run_cycle(bot, jid))
        _running[jid] = task
        task.add_done_callback(_on_done(jid))


async def loop(bot) -> None:
    n = adb.recover_sending()
    if n:
        logging.warning("avto xabar: %s ta noaniq 'sending' yozuvi belgilandi", n)
    await asyncio.sleep(5)
    while True:
        try:
            if adb.acquire_lease(OWNER, LEASE_TTL):
                await tick(bot)
            elif _running:
                logging.warning("avto xabar: boshqa nusxa ijarani oldi, mahalliy vazifalar to'xtatildi")
                await shutdown()
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("avto xabar jadvali")
        await asyncio.sleep(TICK)


async def shutdown(release: bool = False) -> None:
    for t in list(_running.values()):
        t.cancel()
    await asyncio.gather(*_running.values(), return_exceptions=True)
    _running.clear()
    if release:
        adb.release_lease(OWNER)
