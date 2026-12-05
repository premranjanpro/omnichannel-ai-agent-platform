from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database.models import Agent, Base, Tenant
from app.orchestration.planner import (
    PlannedStep,
    create_and_run_orchestration,
    resolve_step_inputs,
    resume_orchestration_run,
    validate_execution_plan,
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


def test_phase4_dag_cycle_and_unknown_tool_validation():
    cyclic = [
        PlannedStep(step_key="a", step_order=1, title="A", depends_on=["b"]),
        PlannedStep(step_key="b", step_order=2, title="B", depends_on=["a"]),
    ]
    with pytest.raises(ValueError, match="Cycle"):
        validate_execution_plan(cyclic)

    bad_tool = [
        PlannedStep(step_key="a", step_order=1, title="A", tool_name="evil_unregistered_tool"),
    ]
    with pytest.raises(ValueError, match="unauthorized"):
        validate_execution_plan(bad_tool, allowed_tool_names={"search_cabs"})


def test_phase4_jsonpath_mapping():
    ctx = {"s1_search": {"cab_id": "CAB-88", "fare": 2400}}
    resolved = resolve_step_inputs({"cab": "$.s1_search.cab_id", "static": "ok"}, ctx)
    assert resolved == {"cab": "CAB-88", "static": "ok"}


@pytest.mark.asyncio
async def test_phase4_conditions_real_compensation_and_rejection(db_session: AsyncSession):
    tenant = Tenant(name="Orch4", slug="orch-4")
    db_session.add(tenant)
    await db_session.flush()
    agent = Agent(tenant_id=tenant.id, name="Coord4", slug="coord4", public_slug=f"c4-{uuid4().hex[:8]}")
    db_session.add(agent)
    await db_session.commit()

    seen_tools: list[str] = []

    async def mock_exec(step, ctx):
        seen_tools.append(f"{step.step_key}:{step.tool_name}")
        if step.step_key == "s1_hold":
            return {"hold_id": "H-500", "fare": 1200}
        if step.step_key == "s2_pay":
            return {"error": "Gateway down"}
        if step.step_key == "s2_pay_compensate":
            return {"released": True}
        return {"ok": True}

    steps = [
        PlannedStep(step_key="s1_hold", step_order=1, title="Hold Cab", tool_name="hold_cab"),
        PlannedStep(
            step_key="s_vip",
            step_order=2,
            title="VIP Discount",
            tool_name="apply_vip",
            depends_on=["s1_hold"],
            condition={"variable": "$.s1_hold.fare", "operator": "gt", "value": 5000},
        ),
        PlannedStep(
            step_key="s2_pay",
            step_order=3,
            title="Pay",
            tool_name="charge_card",
            depends_on=["s1_hold"],
            compensation_tool_name="release_hold",
        ),
    ]

    run = await create_and_run_orchestration(
        db_session,
        tenant_id=tenant.id,
        agent_id=agent.id,
        user_request="Hold cab and pay",
        planned_steps=steps,
        custom_executor=mock_exec,
    )
    assert run.status == "COMPENSATED"
    assert run.context_json["compensation_applied"] == "executed:release_hold"
    assert "s_vip:apply_vip" not in seen_tools  # condition fare > 5000 was False -> skipped
    assert "s2_pay_compensate:release_hold" in seen_tools

    # Test human rejection transitions WAITING_APPROVAL -> CANCELLED
    w_steps = [
        PlannedStep(step_key="w1", step_order=1, title="Confirm Cancel", tool_name="cancel_booking", requires_confirmation=True),
    ]
    w_run = await create_and_run_orchestration(
        db_session,
        tenant_id=tenant.id,
        agent_id=agent.id,
        user_request="Cancel booking",
        planned_steps=w_steps,
        custom_executor=mock_exec,
    )
    assert w_run.status == "WAITING_APPROVAL"
    cancelled = await resume_orchestration_run(db_session, run=w_run, reject_waiting=True, custom_executor=mock_exec)
    assert cancelled.status == "CANCELLED"
