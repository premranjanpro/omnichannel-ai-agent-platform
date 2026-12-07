from uuid import UUID

import app.autopilot.actions.workflows  # noqa: F401
import httpx
import pytest
from app.autopilot.actions import ACTION_REGISTRY
from app.autopilot.schemas import ActionContext
from app.core.security import create_access_token, hash_password
from app.database.models import Agent, ApiConnection, ApiTool, Flow, Tenant, TenantMembership, User
from app.workflows.flow_engine import execute_flow_graph


@pytest.mark.asyncio
async def test_conditional_branching_compiler_execution_and_visual_replay(client, test_session_factory) -> None:
    async with test_session_factory() as db:
        t = Tenant(name="Branch Co", slug="branch-co", status="active", plan="pro")
        db.add(t)
        await db.flush()
        u = User(
            email="branch@example.com",
            password_hash=hash_password("Pass123!"),
            full_name="Branch Owner",
            is_active=True,
            is_superadmin=False,
        )
        db.add(u)
        await db.flush()
        db.add(TenantMembership(tenant_id=t.id, user_id=u.id, role="owner", allowed_menus_json=["*"]))
        ag = Agent(
            tenant_id=t.id,
            name="Booking Ops",
            slug="booking-ops",
            public_slug="branch-booking-ops",
            industry="cab",
            status="active",
        )
        db.add(ag)
        conn = ApiConnection(
            tenant_id=t.id,
            name="dispatch-api",
            base_url="http://127.0.0.1:9999",
            auth_type="none",
            allow_private_network=True,
            status="active",
        )
        db.add(conn)
        await db.flush()
        tool_quote = ApiTool(
            tenant_id=t.id,
            connection_id=conn.id,
            name="quote_trip",
            description="Quote trip fare",
            http_method="GET",
            path="/quote",
            status="approved",
            risk_level="read",
            parameters_schema={"type": "object", "properties": {"city": {"type": "string", "in": "query"}}, "required": ["city"]},
            example_output_json={"quote_id": "Q1", "estimated_fare": 2500},
        )
        tool_err = ApiTool(
            tenant_id=t.id,
            connection_id=conn.id,
            name="flaky_lookup",
            description="Lookup that may error",
            http_method="GET",
            path="/fail",
            status="approved",
            risk_level="read",
            parameters_schema={"type": "object", "properties": {}},
        )
        db.add(tool_quote)
        db.add(tool_err)
        await db.commit()
        tid, uid, aid, wf_slug = t.id, u.id, ag.id, ag.slug

    def mock_dispatch(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/fail":
            return httpx.Response(500, json={"error": "upstream down"})
        fare = 3500 if request.url.params.get("city") == "vip" else 400
        return httpx.Response(200, json={"quote_id": "Q-99", "estimated_fare": fare})

    transport = httpx.MockTransport(mock_dispatch)

    # 1. Autopilot generate_workflow action compiles conditional branch (estimated_fare >= 2000 -> approval_action)
    async with test_session_factory() as db:
        spec = ACTION_REGISTRY.get("generate_workflow")
        assert spec is not None
        ctx = ActionContext(db=db, tenant_id=tid, actor_user_id=uid, plan_id=tid)
        res = await spec.handler(
            ctx,
            spec.schema(
                name="Quote With High Fare Approval",
                agent_slug=wf_slug,
                tool_sequence=["quote_trip"],
                reply_template="Quote ready for {{city}}: {{step_1_out.estimated_fare}}",
                branches=[
                    {
                        "after_step": 1,
                        "variable": "step_1_out.estimated_fare",
                        "operator": "gte",
                        "value": 2000,
                        "true_outcome": "approval",
                        "true_label": "VIP fare >= 2000",
                    }
                ],
            ),
        )
        await db.commit()
        assert res.status == "applied"
        flow_id = UUID(str(res.applied["flow_id"]))

    # 2. Execute FALSE branch (low fare -> completes immediately without approval pause)
    async with test_session_factory() as db:
        fl = await db.get(Flow, flow_id)
        assert fl is not None
        low_run = await execute_flow_graph(db, flow=fl, initial_state={"city": "standard"}, transport=transport)
        assert low_run.status == "completed"
        cond_steps = [s for s in low_run.steps_trace_json if s.get("type") == "condition"]
        assert len(cond_steps) == 1
        assert cond_steps[0]["matched"] is False
        assert cond_steps[0]["branch_taken"] == "false"

        # 3. Execute TRUE branch (VIP fare >= 2000 -> routes to approval_action and pauses)
        vip_run = await execute_flow_graph(db, flow=fl, initial_state={"city": "vip"}, transport=transport)
        assert vip_run.status == "waiting_approval"
        vip_cond = [s for s in vip_run.steps_trace_json if s.get("type") == "condition"]
        assert vip_cond[0]["matched"] is True
        assert vip_cond[0]["branch_taken"] == "true"

        # 4. Condition expression string (conditionExpr) + end node + error branch routing
        branch_flow = Flow(
            tenant_id=tid,
            agent_id=aid,
            name="Error & Expr Branch Flow",
            is_active=True,
            nodes_json=[
                {"id": "t1", "type": "trigger", "data": {}},
                {"id": "call1", "type": "call_tool", "data": {"tool_name": "flaky_lookup", "on_error": "branch"}},
                {"id": "c1", "type": "condition", "data": {"conditionExpr": 'tier == "gold"'}},
                {"id": "end_gold", "type": "end", "data": {"outcome": "gold_done", "reply": "Gold fallback"}},
                {"id": "end_err", "type": "end", "data": {"outcome": "handled_error", "reply": "Recovered error"}},
            ],
            edges_json=[
                {"id": "e1", "source": "t1", "target": "call1"},
                {"id": "e2", "source": "call1", "target": "end_err", "label": "error"},
                {"id": "e3", "source": "call1", "target": "c1"},
                {"id": "e4", "source": "c1", "target": "end_gold", "label": "true"},
                {"id": "e5", "source": "c1", "target": "end_err", "label": "false"},
            ],
        )
        db.add(branch_flow)
        await db.commit()
        err_run = await execute_flow_graph(db, flow=branch_flow, initial_state={"tier": "gold"}, transport=transport)
        assert err_run.status == "completed"
        assert err_run.state_json.get("flow_outcome") == "handled_error"
        assert err_run.state_json.get("last_reply") == "Recovered error"

        low_run_id = str(low_run.id)

    # 5. Verify Visual Step Replay APIs list & inspect FlowRuns
    token = create_access_token(user_id=uid, email="branch@example.com", tenant_id=tid, is_superadmin=False)
    r_list = await client.get("/api/v1/workflows/runs", headers={"Authorization": f"Bearer {token}"})
    assert r_list.status_code == 200
    runs = r_list.json()
    assert len(runs) >= 3
    assert any(r["flow_run_id"] == low_run_id for r in runs)

    r_detail = await client.get(
        f"/api/v1/workflows/runs/{low_run_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_detail.status_code == 200
    det = r_detail.json()
    assert det["flow_name"] == "Quote With High Fare Approval"
    assert len(det["nodes"]) >= 4
    assert len(det["edges"]) >= 3
    assert any(s.get("type") == "condition" and "duration_ms" in s for s in det["steps_trace"])
