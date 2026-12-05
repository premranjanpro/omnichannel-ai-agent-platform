import importlib.util
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.redaction import REDACTED_MASK, redact_summary, redact_value
from app.database.models import ApiConnection, ApiTool, Base, Tenant, ToolExecution
from app.mcp.client import validate_stdio_command
from app.tools.executor import execute_api_tool
from app.tools.openapi_importer import parse_openapi_bundle
from app.tools.policy import requires_tool_confirmation


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


def test_p0_1_strict_default_deny_rls_policy_sql():
    mig_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0022_strict_postgres_rls.py"
    )
    spec = importlib.util.spec_from_file_location("strict_rls", mig_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)

    sql = mod.build_strict_rls_sql("api_tools")
    assert "IS NULL OR" not in sql
    assert "NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL" in sql
    assert "WITH CHECK" in sql
    assert "tool_executions" in mod.ALL_TENANT_SCOPED_TABLES
    assert "mcp_connections" in mod.ALL_TENANT_SCOPED_TABLES
    assert "agent_execution_runs" in mod.ALL_TENANT_SCOPED_TABLES


@pytest.mark.asyncio
async def test_p0_2_mcp_stdio_blocked_for_tenants_and_command_allowlist(client):
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Sec Tenant",
            "tenant_slug": "sec-tenant-43",
            "full_name": "Owner",
            "email": "owner@sectenant43.com",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Tenant attempting stdio RCE must be rejected with 403
    rce_res = await client.post(
        "/api/v1/mcp/servers",
        headers=headers,
        json={
            "name": "Evil STDIO",
            "transport_type": "stdio",
            "server_url": "bash -c 'cat /etc/passwd'",
        },
    )
    assert rce_res.status_code == 403

    # Direct STDIO validator blocks shells & metacharacters
    with pytest.raises(ValueError):
        validate_stdio_command("bash -c id")
    with pytest.raises(ValueError):
        validate_stdio_command("npx @modelcontextprotocol/server-memory; rm -rf /")
    cmd, args = validate_stdio_command("npx -y @modelcontextprotocol/server-memory")
    assert cmd == "npx"
    assert args == ["-y", "@modelcontextprotocol/server-memory"]


@pytest.mark.asyncio
async def test_p0_3_authoritative_write_confirmation_policy(db_session: AsyncSession):
    # Imported POST defaults to requires_confirmation=True
    bundle = parse_openapi_bundle(
        {
            "openapi": "3.0.0",
            "info": {"title": "Test", "version": "1.0.0"},
            "paths": {
                "/bookings": {
                    "post": {
                        "operationId": "createBooking",
                        "summary": "Create booking",
                    }
                }
            },
        }
    )
    assert bundle.tools[0].risk_level == "write_confirm"
    assert bundle.tools[0].requires_confirmation is True

    tenant = Tenant(name="Pol Co", slug="pol-co-43")
    db_session.add(tenant)
    await db_session.flush()
    conn = ApiConnection(
        tenant_id=tenant.id,
        name="Pol API",
        base_url="https://api.example.com",
        allow_private_network=True,
    )
    db_session.add(conn)
    await db_session.flush()

    tool = ApiTool(
        tenant_id=tenant.id,
        connection_id=conn.id,
        name="create_booking",
        description="Create booking",
        http_method="POST",
        path="/bookings",
        parameters_schema={"type": "object", "properties": {"id": {"type": "string"}}},
        risk_level="write_confirm",
        requires_confirmation=False,  # even if DB column was false, risk_level=write_confirm enforces confirmation!
        status="approved",
    )
    db_session.add(tool)
    await db_session.commit()

    assert requires_tool_confirmation(tool) is True

    # Unconfirmed call is blocked by executor
    blocked = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=tool,
        connection=conn,
        arguments={"id": "123"},
    )
    assert blocked.status == "confirmation_required"

    # Admin explicitly exempts safe write tool (risk_level="write", requires_confirmation=False)
    tool.risk_level = "write"
    tool.requires_confirmation = False
    assert requires_tool_confirmation(tool) is False


@pytest.mark.asyncio
async def test_p0_4_recursive_redaction_in_tool_execution_logs(db_session: AsyncSession):
    nested = {
        "customer": "Ravi",
        "auth": {"access_token": "eyJhbGciOiJIUzI1NiJ9.abcdefghij.1234567890", "otp": "482910"},
        "payments": [{"cvv": "999", "note": "Bearer super_secret_token_value"}],
    }
    redacted = redact_value(nested)
    assert redacted["customer"] == "Ravi"
    assert redacted["auth"]["access_token"] == REDACTED_MASK
    assert redacted["auth"]["otp"] == REDACTED_MASK
    assert redacted["payments"][0]["cvv"] == REDACTED_MASK
    assert REDACTED_MASK in redacted["payments"][0]["note"]
    assert "super_secret_token_value" not in redact_summary(nested)

    tenant = Tenant(name="Redact Co", slug="redact-co-43")
    db_session.add(tenant)
    await db_session.flush()
    conn = ApiConnection(
        tenant_id=tenant.id,
        name="Redact API",
        base_url="https://api.example.com",
        allow_private_network=True,
    )
    db_session.add(conn)
    await db_session.flush()
    tool = ApiTool(
        tenant_id=tenant.id,
        connection_id=conn.id,
        name="verify_user",
        description="Verify user",
        http_method="POST",
        path="/verify",
        parameters_schema={"type": "object", "properties": {"phone": {"type": "string"}, "otp": {"type": "string"}}},
        risk_level="write",
        requires_confirmation=False,
        status="approved",
    )
    db_session.add(tool)
    await db_session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok", "session_token": "sk-live-secret-1234567890"})

    res = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=tool,
        connection=conn,
        arguments={"phone": "9999999999", "otp": "123456"},
        transport=httpx.MockTransport(handler),
    )
    assert res.status == "success"

    log = (
        await db_session.execute(select(ToolExecution).where(ToolExecution.tenant_id == tenant.id))
    ).scalar_one()
    assert log.arguments_json["otp"] == REDACTED_MASK
    assert log.arguments_json["phone"] == "9999999999"
    assert "sk-live-secret-1234567890" not in log.response_summary
    assert REDACTED_MASK in log.response_summary
