import time
from uuid import uuid4

import httpx
import pytest

from app.database.models import (
    Agent,
    AgentExecutionRun,
    AgentExecutionStep,
    AgentTool,
    ApiConnection,
    ApiTool,
    Conversation,
    Tenant,
)
from app.llm.base import LLMResponse, ToolSpec
from app.orchestration.planner import (
    PlannedStep,
    create_and_run_orchestration,
    extract_entities_with_llm_fallback,
)
from app.orchestration.runtime import CanonicalMessage, run_agent_turn
from app.tools.openapi_importer import _resolve_ref
from app.tools.unified_registry import RegisteredToolBinding, execute_unified_tool


def test_openapi_allof_conflict_aware_merging():
    spec = {
        "components": {
            "schemas": {
                "A": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "string", "minLength": 4, "maxLength": 20, "enum": ["CAB", "BUS", "TRN"]},
                        "seats": {"type": "integer", "minimum": 1, "maximum": 10},
                    },
                },
                "B": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "string", "minLength": 2, "maxLength": 10, "enum": ["CAB", "TRN", "AIR"]},
                        "seats": {"type": "integer", "minimum": 2, "maximum": 6},
                    },
                },
                "Merged": {"allOf": [{"$ref": "#/components/schemas/A"}, {"$ref": "#/components/schemas/B"}]},
            }
        }
    }
    resolved = _resolve_ref(spec, spec["components"]["schemas"]["Merged"])
    code = resolved["properties"]["code"]
    seats = resolved["properties"]["seats"]
    assert code["minLength"] == 4  # stricter lower bound
    assert code["maxLength"] == 10  # stricter upper bound
    assert code["enum"] == ["CAB", "TRN"]  # intersection
    assert seats["minimum"] == 2
    assert seats["maximum"] == 6


@pytest.mark.asyncio
async def test_execute_unified_tool_dry_run_validates_without_mutating(test_session_factory):
    async with test_session_factory() as db:
        t = Tenant(name="DryRunT", slug=f"dry-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()
        conn = ApiConnection(tenant_id=t.id, name="API", base_url="https://api.example.com", auth_type="none", status="active")
        db.add(conn)
        await db.flush()
        tool = ApiTool(
            tenant_id=t.id,
            connection_id=conn.id,
            name="create_booking",
            http_method="POST",
            path="/bookings",
            parameters_schema={
                "type": "object",
                "required": ["pickup"],
                "properties": {"pickup": {"type": "string"}},
            },
            risk_level="write",
            status="active",
        )
        db.add(tool)
        await db.commit()

        binding = RegisteredToolBinding(
            spec=ToolSpec(name="create_booking", description="Book", parameters_schema=tool.parameters_schema),
            kind="openapi",
            raw_tool_name="create_booking",
            api_tool=tool,
            api_conn=conn,
            risk_level="write",
        )
        # Valid args -> simulated_ok without any HTTP call
        ok = await execute_unified_tool(
            db,
            tenant_id=t.id,
            agent_id=uuid4(),
            conversation_id=uuid4(),
            binding=binding,
            arguments={"pickup": "Noida"},
            dry_run=True,
        )
        assert ok["dry_run"] is True
        assert ok["simulated"] is True
        assert ok["validated_arguments"] == {"pickup": "Noida"}

        # Missing required arg -> schema validation error even in dry_run
        bad = await execute_unified_tool(
            db,
            tenant_id=t.id,
            agent_id=uuid4(),
            conversation_id=uuid4(),
            binding=binding,
            arguments={},
            dry_run=True,
        )
        assert bad["dry_run"] is True
        assert "error" in bad


@pytest.mark.asyncio
async def test_waiting_input_ttl_expiry_and_unrelated_message_guard(test_session_factory):
    async with test_session_factory() as db:
        t = Tenant(name="WaitT", slug=f"wait-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()
        agent = Agent(
            tenant_id=t.id,
            name="CabBot",
            slug=f"cabbot-{uuid4().hex[:6]}",
            public_slug=f"pub-cab-{uuid4().hex[:6]}",
            industry="cab",
            llm_provider="mock",
            llm_model="mock-fast",
            status="active",
            is_public=True,
        )
        db.add(agent)
        await db.flush()
        conv = Conversation(tenant_id=t.id, agent_id=agent.id, channel="web", external_user_id="u1", status="active")
        db.add(conv)
        await db.flush()

        # 1. Expired WAITING_INPUT run -> should be marked CANCELLED and not hijack the turn
        expired_run = AgentExecutionRun(
            tenant_id=t.id,
            agent_id=agent.id,
            conversation_id=conv.id,
            channel="web",
            intent="booking_workflow",
            user_request="Book cab",
            status="WAITING_INPUT",
            context_json={
                "needs_clarification": True,
                "missing_arguments": {"s3_book": ["customer_phone"]},
                "clarification_requested_at": int(time.time()) - 4000,
                "clarification_ttl_sec": 1800,
            },
        )
        db.add(expired_run)
        await db.commit()

        res1 = await run_agent_turn(
            db,
            msg=CanonicalMessage(
                tenant_id=t.id,
                agent_id=agent.id,
                channel="web",
                conversation_id=conv.id,
                external_user_id="u1",
                text="What are your office hours?",
            ),
        )
        await db.refresh(expired_run)
        assert expired_run.status == "CANCELLED"
        assert res1.reply

        # 2. Fresh WAITING_INPUT run with unrelated question -> not hijacked
        fresh_run = AgentExecutionRun(
            tenant_id=t.id,
            agent_id=agent.id,
            conversation_id=conv.id,
            channel="web",
            intent="booking_workflow",
            user_request="Book cab",
            status="WAITING_INPUT",
            context_json={
                "needs_clarification": True,
                "missing_arguments": {"s3_book": ["customer_phone"]},
                "clarification_requested_at": int(time.time()),
                "clarification_ttl_sec": 1800,
            },
        )
        db.add(fresh_run)
        await db.flush()
        db.add(
            AgentExecutionStep(
                run_id=fresh_run.id,
                tenant_id=t.id,
                step_order=1,
                step_key="s3_book",
                title="Book",
                tool_name="",
                status="PENDING",
            )
        )
        await db.commit()

        await run_agent_turn(
            db,
            msg=CanonicalMessage(
                tenant_id=t.id,
                agent_id=agent.id,
                channel="web",
                conversation_id=conv.id,
                external_user_id="u1",
                text="Do you accept UPI payments?",
            ),
        )
        await db.refresh(fresh_run)
        assert fresh_run.status == "WAITING_INPUT"  # still waiting, not falsely resumed


@pytest.mark.asyncio
async def test_llm_entity_extraction_with_regex_fallback(monkeypatch, test_session_factory):
    class _FakeProvider:
        provider_name = "gemini"

        async def generate_with_tools(self, messages, tools, model=None, temperature=0.0):
            return LLMResponse(
                content='{"pickup": "Noida Sector 62", "drop": "IGI Airport", "date": "2026-12-07"}',
                provider="gemini",
                model="gemini-2.5-flash",
                input_tokens=10,
                output_tokens=15,
            )

    async def _fake_resolve(*_a, **_k):
        return _FakeProvider(), "gemini-2.5-flash", "global"

    monkeypatch.setattr("app.orchestration.planner.resolve_llm_from_config", _fake_resolve)
    async with test_session_factory() as db:
        agent = Agent(
            tenant_id=uuid4(),
            name="A",
            slug=f"a-{uuid4().hex[:6]}",
            industry="cab",
            llm_provider="gemini",
            llm_model="gemini-2.5-flash",
        )
        entities = await extract_entities_with_llm_fallback(
            db,
            agent=agent,
            user_request="Noida sector 62 se airport kal jaana hai",
            tool_schemas={"book": {"properties": {"pickup": {"type": "string"}, "drop": {"type": "string"}, "date": {"type": "string"}}}},
        )
        assert entities["pickup"] == "Noida Sector 62"
        assert entities["drop"] == "IGI Airport"
        assert entities["date"] == "2026-12-07"


@pytest.mark.asyncio
async def test_mid_dag_real_http_tool_failure_without_custom_executor(monkeypatch, test_session_factory):
    """Execute a real OpenAPI HTTP DAG (no custom_executor) where step 2 fails with HTTP 500."""
    monkeypatch.setattr("app.tools.executor.validate_outbound_url", lambda url, **_k: url)
    monkeypatch.setattr(
        "app.tools.executor.resolve_and_pin_url",
        lambda url, **_k: (url, "93.184.216.34", "api.example.com"),
    )

    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/search":
            return httpx.Response(200, json={"cabs": ["Sedan"]})
        return httpx.Response(500, json={"error": "upstream booking failure"})

    transport = httpx.MockTransport(_handler)
    orig_async_client = httpx.AsyncClient

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return orig_async_client(*args, **kwargs)

    monkeypatch.setattr("app.tools.executor.httpx.AsyncClient", _patched_client)

    async with test_session_factory() as db:
        t = Tenant(name="HttpDagT", slug=f"httpdag-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()
        agent = Agent(
            tenant_id=t.id,
            name="CabBot",
            slug=f"hdag-{uuid4().hex[:6]}",
            public_slug=f"pub-hdag-{uuid4().hex[:6]}",
            industry="cab",
            llm_provider="mock",
            llm_model="mock-fast",
            status="active",
        )
        db.add(agent)
        await db.flush()
        conn = ApiConnection(tenant_id=t.id, name="CabAPI", base_url="https://api.example.com", auth_type="none", status="active")
        db.add(conn)
        await db.flush()
        t_search = ApiTool(
            tenant_id=t.id, connection_id=conn.id, name="search_cabs",
            http_method="GET", path="/search", parameters_schema={"type": "object", "properties": {}},
            risk_level="read", status="approved",
        )
        t_book = ApiTool(
            tenant_id=t.id, connection_id=conn.id, name="create_booking",
            http_method="POST", path="/book", parameters_schema={"type": "object", "properties": {}},
            risk_level="write", status="approved",
        )
        db.add_all([t_search, t_book])
        await db.flush()
        db.add_all([
            AgentTool(tenant_id=t.id, agent_id=agent.id, tool_id=t_search.id),
            AgentTool(tenant_id=t.id, agent_id=agent.id, tool_id=t_book.id),
        ])
        await db.commit()

        run = await create_and_run_orchestration(
            db,
            tenant_id=t.id,
            agent_id=agent.id,
            user_request="Search and book cab",
            planned_steps=[
                PlannedStep(step_key="s1_search", step_order=1, title="Search", tool_name="search_cabs"),
                PlannedStep(step_key="s2_book", step_order=2, title="Book", tool_name="create_booking", depends_on=["s1_search"]),
            ],
            session_factory=test_session_factory,
        )
        from sqlalchemy import select
        st_rows = (await db.execute(select(AgentExecutionStep).where(AgentExecutionStep.run_id == run.id))).scalars().all()
        assert "/search" in calls
        assert "/book" in calls
        assert run.status == "COMPENSATED"
        by_key = {s.step_key: s.status for s in st_rows}
        assert by_key["s1_search"] == "COMPLETED"
        assert by_key["s2_book"] == "FAILED"
