"""Acceptance tests for consistent executable/approved capability contract across OpenAPI and MCP."""

from uuid import UUID, uuid4

import pytest
from app.autopilot.actions import execute_action, register_builtin_actions
from app.autopilot.capability_resolver import refresh_tenant_capability_matrix, resolve_blueprint_capabilities
from app.autopilot.discovery import discover_tenant_capabilities
from app.autopilot.schemas import ActionContext, BusinessBlueprint
from app.database.models import (
    Agent,
    AgentTool,
    ApiConnection,
    ApiTool,
    BusinessBlueprintRecord,
    CapabilityMatrixEntry,
    McpConnection,
)
from app.mcp.hub import invoke_mcp_with_governance
from app.tools.effects import ToolStatus
from sqlalchemy import select


def _make_blueprint(cap_key: str, cap_title: str, cap_desc: str) -> BusinessBlueprint:
    return BusinessBlueprint.model_validate(
        {
            "business_name": "HonestOps",
            "industry": "logistics",
            "tone": "clear",
            "languages": ["en"],
            "channels": ["web_public"],
            "user_types": [{"role_key": "customer", "display_name": "Customer", "description": "User"}],
            "offerings": [],
            "rules": [],
            "capabilities": [
                {
                    "key": cap_key,
                    "title": cap_title,
                    "description": cap_desc,
                    "mode": "live_api",
                    "confidence": 0.9,
                    "evidence": [{"kind": "swagger", "ref": cap_key}],
                }
            ],
            "entities": [],
            "workflows": [],
            "integrations_needed": [],
            "open_questions": [],
            "assumptions": [],
        }
    )


@pytest.mark.asyncio
async def test_openapi_pending_approved_disabled_capability_contract(client, test_session_factory):
    register_builtin_actions()
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"honest-api-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "Ops Owner",
            "tenant_name": "HonestOps",
            "tenant_slug": f"honest-{suffix}",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    tenant_id = UUID(reg.json()["tenant_id"])
    headers = {"Authorization": f"Bearer {token}"}

    bp = _make_blueprint("create_shipment", "Create Shipment", "Create a new freight shipment")

    async with test_session_factory() as db:
        conn = ApiConnection(tenant_id=tenant_id, name="Freight API", base_url="https://freight.example.com", status="active")
        db.add(conn)
        await db.flush()
        tool = ApiTool(
            tenant_id=tenant_id,
            connection_id=conn.id,
            name="create_shipment",
            description="Create a new freight shipment",
            http_method="POST",
            path="/shipments",
            parameters_schema={"type": "object", "properties": {"dest": {"type": "string"}}, "required": ["dest"]},
            status=ToolStatus.PENDING_REVIEW.value,
        )
        db.add(tool)
        ag = Agent(
            tenant_id=tenant_id,
            name="Freight Bot",
            slug="freight-bot",
            public_slug=f"freight-{suffix}",
            industry="logistics",
            system_prompt="Help with shipments",
            is_public=False,
            status="active",
        )
        db.add(ag)
        bp_rec = BusinessBlueprintRecord(
            tenant_id=tenant_id,
            version=1,
            source_json={"text": "test"},
            blueprint_json=bp.model_dump(),
        )
        db.add(bp_rec)
        await db.commit()
        tool_id = tool.id
        agent_id = ag.id

    # 1. PENDING_REVIEW -> NOT live_api, NOT bound by bind_tools, NOT compiled by generate_workflow
    async with test_session_factory() as db:
        rows = await refresh_tenant_capability_matrix(db, tenant_id)
        await db.commit()
        assert len(rows) == 1
        assert rows[0]["mode"] != "live_api"
        assert rows[0]["mode"] == "unavailable"
        assert any("pending_review" in m for m in rows[0]["missing"])

        ctx = ActionContext(db=db, tenant_id=tenant_id, dry_run=False)
        bind_res = await execute_action(
            ctx, "bind_tools", {"agent_slug": "freight-bot", "tool_names": ["create_shipment"]}
        )
        assert bind_res.applied["bound_tools"] == []
        assert "create_shipment" in bind_res.diff["skipped_unapproved"]

        wf_res = await execute_action(
            ctx,
            "generate_workflow",
            {
                "name": "Shipment Flow",
                "agent_slug": "freight-bot",
                "tool_sequence": ["create_shipment"],
            },
        )
        assert wf_res.status == "failed"

    # 2. APPROVE via Tools Router -> Capability Matrix auto-refreshes to live_api, bind_tools & workflow succeed
    appr_res = await client.post(f"/api/v1/tools/{tool_id}/approve", headers=headers)
    assert appr_res.status_code == 200, appr_res.text

    async with test_session_factory() as db:
        entries = (
            await db.execute(select(CapabilityMatrixEntry).where(CapabilityMatrixEntry.tenant_id == tenant_id))
        ).scalars().all()
        assert len(entries) == 1
        assert entries[0].mode == "live_api"
        assert "openapi:create_shipment" in entries[0].backing_json

        ctx = ActionContext(db=db, tenant_id=tenant_id, dry_run=False)
        bind_res = await execute_action(
            ctx, "bind_tools", {"agent_slug": "freight-bot", "tool_names": ["create_shipment"]}
        )
        assert bind_res.applied["bound_tools"] == ["create_shipment"]
        bound_links = (
            await db.execute(select(AgentTool).where(AgentTool.agent_id == agent_id))
        ).scalars().all()
        assert len(bound_links) == 1

        wf_res = await execute_action(
            ctx,
            "generate_workflow",
            {
                "name": "Shipment Flow",
                "agent_slug": "freight-bot",
                "tool_sequence": ["create_shipment"],
            },
        )
        assert wf_res.status == "applied"

    # 3. DISABLE via Tools Router -> Capability Matrix auto-refreshes back to unavailable
    dis_res = await client.patch(
        f"/api/v1/tools/{tool_id}",
        headers=headers,
        json={"status": "disabled"},
    )
    assert dis_res.status_code == 200, dis_res.text

    async with test_session_factory() as db:
        entries = (
            await db.execute(select(CapabilityMatrixEntry).where(CapabilityMatrixEntry.tenant_id == tenant_id))
        ).scalars().all()
        assert len(entries) == 1
        assert entries[0].mode == "unavailable"
        assert entries[0].backing_json == []


@pytest.mark.asyncio
async def test_mcp_pending_approved_disabled_capability_contract(client, test_session_factory):
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"honest-mcp-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "MCP Owner",
            "tenant_name": "HonestMCP",
            "tenant_slug": f"honestmcp-{suffix}",
        },
    )
    assert reg.status_code == 201
    tenant_id = UUID(reg.json()["tenant_id"])

    bp = _make_blueprint("dispatch_parcel", "Dispatch Parcel", "Dispatch a parcel via warehouse MCP")

    async with test_session_factory() as db:
        mcp_conn = McpConnection(
            tenant_id=tenant_id,
            name="Warehouse MCP",
            transport_type="streamable_http",
            server_url="https://mcp.example.com/mcp",
            status="active",
            discovered_tools_json=[
                {
                    "name": "dispatch_parcel",
                    "description": "Dispatch a parcel via warehouse MCP",
                    "input_schema": {"type": "object", "properties": {"parcel_id": {"type": "string"}}},
                }
            ],
            tool_policies_json={"dispatch_parcel": {"enabled": True, "permission": "write", "status": "pending_review"}},
        )
        db.add(mcp_conn)
        await db.commit()
        conn_id = mcp_conn.id

    # 1. MCP pending_review -> NOT live_api AND blocked at runtime
    async with test_session_factory() as db:
        cat = await discover_tenant_capabilities(db, tenant_id)
        _, rows = resolve_blueprint_capabilities(bp, cat)
        assert rows[0]["mode"] == "unavailable"
        assert any("pending_review" in m for m in rows[0]["missing"])

        conn = await db.get(McpConnection, conn_id)
        res = await invoke_mcp_with_governance(db, conn=conn, kind="tool", target_name="dispatch_parcel", arguments={})
        assert res["is_error"] is True
        assert "pending approval" in res["error"].lower()

        # 2. MCP approved -> live_api executable
        conn.tool_policies_json = {"dispatch_parcel": {"enabled": True, "permission": "write", "status": "approved"}}
        await db.commit()

        cat2 = await discover_tenant_capabilities(db, tenant_id)
        _, rows2 = resolve_blueprint_capabilities(bp, cat2)
        assert rows2[0]["mode"] == "live_api"
        assert any(ref.startswith("mcp:") for ref in rows2[0]["backing"])

        # 3. MCP disabled -> unavailable AND blocked at runtime
        conn.tool_policies_json = {"dispatch_parcel": {"enabled": False, "permission": "write", "status": "disabled"}}
        await db.commit()

        cat3 = await discover_tenant_capabilities(db, tenant_id)
        _, rows3 = resolve_blueprint_capabilities(bp, cat3)
        assert rows3[0]["mode"] == "unavailable"
        assert rows3[0]["backing"] == []

        res3 = await invoke_mcp_with_governance(db, conn=conn, kind="tool", target_name="dispatch_parcel", arguments={})
        assert res3["is_error"] is True
        assert "disabled" in res3["error"].lower() or "restricted" in res3["error"].lower()
