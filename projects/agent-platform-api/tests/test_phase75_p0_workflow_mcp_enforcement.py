from uuid import uuid4

import pytest
from app.database.models import Agent, AgentScheduleConfig, Flow, FlowRun, McpConnection, Tenant
from app.llm.base import ToolSpec
from app.tools.unified_registry import (
    RegisteredToolBinding,
    collect_agent_tools,
    execute_unified_tool,
    mcp_fq_tool_name,
)


@pytest.mark.asyncio
async def test_workflow_tool_executes_real_flow_run_and_nodes(test_session_factory):
    async with test_session_factory() as db:
        t = Tenant(name="WfExecT", slug=f"wfexec-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()
        ag = Agent(
            tenant_id=t.id,
            name="WfAgent",
            slug=f"wfa-{uuid4().hex[:6]}",
            public_slug=f"pub-wfa-{uuid4().hex[:6]}",
            industry="cab",
            llm_provider="mock",
            llm_model="mock-fast",
            status="active",
        )
        db.add(ag)
        await db.flush()
        flow = Flow(
            tenant_id=t.id,
            agent_id=ag.id,
            name="Booking Intake Flow",
            description="Sets booking flag and replies",
            is_active=True,
            audience_role="all",
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "set_state", "data": {"key": "intake_done", "value": "yes"}},
                {"id": "n3", "type": "ai_reply", "data": {"template": "Intake complete for {{input_text}}"}},
            ],
            edges_json=[
                {"id": "e1", "source": "n1", "target": "n2"},
                {"id": "e2", "source": "n2", "target": "n3"},
            ],
        )
        db.add(flow)
        await db.commit()

        bindings = await collect_agent_tools(
            db, tenant_id=t.id, agent_id=ag.id, include_workflows=True
        )
        wf_key = f"workflow__{flow.id.hex[:8]}"
        assert wf_key in bindings

        out = await execute_unified_tool(
            db,
            tenant_id=t.id,
            agent_id=ag.id,
            conversation_id=uuid4(),
            binding=bindings[wf_key],
            arguments={"input_text": "Noida to Airport"},
        )
        assert out["status"] == "completed"
        assert out["steps_executed"] >= 2
        assert out["state"]["input_text"] == "Noida to Airport"
        assert out["state"]["intake_done"] == "yes"
        assert "Intake complete for Noida to Airport" in out["state"]["last_reply"]
        run = await db.get(FlowRun, out["flow_run_id"] if isinstance(out["flow_run_id"], type(flow.id)) else __import__("uuid").UUID(out["flow_run_id"]))
        assert run is not None and run.status == "completed"


@pytest.mark.asyncio
async def test_mcp_agent_allowlist_role_and_tenant_boundary_enforcement(monkeypatch, test_session_factory):
    captured_calls: list[dict] = []

    async def fake_invoke(db, *, conn, kind, target_name, arguments=None, confirmed=False, caller_role=None, caller_tenant_id=None):
        captured_calls.append(
            {
                "conn_id": str(conn.id),
                "target": target_name,
                "caller_role": caller_role,
                "caller_tenant_id": str(caller_tenant_id) if caller_tenant_id else None,
            }
        )
        return {"ok": True}

    monkeypatch.setattr("app.tools.unified_registry.invoke_mcp_with_governance", fake_invoke)

    async with test_session_factory() as db:
        t1 = Tenant(name="McpT1", slug=f"mcpt1-{uuid4().hex[:6]}", industry="cab", status="active")
        t2 = Tenant(name="McpT2", slug=f"mcpt2-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add_all([t1, t2])
        await db.flush()
        ag_allowed = Agent(
            tenant_id=t1.id, name="AllowedAg", slug=f"ag1-{uuid4().hex[:6]}",
            public_slug=f"pub-ag1-{uuid4().hex[:6]}", industry="cab", status="active",
        )
        ag_denied = Agent(
            tenant_id=t1.id, name="DeniedAg", slug=f"ag2-{uuid4().hex[:6]}",
            public_slug=f"pub-ag2-{uuid4().hex[:6]}", industry="cab", status="active",
        )
        db.add_all([ag_allowed, ag_denied])
        await db.flush()

        conn = McpConnection(
            tenant_id=t1.id,
            name="BookingMCP",
            transport_type="streamable_http",
            server_url="https://mcp.example.com",
            status="active",
            discovered_tools_json=[
                {"name": "book_slot", "description": "Book", "input_schema": {"type": "object", "properties": {}}},
                {"name": "admin_audit", "description": "Audit", "input_schema": {"type": "object", "properties": {}}},
            ],
            tool_policies_json={
                "book_slot": {"enabled": True, "allowed_agents": [str(ag_allowed.id)], "allowed_roles": ["operator", "customer"]},
                "admin_audit": {"enabled": True, "allowed_roles": ["admin"]},
            },
        )
        db.add(conn)
        await db.flush()

        fq_book = mcp_fq_tool_name(conn.id, "book_slot")
        db.add(AgentScheduleConfig(tenant_id=t1.id, agent_id=ag_allowed.id, allowed_tool_names_json=[fq_book]))
        await db.commit()

        # 1. ag_allowed gets book_slot (as customer), ag_denied does NOT
        b_ok = await collect_agent_tools(db, tenant_id=t1.id, agent_id=ag_allowed.id, audience_role="customer")
        b_no = await collect_agent_tools(db, tenant_id=t1.id, agent_id=ag_denied.id, audience_role="customer")
        assert fq_book in b_ok
        assert fq_book not in b_no
        assert mcp_fq_tool_name(conn.id, "admin_audit") not in b_ok

        # 2. Execution forwards caller_role + caller_tenant_id
        res = await execute_unified_tool(
            db,
            tenant_id=t1.id,
            agent_id=ag_allowed.id,
            conversation_id=uuid4(),
            binding=b_ok[fq_book],
            arguments={},
            caller_role="customer",
        )
        assert res["result"] == {"ok": True}
        assert captured_calls[-1]["caller_role"] == "customer"
        assert captured_calls[-1]["caller_tenant_id"] == str(t1.id)

        # 3. Cross-tenant MCP invocation denied at execution boundary
        cross = await execute_unified_tool(
            db,
            tenant_id=t2.id,
            agent_id=ag_allowed.id,
            conversation_id=uuid4(),
            binding=b_ok[fq_book],
            arguments={},
            caller_role="operator",
        )
        assert cross["is_error"] is True
        assert "Cross-tenant" in cross["error"]

        # 4. Agent allowlist enforced at execution boundary
        unauthorized_binding = RegisteredToolBinding(
            spec=ToolSpec(name=mcp_fq_tool_name(conn.id, "admin_audit"), description="Audit", parameters_schema={}),
            kind="mcp",
            raw_tool_name="admin_audit",
            mcp_conn=conn,
        )
        blocked = await execute_unified_tool(
            db,
            tenant_id=t1.id,
            agent_id=ag_allowed.id,
            conversation_id=uuid4(),
            binding=unauthorized_binding,
            arguments={},
            caller_role="admin",
        )
        assert blocked["is_error"] is True
        assert "not authorized" in blocked["error"]


@pytest.mark.asyncio
async def test_flow_call_tool_requires_approval_before_execution(test_session_factory):
    import httpx
    from app.database.models import ApiConnection, ApiTool, ApprovalRequest
    from app.workflows.flow_engine import execute_flow_graph, resume_flow_run

    http_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal http_calls
        http_calls += 1
        return httpx.Response(200, json={"paid": True})

    transport = httpx.MockTransport(handler)

    async with test_session_factory() as db:
        t = Tenant(name="FlowApprT", slug=f"flowappr-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()
        ag = Agent(
            tenant_id=t.id,
            name="FlowApprAg",
            slug=f"fag-{uuid4().hex[:6]}",
            public_slug=f"pub-fag-{uuid4().hex[:6]}",
            industry="cab",
            status="active",
        )
        db.add(ag)
        await db.flush()
        conn = ApiConnection(
            tenant_id=t.id,
            name="PayConn",
            base_url="https://pay.example.com",
            allow_private_network=True,
        )
        db.add(conn)
        await db.flush()
        pay_tool = ApiTool(
            tenant_id=t.id,
            connection_id=conn.id,
            name="process_payment",
            description="Charge customer",
            http_method="POST",
            path="/pay",
            parameters_schema={"type": "object", "properties": {"amount": {"type": "number"}}, "required": ["amount"]},
            risk_level="write_confirm",
            requires_confirmation=True,
            status="approved",
        )
        restricted_tool = ApiTool(
            tenant_id=t.id,
            connection_id=conn.id,
            name="wipe_database",
            description="Restricted",
            http_method="DELETE",
            path="/wipe",
            parameters_schema={"type": "object", "properties": {}},
            risk_level="restricted",
            requires_confirmation=True,
            status="approved",
        )
        db.add_all([pay_tool, restricted_tool])
        await db.flush()

        flow = Flow(
            tenant_id=t.id,
            agent_id=ag.id,
            name="Payment Flow",
            is_active=True,
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "call_tool", "data": {"tool_name": "process_payment", "arguments": {"amount": 500}, "save_as": "pay_res"}},
            ],
            edges_json=[{"id": "e1", "source": "n1", "target": "n2"}],
        )
        restricted_flow = Flow(
            tenant_id=t.id,
            agent_id=ag.id,
            name="Restricted Flow",
            is_active=True,
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "call_tool", "data": {"tool_name": "wipe_database", "arguments": {}}},
            ],
            edges_json=[{"id": "e1", "source": "n1", "target": "n2"}],
        )
        db.add_all([flow, restricted_flow])
        await db.commit()

        # 1. Running payment flow without approval MUST pause, not execute HTTP call
        run = await execute_flow_graph(db, flow=flow, initial_state={}, transport=transport)
        assert run.status == "waiting_approval"
        assert run.current_node_id == "n2"
        assert http_calls == 0
        appr_id = run.state_json["approval_request_id"]
        appr = await db.get(ApprovalRequest, __import__("uuid").UUID(appr_id))
        assert appr is not None and appr.status == "pending"

        # 2. Resuming while still pending must remain waiting_approval and not execute
        still_waiting = await resume_flow_run(db, flow=flow, run=run, transport=transport)
        assert still_waiting.status == "waiting_approval"
        assert http_calls == 0

        # 3. Approving allows resume to execute tool once and complete
        appr.status = "approved"
        await db.commit()
        completed = await resume_flow_run(db, flow=flow, run=still_waiting, transport=transport)
        assert completed.status == "completed"
        assert http_calls == 1
        assert completed.state_json["pay_res"] == {"paid": True}
        await db.refresh(appr)
        assert appr.status == "executed"

        # 4. Rejected approval fails the flow without executing HTTP call
        run_rej = await execute_flow_graph(db, flow=flow, initial_state={}, transport=transport)
        assert run_rej.status == "waiting_approval"
        appr_rej = await db.get(ApprovalRequest, __import__("uuid").UUID(run_rej.state_json["approval_request_id"]))
        assert appr_rej is not None
        appr_rej.status = "rejected"
        await db.commit()
        failed_rej = await resume_flow_run(db, flow=flow, run=run_rej, transport=transport)
        assert failed_rej.status == "failed"
        assert http_calls == 1

        # 5. Restricted tool is blocked and fails immediately
        run_rest = await execute_flow_graph(db, flow=restricted_flow, initial_state={}, transport=transport)
        assert run_rest.status == "failed"
        assert http_calls == 1
