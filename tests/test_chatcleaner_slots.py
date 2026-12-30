"""Slot nomlari ("/" teg, raqamli nom) va CHATCLEANER (kirdi/chiqdi o'chirish, rasm, /newphoto, statistika)."""
import asyncio
import io
from types import SimpleNamespace as NS

import conftest  # noqa: F401
import chatcleaner as cc
import chatcleaner_ui as ccu
import chatphoto
import db
import slotparse as sp
from PIL import Image


def test_slash_tag_is_not_part_of_team_name():
    assert sp.parse_slots("1 - pro esports / pr") == ["pro esports"]
    assert sp.parse_slots("2) Team Liquid | TL @x") == ["Team Liquid"]
    assert sp.parse_slots("3. ProEsports/pe") == ["ProEsports"]
    assert sp.clean_team_name("pro esports / pr") == "pro esports"


def test_numeric_team_name_kept_with_slot_number():
    assert list(sp._iter_slots("12- 701")) == [(12, "701")]
    pairs, numbered = sp.parse_team_list("12- 701\n13 - Alfa / al")
    assert numbered and pairs == [(12, "701"), (13, "Alfa")]
    # sana va vaqt qatorlari jamoa emas
    assert sp.parse_slots("26.12\n26/12/2026\n20:00 start\n5000 UC") == []


def test_photo_renders_square_jpeg_with_varied_backgrounds():
    a = chatphoto.render("PRO ESPORTS", seed=1)
    b = chatphoto.render("PRO ESPORTS", seed=2)
    im = Image.open(io.BytesIO(a))
    assert im.size == (chatphoto.SIZE, chatphoto.SIZE) and im.format == "JPEG"
    assert a != b                                    # fon har safar boshqacha
    assert chatphoto.render("日本語", seed=3) and chatphoto.render("", seed=4)   # belgisiz nom ham yiqilmaydi


class FakeMsg:
    def __init__(self, chat_id=-100, new=None, left=None, ctype="supergroup", fail=None):
        self.chat = NS(id=chat_id, type=ctype, title="Test", username=None)
        self.new_chat_members = new
        self.left_chat_member = left
        self.deleted = 0
        self.fail = fail

    async def delete(self):
        if self.fail:
            raise Exception(self.fail)
        self.deleted += 1


def _row(cid):
    return db.conn.execute("SELECT * FROM cc_chats WHERE chat_id=?", (cid,)).fetchone()


def test_join_and_leave_deleted_instantly_and_counted():
    cc.init()
    cc.upsert_chat(NS(id=-100, title="Test", type="supergroup", username=None), "administrator", True, True)
    m1 = FakeMsg(new=[NS(id=1), NS(id=2)])
    m2 = FakeMsg(left=NS(id=3))
    assert asyncio.run(cc.clean_service(m1, 777)) and m1.deleted == 1
    assert asyncio.run(cc.clean_service(m2, 777)) and m2.deleted == 1
    r = _row(-100)
    assert r["joins"] == 2 and r["leaves"] == 1
    assert cc.period_counts(-100)["today"] == {"join": 2, "leave": 1, "photo": 0, "fail": 0}
    # oddiy xabar o'chirilmaydi
    assert not asyncio.run(cc.clean_service(FakeMsg(), 777))


def test_no_rights_is_remembered_and_not_retried():
    cc.init()
    cc.upsert_chat(NS(id=-200, title="NoRights", type="group", username=None), "administrator", True, True)
    m = FakeMsg(chat_id=-200, new=[NS(id=1)], fail="Bad Request: not enough rights to delete message")
    asyncio.run(cc.clean_service(m, 777))
    assert -200 in cc._NODEL and _row(-200)["can_delete"] == 0
    m2 = FakeMsg(chat_id=-200, new=[NS(id=2)])
    asyncio.run(cc.clean_service(m2, 777))
    assert m2.deleted == 0                          # huquq qaytmaguncha urinilmaydi


def test_switches_global_and_per_chat():
    cc.init()
    cc.upsert_chat(NS(id=-300, title="Sw", type="group", username=None), "administrator", True, True)
    cc.set_enabled(-300, False)
    m = FakeMsg(chat_id=-300, new=[NS(id=1)])
    asyncio.run(cc.clean_service(m, 1))
    assert m.deleted == 0
    cc.set_enabled(-300, True)
    cc.set_global(False)
    asyncio.run(cc.clean_service(m, 1))
    assert m.deleted == 0
    cc.set_global(True)
    asyncio.run(cc.clean_service(m, 1))
    assert m.deleted == 1
    # botning o'zi chiqarilsa o'chirishga urinilmaydi
    mb = FakeMsg(chat_id=-300, left=NS(id=777))
    asyncio.run(cc.clean_service(mb, 777))
    assert mb.deleted == 0


class FakeBot:
    id = 777

    def __init__(self, has_photo=False, can_change=True, member_status="member"):
        self.has_photo, self.can_change, self.member_status = has_photo, can_change, member_status
        self.set_photo_calls, self.sent = 0, []

    async def get_chat(self, cid):
        return NS(photo=object() if self.has_photo else None)

    async def set_chat_photo(self, cid, photo):
        self.set_photo_calls += 1

    async def get_chat_member(self, cid, uid):
        if uid == self.id:
            return NS(status="administrator", can_delete_messages=True, can_change_info=self.can_change)
        return NS(status=self.member_status)

    async def send_message(self, cid, text, **k):
        self.sent.append(text)
        return FakeMsg()


def test_auto_photo_only_when_missing():
    cc.init()
    chat = NS(id=-400, title="Foto", type="supergroup", username=None)
    cc.upsert_chat(chat, "administrator", True, True)
    b = FakeBot(has_photo=False)
    assert asyncio.run(cc.ensure_photo(b, chat, True)) == "auto" and b.set_photo_calls == 1
    b2 = FakeBot(has_photo=True)
    assert asyncio.run(cc.ensure_photo(b2, chat, True)) == "had" and b2.set_photo_calls == 0     # rasm bor: tegilmaydi
    b3 = FakeBot(has_photo=False)
    assert asyncio.run(cc.ensure_photo(b3, chat, False)) == "need_right" and b3.set_photo_calls == 0


def _cmd(uid, chat_id=-500):
    return NS(chat=NS(id=chat_id, type="supergroup", title="Yangi", username=None), from_user=NS(id=uid),
              sender_chat=None)


def test_newphoto_admins_only_and_cooldown():
    cc.init()
    cc._LAST_NP.clear()
    b = FakeBot(member_status="member")
    assert "Faqat guruh adminlari" in asyncio.run(cc.new_photo(b, _cmd(5)))
    assert b.set_photo_calls == 0
    b = FakeBot(member_status="administrator")
    assert "✅" in asyncio.run(cc.new_photo(b, _cmd(5)))
    assert b.set_photo_calls == 1
    assert asyncio.run(cc.new_photo(b, _cmd(5))) is None               # ketma-ket spam: javob yozilmaydi
    cc._LAST_NP.clear()
    b = FakeBot(member_status="administrator", can_change=False)
    assert "huquqini bering" in asyncio.run(cc.new_photo(b, _cmd(5)))
    cc._LAST_NP.clear()
    assert "✅" in asyncio.run(cc.new_photo(FakeBot(member_status="member"), _cmd(9001)))    # bot admini (ADMIN_IDS)
    assert _row(-500)["photos"] >= 2


def test_admin_stats_screens_render():
    cc.init()
    text, kb = ccu.menu_view()
    assert "CHATCLEANER" in text and "Bugun" in text and "Hammasi" in text
    t2, _ = ccu.list_view(0)
    assert "Chatlar" in t2
    t3, kb3 = ccu.chat_view(-100)
    assert "Test" in t3 and "Bugun" in t3
    assert "CHATCLEANER" in ccu.HELP and "/newphoto" in ccu.HELP


def test_bullet_slot_format_and_sample_roster():
    raw = """AYDUZA SCRIMS S3
PRIZE POOL : 500.000 UZS
ETAP 1/2 PRAXOD TOP 3
MAPS ERA | MIR | RONDO | ERA
1•IMPOT
2•IMPUT
3•WND FEMILY @Xamzayev_78
4•75-TEAM @sardor_9229
5•Eleven TeaM @TGzenitsu
6•Uztality @ZARIPOVov
7•мега теам @bonno69
8•orgEASPORT @Majidovic_13
9•мх7 @ernaev_07
10•Im jamosi @sama_ntoy
11•Nongshim red force @ns_soez
12•Qaraken @urallbaevv
13•UFO
14•Xxx team @Frdavs_JR
15•Beznk Femli @ozodbek_799
16•
17•
18•
19•
20•
21•
22•"""
    names, total, empty = sp.slot_report(raw)
    assert len(names) == 15 and total == 22 and empty == 7
    assert names[0] == "IMPOT" and names[2] == "WND FEMILY"
    assert names[-1] == "Beznk Femli"


def test_slot_parser_does_not_treat_plain_number_prefix_as_slot():
    assert sp.parse_slots("1 2 - slotlarni ajratmasin\n2 3 - boshqa matn") == []
    assert sp.parse_slots("1•IMPOT\n2•IMPUT\n3 - WND FEMILY") == ["IMPOT", "IMPUT", "WND FEMILY"]
