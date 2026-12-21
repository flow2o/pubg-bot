import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="pubgtest_"))
os.environ.setdefault("ADMIN_IDS", "9001")
os.environ.setdefault("SESSION_KEY", "Zm9vYmFyZm9vYmFyZm9vYmFyZm9vYmFyZm9vYmFyMTI=")
for p in (str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import aiogram_stub  # noqa: E402

aiogram_stub.install()

import db  # noqa: E402
import ptsdb  # noqa: E402

db.init()
ptsdb.init()
try:
    import botcfg  # noqa: E402
    botcfg.init()
except ImportError:
    pass


# pytest-asyncio plagini bo'lmasa ham `async def test_...` ishlashi uchun
import asyncio  # noqa: E402
import inspect  # noqa: E402


def pytest_pyfunc_call(pyfuncitem):
    if inspect.iscoroutinefunction(pyfuncitem.obj):
        names = pyfuncitem._fixtureinfo.argnames
        asyncio.run(pyfuncitem.obj(**{n: pyfuncitem.funcargs[n] for n in names}))
        return True
