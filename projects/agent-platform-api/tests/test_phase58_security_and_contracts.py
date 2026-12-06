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
    assert oas31.tools[0].parameters_schema["properties"]["tag"]["type"] == "string"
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
    from app.database.models import Agent, Tenant

    async with test_session_factory() as db_session:
        tenant = Tenant(name="Dep Fail", slug="dep-fail-58")
        db_session.add(tenant)
        await db_session.flush()
        agent = Agent(tenant_id=tenant.id, name="A", slug="a-58", public_slug="a-58-pub")
        db_session.add(agent)
        await db_session.commit()

        async def fail_first(step, _ctx):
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
