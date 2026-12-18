"""Supabase client factory helpers enforcing user JWT Row Level Security."""

from __future__ import annotations

from supabase import Client, create_client
from supabase.client import ClientOptions

from app.config import AppConfig


class SupabaseConfigError(Exception):
    """Raised when Supabase URL or keys are missing or invalid."""


def _ensure_configured(config: AppConfig) -> None:
    if not config.supabase_configured:
        raise SupabaseConfigError(
            "Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY "
            "(or SUPABASE_PUBLISHABLE_KEY) in your .env file."
        )


def get_anon_client(config: AppConfig) -> Client:
    """Create a Supabase client using the public anon key (for auth sign-in/sign-up)."""
    _ensure_configured(config)
    return create_client(config.supabase_url, config.supabase_anon_key)


def get_user_client(config: AppConfig, access_token: str) -> Client:
    """Create a user-scoped Supabase client so RLS policies apply on DB and Storage."""
    _ensure_configured(config)
    if not access_token:
        raise SupabaseConfigError("Missing user access token for authenticated Supabase request.")

    options = ClientOptions(
        headers={"Authorization": f"Bearer {access_token}"},
        auto_refresh_token=False,
        persist_session=False,
    )
    client = create_client(config.supabase_url, config.supabase_anon_key, options=options)
    client.postgrest.auth(access_token)
    return client


def get_admin_client(config: AppConfig) -> Client:
    """Create a server-side service-role client (strictly backend-only, never exposed)."""
    _ensure_configured(config)
    if not config.supabase_service_role_key or "your-supabase" in config.supabase_service_role_key:
        raise SupabaseConfigError("SUPABASE_SERVICE_ROLE_KEY is not configured.")
    return create_client(config.supabase_url, config.supabase_service_role_key)
