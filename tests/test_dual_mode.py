"""Tests for Dual-Mode multi-format validation, sync-check API, and PWA routes."""

from __future__ import annotations

import zipfile
from io import BytesIO
from types import SimpleNamespace

import pytest

from app import create_app
from app.config import AppConfig
from app.services.backup_service import sanitize_filename
from app.services.file_validator import (
    FileValidationError,
    extract_non_pdf_text,
    validate_uploaded_file,
)


def _make_docx_bytes(text: str) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return buf.getvalue()


def test_validate_supported_formats_and_rejects_bad_signatures():
    ext, mime, _label = validate_uploaded_file("notes.txt", b"Cloud computing notes")
    assert ext == ".txt"
    assert mime == "text/plain"

    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    ext, mime, _label = validate_uploaded_file("diagram.png", png_bytes)
    assert ext == ".png"
    assert mime == "image/png"

    jpg_bytes = b"\xff\xd8\xff\xe0" + b"\x00" * 32
    ext, mime, _label = validate_uploaded_file("photo.jpg", jpg_bytes)
    assert ext == ".jpg"
    assert mime == "image/jpeg"

    docx_bytes = _make_docx_bytes("Project report text")
    ext, mime, _label = validate_uploaded_file("report.docx", docx_bytes)
    assert ext == ".docx"
    assert "wordprocessingml" in mime

    with pytest.raises(FileValidationError, match="Unsupported file type"):
        validate_uploaded_file("malware.exe", b"MZ\x90\x00")

    with pytest.raises(FileValidationError, match="Invalid PNG"):
        validate_uploaded_file("fake.png", b"not-a-png-file")


def test_sanitize_filename_preserves_multiformat_extensions():
    assert sanitize_filename("../../notes.txt") == "notes.txt"
    assert sanitize_filename("Budget 2026.xlsx") == "Budget_2026.xlsx"
    assert sanitize_filename("Slide Deck.pptx") == "Slide_Deck.pptx"
    assert sanitize_filename("photo.png") == "photo.png"


def test_extract_non_pdf_text_for_txt_and_docx():
    txt, chunks, pages = extract_non_pdf_text(".txt", b"Offline cloud vault sync notes.")
    assert pages == 1
    assert "Offline cloud vault" in txt
    assert len(chunks) == 1

    docx_bytes = _make_docx_bytes("Architecture diagram overview")
    docx_txt, docx_chunks, docx_pages = extract_non_pdf_text(".docx", docx_bytes)
    assert docx_pages == 1
    assert "Architecture diagram overview" in docx_txt
    assert len(docx_chunks) == 1


def test_pwa_routes_and_sync_check_endpoint(monkeypatch):
    cloud_docs = [
        {
            "id": "doc-same",
            "user_id": "u1",
            "filename": "same.pdf",
            "file_size": 100,
            "mime_type": "application/pdf",
            "current_version": 1,
            "checksum_sha256": "hash-v1",
            "is_deleted": False,
            "updated_at": "2026-12-19T10:00:00Z",
        },
        {
            "id": "doc-updated",
            "user_id": "u1",
            "filename": "updated.docx",
            "file_size": 250,
            "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "current_version": 3,
            "checksum_sha256": "hash-v3",
            "is_deleted": False,
            "updated_at": "2026-12-19T11:00:00Z",
        },
        {
            "id": "doc-deleted",
            "user_id": "u1",
            "filename": "old.txt",
            "file_size": 50,
            "mime_type": "text/plain",
            "current_version": 1,
            "checksum_sha256": "hash-old",
            "is_deleted": True,
            "updated_at": "2026-12-19T12:00:00Z",
        },
    ]

    class FakeTbl:
        def select(self, *_a):
            return self

        def eq(self, *_a):
            return self

        def execute(self):
            return SimpleNamespace(data=cloud_docs)

    fake_sb = SimpleNamespace(
        table=lambda _n: FakeTbl(),
        auth=SimpleNamespace(
            get_user=lambda _t: SimpleNamespace(user=SimpleNamespace(id="u1", email="u1@test.edu"))
        ),
    )
    monkeypatch.setattr("app.routes.helpers.get_anon_client", lambda _c: fake_sb)
    monkeypatch.setattr("app.routes.helpers.get_user_client", lambda _c, _t: fake_sb)

    cfg = AppConfig(
        flask_secret_key="test-secret",
        flask_env="testing",
        port=5000,
        supabase_url="https://example.supabase.co",
        supabase_anon_key="anon-key",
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
    app = create_app(cfg)
    app.config["TESTING"] = True

    with app.test_client() as client:
        # PWA endpoints work cleanly
        sw_res = client.get("/sw.js")
        assert sw_res.status_code == 200
        assert sw_res.headers.get("Service-Worker-Allowed") == "/"
        assert "ic-dms-shell" in sw_res.get_data(as_text=True)

        mf_res = client.get("/manifest.webmanifest")
        assert mf_res.status_code == 200
        assert mf_res.get_json()["short_name"] == "IC-DMS"

        assert client.get("/offline").status_code == 200

        # Authenticated sync-check detects up-to-date, update available, and deleted-in-cloud
        with client.session_transaction() as sess:
            sess["access_token"] = "tok"
            sess["user_id"] = "u1"
            sess["email"] = "u1@test.edu"

        res = client.post(
            "/api/documents/sync-check",
            json={
                "cached": [
                    {"id": "doc-same", "version": 1, "checksum_sha256": "hash-v1"},
                    {"id": "doc-updated", "version": 2, "checksum_sha256": "hash-v2"},
                    {"id": "doc-deleted", "version": 1, "checksum_sha256": "hash-old"},
                ]
            },
        )
        assert res.status_code == 200
        payload = res.get_json()
        assert payload["up_to_date"] == ["doc-same"]
        assert len(payload["updates_available"]) == 1
        assert payload["updates_available"][0]["id"] == "doc-updated"
        assert payload["updates_available"][0]["cloud_version"] == 3
        assert payload["deleted_in_cloud"] == ["doc-deleted"]


def test_offline_selection_sync_and_user_isolation(monkeypatch):
    store = [
        {
            "id": "doc-1",
            "user_id": "user-a",
            "filename": "notes.pdf",
            "is_deleted": False,
            "is_offline_selected": False,
        },
        {
            "id": "doc-2",
            "user_id": "user-b",
            "filename": "secret.pdf",
            "is_deleted": False,
            "is_offline_selected": False,
        },
    ]

    class FakeTbl:
        def __init__(self):
            self._payload = None
            self._filters = []

        def update(self, payload):
            self._payload = payload
            return self

        def eq(self, col, val):
            self._filters.append((col, val))
            return self

        def execute(self):
            updated = []
            for row in store:
                if all(row.get(c) == v for c, v in self._filters):
                    row.update(self._payload)
                    updated.append(dict(row))
            return SimpleNamespace(data=updated)

    fake_sb = SimpleNamespace(
        table=lambda _n: FakeTbl(),
        auth=SimpleNamespace(
            get_user=lambda _t: SimpleNamespace(
                user=SimpleNamespace(id="user-a", email="a@test.edu")
            )
        ),
    )
    monkeypatch.setattr("app.routes.helpers.get_anon_client", lambda _c: fake_sb)
    monkeypatch.setattr("app.routes.helpers.get_user_client", lambda _c, _t: fake_sb)

    cfg = AppConfig(
        flask_secret_key="test-secret",
        flask_env="testing",
        port=5000,
        supabase_url="https://example.supabase.co",
        supabase_anon_key="anon-key",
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
    app = create_app(cfg)
    app.config["TESTING"] = True

    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess["access_token"] = "tok-a"
            sess["user_id"] = "user-a"
            sess["email"] = "a@test.edu"

        # Invalid payload rejected
        bad = client.patch("/api/documents/doc-1/offline-selection", json={"selected": "yes"})
        assert bad.status_code == 400

        # Device 1 (laptop) marks doc-1 offline
        on_res = client.patch("/api/documents/doc-1/offline-selection", json={"selected": True})
        assert on_res.status_code == 200
        assert on_res.get_json()["document"]["is_offline_selected"] is True
        assert store[0]["is_offline_selected"] is True

        # Cannot modify another user's document (RLS + user_id filter)
        iso_res = client.patch("/api/documents/doc-2/offline-selection", json={"selected": True})
        assert iso_res.status_code == 404
        assert store[1]["is_offline_selected"] is False

        # Removing offline selection syncs false to Supabase
        off_res = client.patch("/api/documents/doc-1/offline-selection", json={"selected": False})
        assert off_res.status_code == 200
        assert off_res.get_json()["document"]["is_offline_selected"] is False
        assert store[0]["is_offline_selected"] is False
