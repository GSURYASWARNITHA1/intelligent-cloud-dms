"""User profile, storage usage, backup, and retention policy settings routes."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from app.routes.helpers import get_app_config, login_required
from app.services.backup_service import get_user_retention_settings

settings_bp = Blueprint("settings", __name__, url_prefix="/api/settings")


@settings_bp.route("", methods=["GET"])
@login_required
def get_settings():
    config = get_app_config()
    settings = get_user_retention_settings(g.supabase, g.user_id, config)

    docs_res = (
        g.supabase.table("documents")
        .select("file_size, is_deleted")
        .eq("user_id", g.user_id)
        .execute()
    )
    active_bytes = 0
    recycle_bytes = 0
    for row in docs_res.data or []:
        size = int(row.get("file_size") or 0)
        if row.get("is_deleted"):
            recycle_bytes += size
        else:
            active_bytes += size

    return jsonify(
        {
            "profile": {
                "user_id": g.user_id,
                "email": g.user_email,
                "full_name": settings.get("full_name", ""),
            },
            "retention_days": int(settings.get("retention_days", config.default_retention_days)),
            "auto_backup": bool(settings.get("auto_backup", True)),
            "storage": {
                "active_bytes": active_bytes,
                "recycle_bin_bytes": recycle_bytes,
                "total_used_bytes": active_bytes + recycle_bytes,
                "quota_bytes": int(
                    settings.get("storage_quota_bytes", config.default_storage_quota_bytes)
                ),
            },
        }
    )


@settings_bp.route("", methods=["PUT"])
@login_required
def update_settings():
    config = get_app_config()
    data = request.get_json(silent=True) or {}

    full_name = (data.get("full_name") or "").strip()[:120]
    try:
        retention_days = int(data.get("retention_days", config.default_retention_days))
    except (TypeError, ValueError):
        return jsonify({"error": "Retention days must be a valid integer."}), 400

    if not 1 <= retention_days <= 365:
        return jsonify({"error": "Retention days must be between 1 and 365."}), 400

    auto_backup = bool(data.get("auto_backup", True))

    payload = {
        "user_id": g.user_id,
        "full_name": full_name,
        "retention_days": retention_days,
        "auto_backup": auto_backup,
        "storage_quota_bytes": config.default_storage_quota_bytes,
    }
    res = g.supabase.table("user_settings").upsert(payload).execute()
    return jsonify(
        {
            "message": "Settings saved successfully.",
            "settings": (res.data or [payload])[0],
        }
    )
