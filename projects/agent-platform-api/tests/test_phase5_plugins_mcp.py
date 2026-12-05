import importlib.util
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import select

from app.database.models import AuditLog, SecretVaultEntry

MCP_SERVER_PATH = (
    Path(__file__).resolve().parents[3] / "projects" / "mcp-servers" / "app" / "server.py"
)


@pytest.mark.asyncio
async def test_plugin_marketplace_vault_encryption_and_mcp(
    client, test_session_factory, monkeypatch
) -> None:
    # 1. Marketplace lists auto-discovered Tier 1 plugins
    mkt = await client.get("/api/v1/plugins/marketplace")
    assert mkt.status_code == 200
    plugin_ids = {p["plugin_id"] for p in mkt.json()}
    assert "razorpay-payments" in plugin_ids
    assert "webhook-action" in plugin_ids

    # Register Tenant A and Tenant B
    reg_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Plugin Tenant A",
            "tenant_slug": "plugin-a",
            "full_name": "Owner A",
            "email": "a@plugina.com",
            "password": "Password123!",
        },
    )
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}
    tenant_a_id = UUID(reg_a.json()["tenant_id"])

    reg_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Plugin Tenant B",
            "tenant_slug": "plugin-b",
            "full_name": "Owner B",
            "email": "b@pluginb.com",
            "password": "Password123!",
        },
    )
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    # 2. Install razorpay-payments with secret credentials
    secret_val = "rzp_live_super_secret_987654"
    inst = await client.post(
        "/api/v1/plugins/razorpay-payments/install",
        headers=headers_a,
        json={"credentials": {"key_id": "rzp_test_123456", "key_secret": secret_val}},
    )
    assert inst.status_code == 201

    # Verify Vault stores encrypted blob (plaintext absent) and AuditLog redacts secrets
    async with test_session_factory() as session:
        v_row = (
            await session.execute(
                select(SecretVaultEntry).where(SecretVaultEntry.tenant_id == tenant_a_id)
            )
        ).scalar_one()
        assert secret_val not in v_row.encrypted_blob

        a_row = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant_a_id,
                    AuditLog.action == "plugin.installed",
                )
            )
        ).scalar_one()
        assert a_row.details_json["credentials"]["key_secret"] == "***REDACTED***"

    # 3. Execute installed plugin tool
    exe = await client.post(
        "/api/v1/plugins/razorpay-payments/execute",
        headers=headers_a,
        json={
            "tool_name": "create_payment_link",
            "arguments": {"amount_inr": 4500, "customer_name": "Rohan Kumar"},
        },
    )
    assert exe.status_code == 200
    assert exe.json()["result"]["status"] == "created"
    assert exe.json()["result"]["amount_inr"] == 4500.0

    # Cross-tenant negative test: Tenant B cannot execute Tenant A's plugin
    cross = await client.post(
        "/api/v1/plugins/razorpay-payments/execute",
        headers=headers_b,
        json={
            "tool_name": "create_payment_link",
            "arguments": {"amount_inr": 100, "customer_name": "Hacker"},
        },
    )
    assert cross.status_code == 404

    # 4. Official FastMCP server tool verification + MCP connection SSRF + call
    spec = importlib.util.spec_from_file_location("mcp_sample_server", MCP_SERVER_PATH)
    assert spec and spec.loader
    mcp_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mcp_mod)

    mcp_tools = await mcp_mod.mcp_server.list_tools()
    tool_names = {t.name for t in mcp_tools}
    assert "rag_search_knowledge_base" in tool_names
    assert "get_tenant_quota_status" in tool_names

    # SSRF block on MCP server URL
    ssrf_mcp = await client.post(
        "/api/v1/mcp/connections",
        headers=headers_a,
        json={"name": "Bad MCP", "server_url": "http://169.254.169.254/mcp"},
    )
    assert ssrf_mcp.status_code == 400

    # Register MCP connection and invoke tool via mocked HTTP MCP client bridge to FastMCP
    async def fake_call_mcp(server_url: str, *, tool_name: str, arguments: dict):
        import json

        res = await mcp_mod.mcp_server.call_tool(tool_name, arguments)
        if hasattr(res, "structured_content") and res.structured_content is not None:
            return {"is_error": False, "data": res.structured_content}
        if isinstance(res, tuple) and len(res) == 2:
            return {"is_error": False, "data": res[1]}
        content = getattr(res, "content", res)
        first_text = getattr(content[0], "text", str(content[0]))
        return {"is_error": False, "data": json.loads(first_text)}

    monkeypatch.setattr("app.plugins.router.call_mcp_tool_http", fake_call_mcp)

    conn_res = await client.post(
        "/api/v1/mcp/connections",
        headers=headers_a,
        json={
            "name": "School MCP",
            "server_url": "http://mcp-school.local.test/mcp",
            "allow_private_network": True,
            "discovered_tools": [
                {"name": t.name, "description": t.description or ""} for t in mcp_tools
            ],
        },
    )
    assert conn_res.status_code == 201
    conn_id = conn_res.json()["connection_id"]
    assert conn_res.json()["tools_discovered"] >= 6

    from tenant_scope import set_mcp_session_factory  # type: ignore[import-not-found]

    set_mcp_session_factory(test_session_factory)
    try:
        call_res = await client.post(
            f"/api/v1/mcp/connections/{conn_id}/call",
            headers=headers_a,
            json={"tool_name": "get_tenant_quota_status", "arguments": {"tenant_id": str(tenant_a_id)}},
        )
        assert call_res.status_code == 200
        assert call_res.json()["data"]["tenant_slug"] == "plugin-a"
    finally:
        set_mcp_session_factory(None)
