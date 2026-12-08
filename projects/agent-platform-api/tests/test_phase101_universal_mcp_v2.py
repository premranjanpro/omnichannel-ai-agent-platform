"""Phase 101 (Master Plan Phase 5): Universal Self-Describing MCP Server v2 & Per-Tenant Bearer TenantApiKey Auth."""

import json
import uuid

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_phase5_universal_mcp_v2_resources_tools_and_scope_enforcement(
    client: AsyncClient,
) -> None:
    suffix = uuid.uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"McpBrain {suffix}",
            "tenant_slug": f"mcpbrain-{suffix}",
            "full_name": "MCP Owner",
            "email": f"mcp-{suffix}@example.com",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Seed catalog & rules so business://brain has real data
    seed = await client.post("/api/v1/commerce/catalog/seed-starter", headers=headers, json={"domain": "commerce"})
    assert seed.status_code == 201, seed.text

    # Import & approve an OpenAPI tool so execute_business_api can run with ToolExecution + AuditLog
    spec_text = json.dumps(
        {
            "openapi": "3.0.0",
            "info": {"title": "Orders API", "version": "1.0.0"},
            "paths": {
                "/orders/dispatch": {
                    "post": {"operationId": "dispatchOrder", "summary": "Dispatch an order"},
                }
            },
        }
    )
    imp = await client.post(
        "/api/v1/tools/import-openapi",
        headers=headers,
        json={
            "connection_name": "OrdersAPI",
            "base_url": "http://localhost:8001",
            "allow_private_network": True,
            "spec_raw": spec_text,
        },
    )
    assert imp.status_code in (200, 201), imp.text
    tool_id = imp.json()["tools"][0]["id"]
    tool_name = imp.json()["tools"][0]["name"]

    appr = await client.post(f"/api/v1/tools/{tool_id}/approve", headers=headers)
    assert appr.status_code == 200, appr.text

    # Generate 2 scoped TenantApiKeys: operator (read+write) and read-only
    op_key_res = await client.post(
        "/api/v1/commerce/api-keys",
        headers=headers,
        json={"name": "Claude Desktop Operator", "role_scope": "operator", "scopes": ["read", "write"]},
    )
    assert op_key_res.status_code == 201, op_key_res.text
    op_secret = op_key_res.json()["api_key"]
    assert op_secret.startswith("ag_mcp_live_")

    ro_key_res = await client.post(
        "/api/v1/commerce/api-keys",
        headers=headers,
        json={"name": "ReadOnly Auditor", "role_scope": "read", "scopes": ["read"]},
    )
    assert ro_key_res.status_code == 201, ro_key_res.text
    ro_secret = ro_key_res.json()["api_key"]

    # 1. Unauthenticated / bad key MUST return 401
    bad = await client.post(
        "/mcp/v2",
        headers={"Authorization": "Bearer ag_mcp_live_invalid"},
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
    )
    assert bad.status_code == 401

    mcp_headers = {"Authorization": f"Bearer {op_secret}"}

    # 2. Initialize & auto-resolve tenant
    init_res = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "initialize"},
    )
    assert init_res.status_code == 200, init_res.text
    assert init_res.json()["result"]["tenant"]["slug"] == f"mcpbrain-{suffix}"

    # 3. List & Read self-describing business://brain, schema, and analytics resources
    rlist = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
    )
    uris = [r["uri"] for r in rlist.json()["result"]["resources"]]
    assert {"business://brain", "business://records/schema", "business://analytics/today"}.issubset(set(uris))

    brain_res = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "business://brain"}},
    )
    assert brain_res.status_code == 200, brain_res.text
    brain = json.loads(brain_res.json()["result"]["contents"][0]["text"])
    assert brain["readiness"]["catalog_items_count"] >= 1
    assert brain["readiness"]["approved_api_tools_count"] >= 1

    schema_res = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "business://records/schema"}},
    )
    schema_data = json.loads(schema_res.json()["result"]["contents"][0]["text"])
    assert "commerce" in schema_data["domain_adapters"]

    # 4. List Universal MCP v2 tools & call create_and_send_quotation + execute_business_api
    tlist = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={"jsonrpc": "2.0", "id": 6, "method": "tools/list"},
    )
    tool_names = [t["name"] for t in tlist.json()["result"]["tools"]]
    assert "create_and_send_quotation" in tool_names
    assert "execute_business_api" in tool_names

    q_call = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "create_and_send_quotation",
                "arguments": {
                    "customer_name": "Claude External Buyer",
                    "customer_email": "claude.buyer@example.com",
                    "domain_adapter": "commerce",
                    "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 2}],
                    "create_payment_link": True,
                    "send_email": False,
                },
            },
        },
    )
    assert q_call.status_code == 200, q_call.text
    q_out = q_call.json()["result"]["structuredContent"]
    assert q_out["quote_number"].startswith("QT-")
    assert q_out["payment_url"].startswith("/pay/")

    api_call = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "execute_business_api",
                "arguments": {
                    "tool_name": tool_name,
                    "arguments": {"order_ref": q_out["quote_number"]},
                    "dry_run": True,
                },
            },
        },
    )
    assert api_call.status_code == 200, api_call.text
    api_out = api_call.json()["result"]["structuredContent"]
    assert api_out["allowed"] is True
    assert api_out["status"] == "succeeded"
    assert api_out["execution_id"]

    # 5. Analytics resource reflects newly created quotation
    an_res = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={"jsonrpc": "2.0", "id": 9, "method": "resources/read", "params": {"uri": "business://analytics/today"}},
    )
    an_data = json.loads(an_res.json()["result"]["contents"][0]["text"])
    assert an_data["quotations_total"] >= 1

    # 6. Read-only key MUST be denied write tools (-32003)
    ro_denied = await client.post(
        "/mcp/v2",
        headers={"Authorization": f"Bearer {ro_secret}"},
        json={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "upsert_record",
                "arguments": {"customer_name": "Denied", "contact_info": "+910000000000"},
            },
        },
    )
    assert ro_denied.status_code == 200
    assert ro_denied.json()["error"]["code"] == -32003
