"""Full-text content search and AI semantic search routes."""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from app.routes.helpers import get_app_config, login_required
from app.services.gemini_service import GeminiServiceError
from app.services.search_service import full_text_search, semantic_search

search_bp = Blueprint("search", __name__, url_prefix="/api/search")


@search_bp.route("/fulltext", methods=["GET"])
@login_required
def search_fulltext():
    query = (request.args.get("q") or "").strip()
    category = (request.args.get("category") or "").strip() or None

    if not query:
        return jsonify({"error": "Please enter a search phrase."}), 400

    results = full_text_search(g.supabase, query=query, category=category)
    return jsonify({"mode": "fulltext", "query": query, "results": results})


@search_bp.route("/semantic", methods=["POST"])
@login_required
def search_semantic():
    data = request.get_json(silent=True) or {}
    query = (data.get("query") or "").strip()
    threshold = float(data.get("threshold", 0.28))

    if not query:
        return jsonify({"error": "Please enter a natural-language question or search query."}), 400

    config = get_app_config()
    try:
        results = semantic_search(g.supabase, query=query, config=config, threshold=threshold)
    except GeminiServiceError as exc:
        return jsonify({"error": str(exc)}), 503
    except Exception as exc:
        return jsonify({"error": f"Semantic search failed: {exc}"}), 500

    return jsonify({"mode": "semantic", "query": query, "results": results})
