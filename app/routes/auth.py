"""Authentication routes backed by Supabase Auth."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request, session

from app.routes.helpers import get_app_config, login_required
from app.services.backup_service import get_user_retention_settings
from app.services.supabase_client import SupabaseConfigError, get_anon_client, get_user_client

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    full_name = (data.get("full_name") or "").strip()

    if not email or "@" not in email:
        return jsonify({"error": "Please enter a valid email address."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters long."}), 400

    config = get_app_config()
    try:
        client = get_anon_client(config)
        res = client.auth.sign_up(
            {
                "email": email,
                "password": password,
                "options": {"data": {"full_name": full_name}},
            }
        )
    except SupabaseConfigError as exc:
        return jsonify({"error": str(exc)}), 503
    except Exception as exc:
        return jsonify({"error": f"Registration failed: {exc}"}), 400

    if not res.user:
        return jsonify({"error": "Unable to register user. Please try again."}), 400

    # If Supabase email confirmation is disabled, a session is returned immediately
    if res.session and res.session.access_token:
        session.permanent = True
        session["access_token"] = res.session.access_token
        session["refresh_token"] = res.session.refresh_token
        session["user_id"] = res.user.id
        session["email"] = res.user.email or email

        try:
            user_client = get_user_client(config, res.session.access_token)
            user_client.table("user_settings").upsert(
                {
                    "user_id": res.user.id,
                    "full_name": full_name,
                    "retention_days": config.default_retention_days,
                    "auto_backup": True,
                    "storage_quota_bytes": config.default_storage_quota_bytes,
                }
            ).execute()
        except Exception:
            pass

        return (
            jsonify(
                {
                    "message": "Account created successfully.",
                    "authenticated": True,
                    "user": {"id": res.user.id, "email": res.user.email},
                }
            ),
            201,
        )

    return (
        jsonify(
            {
                "message": "Account created! Please check your email inbox to confirm your email address, then log in.",
                "authenticated": False,
                "requires_email_confirmation": True,
            }
        ),
        201,
    )


@auth_bp.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    config = get_app_config()
    try:
        client = get_anon_client(config)
        res = client.auth.sign_in_with_password({"email": email, "password": password})
    except SupabaseConfigError as exc:
        return jsonify({"error": str(exc)}), 503
    except Exception as exc:
        return jsonify({"error": f"Invalid credentials or login failed: {exc}"}), 401

    if not res.session or not res.user:
        return jsonify({"error": "Invalid email or password."}), 401

    session.permanent = True
    session["access_token"] = res.session.access_token
    session["refresh_token"] = res.session.refresh_token
    session["user_id"] = res.user.id
    session["email"] = res.user.email or email

    try:
        user_client = get_user_client(config, res.session.access_token)
        get_user_retention_settings(user_client, res.user.id, config)
    except Exception:
        pass

    return jsonify(
        {
            "message": "Logged in successfully.",
            "authenticated": True,
            "user": {"id": res.user.id, "email": res.user.email or email},
        }
    )


@auth_bp.route("/logout", methods=["POST"])
def logout():
    config = get_app_config()
    token = session.get("access_token")
    if token and config.supabase_configured:
        try:
            user_client = get_user_client(config, token)
            user_client.auth.sign_out()
        except Exception:
            pass
    session.clear()
    return jsonify({"message": "Logged out successfully."})


@auth_bp.route("/me", methods=["GET"])
@login_required
def current_user():
    config = get_app_config()
    settings = get_user_retention_settings(g.supabase, g.user_id, config)
    return jsonify(
        {
            "user": {
                "id": g.user_id,
                "email": g.user_email,
                "full_name": settings.get("full_name", ""),
            },
            "config": {
                "supabase_configured": config.supabase_configured,
                "gemini_configured": config.gemini_configured,
                "max_upload_size_bytes": config.max_upload_size_bytes,
            },
        }
    )


@auth_bp.route("/change-password", methods=["POST"])
@login_required
def change_password():
    data = request.get_json(silent=True) or {}
    new_password = data.get("new_password") or ""
    if len(new_password) < 6:
        return jsonify({"error": "New password must be at least 6 characters long."}), 400

    config = get_app_config()
    try:
        anon = get_anon_client(config)
        refresh_token = session.get("refresh_token", "")
        anon.auth.set_session(g.access_token, refresh_token)
        anon.auth.update_user({"password": new_password})
        return jsonify({"message": "Password updated successfully."})
    except Exception as exc:
        return jsonify({"error": f"Failed to update password: {exc}"}), 400
