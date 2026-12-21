import asyncio
import json
from types import SimpleNamespace as NS

import aiogram_stub

aiogram_stub.install()
import common  # noqa: E402
import db  # noqa: E402
import cmds  # noqa: E402


class M:
    def __init__(self, text, uid=1):
        self.text, self.from_user, self.out = text, NS(id=uid, full_name="T"), []
        self.reply_to_message = None
        self.entities = []

    async def answer(self, t, **k):
        self.out.append(t)


def test_menus_by_role():
    assert {c.command for c in cmds.commands_for(777000)} == {c for c, _ in cmds.PUBLIC}
    db.set_role(5551, "host")
    names = {c.command for c in cmds.commands_for(5551)}
    assert "screenshot" in names and "stats" not in names
    db.set_role(5552, "admin")
    assert "stats" in {c.command for c in cmds.commands_for(5552)}


def test_ban_unban_and_pro():
    db.set_role(9, "admin")
    asyncio.run(cmds.c_ban(M("/ban 4242", 9)))
    assert 4242 in cmds.banned()
    asyncio.run(cmds.c_unban(M("/unban 4242", 9)))
    assert 4242 not in cmds.banned()
    asyncio.run(cmds.c_pro(M("/pro add 31337", 9)))
    assert "31337" in db.get_text("pro_users", "")
    asyncio.run(cmds.c_pro(M("/pro del 31337", 9)))
    assert "31337" not in db.get_text("pro_users", "")


def test_button_override_applies():
    db.set_text("btn_over", json.dumps({"Salom tugma": {"t": "Yangi", "s": "danger", "e": "123"}}))
    common.btn_override_reset_cache()
    b = common.ibtn("Salom tugma", "primary", callback_data="x")
    assert b.text == "Yangi" and getattr(b, "style", None) == "danger"
    r = common.rbtn("Salom tugma")            # pastki menyu: matn o'zgarmaydi
    assert r.text == "Salom tugma"
    db.set_text("btn_over", "")
    common.btn_override_reset_cache()
