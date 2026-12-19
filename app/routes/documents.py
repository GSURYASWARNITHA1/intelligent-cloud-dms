"""Document CRUD, cloud upload, PDF streaming, categorization, versions, and recovery routes."""

from __future__ import annotations

import uuid
from io import BytesIO
from typing import Any

from flask import Blueprint, g, jsonify, request, send_file

from app.config import DOCUMENT_CATEGORIES
from app.routes.helpers import get_app_config, login_required
from app.services.backup_service import (
    BackupServiceError,
    get_user_retention_settings,
    permanently_delete_document,
    purge_expired_documents,
    record_document_version,
    restore_deleted_document,
    restore_document_version,
    sanitize_filename,
    soft_delete_document,
    upload_file_with_backup,
)
from app.services.document_pipeline import enqueue_document_processing
from app.services.file_validator import FileValidationError, get_mime_and_label, validate_uploaded_file

documents_bp = Blueprint("documents", __name__, url_prefix="/api/documents")

_LIST_FIELDS = (
    "id, filename, file_size, mime_type, checksum_sha256, page_count, ocr_required, processing_status, "
    "processing_error, category, ai_predicted_category, category_manually_edited, "
    "summary, current_version, is_offline_selected, is_deleted, deleted_at, purge_after, created_at, updated_at"
)


def _compute_storage_used(client: Any, user_id: str) -> int:
    res = client.table("documents").select("file_size").eq("user_id", user_id).execute()
    return sum(int(row.get("file_size") or 0) for row in (res.data or []))


@documents_bp.route("", methods=["GET"])
@login_required
def list_documents():
    config = get_app_config()
    category_filter = (request.args.get("category") or "").strip()

    # Enforce retention policy cleanup silently when listing dashboard if desired, or keep non-destructive
    query = (
        g.supabase.table("documents")
        .select(_LIST_FIELDS)
        .eq("user_id", g.user_id)
        .eq("is_deleted", False)
        .order("created_at", desc=True)
    )
    if category_filter and category_filter != "All":
        query = query.eq("category", category_filter)

    docs = query.execute().data or []

    # Full category breakdown & storage stats across all active documents
    all_active = (
        g.supabase.table("documents")
        .select("id, category, file_size, is_deleted")
        .eq("user_id", g.user_id)
        .execute()
    ).data or []

    category_counts: dict[str, int] = {cat: 0 for cat in DOCUMENT_CATEGORIES}
    active_count = 0
    recycle_bin_count = 0
    storage_used_bytes = 0

    for item in all_active:
        storage_used_bytes += int(item.get("file_size") or 0)
        if item.get("is_deleted"):
            recycle_bin_count += 1
        else:
            active_count += 1
            cat = item.get("category") or "Other Documents"
            category_counts[cat] = category_counts.get(cat, 0) + 1

    settings = get_user_retention_settings(g.supabase, g.user_id, config)

    return jsonify(
        {
            "documents": docs,
            "stats": {
                "total_documents": active_count,
                "recycle_bin_count": recycle_bin_count,
                "storage_used_bytes": storage_used_bytes,
                "storage_quota_bytes": int(
                    settings.get("storage_quota_bytes", config.default_storage_quota_bytes)
                ),
                "offline_quota_bytes": config.default_offline_quota_bytes,
                "category_counts": category_counts,
            },
        }
    )


@documents_bp.route("/sync-check", methods=["POST"])
@login_required
def sync_check():
    """Compare locally cached offline documents against cloud versions and SHA-256 hashes."""
    data = request.get_json(silent=True) or {}
    cached_items = data.get("cached") or []
    if not isinstance(cached_items, list):
        return jsonify({"error": "Invalid cached document list."}), 400

    res = (
        g.supabase.table("documents")
        .select("id, filename, file_size, mime_type, current_version, checksum_sha256, is_deleted, updated_at")
        .eq("user_id", g.user_id)
        .execute()
    )
    cloud_map = {row["id"]: row for row in (res.data or [])}

    up_to_date: list[str] = []
    updates_available: list[dict[str, Any]] = []
    deleted_in_cloud: list[str] = []

    for item in cached_items:
        doc_id = str(item.get("id") or "")
        if not doc_id:
            continue
        local_version = int(item.get("version") or 1)
        local_checksum = (item.get("checksum_sha256") or "").strip()

        cloud_doc = cloud_map.get(doc_id)
        if not cloud_doc or cloud_doc.get("is_deleted"):
            deleted_in_cloud.append(doc_id)
            continue

        cloud_version = int(cloud_doc.get("current_version") or 1)
        cloud_checksum = (cloud_doc.get("checksum_sha256") or "").strip()

        version_changed = cloud_version != local_version
        hash_changed = bool(local_checksum and cloud_checksum and local_checksum != cloud_checksum)

        if version_changed or hash_changed:
            updates_available.append(
                {
                    "id": doc_id,
                    "filename": cloud_doc.get("filename"),
                    "local_version": local_version,
                    "cloud_version": cloud_version,
                    "cloud_checksum": cloud_checksum,
                    "file_size": cloud_doc.get("file_size", 0),
                    "mime_type": cloud_doc.get("mime_type", "application/pdf"),
                    "updated_at": cloud_doc.get("updated_at"),
                }
            )
        else:
            up_to_date.append(doc_id)

    return jsonify(
        {
            "up_to_date": up_to_date,
            "updates_available": updates_available,
            "deleted_in_cloud": deleted_in_cloud,
        }
    )


@documents_bp.route("/upload", methods=["POST"])
@login_required
def upload_document():
    config = get_app_config()
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        return jsonify({"error": "Please select a document file to upload."}), 400

    original_filename = uploaded.filename.strip()
    file_bytes = uploaded.read()
    try:
        _ext, mime_type, _label = validate_uploaded_file(
            original_filename,
            file_bytes,
            max_size_bytes=config.max_upload_size_bytes,
        )
    except FileValidationError as exc:
        return jsonify({"error": str(exc)}), 400

    settings = get_user_retention_settings(g.supabase, g.user_id, config)
    quota = int(settings.get("storage_quota_bytes", config.default_storage_quota_bytes))
    used = _compute_storage_used(g.supabase, g.user_id)
    if used + len(file_bytes) > quota:
        return jsonify({"error": "Storage quota exceeded. Please delete unused files or empty Recycle Bin."}), 400

    doc_id = str(uuid.uuid4())
    version_number = 1
    auto_backup = bool(settings.get("auto_backup", True))

    try:
        primary_path, backup_path, checksum = upload_file_with_backup(
            client=g.supabase,
            config=config,
            user_id=g.user_id,
            doc_id=doc_id,
            version_number=version_number,
            original_filename=original_filename,
            file_bytes=file_bytes,
            mime_type=mime_type,
            auto_backup=auto_backup,
        )
    except BackupServiceError as exc:
        return jsonify({"error": str(exc)}), 500

    doc_payload = {
        "id": doc_id,
        "user_id": g.user_id,
        "filename": original_filename,
        "storage_path": primary_path,
        "file_size": len(file_bytes),
        "mime_type": mime_type,
        "checksum_sha256": checksum,
        "processing_status": "pending",
        "category": "Other Documents",
        "current_version": version_number,
        "is_deleted": False,
    }
    inserted = g.supabase.table("documents").insert(doc_payload).execute()
    created_doc = (inserted.data or [doc_payload])[0]

    record_document_version(
        client=g.supabase,
        document_id=doc_id,
        user_id=g.user_id,
        version_number=version_number,
        filename=original_filename,
        storage_path=primary_path,
        backup_storage_path=backup_path,
        file_size=len(file_bytes),
        checksum_sha256=checksum,
        change_note="Initial upload with cloud backup",
    )

    enqueue_document_processing(
        config=config,
        access_token=g.access_token,
        user_id=g.user_id,
        document_id=doc_id,
        version_number=version_number,
        filename=original_filename,
        pdf_bytes=file_bytes,
    )

    return jsonify({"message": "Document uploaded. Processing started.", "document": created_doc}), 201


@documents_bp.route("/<doc_id>", methods=["GET"])
@login_required
def get_document(doc_id: str):
    res = (
        g.supabase.table("documents")
        .select(_LIST_FIELDS + ", extracted_text, checksum_sha256, storage_path")
        .eq("id", doc_id)
        .eq("user_id", g.user_id)
        .limit(1)
        .execute()
    )
    if not res.data:
        return jsonify({"error": "Document not found."}), 404

    versions = (
        g.supabase.table("document_versions")
        .select("*")
        .eq("document_id", doc_id)
        .eq("user_id", g.user_id)
        .order("version_number", desc=True)
        .execute()
    ).data or []

    doc = res.data[0]
    doc["versions"] = versions
    return jsonify({"document": doc})


@documents_bp.route("/<doc_id>/status", methods=["GET"])
@login_required
def get_document_status(doc_id: str):
    res = (
        g.supabase.table("documents")
        .select(
            "id, processing_status, processing_error, ocr_required, "
            "category, ai_predicted_category, summary, page_count"
        )
        .eq("id", doc_id)
        .eq("user_id", g.user_id)
        .limit(1)
        .execute()
    )
    if not res.data:
        return jsonify({"error": "Document not found."}), 404
    return jsonify(res.data[0])


@documents_bp.route("/<doc_id>/file", methods=["GET"])
@login_required
def serve_document_file(doc_id: str):
    config = get_app_config()
    download = request.args.get("download", "0") == "1"

    res = (
        g.supabase.table("documents")
        .select("id, filename, storage_path, mime_type, checksum_sha256, current_version")
        .eq("id", doc_id)
        .eq("user_id", g.user_id)
        .limit(1)
        .execute()
    )
    if not res.data:
        return jsonify({"error": "Document not found."}), 404

    doc = res.data[0]
    try:
        file_bytes = g.supabase.storage.from_(config.supabase_storage_bucket).download(
            doc["storage_path"]
        )
    except Exception as exc:
        return jsonify({"error": f"Failed to retrieve file from cloud storage: {exc}"}), 500

    safe_name = sanitize_filename(doc["filename"])
    mime_type, _label = get_mime_and_label(doc["filename"], doc.get("mime_type"))
    response = send_file(
        BytesIO(file_bytes),
        mimetype=mime_type,
        as_attachment=download,
        download_name=safe_name,
    )
    response.headers["Cache-Control"] = "private, no-store, max-age=0"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if doc.get("checksum_sha256"):
        response.headers["X-Document-Checksum"] = str(doc["checksum_sha256"])
    if doc.get("current_version"):
        response.headers["X-Document-Version"] = str(doc["current_version"])
    return response


@documents_bp.route("/<doc_id>/category", methods=["PATCH"])
@login_required
def update_category(doc_id: str):
    data = request.get_json(silent=True) or {}
    new_category = (data.get("category") or "").strip()
    if new_category not in DOCUMENT_CATEGORIES:
        return jsonify({"error": "Invalid document category selected."}), 400

    res = (
        g.supabase.table("documents")
        .update({"category": new_category, "category_manually_edited": True})
        .eq("id", doc_id)
        .eq("user_id", g.user_id)
        .execute()
    )
    if not res.data:
        return jsonify({"error": "Document not found."}), 404
    return jsonify({"message": "Category updated.", "document": res.data[0]})


@documents_bp.route("/<doc_id>/offline-selection", methods=["PATCH"])
@login_required
def update_offline_selection(doc_id: str):
    """Persist cross-device offline document selection in Supabase PostgreSQL (RLS-isolated)."""
    data = request.get_json(silent=True) or {}
    if "selected" not in data or not isinstance(data["selected"], bool):
        return jsonify({"error": "Request body must include boolean 'selected'."}), 400

    selected = bool(data["selected"])
    try:
        res = (
            g.supabase.table("documents")
            .update({"is_offline_selected": selected})
            .eq("id", doc_id)
            .eq("user_id", g.user_id)
            .eq("is_deleted", False)
            .execute()
        )
    except Exception as exc:
        msg = str(exc)
        if "is_offline_selected" in msg or "42703" in msg:
            return (
                jsonify(
                    {
                        "error": (
                            "Database column 'is_offline_selected' is missing. Run "
                            "'ALTER TABLE public.documents ADD COLUMN IF NOT EXISTS "
                            "is_offline_selected boolean NOT NULL DEFAULT false;' "
                            "in your Supabase SQL Editor."
                        )
                    }
                ),
                503,
            )
        return jsonify({"error": f"Failed to sync offline selection: {msg}"}), 500

    if not res.data:
        return jsonify({"error": "Document not found or access denied."}), 404
    return jsonify(
        {
            "message": "Offline selection synced across your devices.",
            "document": res.data[0],
        }
    )


@documents_bp.route("/<doc_id>/reanalyze", methods=["POST"])
@login_required
def reanalyze_document(doc_id: str):
    config = get_app_config()
    res = (
        g.supabase.table("documents")
        .select("id, filename, storage_path, current_version, category_manually_edited")
        .eq("id", doc_id)
        .eq("user_id", g.user_id)
        .eq("is_deleted", False)
        .limit(1)
        .execute()
    )
    if not res.data:
        return jsonify({"error": "Document not found."}), 404

    doc = res.data[0]
    try:
        pdf_bytes = g.supabase.storage.from_(config.supabase_storage_bucket).download(
            doc["storage_path"]
        )
    except Exception as exc:
        return jsonify({"error": f"Failed to fetch PDF from storage: {exc}"}), 500

    g.supabase.table("documents").update(
        {"processing_status": "processing", "processing_error": None}
    ).eq("id", doc_id).eq("user_id", g.user_id).execute()

    enqueue_document_processing(
        config=config,
        access_token=g.access_token,
        user_id=g.user_id,
        document_id=doc_id,
        version_number=int(doc.get("current_version", 1)),
        filename=doc["filename"],
        pdf_bytes=pdf_bytes,
        preserve_manual_category=bool(doc.get("category_manually_edited", False)),
    )

    return jsonify({"message": "Document queued for AI re-analysis."})


@documents_bp.route("/<doc_id>/versions", methods=["GET"])
@login_required
def list_versions(doc_id: str):
    res = (
        g.supabase.table("document_versions")
        .select("*")
        .eq("document_id", doc_id)
        .eq("user_id", g.user_id)
        .order("version_number", desc=True)
        .execute()
    )
    return jsonify({"versions": res.data or []})


@documents_bp.route("/<doc_id>/versions", methods=["POST"])
@login_required
def upload_new_version(doc_id: str):
    config = get_app_config()
    doc_res = (
        g.supabase.table("documents")
        .select("*")
        .eq("id", doc_id)
        .eq("user_id", g.user_id)
        .eq("is_deleted", False)
        .limit(1)
        .execute()
    )
    if not doc_res.data:
        return jsonify({"error": "Document not found."}), 404
    existing_doc = doc_res.data[0]

    uploaded = request.files.get("file")
    change_note = (request.form.get("change_note") or "Uploaded updated version").strip()
    if not uploaded or not uploaded.filename:
        return jsonify({"error": "Please select a file for the new version."}), 400

    new_filename = uploaded.filename.strip()
    file_bytes = uploaded.read()
    try:
        _ext, mime_type, _label = validate_uploaded_file(
            new_filename,
            file_bytes,
            max_size_bytes=config.max_upload_size_bytes,
        )
    except FileValidationError as exc:
        return jsonify({"error": str(exc)}), 400

    new_version = int(existing_doc.get("current_version", 1)) + 1
    settings = get_user_retention_settings(g.supabase, g.user_id, config)

    try:
        primary_path, backup_path, checksum = upload_file_with_backup(
            client=g.supabase,
            config=config,
            user_id=g.user_id,
            doc_id=doc_id,
            version_number=new_version,
            original_filename=new_filename,
            file_bytes=file_bytes,
            mime_type=mime_type,
            auto_backup=bool(settings.get("auto_backup", True)),
        )
    except BackupServiceError as exc:
        return jsonify({"error": str(exc)}), 500

    updated = (
        g.supabase.table("documents")
        .update(
            {
                "filename": new_filename,
                "storage_path": primary_path,
                "file_size": len(file_bytes),
                "mime_type": mime_type,
                "checksum_sha256": checksum,
                "current_version": new_version,
                "processing_status": "pending",
                "processing_error": None,
            }
        )
        .eq("id", doc_id)
        .eq("user_id", g.user_id)
        .execute()
    )

    record_document_version(
        client=g.supabase,
        document_id=doc_id,
        user_id=g.user_id,
        version_number=new_version,
        filename=new_filename,
        storage_path=primary_path,
        backup_storage_path=backup_path,
        file_size=len(file_bytes),
        checksum_sha256=checksum,
        change_note=change_note,
    )

    enqueue_document_processing(
        config=config,
        access_token=g.access_token,
        user_id=g.user_id,
        document_id=doc_id,
        version_number=new_version,
        filename=new_filename,
        pdf_bytes=file_bytes,
        preserve_manual_category=bool(existing_doc.get("category_manually_edited", False)),
    )

    return jsonify(
        {
            "message": f"Uploaded version v{new_version} with cloud backup.",
            "document": (updated.data or [existing_doc])[0],
        }
    )


@documents_bp.route("/<doc_id>/versions/<int:version_number>/restore", methods=["POST"])
@login_required
def restore_version(doc_id: str, version_number: int):
    config = get_app_config()
    try:
        updated_doc, pdf_bytes = restore_document_version(
            client=g.supabase,
            config=config,
            user_id=g.user_id,
            doc_id=doc_id,
            version_number=version_number,
        )
    except BackupServiceError as exc:
        return jsonify({"error": str(exc)}), 400

    enqueue_document_processing(
        config=config,
        access_token=g.access_token,
        user_id=g.user_id,
        document_id=doc_id,
        version_number=int(updated_doc.get("current_version", 1)),
        filename=updated_doc["filename"],
        pdf_bytes=pdf_bytes,
        preserve_manual_category=bool(updated_doc.get("category_manually_edited", False)),
    )

    return jsonify(
        {
            "message": f"Version v{version_number} restored as v{updated_doc['current_version']}.",
            "document": updated_doc,
        }
    )


@documents_bp.route("/<doc_id>", methods=["DELETE"])
@login_required
def move_to_recycle_bin(doc_id: str):
    config = get_app_config()
    settings = get_user_retention_settings(g.supabase, g.user_id, config)
    retention_days = int(settings.get("retention_days", config.default_retention_days))

    try:
        deleted_doc = soft_delete_document(
            client=g.supabase,
            user_id=g.user_id,
            doc_id=doc_id,
            retention_days=retention_days,
        )
    except BackupServiceError as exc:
        return jsonify({"error": str(exc)}), 404

    return jsonify(
        {
            "message": f"Moved to Recycle Bin. Retained for {retention_days} days before purge.",
            "document": deleted_doc,
        }
    )


@documents_bp.route("/recycle-bin", methods=["GET"])
@login_required
def list_recycle_bin():
    res = (
        g.supabase.table("documents")
        .select(_LIST_FIELDS)
        .eq("user_id", g.user_id)
        .eq("is_deleted", True)
        .order("deleted_at", desc=True)
        .execute()
    )
    return jsonify({"documents": res.data or []})


@documents_bp.route("/<doc_id>/restore", methods=["POST"])
@login_required
def restore_from_recycle_bin(doc_id: str):
    try:
        restored = restore_deleted_document(g.supabase, g.user_id, doc_id)
    except BackupServiceError as exc:
        return jsonify({"error": str(exc)}), 404
    return jsonify({"message": "Document restored from Recycle Bin.", "document": restored})


@documents_bp.route("/<doc_id>/permanent", methods=["DELETE"])
@login_required
def delete_permanently(doc_id: str):
    config = get_app_config()
    try:
        permanently_delete_document(g.supabase, config, g.user_id, doc_id)
    except BackupServiceError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"message": "Document and all cloud backups permanently deleted."})


@documents_bp.route("/recycle-bin/purge-expired", methods=["POST"])
@login_required
def purge_expired():
    config = get_app_config()
    try:
        purged_count = purge_expired_documents(g.supabase, config, g.user_id)
    except BackupServiceError as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify(
        {
            "message": f"Retention policy enforced: {purged_count} expired document(s) permanently purged.",
            "purged_count": purged_count,
        }
    )
