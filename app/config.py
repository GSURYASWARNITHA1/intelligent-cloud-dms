"""Application configuration and constants."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = PROJECT_ROOT / ".env"

load_dotenv(dotenv_path=ENV_FILE, override=True)

DOCUMENT_CATEGORIES: list[str] = [
    "Educational Certificates",
    "Resumes",
    "Invoices",
    "Bank Statements",
    "Government Documents",
    "Research Papers",
    "Other Documents",
]

SUPPORTED_FILE_FORMATS: dict[str, tuple[str, str]] = {
    ".pdf": ("application/pdf", "PDF Document"),
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "Word Document",
    ),
    ".xlsx": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "Excel Spreadsheet",
    ),
    ".xls": ("application/vnd.ms-excel", "Excel Spreadsheet"),
    ".pptx": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "PowerPoint Presentation",
    ),
    ".jpg": ("image/jpeg", "JPEG Image"),
    ".jpeg": ("image/jpeg", "JPEG Image"),
    ".png": ("image/png", "PNG Image"),
    ".txt": ("text/plain", "Text Document"),
}

ALLOWED_EXTENSIONS: tuple[str, ...] = tuple(SUPPORTED_FILE_FORMATS.keys())


def _clean_env(name: str, default: str = "") -> str:
    value = os.getenv(name, default).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        value = value[1:-1].strip()
    return value


def _first_env(*names: str, default: str = "") -> str:
    for name in names:
        val = _clean_env(name)
        if val:
            return val
    return default


def _clean_supabase_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    for suffix in ("/rest/v1", "/auth/v1", "/storage/v1"):
        if url.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
    return url


@dataclass(frozen=True)
class AppConfig:
    """Strongly typed configuration loaded from environment variables."""

    flask_secret_key: str
    flask_env: str
    port: int
    supabase_url: str
    supabase_anon_key: str
    supabase_service_role_key: str
    supabase_storage_bucket: str
    gemini_api_key: str
    gemini_model: str
    gemini_embedding_model: str
    gemini_embedding_dim: int
    max_upload_size_bytes: int
    default_retention_days: int
    default_storage_quota_bytes: int
    default_offline_quota_bytes: int = 500 * 1024 * 1024

    @property
    def supabase_configured(self) -> bool:
        url_ok = bool(
            self.supabase_url
            and self.supabase_url.startswith(("https://", "http://"))
            and "your-project-ref" not in self.supabase_url
        )
        key_ok = bool(
            self.supabase_anon_key
            and not self.supabase_anon_key.startswith("your-supabase")
        )
        return url_ok and key_ok

    @property
    def gemini_configured(self) -> bool:
        return bool(
            self.gemini_api_key
            and not self.gemini_api_key.startswith("your-google-gemini")
        )


def load_config() -> AppConfig:
    """Load configuration from the project-root .env and environment variables."""
    if ENV_FILE.is_file():
        load_dotenv(dotenv_path=ENV_FILE, override=True)

    max_mb = int(_clean_env("MAX_UPLOAD_SIZE_MB", "25") or "25")
    quota_mb = int(_clean_env("DEFAULT_STORAGE_QUOTA_MB", "500") or "500")
    offline_quota_mb = int(_clean_env("DEFAULT_OFFLINE_QUOTA_MB", "500") or "500")
    retention_days = int(_clean_env("DEFAULT_RETENTION_DAYS", "30") or "30")
    embedding_dim = int(_clean_env("GEMINI_EMBEDDING_DIM", "768") or "768")

    return AppConfig(
        flask_secret_key=_clean_env("FLASK_SECRET_KEY", "dev-only-change-in-production-secret-key"),
        flask_env=_clean_env("FLASK_ENV", "development"),
        port=int(_clean_env("PORT", "5000") or "5000"),
        supabase_url=_clean_supabase_url(_clean_env("SUPABASE_URL")),
        supabase_anon_key=_first_env(
            "SUPABASE_ANON_KEY",
            "SUPABASE_PUBLISHABLE_KEY",
            "SUPABASE_KEY",
        ),
        supabase_service_role_key=_first_env(
            "SUPABASE_SERVICE_ROLE_KEY",
            "SUPABASE_SECRET_KEY",
        ),
        supabase_storage_bucket=_clean_env("SUPABASE_STORAGE_BUCKET", "documents") or "documents",
        gemini_api_key=_clean_env("GEMINI_API_KEY"),
        gemini_model=_clean_env("GEMINI_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash",
        gemini_embedding_model=_clean_env("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001") or "gemini-embedding-001",
        gemini_embedding_dim=embedding_dim,
        max_upload_size_bytes=max_mb * 1024 * 1024,
        default_retention_days=max(1, min(365, retention_days)),
        default_storage_quota_bytes=quota_mb * 1024 * 1024,
        default_offline_quota_bytes=max(10, offline_quota_mb) * 1024 * 1024,
    )
