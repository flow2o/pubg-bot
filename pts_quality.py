"""Quality scoring and audit helpers for the existing screenshot -> preview -> confirm pipeline."""
from __future__ import annotations

import uuid


def request_id() -> str:
    return uuid.uuid4().hex


def confidence(preview: dict, pages: list[dict] | None = None) -> float:
    """Deterministic 0..100 review score. It is a quality indicator, not an AI truth claim."""
    teams = preview.get("teams") or []
    if not teams:
        return 0.0
    values = []
    for team in teams:
        place_ok = bool(team.get("place_ok")) and team.get("place") is not None
        values.append(100.0 if place_ok else 35.0)
        values.append(100.0 if team.get("slot") is not None else 20.0)
        for player in team.get("players") or []:
            name_conf = player.get("conf", 70)
            try:
                name_conf = max(0.0, min(100.0, float(name_conf)))
            except (TypeError, ValueError):
                name_conf = 50.0
            values.append(name_conf)
            values.append(100.0 if player.get("kills") is not None and player.get("ok") else 25.0)
    score = sum(values) / len(values) if values else 0.0
    errors = sum(x.get("sev") == "err" for x in preview.get("issues", []))
    warnings = sum(x.get("sev") == "warn" for x in preview.get("issues", []))
    score -= errors * 15 + warnings * 4
    if pages:
        unknown = sum(p.get("kind") not in {"roster", "result"} for p in pages)
        score -= unknown * 8
    return round(max(0.0, min(100.0, score)), 1)


def audit_preview(db_layer, tournament_id: int, match_num: int, actor_id: int,
                  preview: dict, pages: list[dict], *, source="local", request=None, match_id=None, edits=None) -> tuple[str, float]:
    """Persist OCR run + final field values. Called only after host confirmation."""
    rid = request or request_id()
    score = confidence(preview, pages)
    import hashlib
    import json
    raw = json.dumps([p.get("sha", "") for p in pages], sort_keys=True).encode()
    sha = hashlib.sha256(raw).hexdigest()
    db_layer.record_ocr_run(rid, tournament_id, match_num, source, score, "confirmed", sha)
    for edit in edits or []:
        db_layer.record_result_edit(tournament_id, match_id, actor_id, edit.get("path", "field"),
                                    edit.get("old"), edit.get("new"), "manual", rid)
    for ti, team in enumerate(preview.get("teams") or []):
        prefix = f"teams[{ti}]"
        db_layer.record_result_edit(tournament_id, match_id, actor_id, prefix + ".slot", None,
                                    team.get("slot"), "manual" if not team.get("slot_auto") else source, rid)
        db_layer.record_result_edit(tournament_id, match_id, actor_id, prefix + ".place", None,
                                    team.get("place"), "manual" if not team.get("place_ok") else source, rid)
        for pi, player in enumerate(team.get("players") or []):
            src = "manual" if player.get("edited") or player.get("manual") else source
            db_layer.record_result_edit(tournament_id, match_id, actor_id, f"{prefix}.players[{pi}].nickname", None,
                                        player.get("name"), src, rid)
            db_layer.record_result_edit(tournament_id, match_id, actor_id, f"{prefix}.players[{pi}].kills", None,
                                        player.get("kills"), src, rid)
    return rid, score
