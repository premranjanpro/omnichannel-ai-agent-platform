from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Agent, AgentTool, ApiConnection, ApiTool, Tenant
from app.llm.base import LLMToolResponse, ToolCallProposal, ToolSpec
from app.orchestration.runtime import CanonicalMessage, run_agent_turn
from app.tools.discovery import _tokenize, score_tool_binding
from app.tools.unified_registry import RegisteredToolBinding


def test_capability_group_boosts_non_keyword_tool():
    query_tokens = _tokenize("mujhe apni trip radd karni hai")  # Hinglish 'radd' -> cancellation
    b_cancel = RegisteredToolBinding(
        spec=ToolSpec(name="void_trip_v2", description="Void an active trip", parameters_schema={"type": "object"}),
        kind="openapi",
        api_tool=SimpleNamespace(risk_level="write", path="/v2/trips/void", capability_group="cancellation"),  # type: ignore[arg-type]
    )
    b_other = RegisteredToolBinding(
        spec=ToolSpec(name="list_drivers", description="List drivers", parameters_schema={"type": "object"}),
        kind="openapi",
        api_tool=SimpleNamespace(risk_level="read", path="/v2/drivers", capability_group="search"),  # type: ignore[arg-type]
    )
    assert score_tool_binding(query_tokens, "void_trip_v2", b_cancel) > score_tool_binding(
        query_tokens, "list_drivers", b_other
    )


@pytest.mark.asyncio
async def test_runtime_clarification_for_missing_required_fields(
    test_session_factory: async_sessionmaker[AsyncSession],
):
    async with test_session_factory() as db:
        tenant = Tenant(name="Smart Cab", slug=f"smart-{uuid4().hex[:6]}")
        db.add(tenant)
        await db.flush()

        agent = Agent(
            tenant_id=tenant.id,
            name="Cab Agent",
            slug=f"cab-{uuid4().hex[:6]}",
            public_slug=f"pub-cab-{uuid4().hex[:6]}",
        )
        db.add(agent)
        await db.flush()

        conn = ApiConnection(
            tenant_id=tenant.id,
            name="Cab API",
            base_url="http://localhost:8001",
            allow_private_network=True,
        )
        db.add(conn)
        await db.flush()

        tool = ApiTool(
            tenant_id=tenant.id,
            connection_id=conn.id,
            name="create_cab_booking",
            description="Create cab booking",
            http_method="POST",
            path="/api/cab/bookings",
            parameters_schema={
                "type": "object",
                "properties": {"pickup": {"type": "string"}, "drop": {"type": "string"}},
                "required": ["pickup", "drop"],
            },
            risk_level="write",
            status="approved",
            capability_group="booking",
        )
        db.add(tool)
        await db.flush()
        db.add(AgentTool(tenant_id=tenant.id, agent_id=agent.id, tool_id=tool.id))
        await db.commit()

        fake_provider = AsyncMock()
        fake_provider.provider_name = "mock"
        fake_provider.generate_with_tools = AsyncMock(
            side_effect=[
                LLMToolResponse(
                    content="",
                    provider="mock",
                    model="mock-gpt",
                    input_tokens=10,
                    output_tokens=10,
                    tool_calls=[
                        ToolCallProposal(id="tc_1", name="create_cab_booking", arguments={"pickup": "Airport"})
                    ],
                ),
                LLMToolResponse(
                    content="Sure, where would you like to be dropped off?",
                    provider="mock",
                    model="mock-gpt",
                    input_tokens=10,
                    output_tokens=10,
                    tool_calls=[],
                ),
            ]
        )

        with patch("app.orchestration.runtime.resolve_llm_with_failover", return_value=[(fake_provider, "mock-gpt", "global")]):
            res = await run_agent_turn(
                db,
                CanonicalMessage(
                    tenant_id=tenant.id,
                    agent_id=agent.id,
                    text="Book a cab from Airport",
                    channel="playground",
                ),
            )

        assert "dropped off" in res.reply
        assert any(
            a.get("status") == "clarification_needed" and a.get("missing_fields") == ["drop"]
            for a in res.actions_performed
        )
