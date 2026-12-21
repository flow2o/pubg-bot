"""pytest bo'lmagan muhitda yangi testlarni ishga tushiradi:  python tests/run_all.py
(pytest bor bo'lsa:  python -m pytest -q)"""
import asyncio
import importlib
import inspect
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

MODULES = sys.argv[1:] or ["test_community", "test_community_ui", "test_cmds"]
ok = bad = 0
for name in MODULES:
    mod = importlib.import_module(name)
    for fn_name, fn in inspect.getmembers(mod, inspect.isfunction):
        if not fn_name.startswith("test_") or fn.__module__ != mod.__name__:
            continue
        try:
            if inspect.iscoroutinefunction(fn):
                asyncio.run(fn())
            else:
                fn()
            ok += 1
            print(f"  ok   {name}.{fn_name}")
        except Exception:
            bad += 1
            print(f"  FAIL {name}.{fn_name}")
            traceback.print_exc()
print(f"\n{ok} o'tdi, {bad} yiqildi")
sys.exit(1 if bad else 0)
