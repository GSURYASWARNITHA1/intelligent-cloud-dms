"""Tests for Google Gemini integration, redaction, and error handling."""

from __future__ import annotations

from types import SimpleNamespace
import pytest

from app.config import AppConfig
from app.services import gemini_service


def _test_config(api_key: str = "test-gemini-key") -> AppConfig:
    return AppConfig(
        flask_secret_key="test-secret",
        flask_env="testing",
        port=5000,
        supabase_url="https://example.supabase.co",
        supabase_anon_key="anon-key",
        supabase_service_role_key="",
        supabase_storage_bucket="documents",
        gemini_api_key=api_key,
        gemini_model="gemini-2.5-flash",
        gemini_embedding_model="gemini-embedding-001",
        gemini_embedding_dim=768,
        max_upload_size_bytes=25 * 1024 * 1024,
        default_retention_days=30,
        default_storage_quota_bytes=500 * 1024 * 1024,
    )


def test_sanitize_and_trim_redacts_secrets():
    text = "Card: 4111-2222-3333-4444\npassword: MySecret123\nCollege Tuition Receipt"
    cleaned = gemini_service.sanitize_and_trim_for_ai(text)
    assert "4111-2222-3333" not in cleaned
    assert "XXXX-XXXX-XXXX-4444" in cleaned
    assert "MySecret123" not in cleaned
    assert "[REDACTED]" in cleaned
    assert "College Tuition Receipt" in cleaned


def test_missing_api_key_raises_clear_error():
    cfg = _test_config(api_key="")
    with pytest.raises(gemini_service.GeminiServiceError, match="GEMINI_API_KEY"):
        gemini_service.analyze_document("Sample text", "sample.pdf", cfg)


def test_analyze_document_normalizes_category_and_summary(monkeypatch):
    class FakeModels:
        def generate_content(self, **_kwargs):
            return SimpleNamespace(
                text='{"category": "Invoices", "summary": "Semester fee invoice for Rs 45000."}'
            )

        def embed_content(self, *, contents, **_kwargs):
            items = [contents] if isinstance(contents, str) else contents
            return SimpleNamespace(
                embeddings=[SimpleNamespace(values=[0.1] * 768) for _ in items]
            )

    fake_client = SimpleNamespace(models=FakeModels())
    monkeypatch.setattr(gemini_service, "_get_client", lambda _cfg: fake_client)

    cfg = _test_config()
    analysis = gemini_service.analyze_document("Invoice #123 tuition fee", "fee.pdf", cfg)
    assert analysis.category == "Invoices"
    assert "Semester fee invoice" in analysis.summary

    doc_embs = gemini_service.generate_document_embeddings(["chunk 1", "chunk 2"], cfg)
    assert len(doc_embs) == 2
    assert len(doc_embs[0]) == 768

    q_emb = gemini_service.generate_query_embedding("college fee payment", cfg)
    assert len(q_emb) == 768
