import conftest  # noqa: F401

import admin_ui
import auto_message_ui


def _labels(kb):
    return [button.text for row in kb.inline_keyboard for button in row]


def test_auto_message_account_has_no_duplicate_disconnect_button(monkeypatch):
    monkeypatch.setattr(auto_message_ui.db, "get_session", lambda uid: "session")
    monkeypatch.setattr(auto_message_ui.adb, "account_state", lambda uid, has: ("connected", "Ulangan"))
    monkeypatch.setattr(auto_message_ui.adb, "account_get", lambda uid: {"username": "demo", "tg_id": 1,
                                                                           "name": "Demo", "phone_mask": "***"})
    monkeypatch.setattr(auto_message_ui.adb, "kind_counts", lambda uid: (2, 0))
    monkeypatch.setattr(auto_message_ui.adb, "last_send_ts", lambda uid: 0)
    labels = _labels(auto_message_ui.v_account(123456)[1])
    assert labels.count("⏏️ Akkauntni uzish") == 1


def test_admin_panel_groups_features_in_separate_screen():
    text, kb = admin_ui.panel_view()
    labels = _labels(kb)
    assert "⚙️ Bot funksiyalari" in labels
    assert not any("Free Agents" in item or "Esports" in item for item in labels)
    feature_text, feature_kb = admin_ui.features_view()
    feature_labels = _labels(feature_kb)
    assert "🧹 CHATCLEANER" in feature_labels
    assert "🛡 Guruh moderatsiyasi" in feature_labels
