"""Flask application factory for the Intelligent Cloud Document Management System."""

from __future__ import annotations

from datetime import timedelta

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from app.config import AppConfig, load_config
from app.routes.auth import auth_bp
from app.routes.documents import documents_bp
from app.routes.pages import pages_bp
from app.routes.search import search_bp
from app.routes.settings import settings_bp


def create_app(config: AppConfig | None = None) -> Flask:
    """Create and configure the Flask application."""
    app_config = config or load_config()

    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.secret_key = app_config.flask_secret_key
    app.config["APP_CONFIG"] = app_config
    app.config["MAX_CONTENT_LENGTH"] = app_config.max_upload_size_bytes + (1024 * 1024)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = app_config.flask_env == "production"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=7)

    app.register_blueprint(pages_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(documents_bp)
    app.register_blueprint(search_bp)
    app.register_blueprint(settings_bp)

    @app.errorhandler(413)
    def handle_file_too_large(_error):
        max_mb = app_config.max_upload_size_bytes // (1024 * 1024)
        return jsonify({"error": f"File exceeds the {max_mb} MB upload limit."}), 413

    @app.errorhandler(404)
    def handle_not_found(_error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Requested API endpoint was not found."}), 404
        return "Page not found", 404

    @app.errorhandler(HTTPException)
    def handle_http_exception(error: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": error.description or error.name}), error.code or 500
        return error

    @app.errorhandler(Exception)
    def handle_unexpected_exception(error: Exception):
        app.logger.exception("Unhandled exception on %s", request.path)
        if request.path.startswith("/api/"):
            message = str(error)
            if "permission denied" in message.lower() or "42501" in message:
                return (
                    jsonify(
                        {
                            "error": (
                                "Database permission error. Please run sql/supabase_schema.sql "
                                "in your Supabase SQL Editor and verify RLS policies."
                            )
                        }
                    ),
                    403,
                )
            return jsonify({"error": f"Server error: {message}"}), 500
        return "An unexpected server error occurred. Please try again.", 500

    return app
