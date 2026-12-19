"""Cloud backup, version tracking, soft-delete Recycle Bin, and retention recovery service."""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from supabase import Client

from app.config import ALLOWED_EXTENSIONS, AppConfig
from app.services.pdf_processor import compute_sha256


class BackupServiceError(Exception):
    """Raised when storage backup, version restore, or recovery fails."""


def sanitize_filename(filename: str) -> str:
    """Keep a readable, safe filename preserving allowed extensions without path traversal."""
    base = (filename or "document.pdf").replace("\\", "/").split("/")[-1].strip()
    stem, ext = os.path.splitext(base)
    ext_lower = ext.lower()
    if ext_lower not in ALLOWED_EXTENSIONS:
        kept_ext = ".pdf"
        stem = base
    else:
        kept_ext = ext
    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")
    if not clean_stem:
        clean_stem = "document"
    max_stem_len = 150 - len(kept_ext)
    return f"{clean_stem[:max_stem_len]}{kept_ext}"


def get_user_retention_settings(client: Client, user_id: str, config: AppConfig) -> dict[str, Any]:
    """Fetch or initialize user_settings row for retention policy and auto-backup."""
    res = client.table("user_settings").select("*").eq("user_id", user_id).limit(1).execute()
    if res.data:
        return res.data[0]

    defaults = {
        "user_id": user_id,
        "full_name": "",
        "retention_days": config.default_retention_days,
        "auto_backup": True,
        "storage_quota_bytes": config.default_storage_quota_bytes,
    }
    inserted = client.table("user_settings").insert(defaults).execute()
    return (inserted.data or [defaults])[0]


def upload_file_with_backup(
    client: Client,
    config: AppConfig,
    user_id: str,
    doc_id: str,
    version_number: int,
    original_filename: str,
    file_bytes: bytes,
    mime_type: str = "application/pdf",
    auto_backup: bool = True,
) -> tuple[str, str, str]:
    """Upload primary document and a dedicated backup copy to Supabase private Storage."""
    safe_name = sanitize_filename(original_filename)
    primary_path = f"{user_id}/{doc_id}/v{version_number}/{safe_name}"
    backup_path = f"{user_id}/backups/{doc_id}/v{version_number}/{safe_name}"
    checksum = compute_sha256(file_bytes)

    bucket = client.storage.from_(config.supabase_storage_bucket)
    file_opts = {"content-type": mime_type or "application/octet-stream", "upsert": "true"}

    try:
        bucket.upload(path=primary_path, file=file_bytes, file_options=file_opts)
        if auto_backup:
            bucket.upload(path=backup_path, file=file_bytes, file_options=file_opts)
        else:
            backup_path = primary_path
    except Exception as exc:
        raise BackupServiceError(f"Cloud storage upload failed: {exc}") from exc

    return primary_path, backup_path, checksum


def upload_pdf_with_backup(
    client: Client,
    config: AppConfig,
    user_id: str,
    doc_id: str,
    version_number: int,
    original_filename: str,
    pdf_bytes: bytes,
    auto_backup: bool = True,
) -> tuple[str, str, str]:
    """Backwards-compatible wrapper for PDF uploads."""
    return upload_file_with_backup(
        client=client,
        config=config,
        user_id=user_id,
        doc_id=doc_id,
        version_number=version_number,
        original_filename=original_filename,
        file_bytes=pdf_bytes,
        mime_type="application/pdf",
        auto_backup=auto_backup,
    )


def record_document_version(
    client: Client,
    document_id: str,
    user_id: str,
    version_number: int,
    filename: str,
    storage_path: str,
    backup_storage_path: str,
    file_size: int,
    checksum_sha256: str,
    category: str | None = None,
    summary: str | None = None,
    change_note: str = "Initial upload",
) -> dict[str, Any]:
    """Insert an immutable version & backup record in document_versions."""
    payload = {
        "document_id": document_id,
        "user_id": user_id,
        "version_number": version_number,
        "filename": filename,
        "storage_path": storage_path,
        "backup_storage_path": backup_storage_path,
        "file_size": file_size,
        "checksum_sha256": checksum_sha256,
        "category": category,
        "summary": summary,
        "change_note": change_note,
    }
    res = client.table("document_versions").insert(payload).execute()
    return (res.data or [payload])[0]


def soft_delete_document(
    client: Client,
    user_id: str,
    doc_id: str,
    retention_days: int,
) -> dict[str, Any]:
    """Move a document to the Recycle Bin with an explicit retention expiry timestamp."""
    now = datetime.now(timezone.utc)
    purge_after = now + timedelta(days=retention_days)
    res = (
        client.table("documents")
        .update(
            {
                "is_deleted": True,
                "deleted_at": now.isoformat(),
                "purge_after": purge_after.isoformat(),
            }
        )
        .eq("id", doc_id)
        .eq("user_id", user_id)
        .execute()
    )
    if not res.data:
        raise BackupServiceError("Document not found or access denied.")
    return res.data[0]


def restore_deleted_document(client: Client, user_id: str, doc_id: str) -> dict[str, Any]:
    """Recover a document from the Recycle Bin back to active My Documents."""
    res = (
        client.table("documents")
        .update(
            {
                "is_deleted": False,
                "deleted_at": None,
                "purge_after": None,
            }
        )
        .eq("id", doc_id)
        .eq("user_id", user_id)
        .eq("is_deleted", True)
        .execute()
    )
    if not res.data:
        raise BackupServiceError("Deleted document not found in Recycle Bin.")
    return res.data[0]


def restore_document_version(
    client: Client,
    config: AppConfig,
    user_id: str,
    doc_id: str,
    version_number: int,
) -> tuple[dict[str, Any], bytes]:
    """Restore an older version from its cloud backup into a new active version."""
    doc_res = (
        client.table("documents")
        .select("*")
        .eq("id", doc_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if not doc_res.data:
        raise BackupServiceError("Document not found.")
    doc = doc_res.data[0]

    ver_res = (
        client.table("document_versions")
        .select("*")
        .eq("document_id", doc_id)
        .eq("user_id", user_id)
        .eq("version_number", version_number)
        .limit(1)
        .execute()
    )
    if not ver_res.data:
        raise BackupServiceError(f"Version v{version_number} not found for this document.")
    target_ver = ver_res.data[0]

    bucket = client.storage.from_(config.supabase_storage_bucket)
    pdf_bytes: bytes | None = None
    for candidate_path in (target_ver["backup_storage_path"], target_ver["storage_path"]):
        try:
            pdf_bytes = bucket.download(candidate_path)
            if pdf_bytes:
                break
        except Exception:
            continue

    if not pdf_bytes:
        raise BackupServiceError("Could not download backup copy from cloud storage.")

    actual_checksum = compute_sha256(pdf_bytes)
    expected_checksum = target_ver.get("checksum_sha256")
    if expected_checksum and actual_checksum != expected_checksum:
        raise BackupServiceError("Backup integrity verification failed (SHA-256 checksum mismatch).")

    new_version = int(doc.get("current_version", 1)) + 1
    settings = get_user_retention_settings(client, user_id, config)
    primary_path, backup_path, checksum = upload_pdf_with_backup(
        client=client,
        config=config,
        user_id=user_id,
        doc_id=doc_id,
        version_number=new_version,
        original_filename=target_ver["filename"],
        pdf_bytes=pdf_bytes,
        auto_backup=bool(settings.get("auto_backup", True)),
    )

    updated = (
        client.table("documents")
        .update(
            {
                "filename": target_ver["filename"],
                "storage_path": primary_path,
                "file_size": len(pdf_bytes),
                "checksum_sha256": checksum,
                "current_version": new_version,
                "is_deleted": False,
                "deleted_at": None,
                "purge_after": None,
                "processing_status": "processing",
                "processing_error": None,
            }
        )
        .eq("id", doc_id)
        .eq("user_id", user_id)
        .execute()
    )

    record_document_version(
        client=client,
        document_id=doc_id,
        user_id=user_id,
        version_number=new_version,
        filename=target_ver["filename"],
        storage_path=primary_path,
        backup_storage_path=backup_path,
        file_size=len(pdf_bytes),
        checksum_sha256=checksum,
        category=target_ver.get("category"),
        summary=target_ver.get("summary"),
        change_note=f"Restored from version v{version_number}",
    )

    return (updated.data or [doc])[0], pdf_bytes


def permanently_delete_document(
    client: Client,
    config: AppConfig,
    user_id: str,
    doc_id: str,
) -> None:
    """Permanently remove document metadata, versions, chunks, and all storage objects."""
    doc_res = (
        client.table("documents")
        .select("id, storage_path")
        .eq("id", doc_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if not doc_res.data:
        raise BackupServiceError("Document not found.")

    vers_res = (
        client.table("document_versions")
        .select("storage_path, backup_storage_path")
        .eq("document_id", doc_id)
        .eq("user_id", user_id)
        .execute()
    )

    paths: set[str] = set()
    if doc_res.data[0].get("storage_path"):
        paths.add(doc_res.data[0]["storage_path"])
    for ver in vers_res.data or []:
        if ver.get("storage_path"):
            paths.add(ver["storage_path"])
        if ver.get("backup_storage_path"):
            paths.add(ver["backup_storage_path"])

    if paths:
        try:
            client.storage.from_(config.supabase_storage_bucket).remove(list(paths))
        except Exception as exc:
            raise BackupServiceError(f"Failed to delete cloud storage files: {exc}") from exc

    client.table("documents").delete().eq("id", doc_id).eq("user_id", user_id).execute()


def purge_expired_documents(client: Client, config: AppConfig, user_id: str) -> int:
    """Enforce retention policy by permanently deleting expired Recycle Bin items."""
    now_iso = datetime.now(timezone.utc).isoformat()
    expired_res = (
        client.table("documents")
        .select("id")
        .eq("user_id", user_id)
        .eq("is_deleted", True)
        .lte("purge_after", now_iso)
        .execute()
    )
    purged = 0
    for row in expired_res.data or []:
        permanently_delete_document(client, config, user_id, row["id"])
        purged += 1
    return purged
