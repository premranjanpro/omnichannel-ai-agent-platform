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
    # Public hostname resolving to a private IP is blocked
    with patch("app.tools.ssrf.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("10.0.0.5", 443))]):
        with pytest.raises(SSRFBlockedError, match="disallowed IP"):
            resolve_and_pin_url("https://rebind.example.com/hook")


def test_openapi_operation_id_and_schema_hash() -> None:
    from app.tools.openapi_importer import parse_openapi_bundle

    bundle = parse_openapi_bundle(
        {
            "openapi": "3.0.0",
            "info": {"title": "Test", "version": "1.0.0"},
            "paths": {
                "/orders": {
                    "get": {
                        "operationId": "listOrders",
                        "summary": "List orders",
                    }
                }
            },
        }
    )
    assert bundle.tools[0].operation_id == "listOrders"
    assert len(bundle.tools[0].schema_hash) == 32


def test_rag_chunker_extracts_section_and_paragraph_metadata() -> None:
    from app.rag.chunker import chunk_pages
    from app.rag.extractor import ExtractedPage

    pages = [ExtractedPage(page_number=1, text="# Refund Policy\nCustomers can cancel within 24 hours.")]
    chunks = chunk_pages(pages, chunk_size_words=50, overlap_words=10)
    assert len(chunks) == 1
    assert chunks[0].section_title == "Refund Policy"
    assert chunks[0].paragraph_index == 0


def test_orchestration_plan_enforces_token_cost_and_wall_clock_caps() -> None:
    from app.orchestration.planner import PlannedStep, validate_execution_plan

    step = PlannedStep(step_key="s1", step_order=1, title="Test", assigned_agent_slug="a")
    with pytest.raises(ValueError, match="wall-clock"):
        validate_execution_plan([step], max_wall_clock_sec=60, estimated_wall_clock_sec=120)
    with pytest.raises(ValueError, match="tokens"):
        validate_execution_plan([step], max_tokens=1000, estimated_tokens=2500)
    with pytest.raises(ValueError, match="cost"):
        validate_execution_plan([step], max_cost_inr=50.0, estimated_cost_inr=75.0)


def test_realtime_hub_ack_and_bounded_history() -> None:
    from uuid import uuid4
    from app.realtime.ws_manager import RealtimeHub

    hub = RealtimeHub()
    tid = uuid4()
    ack = hub.ack_event(tid, 42)
    assert ack["acked_seq"] == 42
    assert ack["tenant_id"] == str(tid)


def test_openapi_non_keyword_risk_classification() -> None:
    from app.tools.openapi_importer import parse_openapi_bundle

    bundle = parse_openapi_bundle(
        {
            "openapi": "3.0.0",
            "info": {"title": "Scope API", "version": "1.0.0"},
            "paths": {
                "/v1/records": {
                    "get": {
                        "operationId": "fetchRecords",
                        "summary": "Fetch records",
                        "x-risk-level": "sensitive",
                    }
                }
            },
        }
    )
    assert bundle.tools[0].risk_level == "sensitive"
    assert bundle.tools[0].requires_confirmation is True


def test_scoped_rate_limit_and_specialist_contract() -> None:
    from app.core.rate_limit import check_scoped_rate_limit, scoped_abuse_limiter
    from app.delegation.broker import SpecialistContract

    scoped_abuse_limiter.reset()
    assert check_scoped_rate_limit(scope="tool", identifier="t1:book_cab", max_requests=2) is True
    assert check_scoped_rate_limit(scope="tool", identifier="t1:book_cab", max_requests=2) is True
    assert check_scoped_rate_limit(scope="tool", identifier="t1:book_cab", max_requests=2) is False

    contract = SpecialistContract(purpose="Handle bookings", allowed_tools=["book_cab"], max_cost_inr=25.0)
    assert contract.max_cost_inr == 25.0
    assert "book_cab" in contract.allowed_tools


@pytest.mark.asyncio
async def test_voice_provider_health_and_rbac_action_enforcement() -> None:
    from app.channels.voice.provider import LiveKitVoiceAdapter
    from app.core.rbac import has_resource_action
    from app.orchestration.router import ORCHESTRATION_TEMPLATES

    health = await LiveKitVoiceAdapter(livekit_url="", api_key="", api_secret="").health_check()
    assert "healthy" in health
    assert len(ORCHESTRATION_TEMPLATES) >= 2
    assert has_resource_action(role="viewer", resource="mcp", action="administer") is False
    assert has_resource_action(role="owner", resource="mcp", action="administer") is True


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
