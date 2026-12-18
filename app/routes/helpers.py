"""Shared route authentication decorators and session helpers."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from flask import current_app, g, jsonify, redirect, request, session, url_for

from app.config import AppConfig, load_config
from app.services.supabase_client import SupabaseConfigError, get_anon_client, get_user_client


def get_app_config() -> AppConfig:
    cfg: AppConfig = current_app.config["APP_CONFIG"]
    if not current_app.config.get("TESTING") and (not cfg.supabase_configured or not cfg.gemini_configured):
        refreshed = load_config()
        if refreshed.supabase_configured or refreshed.gemini_configured:
            current_app.config["APP_CONFIG"] = refreshed
            return refreshed
    return cfg


def _try_refresh_token(config: AppConfig) -> str | None:
    refresh_token = session.get("refresh_token")
    if not refresh_token:
        return None
    try:
        anon = get_anon_client(config)
        res = anon.auth.refresh_session(refresh_token)
        if res and res.session and res.session.access_token:
            session["access_token"] = res.session.access_token
            session["refresh_token"] = res.session.refresh_token or refresh_token
            if res.user:
                session["user_id"] = res.user.id
                session["email"] = res.user.email
            return res.session.access_token
    except Exception:
        return None
    return None


def get_authenticated_context() -> tuple[str, str, str] | None:
    """Return (user_id, email, access_token) if logged in, refreshing token if needed."""
    access_token = session.get("access_token")
    user_id = session.get("user_id")
    email = session.get("email", "")
    if not access_token or not user_id:
        return None

    config = get_app_config()
    try:
        anon = get_anon_client(config)
        user_resp = anon.auth.get_user(access_token)
        if user_resp and user_resp.user:
            return user_resp.user.id, user_resp.user.email or email, access_token
    except Exception:
        refreshed = _try_refresh_token(config)
        if refreshed:
            return str(session.get("user_id")), str(session.get("email", "")), refreshed
        return None

    return None


def login_required(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Protect API and page routes; return 401 JSON for /api/* or redirect to /login."""

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            ctx = get_authenticated_context()
        except SupabaseConfigError as exc:
            if request.path.startswith("/api/"):
                return jsonify({"error": str(exc)}), 503
            return redirect(url_for("pages.login_page"))

        if not ctx:
            session.clear()
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required. Please log in."}), 401
            return redirect(url_for("pages.login_page"))

        user_id, email, access_token = ctx
        g.user_id = user_id
        g.user_email = email
        g.access_token = access_token
        g.supabase = get_user_client(get_app_config(), access_token)
        return fn(*args, **kwargs)

    return wrapper
