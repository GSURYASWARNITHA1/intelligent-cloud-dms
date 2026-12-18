"""Tests for full-text search highlighting, semantic search grouping, and backup service."""

from __future__ import annotations

from types import SimpleNamespace

from app.config import AppConfig
from app.services.backup_service import sanitize_filename
from app.services.search_service import build_highlighted_snippets, semantic_search


def test_highlighted_snippets_escapes_html_and_marks_matches():
    text = "Unit 1 introduces <script>alert(1)</script> Cloud Computing models and elasticity."
    snippets, count = build_highlighted_snippets(text, "Cloud Computing")

    assert count == 1
    assert len(snippets) == 1
    assert "<script>" not in snippets[0]
    assert "&lt;script&gt;" in snippets[0]
    assert "<mark>Cloud Computing</mark>" in snippets[0]


def test_sanitize_filename_prevents_traversal():
    assert sanitize_filename("../../etc/passwd") == "passwd.pdf"
    assert sanitize_filename("My Resume (Final) 2026.PDF") == "My_Resume_Final_2026.PDF"


def test_semantic_search_groups_by_document(monkeypatch):
    monkeypatch.setattr(
        "app.services.search_service.generate_query_embedding",
        lambda _q, _cfg: [0.05] * 768,
    )

    class FakeRPCResult:
        data = [
            {
                "chunk_id": "c1",
                "document_id": "doc-1",
                "filename": "fee_receipt.pdf",
                "category": "Invoices",
                "summary": "Tuition fee receipt",
                "page_number": 1,
                "chunk_text": "Paid college tuition fee of Rs 50,000 on 10 Aug 2026.",
                "similarity": 0.91,
            },
            {
                "chunk_id": "c2",
                "document_id": "doc-1",
                "filename": "fee_receipt.pdf",
                "category": "Invoices",
                "summary": "Tuition fee receipt",
                "page_number": 2,
                "chunk_text": "Hostel and exam fee breakdown.",
                "similarity": 0.82,
            },
        ]

    class FakeClient:
        def rpc(self, _name, _params):
            return SimpleNamespace(execute=lambda: FakeRPCResult())

    cfg = AppConfig(
        flask_secret_key="x",
        flask_env="testing",
        port=5000,
        supabase_url="https://example.supabase.co",
        supabase_anon_key="anon",
        supabase_service_role_key="",
        supabase_storage_bucket="documents",
        gemini_api_key="key",
        gemini_model="gemini-2.5-flash",
        gemini_embedding_model="gemini-embedding-001",
        gemini_embedding_dim=768,
        max_upload_size_bytes=25 * 1024 * 1024,
        default_retention_days=30,
        default_storage_quota_bytes=500 * 1024 * 1024,
    )

    results = semantic_search(FakeClient(), "college fee payment information", cfg)
    assert len(results) == 1
    assert results[0]["filename"] == "fee_receipt.pdf"
    assert results[0]["similarity_percent"] == 91.0
    assert len(results[0]["excerpts"]) == 2
