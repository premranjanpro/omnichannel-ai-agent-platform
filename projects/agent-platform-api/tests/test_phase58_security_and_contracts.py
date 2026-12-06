"""Phase 58 verification tests for security regressions, OpenAPI 3.0/3.1/2.0 contracts, MCP schema diff, and STDIO strict mode."""

from unittest.mock import patch

import pytest

from app.core.config import Settings
from app.mcp.client import validate_stdio_command
from app.mcp.hub import diff_mcp_tools
from app.orchestration.planner import PlannedStep, create_and_run_orchestration
from app.tools.openapi_importer import parse_openapi_bundle


def test_stdio_strict_binary_only_blocks_npx_uvx() -> None:
    strict_settings = Settings(app_env="production", mcp_stdio_strict_binary_only=True)
    with patch("app.core.config.get_settings", return_value=strict_settings):
        with pytest.raises(ValueError, match="strict binary-only"):
            validate_stdio_command("npx @modelcontextprotocol/server-github@0.6.2")
        with pytest.raises(ValueError, match="strict binary-only"):
            validate_stdio_command("uvx mcp-server-fetch==1.0.0")
        cmd, args = validate_stdio_command("mcp-server --port 9000")
        assert cmd == "mcp-server"
        assert args == ["--port", "9000"]


def test_openapi_30_31_and_swagger_20_compatibility() -> None:
    oas30 = parse_openapi_bundle(
        {
            "openapi": "3.0.3",
            "info": {"title": "V30", "version": "1.0"},
            "servers": [{"url": "https://api.example.com"}],
            "paths": {"/items": {"get": {"operationId": "listItems", "summary": "List"}}},
        }
    )
    oas31 = parse_openapi_bundle(
        {
            "openapi": "3.1.0",
            "info": {"title": "V31", "version": "1.0"},
            "servers": [{"url": "https://api.example.com"}],
            "paths": {
                "/items": {
                    "post": {
                        "operationId": "createItem",
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {"tag": {"type": ["string", "null"]}},
                                    }
                                }
                            }
                        },
                    }
                }
            },
        }
    )
    sw20 = parse_openapi_bundle(
        {
            "swagger": "2.0",
            "info": {"title": "SW2", "version": "1.0"},
            "host": "api.example.com",
            "basePath": "/v2",
            "schemes": ["https"],
            "paths": {"/orders": {"get": {"operationId": "getOrders", "summary": "Orders"}}},
        }
    )
    assert oas30.tools[0].operation_id == "listItems"
    assert oas31.tools[0].parameters_schema["properties"]["tag"]["type"] == ["string", "null"]
    assert sw20.base_url == "https://api.example.com/v2"


def test_mcp_schema_diff_contract() -> None:
    old = [{"name": "search", "input_schema": {"type": "object", "required": ["q"]}}]
    new = [
        {"name": "search", "input_schema": {"type": "object", "required": ["q", "limit"]}},
        {"name": "book", "input_schema": {"type": "object"}},
    ]
    diff = diff_mcp_tools(old, new)
    assert "book" in diff["added"]
    assert any(c["name"] == "search" for c in diff["changed"])


@pytest.mark.asyncio
async def test_workflow_dependency_failure_skips_downstream(test_session_factory) -> None:
    from sqlalchemy import select
    from app.database.models import Agent, AgentExecutionStep, Tenant

    async with test_session_factory() as db_session:
        tenant = Tenant(name="Dep Fail", slug="dep-fail-58")
        db_session.add(tenant)
        await db_session.flush()
        agent = Agent(tenant_id=tenant.id, name="A", slug="a-58", public_slug="a-58-pub")
        db_session.add(agent)
        await db_session.commit()

        called_steps: list[str] = []

        async def fail_first(step, _ctx):
            called_steps.append(step.step_key)
            if step.step_key == "s1":
                return {"error": "Upstream outage"}
            return {"ok": True}

        steps = [
            PlannedStep(step_key="s1", step_order=1, title="Step 1", assigned_agent_slug="a-58", tool_name="t1"),
            PlannedStep(step_key="s2", step_order=2, title="Step 2", assigned_agent_slug="a-58", tool_name="t2", depends_on=["s1"]),
        ]
        run = await create_and_run_orchestration(
            db_session,
            tenant_id=tenant.id,
            agent_id=agent.id,
            user_request="Test downstream skip",
            planned_steps=steps,
            custom_executor=fail_first,
        )
        assert run.status == "FAILED"
        assert called_steps == ["s1"]
        s2_row = (
            await db_session.execute(
                select(AgentExecutionStep).where(
                    AgentExecutionStep.run_id == run.id,
                    AgentExecutionStep.step_key == "s2",
                )
            )
        ).scalar_one()
        assert s2_row.status == "SKIPPED"


def test_planner_verify_arguments_allowlist_and_unresolved_var() -> None:
    from app.orchestration.planner import (
        UnresolvedWorkflowVariable,
        resolve_step_inputs,
        validate_plan_schema,
    )

    raw_plan = {
        "intent": "book_and_verify",
        "steps": [
            {
                "step_key": "s1",
                "step_order": 1,
                "title": "Book",
                "tool_name": "book_cab",
                "verify_tool_name": "evil_verify",
                "verify_arguments": {"id": "1"},
            }
        ],
    }
    with pytest.raises(ValueError, match="verify_tool_name"):
        validate_plan_schema(raw_plan, allowed_tool_names={"book_cab"})

    valid = validate_plan_schema(raw_plan, allowed_tool_names={"book_cab", "evil_verify"})
    assert valid.steps[0].verify_arguments == {"id": "1"}

    with pytest.raises(UnresolvedWorkflowVariable):
        resolve_step_inputs({"cab_id": "$.s1.missing"}, {}, strict=True)


@pytest.mark.asyncio
async def test_confirmed_arg_bypass_blocked_and_missing_creds_fail_closed(test_session_factory) -> None:
    from uuid import uuid4
    import httpx
    from app.database.models import ApiConnection, ApiTool, Tenant
    from app.llm.base import ToolSpec
    from app.tools.executor import execute_api_tool
    from app.tools.unified_registry import RegisteredToolBinding, authorize_and_execute_capability

    async with test_session_factory() as db_session:
        t = Tenant(name="Sec Audit", slug=f"secaudit-{uuid4().hex[:6]}")
        db_session.add(t)
        await db_session.flush()

        conn = ApiConnection(
            tenant_id=t.id,
            name="Auth Conn",
            base_url="https://api.example.com",
            auth_type="bearer",
            vault_entry_id=None,
            allow_private_network=True,
        )
        db_session.add(conn)
        await db_session.flush()

        tool = ApiTool(
            tenant_id=t.id,
            connection_id=conn.id,
            name="pay_order",
            description="Pay",
            http_method="POST",
            path="/pay",
            parameters_schema={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
            risk_level="write_confirm",
            requires_confirmation=True,
            status="approved",
        )
        db_session.add(tool)
        await db_session.commit()

        binding = RegisteredToolBinding(
            spec=ToolSpec(name="pay_order", description="Pay", parameters_schema=tool.parameters_schema),
            kind="openapi",
            raw_tool_name="pay_order",
            api_tool=tool,
            api_conn=conn,
            requires_confirmation=True,
        )
        # 1. Passing _confirmed=True in arguments MUST NOT bypass confirmation
        res = await authorize_and_execute_capability(
            db_session,
            tenant_id=t.id,
            agent_id=uuid4(),
            conversation_id=uuid4(),
            binding=binding,
            arguments={"id": "123", "_confirmed": True},
        )
        assert res["result"]["confirmation_required"] is True

        # 2. Missing vault_entry_id when auth_type='bearer' must fail closed (401)
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))
        fail_res = await execute_api_tool(
            db_session,
            tenant_id=t.id,
            tool=tool,
            connection=conn,
            arguments={"id": "123"},
            confirmed=True,
            transport=transport,
        )
        assert fail_res.status == "error"
        assert fail_res.http_status == 401

        # 3. Mutating POST receiving 503 must NOT retry
        conn.auth_type = "none"
        await db_session.commit()
        calls = {"n": 0}

        def post_503(_req: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(503, json={"err": "down"})

        no_retry_res = await execute_api_tool(
            db_session,
            tenant_id=t.id,
            tool=tool,
            connection=conn,
            arguments={"id": "123"},
            confirmed=True,
            transport=httpx.MockTransport(post_503),
        )
        assert no_retry_res.http_status == 503
        assert calls["n"] == 1
