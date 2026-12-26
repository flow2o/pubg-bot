from types import SimpleNamespace as NS

import botcfg
import chatcleaner
import groupmgr_ui


def test_groupmgr_button_before_giveaway_in_default_layout():
    row = next(r for r in botcfg.DEFAULT_LAYOUT if "giveaway" in r)
    assert row.index("groupmgr") < row.index("giveaway")
    assert botcfg.label("groupmgr") == "GROUP MANAGE"


def test_photo_service_messages_are_cleaned():
    assert chatcleaner._is_service(NS(new_chat_photo=[object()], new_chat_members=None, left_chat_member=None))
    assert chatcleaner._is_service(NS(delete_chat_photo=True, new_chat_members=None, left_chat_member=None))
    assert not chatcleaner._is_service(NS(new_chat_photo=None, new_chat_members=None, left_chat_member=None))


def test_admin_rights_in_url_are_valid_names():
    valid = {"change_info", "post_messages", "edit_messages", "delete_messages", "invite_users",
             "restrict_members", "pin_messages", "promote_members", "manage_video_chats", "manage_chat"}
    assert set(groupmgr_ui.ADMIN_RIGHTS.split("+")) <= valid


def test_newphoto_in_chat_admin_menu():
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "guard.py").read_text(encoding="utf-8")
    assert '("newphoto", ' in src                  # guruh admin menyusi (chat-admin scope) ham /newphoto ni o'z ichiga oladi
