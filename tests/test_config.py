"""Tests for project-root .env loading and Supabase key aliases."""

from __future__ import annotations

from app import config as cfg_module


def _clear_supabase_env(monkeypatch):
    for name in (
        "SUPABASE_URL",
        "SUPABASE_ANON_KEY",
        "SUPABASE_PUBLISHABLE_KEY",
        "SUPABASE_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_SECRET_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_accepts_supabase_publishable_and_secret_key_aliases(monkeypatch):
    _clear_supabase_env(monkeypatch)
    monkeypatch.setattr(cfg_module, "ENV_FILE", cfg_module.PROJECT_ROOT / ".nonexistent_env_for_test")
    monkeypatch.setenv("SUPABASE_URL", '"https://demo-proj.supabase.co"')
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_example_token")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_example_token")

    loaded = cfg_module.load_config()
    assert loaded.supabase_url == "https://demo-proj.supabase.co"
    assert loaded.supabase_anon_key == "sb_publishable_example_token"
    assert loaded.supabase_service_role_key == "sb_secret_example_token"
    assert loaded.supabase_configured is True


def test_rejects_template_placeholder_values(monkeypatch):
    _clear_supabase_env(monkeypatch)
    monkeypatch.setattr(cfg_module, "ENV_FILE", cfg_module.PROJECT_ROOT / ".nonexistent_env_for_test")
    monkeypatch.setenv("SUPABASE_URL", "https://your-project-ref.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "your-supabase-publishable-or-anon-key")

    loaded = cfg_module.load_config()
    assert loaded.supabase_configured is False


def test_strips_rest_v1_suffix_from_supabase_url(monkeypatch):
    _clear_supabase_env(monkeypatch)
    monkeypatch.setattr(cfg_module, "ENV_FILE", cfg_module.PROJECT_ROOT / ".nonexistent_env_for_test")
    monkeypatch.setenv("SUPABASE_URL", "https://demo-proj.supabase.co/rest/v1/")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "sb_publishable_example_token")

    loaded = cfg_module.load_config()
    assert loaded.supabase_url == "https://demo-proj.supabase.co"
    assert loaded.supabase_configured is True


def test_loads_env_file_from_project_root_regardless_of_cwd(tmp_path, monkeypatch):
    _clear_supabase_env(monkeypatch)
    fake_env = tmp_path / ".env"
    fake_env.write_text(
        "SUPABASE_URL=https://root-test.supabase.co\n"
        "SUPABASE_PUBLISHABLE_KEY=sb_publishable_from_file\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(cfg_module, "ENV_FILE", fake_env)

    # Change CWD elsewhere to verify ENV_FILE absolute path loading works
    other_dir = tmp_path / "subdir"
    other_dir.mkdir()
    monkeypatch.chdir(other_dir)

    loaded = cfg_module.load_config()
    assert loaded.supabase_url == "https://root-test.supabase.co"
    assert loaded.supabase_anon_key == "sb_publishable_from_file"
    assert loaded.supabase_configured is True
