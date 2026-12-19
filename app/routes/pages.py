"""HTML page rendering and health-check routes."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    jsonify,
    redirect,
    render_template,
    send_from_directory,
    session,
    url_for,
)

from app.config import ALLOWED_EXTENSIONS, DOCUMENT_CATEGORIES
from app.routes.helpers import get_app_config, get_authenticated_context

pages_bp = Blueprint("pages", __name__)


@pages_bp.route("/")
def dashboard_page():
    config = get_app_config()
    if config.supabase_configured:
        ctx = get_authenticated_context()
        if not ctx:
            session.clear()
            return redirect(url_for("pages.login_page"))
    elif not session.get("user_id"):
        return redirect(url_for("pages.login_page"))

    return render_template(
        "dashboard.html",
        categories=DOCUMENT_CATEGORIES,
        user_id=session.get("user_id", ""),
        user_email=session.get("email", ""),
        supabase_configured=config.supabase_configured,
        gemini_configured=config.gemini_configured,
        max_upload_mb=config.max_upload_size_bytes // (1024 * 1024),
        offline_quota_bytes=config.default_offline_quota_bytes,
        offline_quota_mb=config.default_offline_quota_bytes // (1024 * 1024),
        allowed_extensions=",".join(ALLOWED_EXTENSIONS),
    )


@pages_bp.route("/sw.js")
def service_worker():
    response = send_from_directory(
        current_app.static_folder,
        "sw.js",
        mimetype="application/javascript",
    )
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@pages_bp.route("/manifest.webmanifest")
def web_manifest():
    response = send_from_directory(
        current_app.static_folder,
        "manifest.webmanifest",
        mimetype="application/manifest+json",
    )
    response.headers["Cache-Control"] = "no-cache"
    return response


@pages_bp.route("/offline")
def offline_page():
    return render_template("offline.html")


@pages_bp.route("/login")
def login_page():
    config = get_app_config()
    if config.supabase_configured and get_authenticated_context():
        return redirect(url_for("pages.dashboard_page"))
    return render_template(
        "login.html",
        supabase_configured=config.supabase_configured,
    )


@pages_bp.route("/register")
def register_page():
    config = get_app_config()
    if config.supabase_configured and get_authenticated_context():
        return redirect(url_for("pages.dashboard_page"))
    return render_template(
        "register.html",
        supabase_configured=config.supabase_configured,
    )


@pages_bp.route("/health")
def health_check():
    config = get_app_config()
    return jsonify(
        {
            "status": "ok",
            "supabase_configured": config.supabase_configured,
            "gemini_configured": config.gemini_configured,
            "storage_bucket": config.supabase_storage_bucket,
        }
    )
