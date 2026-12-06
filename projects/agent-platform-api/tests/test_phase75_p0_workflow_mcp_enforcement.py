from uuid import uuid4

import pytest

from app.database.models import Agent, AgentScheduleConfig, Flow, FlowRun, McpConnection, Tenant
from app.llm.base import ToolSpec
from app.tools.unified_registry import RegisteredToolBinding, collect_agent_tools, execute_unified_tool, mcp_fq_tool_name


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
