from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database.models import Agent, Base, McpConnection, PlatformIncident, Tenant
from app.mcp.hub import (
    diff_mcp_tools,
    get_federated_mcp_catalog,
    invoke_mcp_with_governance,
)
from app.orchestration.planner import (
    PlannedStep,
    build_run_replay,
    create_and_run_orchestration,
    create_dynamic_plan_from_tools,
    resume_orchestration_run,
)


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


def test_mcp_schema_version_diff():
    old = [
        {"name": "create_booking", "input_schema": {"type": "object", "required": ["pickup"]}},
        {"name": "legacy_ping", "input_schema": {"type": "object", "required": []}},
    ]
    new = [
        {"name": "create_booking", "input_schema": {"type": "object", "required": ["pickup", "drop"]}},
        {"name": "cancel_booking", "input_schema": {"type": "object", "required": ["id"]}},
    ]
    diff = diff_mcp_tools(old, new)
    assert diff["added"] == ["cancel_booking"]
    assert diff["removed"] == ["legacy_ping"]
    assert diff["has_breaking_changes"] is True
    assert diff["changed"][0]["newly_required"] == ["drop"]


@pytest.mark.asyncio
async def test_mcp_federation_policy_and_circuit_breaker(db_session: AsyncSession):
    tenant = Tenant(name="Fed Cab", slug="fed-cab")
    db_session.add(tenant)
    await db_session.flush()

    m1 = McpConnection(
        tenant_id=tenant.id,
        name="Booking MCP",
        transport_type="streamable_http",
        server_url="http://127.0.0.1:9991/mcp",
        allow_private_network=True,
        discovered_tools_json=[
            {"name": "search_cabs", "description": "Search cabs", "input_schema": {}},
            {"name": "cancel_all_cabs", "description": "Admin cancel", "input_schema": {}},
        ],
        discovered_resources_json=[{"uri": "cab://pricing", "name": "Pricing Rules", "mime_type": "text/plain"}],
        discovered_prompts_json=[{"name": "cab_quote_prompt", "description": "Quote template"}],
        tool_policies_json={
            "search_cabs": {"permission": "read", "requires_confirmation": False, "enabled": True},
            "cancel_all_cabs": {"permission": "restricted", "requires_confirmation": True, "enabled": True},
        },
    )
    m2 = McpConnection(
        tenant_id=tenant.id,
        name="Payment MCP",
        transport_type="streamable_http",
        server_url="http://127.0.0.1:9992/mcp",
        allow_private_network=True,
        discovered_tools_json=[{"name": "create_payment_link", "description": "Create link", "input_schema": {}}],
        tool_policies_json={
            "create_payment_link": {"permission": "sensitive", "requires_confirmation": True, "enabled": True}
        },
    )
    db_session.add_all([m1, m2])
    await db_session.commit()

    # 1. Federated catalog merges Tools, Resources & Prompts across both MCP servers
    cat = await get_federated_mcp_catalog(db_session, tenant_id=tenant.id)
    assert cat["servers_count"] == 2
    s1 = str(m1.id).replace("-", "")[:8]
    s2 = str(m2.id).replace("-", "")[:8]
    assert {t["fq_name"] for t in cat["tools"]} == {
        f"mcp__{s1}__search_cabs",
        f"mcp__{s1}__cancel_all_cabs",
        f"mcp__{s2}__create_payment_link",
    }
    assert len(cat["resources"]) == 1
    assert len(cat["prompts"]) == 1

    # 2. Policy enforcement: restricted blocked, sensitive requires confirmation
    blocked = await invoke_mcp_with_governance(db_session, conn=m1, kind="tool", target_name="cancel_all_cabs")
    assert blocked["is_error"] is True

    confirm = await invoke_mcp_with_governance(db_session, conn=m2, kind="tool", target_name="create_payment_link")
    assert confirm["confirmation_required"] is True

    # 3. Circuit breaker opens after 3 failures and logs a deduplicated PlatformIncident
    for _ in range(3):
        await invoke_mcp_with_governance(db_session, conn=m1, kind="tool", target_name="search_cabs")
    assert m1.circuit_state == "open"
    assert m1.health_status == "open_circuit"

    short_circuit = await invoke_mcp_with_governance(db_session, conn=m1, kind="tool", target_name="search_cabs")
    assert "Circuit breaker OPEN" in short_circuit["error"]

    incidents = (
        await db_session.execute(
            select(PlatformIncident).where(PlatformIncident.tenant_id == tenant.id, PlatformIncident.source == "mcp_server")
        )
    ).scalars().all()
    assert len(incidents) == 1
    assert incidents[0].occurrence_count == 3


def test_dynamic_planner_generates_parallel_and_verify_steps():
    intent, steps = create_dynamic_plan_from_tools(
        user_request="Kal Patna airport se 4 logon ke liye Ertiga book karo aur payment link bhejo",
        available_tool_names=["search_vehicles", "calculate_fare", "create_booking", "get_booking_status", "create_payment_link"],
        specialist_slugs=["booking-agent", "payment-agent"],
    )
    assert intent == "booking_workflow"
    keys = [s.step_key for s in steps]
    assert keys == ["s1_search", "s2_fare", "s3_book", "s4_payment"]
    assert steps[0].parallel_group == "pg_discover"
    assert steps[1].parallel_group == "pg_discover"
    assert steps[2].requires_confirmation is True
    assert steps[2].verify_tool_name == "get_booking_status"


@pytest.mark.asyncio
async def test_durable_orchestration_parallel_verify_compensate_and_replay(db_session: AsyncSession):
    tenant = Tenant(name="Orch Cab", slug="orch-cab")
    db_session.add(tenant)
    await db_session.flush()

    agent = Agent(
        tenant_id=tenant.id,
        name="Coordinator",
        slug="coord-42",
        public_slug=f"coord-{uuid4().hex[:8]}",
    )
    db_session.add(agent)
    await db_session.commit()

    executed_order: list[str] = []

    async def mock_exec(step, ctx):
        executed_order.append(step.step_key)
        if step.step_key == "s1_search":
            return {"vehicles": ["Ertiga"], "token": "secret-should-redact"}
        if step.step_key == "s2_fare":
            return {"fare_inr": 2400}
        if step.step_key == "s3_book":
            return {"booking_id": "CAB-1024", "status": "CONFIRMED"}
        if step.step_key == "s3_book_verify":
            return {"booking_id": "CAB-1024", "status": "CONFIRMED"}
        if step.step_key == "s4_payment":
            if ctx.get("fail_payment"):
                return {"error": "Razorpay timeout"}
            return {"payment_link": "https://pay.example.com/CAB-1024"}
        return {"ok": True}

    steps = [
        PlannedStep(step_key="s1_search", step_order=1, title="Search Vehicles", assigned_agent_slug="booking-agent", tool_name="search_vehicles", parallel_group="pg_discover"),
        PlannedStep(step_key="s2_fare", step_order=2, title="Calculate Fare", assigned_agent_slug="booking-agent", tool_name="calculate_fare", parallel_group="pg_discover"),
        PlannedStep(step_key="s3_book", step_order=3, title="Create Booking", assigned_agent_slug="booking-agent", tool_name="create_booking", depends_on=["s1_search", "s2_fare"], requires_confirmation=True, verify_tool_name="get_booking_status"),
        PlannedStep(step_key="s4_payment", step_order=4, title="Generate Payment Link", assigned_agent_slug="payment-agent", tool_name="create_payment_link", depends_on=["s3_book"], compensation_policy="pending_payment"),
    ]

    # 1. Parallel search + fare run, then pauses at s3_book WAITING_APPROVAL
    run = await create_and_run_orchestration(
        db_session,
        tenant_id=tenant.id,
        agent_id=agent.id,
        user_request="Book Ertiga from Patna Airport",
        planned_steps=steps,
        initial_context={"fail_payment": True},
        custom_executor=mock_exec,
    )
    assert run.status == "WAITING_APPROVAL"
    assert set(executed_order) == {"s1_search", "s2_fare"}

    # 2. Approve s3_book -> s3_book runs + verifies, then s4_payment fails -> COMPENSATED (pending_payment)
    run = await resume_orchestration_run(db_session, run=run, approve_waiting=True, custom_executor=mock_exec)
    assert run.status == "COMPENSATED"
    assert run.context_json.get("compensation_applied") == "booking_kept_pending_payment"
    assert "s3_book_verify" in executed_order

    # 3. Recover payment & resume -> completes cleanly without re-running s1/s2/s3
    run.context_json = {**run.context_json, "fail_payment": False}
    await db_session.commit()
    run = await resume_orchestration_run(db_session, run=run, custom_executor=mock_exec)
    assert run.status == "COMPLETED"

    # 4. Run Replay redacts sensitive keys
    replay = await build_run_replay(db_session, run=run)
    assert replay["status"] == "COMPLETED"
    assert len(replay["timeline"]) == 4
    assert "***REDACTED***" in replay["timeline"][0]["output_summary"]
    assert "secret-should-redact" not in replay["timeline"][0]["output_summary"]


def test_deterministic_planner_populates_arguments_and_detects_missing_fields():
    schemas = {
        "search_cabs": {
            "type": "object",
            "required": ["pickup", "drop", "date"],
            "properties": {
                "pickup": {"type": "string"},
                "drop": {"type": "string"},
                "date": {"type": "string"},
                "vehicle_type": {"type": "string"},
                "passengers": {"type": "integer"},
            },
        },
        "calculate_fare": {
            "type": "object",
            "required": ["pickup", "drop"],
            "properties": {
                "pickup": {"type": "string"},
                "drop": {"type": "string"},
            },
        },
        "create_booking": {
            "type": "object",
            "required": ["pickup", "drop", "date", "customer_phone"],
            "properties": {
                "pickup": {"type": "string"},
                "drop": {"type": "string"},
                "date": {"type": "string"},
                "customer_phone": {"type": "string"},
                "fare": {"type": "number"},
            },
        },
        "create_payment_link": {
            "type": "object",
            "required": ["booking_id", "amount"],
            "properties": {
                "booking_id": {"type": "string"},
                "amount": {"type": "number"},
            },
        },
    }
    missing: dict[str, list[str]] = {}
    intent, steps = create_dynamic_plan_from_tools(
        user_request="Book a sedan cab from Noida to IGI Airport tomorrow for 3 passengers",
        available_tool_names=list(schemas.keys()),
        tool_schemas=schemas,
        missing_fields_out=missing,
    )
    assert intent == "booking_workflow"
    by_key = {s.step_key: s for s in steps}
    assert by_key["s1_search"].arguments["pickup"] == "Noida"
    assert by_key["s1_search"].arguments["drop"] == "IGI Airport"
    assert by_key["s1_search"].arguments["date"] == "tomorrow"
    assert by_key["s1_search"].arguments["vehicle_type"] == "sedan"
    assert by_key["s1_search"].arguments["passengers"] == 3
    assert by_key["s3_book"].arguments["fare"] == "$.steps.s2_fare.output.fare"
    assert by_key["s4_payment"].arguments["booking_id"] == "$.steps.s3_book.output.booking_id"
    assert missing == {"s3_book": ["customer_phone"]}
