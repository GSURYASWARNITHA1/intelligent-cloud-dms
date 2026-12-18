"""Flask API contract and authorization tests with an in-memory Supabase double."""

from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
import pymupdf
import pytest

from app import create_app
from app.config import AppConfig


def _make_pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


class _FakeQuery:
    def __init__(self, store: dict[str, list[dict]], table: str):
        self.store = store
        self.table = table
        self.op = "select"
        self.payload = None
        self.filters: list = []
        self.order_col = None
        self.order_desc = False
        self.limit_n = None

    def select(self, *_args, **_kwargs):
        self.op = "select"
        return self

    def insert(self, payload):
        self.op = "insert"
        self.payload = payload
        return self

    def upsert(self, payload):
        self.op = "upsert"
        self.payload = payload
        return self

    def update(self, payload):
        self.op = "update"
        self.payload = payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, col, val):
        self.filters.append(("eq", col, val))
        return self

    def lte(self, col, val):
        self.filters.append(("lte", col, val))
        return self

    def or_(self, expr):
        self.filters.append(("or", expr))
        return self

    def text_search(self, col, query, **_kwargs):
        self.filters.append(("fts", col, query))
        return self

    def order(self, col, desc=False):
        self.order_col = col
        self.order_desc = desc
        return self

    def limit(self, n):
        self.limit_n = n
        return self

    def _matches(self, row: dict) -> bool:
        for f in self.filters:
            kind = f[0]
            if kind == "eq":
                if row.get(f[1]) != f[2]:
                    return False
            elif kind == "lte":
                if (row.get(f[1]) or "") > f[2]:
                    return False
            elif kind == "or":
                # Simple ilike parser for extracted_text/filename/summary
                tokens = f[1].split(",")
                matched_any = False
                for tok in tokens:
                    if ".ilike." in tok:
                        col, pat = tok.split(".ilike.", 1)
                        needle = pat.strip("%").replace("\\%", "%").replace("\\_", "_").lower()
                        if needle in str(row.get(col, "")).lower():
                            matched_any = True
                if not matched_any:
                    return False
            elif kind == "fts":
                needle = f[2].lower()
                blob = " ".join(
                    str(row.get(k, "")) for k in ("filename", "category", "summary", "extracted_text")
                ).lower()
                if not all(w in blob for w in needle.split()):
                    return False
        return True

    def execute(self):
        rows = self.store.setdefault(self.table, [])
        if self.op == "select":
            matched = [dict(r) for r in rows if self._matches(r)]
            if self.order_col:
                matched.sort(key=lambda r: r.get(self.order_col) or "", reverse=self.order_desc)
            if self.limit_n is not None:
                matched = matched[: self.limit_n]
            return SimpleNamespace(data=matched)

        if self.op == "insert":
            items = self.payload if isinstance(self.payload, list) else [self.payload]
            inserted = []
            for item in items:
                row = dict(item)
                row.setdefault("created_at", "2026-12-17T10:00:00Z")
                rows.append(row)
                inserted.append(dict(row))
            return SimpleNamespace(data=inserted)

        if self.op == "upsert":
            item = dict(self.payload)
            key = "user_id" if self.table == "user_settings" else "id"
            existing = next((r for r in rows if r.get(key) == item.get(key)), None)
            if existing:
                existing.update(item)
                return SimpleNamespace(data=[dict(existing)])
            rows.append(item)
            return SimpleNamespace(data=[dict(item)])

        if self.op == "update":
            updated = []
            for r in rows:
                if self._matches(r):
                    r.update(self.payload)
                    updated.append(dict(r))
            return SimpleNamespace(data=updated)

        if self.op == "delete":
            remaining = []
            deleted = []
            for r in rows:
                if self._matches(r):
                    deleted.append(dict(r))
                else:
                    remaining.append(r)
            self.store[self.table] = remaining
            return SimpleNamespace(data=deleted)

        return SimpleNamespace(data=[])


class _FakeStorageBucket:
    def __init__(self, blobs: dict[str, bytes]):
        self.blobs = blobs

    def upload(self, path, file, file_options=None):
        self.blobs[path] = file

    def download(self, path):
        if path not in self.blobs:
            raise FileNotFoundError(path)
        return self.blobs[path]

    def remove(self, paths):
        for p in paths:
            self.blobs.pop(p, None)


class _FakeSupabase:
    def __init__(self, store: dict, blobs: dict):
        self.store = store
        self.blobs = blobs
        self.storage = SimpleNamespace(from_=lambda _bucket: _FakeStorageBucket(self.blobs))
        self.auth = SimpleNamespace(
            get_user=lambda _tok: SimpleNamespace(user=SimpleNamespace(id="user-1", email="student@uni.edu")),
            sign_out=lambda: None,
            set_session=lambda _a, _r: None,
            update_user=lambda _d: None,
        )

    def table(self, name: str):
        return _FakeQuery(self.store, name)

    def rpc(self, _name: str, _params: dict):
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=[]))


@pytest.fixture
def client(monkeypatch):
    store = {"documents": [], "document_versions": [], "document_chunks": [], "user_settings": []}
    blobs = {}
    fake_sb = _FakeSupabase(store, blobs)

    monkeypatch.setattr("app.routes.helpers.get_anon_client", lambda _cfg: fake_sb)
    monkeypatch.setattr("app.routes.helpers.get_user_client", lambda _cfg, _tok: fake_sb)
    monkeypatch.setattr("app.services.document_pipeline.get_user_client", lambda _cfg, _tok: fake_sb)
    monkeypatch.setattr(
        "app.services.document_pipeline.analyze_document",
        lambda _txt, _fn, _cfg: SimpleNamespace(
            category="Research Papers",
            summary="Detailed analysis of cloud computing and distributed storage.",
        ),
    )
    monkeypatch.setattr(
        "app.services.document_pipeline.generate_document_embeddings",
        lambda texts, _cfg: [[0.1] * 768 for _ in texts],
    )
    # Run pipeline synchronously inside test so assertions see final DB state immediately
    monkeypatch.setattr(
        "app.routes.documents.enqueue_document_processing",
        lambda **kwargs: __import__(
            "app.services.document_pipeline", fromlist=["process_document_pipeline"]
        ).process_document_pipeline(**kwargs),
    )

    cfg = AppConfig(
        flask_secret_key="test-secret-key",
        flask_env="testing",
        port=5000,
        supabase_url="https://example.supabase.co",
        supabase_anon_key="anon-key",
        supabase_service_role_key="",
        supabase_storage_bucket="documents",
        gemini_api_key="test-gemini-key",
        gemini_model="gemini-2.5-flash",
        gemini_embedding_model="gemini-embedding-001",
        gemini_embedding_dim=768,
        max_upload_size_bytes=25 * 1024 * 1024,
        default_retention_days=30,
        default_storage_quota_bytes=500 * 1024 * 1024,
    )
    app = create_app(cfg)
    app.config["TESTING"] = True

    with app.test_client() as test_client:
        with test_client.session_transaction() as sess:
            sess["access_token"] = "valid-jwt"
            sess["refresh_token"] = "valid-refresh"
            sess["user_id"] = "user-1"
            sess["email"] = "student@uni.edu"
        test_client._store = store
        test_client._blobs = blobs
        yield test_client


def test_full_upload_search_backup_and_recovery_flow(client):
    # 1. Health & Dashboard pages render
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200

    # 2. Upload real PDF
    pdf_data = _make_pdf_bytes("Cloud Computing provides elastic virtualized storage and compute.")
    res = client.post(
        "/api/documents/upload",
        data={"file": (BytesIO(pdf_data), "cloud_notes.pdf")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 201
    doc_id = res.get_json()["document"]["id"]

    # Verify both primary and backup objects exist in storage double
    assert len(client._blobs) == 2

    # 3. Verify AI categorization, saved summary, and full-text search
    list_res = client.get("/api/documents")
    assert list_res.status_code == 200
    docs = list_res.get_json()["documents"]
    assert len(docs) == 1
    assert docs[0]["category"] == "Research Papers"
    assert "cloud computing" in docs[0]["summary"].lower()

    fts_res = client.get("/api/search/fulltext?q=Cloud%20Computing")
    assert fts_res.status_code == 200
    fts_items = fts_res.get_json()["results"]
    assert len(fts_items) == 1
    assert "<mark>Cloud Computing</mark>" in fts_items[0]["snippets"][0]

    # 4. Manual category override
    cat_res = client.patch(
        f"/api/documents/{doc_id}/category",
        json={"category": "Educational Certificates"},
    )
    assert cat_res.status_code == 200
    assert cat_res.get_json()["document"]["category"] == "Educational Certificates"

    # 5. Soft delete -> Recycle Bin -> Restore -> Permanent Delete
    del_res = client.delete(f"/api/documents/{doc_id}")
    assert del_res.status_code == 200
    assert len(client.get("/api/documents/recycle-bin").get_json()["documents"]) == 1

    rest_res = client.post(f"/api/documents/{doc_id}/restore")
    assert rest_res.status_code == 200
    assert len(client.get("/api/documents").get_json()["documents"]) == 1

    client.delete(f"/api/documents/{doc_id}")
    perm_res = client.delete(f"/api/documents/{doc_id}/permanent")
    assert perm_res.status_code == 200
    assert len(client._blobs) == 0


def test_unauthenticated_api_request_returns_401(client):
    with client.session_transaction() as sess:
        sess.clear()
    res = client.get("/api/documents")
    assert res.status_code == 401


def test_version_upload_restore_scanned_ocr_and_settings(client):
    # 1. Upload v1
    v1_bytes = _make_pdf_bytes("Version 1 content: B.Tech Computer Science semester marks.")
    r1 = client.post(
        "/api/documents/upload",
        data={"file": (BytesIO(v1_bytes), "marksheet.pdf")},
        content_type="multipart/form-data",
    )
    assert r1.status_code == 201
    doc_id = r1.get_json()["document"]["id"]

    # 2. Upload v2
    v2_bytes = _make_pdf_bytes("Version 2 content: Updated final CGPA transcript.")
    r2 = client.post(
        f"/api/documents/{doc_id}/versions",
        data={"file": (BytesIO(v2_bytes), "marksheet_v2.pdf"), "change_note": "Updated CGPA"},
        content_type="multipart/form-data",
    )
    assert r2.status_code == 200
    assert r2.get_json()["document"]["current_version"] == 2

    vers = client.get(f"/api/documents/{doc_id}/versions").get_json()["versions"]
    assert len(vers) == 2

    # 3. Restore v1 -> creates v3 from v1 backup
    restore_v1 = client.post(f"/api/documents/{doc_id}/versions/1/restore")
    assert restore_v1.status_code == 200
    assert restore_v1.get_json()["document"]["current_version"] == 3

    # 4. File download/stream works
    file_res = client.get(f"/api/documents/{doc_id}/file?download=1")
    assert file_res.status_code == 200
    assert file_res.data == v1_bytes

    # 5. Scanned PDF sets ocr_required status gracefully
    blank_doc = pymupdf.open()
    blank_doc.new_page()
    blank_bytes = blank_doc.tobytes()
    blank_doc.close()

    r_scan = client.post(
        "/api/documents/upload",
        data={"file": (BytesIO(blank_bytes), "scanned_id.pdf")},
        content_type="multipart/form-data",
    )
    assert r_scan.status_code == 201
    scan_id = r_scan.get_json()["document"]["id"]
    scan_status = client.get(f"/api/documents/{scan_id}/status").get_json()
    assert scan_status["processing_status"] == "ocr_required"
    assert scan_status["ocr_required"] is True

    # 6. Settings update & retrieval
    put_set = client.put(
        "/api/settings",
        json={"full_name": "Swarnitha", "retention_days": 45, "auto_backup": True},
    )
    assert put_set.status_code == 200
    get_set = client.get("/api/settings").get_json()
    assert get_set["retention_days"] == 45
    assert get_set["profile"]["full_name"] == "Swarnitha"

