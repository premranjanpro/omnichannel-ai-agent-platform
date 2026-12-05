"""Phase 57 verification tests for P0/P1 production hardening fixes."""

import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.config import Settings, validate_production_settings
from app.core.correlation import log_structured_error
from app.core.vault import encrypt_secret_dict, reencrypt_secret_dict
from app.mcp.client import validate_stdio_command
from app.tools.ssrf import SSRFBlockedError, resolve_and_pin_url


def test_production_config_rejects_empty_database_url() -> None:
    s = Settings(
        app_env="production",
        dev_otp_bypass=False,
        jwt_secret_key="a" * 32,
        encryption_key="b" * 32,
        superadmin_password="StrongProdPassword!2026",
        database_url="",
    )
    with pytest.raises(RuntimeError, match="database_url"):
        validate_production_settings(s)


def test_key_versioning_and_rotation_reencrypts_previous_key() -> None:
    old_settings = Settings(
        encryption_key="old-key-32-chars-minimum-secret-1",
        encryption_key_version="v1",
        previous_encryption_key="",
    )
    with patch("app.core.vault.get_settings", return_value=old_settings):
        v1_blob = encrypt_secret_dict({"api_key": "sk-secret-123"})
    assert v1_blob.startswith("v1:")

    new_settings = Settings(
        encryption_key="new-key-32-chars-minimum-secret-2",
        encryption_key_version="v2",
        previous_encryption_key="old-key-32-chars-minimum-secret-1",
    )
    with patch("app.core.vault.get_settings", return_value=new_settings):
        rotated, changed = reencrypt_secret_dict(v1_blob)
    assert changed is True
    assert rotated.startswith("v2:")


def test_log_structured_error_redacts_secrets() -> None:
    out = log_structured_error(
        "test_comp",
        "Failed with token=sk-secret1234567890",
        api_key="my-secret-api-key",
    )
    assert "sk-secret1234567890" not in str(out["error"])
    assert out["api_key"] == "***REDACTED***"


def test_ssrf_resolve_and_pin_url() -> None:
    with pytest.raises(SSRFBlockedError):
        resolve_and_pin_url("http://127.0.0.1:8000/admin")
    with pytest.raises(SSRFBlockedError):
        resolve_and_pin_url("http://169.254.169.254/latest/meta-data")


def test_stdio_production_requires_pinned_approved_package() -> None:
    prod_settings = Settings(app_env="production", mcp_stdio_require_pinned=True)
    with patch("app.core.config.get_settings", return_value=prod_settings):
        with pytest.raises(ValueError, match="pinned"):
            validate_stdio_command("npx some-random-pkg")
        with pytest.raises(ValueError, match="APPROVED_STDIO_PACKAGES"):
            validate_stdio_command("npx evil-pkg@1.0.0")
        cmd, args = validate_stdio_command("npx @modelcontextprotocol/server-github@0.6.2")
        assert cmd == "npx"
        assert "@modelcontextprotocol/server-github@0.6.2" in args


def test_migration_0024_covers_remaining_tenant_tables() -> None:
    mig_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0024_rls_complete_and_auth_hardening.py"
    )
    spec = importlib.util.spec_from_file_location("mig0024", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for tbl in ("channel_outbox", "tool_idempotency_records", "wallet_accounts", "tenant_roles"):
        assert tbl in mod.REMAINING_TENANT_TABLES
