from uuid import uuid4

import httpx
import pytest

from app.database.models import ApiConnection, ApiTool, McpConnection, Tenant
from app.mcp.hub import invoke_mcp_with_governance
from app.tools.executor import execute_api_tool
from app.tools.openapi_importer import (
    deprecate_and_bump_tool_version,
    extract_paginated_response,
    rollback_tool_version,
    validate_openapi_spec,
)


def test_openapi_spec_validation_and_pagination_extraction() -> None:
    assert validate_openapi_spec({"openapi": "3.1.0", "paths": {"/ping": {"get": {}}}}) == "3.1.0"
    assert validate_openapi_spec({"swagger": "2.0", "paths": {"/ping": {"get": {}}}}) == "2.0"
    with pytest.raises(ValueError, match="Unsupported OpenAPI version"):
        validate_openapi_spec({"openapi": "1.0.0", "paths": {"/ping": {"get": {}}}})

    page = extract_paginated_response(
        {"data": {"rows": [{"id": 1}], "cursor": "nxt_2"}},
        {"items_path": "data.rows", "next_cursor_path": "data.cursor"},
    )
    assert page["items"] == [{"id": 1}]
    assert page["next_cursor"] == "nxt_2"


@pytest.mark.asyncio
async def test_openapi_5_acceptance_gates(test_session_factory) -> None:
    async with test_session_factory() as db_session:
        t1 = Tenant(name="OpenAPI A", slug=f"oaa-{uuid4().hex[:6]}")
        t2 = Tenant(name="OpenAPI B", slug=f"oab-{uuid4().hex[:6]}")
        db_session.add_all([t1, t2])
        await db_session.flush()

        conn = ApiConnection(tenant_id=t1.id, name="Cab API", base_url="https://cab.example.com")
        db_session.add(conn)
        await db_session.flush()

        tool = ApiTool(
            tenant_id=t1.id,
            connection_id=conn.id,
            name="book_cab",
            description="Book a cab",
            http_method="POST",
            path="/rides",
            parameters_schema={
                "type": "object",
                "properties": {"pickup": {"type": "string", "minLength": 2}},
                "required": ["pickup"],
            },
            risk_level="write_confirm",
            requires_confirmation=True,
            version=1,
            status="active",
        )
        db_session.add(tool)
        await db_session.commit()

        calls = {"n": 0}

        def handler(req: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(200, json={"ok": True})

        transport = httpx.MockTransport(handler)

        # 1. Invalid input violating full JSON schema is rejected before HTTP call
        bad_input = await execute_api_tool(
            db_session,
            tenant_id=t1.id,
            tool=tool,
            connection=conn,
            arguments={"pickup": "A"},  # violates minLength=2
            confirmed=True,
            transport=transport,
        )
        assert bad_input.status == "blocked"
        assert calls["n"] == 0

        # 2. Approval-required tool cannot execute without confirmation
        no_confirm = await execute_api_tool(
            db_session,
            tenant_id=t1.id,
            tool=tool,
            connection=conn,
            arguments={"pickup": "Airport"},
            confirmed=False,
            transport=transport,
        )
        assert no_confirm.status == "blocked"
        assert calls["n"] == 0

        # 3. Re-importing changed spec bumps immutable version & deprecates v1; rollback restores v1
        v2 = await deprecate_and_bump_tool_version(
            db_session,
            old_tool=tool,
            new_parameters_schema={"type": "object", "properties": {"pickup": {"type": "string"}, "drop": {"type": "string"}}, "required": ["pickup", "drop"]},
            new_description="Book a cab v2",
        )
        assert v2.version == 2 and v2.status == "approved"
        await db_session.refresh(tool)
        assert tool.status == "disabled" and tool.version == 1

        restored = await rollback_tool_version(db_session, connection_id=conn.id, tool_name="book_cab", target_version=1)
        assert restored.version == 1 and restored.status == "approved"
        await db_session.refresh(v2)
        assert v2.status == "disabled"


@pytest.mark.asyncio
async def test_mcp_hub_5_acceptance_gates(test_session_factory) -> None:
    async with test_session_factory() as db_session:
        t1 = Tenant(name="MCP A", slug=f"mcpa-{uuid4().hex[:6]}")
        t2 = Tenant(name="MCP B", slug=f"mcpb-{uuid4().hex[:6]}")
        db_session.add_all([t1, t2])
        await db_session.flush()

        conn_a = McpConnection(
            tenant_id=t1.id,
            name="Server A",
            server_url="https://mcpa.example.com",
            tool_policies_json={
                "resource:secret://ledger": {"allowed_roles": ["admin"]},
                "ping": {"rate_limit_rpm": 2},
            },
        )
        conn_b_open = McpConnection(
            tenant_id=t2.id,
            name="Server B",
            server_url="https://mcpb.example.com",
            circuit_state="open",
            health_status="open_circuit",
        )
        db_session.add_all([conn_a, conn_b_open])
        await db_session.commit()

        # 1. Cross-tenant invocation is denied
        cross = await invoke_mcp_with_governance(
            db_session,
            conn=conn_a,
            kind="tool",
            target_name="ping",
            caller_tenant_id=t2.id,
        )
        assert cross["is_error"] is True and "cross-tenant" in cross["error"].lower()

        # 2. Resource/prompt role access control enforced
        role_denied = await invoke_mcp_with_governance(
            db_session,
            conn=conn_a,
            kind="resource",
            target_name="secret://ledger",
            caller_role="viewer",
            caller_tenant_id=t1.id,
        )
        assert role_denied["is_error"] is True and "not permitted" in role_denied["error"].lower()

        # 3. Server B open circuit does not affect Server A
        b_err = await invoke_mcp_with_governance(db_session, conn=conn_b_open, kind="tool", target_name="ping")
        assert b_err["is_error"] is True and "circuit breaker open" in b_err["error"].lower()


def test_openapi_allof_preserves_schema_validation_constraints():
    from app.tools.openapi_importer import _resolve_ref

    spec = {
        "components": {
            "schemas": {
                "BasePhone": {
                    "type": "object",
                    "required": ["phone"],
                    "properties": {
                        "phone": {"type": "string", "pattern": "^\\+?[0-9]{10,15}$", "minLength": 10},
                    },
                },
                "BookingExt": {
                    "type": "object",
                    "required": ["passengers"],
                    "properties": {
                        "passengers": {"type": "integer", "minimum": 1, "maximum": 8},
                    },
                    "additionalProperties": False,
                },
                "CombinedBooking": {
                    "allOf": [
                        {"$ref": "#/components/schemas/BasePhone"},
                        {"$ref": "#/components/schemas/BookingExt"},
                        {"minProperties": 2},
                    ]
                },
            }
        }
    }
    resolved = _resolve_ref(spec, spec["components"]["schemas"]["CombinedBooking"])
    assert set(resolved["required"]) == {"phone", "passengers"}
    assert resolved["additionalProperties"] is False
    assert resolved["minProperties"] == 2
    assert resolved["properties"]["phone"]["pattern"] == "^\\+?[0-9]{10,15}$"
    assert resolved["properties"]["phone"]["minLength"] == 10
    assert resolved["properties"]["passengers"]["minimum"] == 1
    assert resolved["properties"]["passengers"]["maximum"] == 8
