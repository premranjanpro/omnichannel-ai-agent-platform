from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.autopilot.actions import execute_action, register_builtin_actions, undo_registered_action
from app.autopilot.schemas import ActionContext
from app.database.models import (
    Agent,
    AgentDelegationRule,
    ApiConnection,
    ApiTool,
    AuditLog,
    Conversation,
    Flow,
    Tenant,
)
from app.orchestration.context import build_layered_context
from app.orchestration.handoff import HandoffReason, find_alternative_capability, trigger_human_handoff
from app.tools.effects import ToolStatus
from app.workflows.flow_engine import execute_flow_graph
from app.workflows.recovery import recover_stuck_workflow_runs


def test_layered_context_builder_isolates_layers_and_enforces_budgets():
    tenant = SimpleNamespace(
        name="Acme Services",
        industry="services",
        language="en",
        timezone="Asia/Kolkata",
        description="A" * 500,
    )
    caps = [
        {"capability_key": "book_slot", "title": "Book Slot", "mode": "live_api"},
        {"capability_key": "live_stock", "title": "Live Stock", "mode": "unavailable"},
    ]
    history = [SimpleNamespace(role="user", content=f"Turn {i} " + ("x" * 120)) for i in range(15)]

    ctx = build_layered_context(
        tenant=tenant,
        capability_entries=caps,
        history_messages=history,
        tenant_budget=120,
        business_budget=600,
        conversation_budget=500,
        max_turns=10,
    )
    assert len(ctx.tenant_text) <= 120
    assert "LIVE CAPABILITIES" in ctx.business_text
    assert "UNAVAILABLE CAPABILITIES" in ctx.business_text
    assert len(ctx.conversation_messages) <= 10
    assert ctx.char_usage["conversation"] <= 550


@pytest.mark.asyncio
async def test_configure_delegation_action_apply_idempotent_and_undo(test_session_factory):
    register_builtin_actions()
    async with test_session_factory() as db:
        t = Tenant(name="DelegT", slug=f"deleg-{uuid4().hex[:6]}")
        db.add(t)
        await db.flush()
        a1 = Agent(tenant_id=t.id, name="Support", slug="support-assistant", public_slug=f"sup-{uuid4().hex[:6]}")
        a2 = Agent(tenant_id=t.id, name="Booking", slug="booking-specialist", public_slug=f"bk-{uuid4().hex[:6]}")
        db.add_all([a1, a2])
        await db.commit()

        ctx = ActionContext(db=db, tenant_id=t.id, actor_kind="ai_autopilot")
        payload = {
            "rules": [
                {
                    "source_agent_slug": "support-assistant",
                    "target_agent_slug": "booking-specialist",
                    "task_trigger": "Handle live reservations",
                    "max_depth": 2,
                }
            ]
        }
        res = await execute_action(ctx, "configure_delegation", payload, action_key="delegation.init")
        assert res.status == "applied"
        assert len(res.applied["rule_ids"]) == 1

        # Re-applying is idempotent
        again = await execute_action(ctx, "configure_delegation", payload)
        assert again.status == "skipped"

        # Undo removes the created rule
        await undo_registered_action(ctx, "configure_delegation", res.undo or {})
        await db.commit()
        rules = (
            await db.execute(select(AgentDelegationRule).where(AgentDelegationRule.tenant_id == t.id))
        ).scalars().all()
        assert rules == []


@pytest.mark.asyncio
async def test_human_handoff_routing_and_alternative_capability_fallback(test_session_factory):
    async with test_session_factory() as db:
        t = Tenant(name="HandoffT", slug=f"ho-{uuid4().hex[:6]}")
        db.add(t)
        await db.flush()
        ag = Agent(tenant_id=t.id, name="Ag", slug="ag", public_slug=f"ag-{uuid4().hex[:6]}")
        db.add(ag)
        await db.flush()
        conv = Conversation(tenant_id=t.id, agent_id=ag.id, channel="web_public", status="open")
        conn = ApiConnection(tenant_id=t.id, name="Conn", base_url="https://api.example.com")
        db.add_all([conv, conn])
        await db.flush()

        t_primary = ApiTool(
            tenant_id=t.id, connection_id=conn.id, name="quote_primary",
            http_method="GET", path="/quote1", capability_group="fare_quote", status=ToolStatus.APPROVED.value,
        )
        t_backup = ApiTool(
            tenant_id=t.id, connection_id=conn.id, name="quote_backup",
            http_method="GET", path="/quote2", capability_group="fare_quote", status=ToolStatus.APPROVED.value,
        )
        db.add_all([t_primary, t_backup])
        await db.commit()

        alt = await find_alternative_capability(
            db, tenant_id=t.id, failed_tool_name="quote_primary", capability_group="fare_quote"
        )
        assert alt is not None and alt.name == "quote_backup"

        ho = await trigger_human_handoff(
            db,
            tenant_id=t.id,
            conversation=conv,
            reason=HandoffReason.COMPLAINT,
            summary="Customer reported billing discrepancy",
            attempted_steps=[{"tool": "quote_primary", "status": "error"}],
        )
        await db.commit()
        assert conv.status == "human_handoff"
        assert ho["target_role"] == "manager"
        audits = (
            await db.execute(select(AuditLog).where(AuditLog.tenant_id == t.id, AuditLog.action == "orchestration.human_handoff"))
        ).scalars().all()
        assert len(audits) == 1


@pytest.mark.asyncio
async def test_recover_stuck_workflow_runs_resumes_retryable_failure(test_session_factory):
    async with test_session_factory() as db:
        t = Tenant(name="RecT", slug=f"rec-{uuid4().hex[:6]}")
        db.add(t)
        await db.flush()
        ag = Agent(tenant_id=t.id, name="RecAg", slug="rec-ag", public_slug=f"rec-{uuid4().hex[:6]}")
        conn = ApiConnection(tenant_id=t.id, name="RecConn", base_url="https://rec.example.com", allow_private_network=True)
        db.add_all([ag, conn])
        await db.flush()
        tool = ApiTool(
            tenant_id=t.id, connection_id=conn.id, name="fetch_status",
            http_method="GET", path="/status", parameters_schema={"type": "object", "properties": {}},
            risk_level="read", status=ToolStatus.APPROVED.value,
        )
        flow = Flow(
            tenant_id=t.id, agent_id=ag.id, name="Recovery Flow", is_active=True,
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "call_tool", "data": {"tool_name": "fetch_status", "save_as": "st"}},
            ],
            edges_json=[{"source": "n1", "target": "n2"}],
        )
        db.add_all([tool, flow])
        await db.commit()

        # First execution fails with transient 500
        failed_run = await execute_flow_graph(
            db,
            flow=flow,
            initial_state={},
            transport=httpx.MockTransport(lambda req: httpx.Response(500, json={"err": "down"})),
        )
        assert failed_run.status == "failed"

        # Recovery worker resumes it when upstream recovers
        recovered = await recover_stuck_workflow_runs(
            db,
            tenant_id=t.id,
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True})),
        )
        assert len(recovered) == 1
        assert recovered[0]["status"] == "completed"
