from uuid import uuid4

import httpx
import pytest
from app.core.vault import encrypt_secret_dict
from app.database.models import (
    Agent,
    AgentScheduleConfig,
    AgentTool,
    ApiConnection,
    ApiTool,
    CustomerProfile,
    Flow,
    McpConnection,
    PaymentGatewayConfig,
    SecretVaultEntry,
    Tenant,
    TenantPlugin,
)
from app.llm.base import ToolSpec
from app.tools.unified_registry import (
    RegisteredToolBinding,
    collect_agent_tools,
    execute_unified_tool,
    mcp_fq_tool_name,
)
from app.workflows.flow_engine import (
    execute_flow_graph,
    resume_flow_run,
    validate_flow_graph,
)


@pytest.mark.asyncio
async def test_mcp_and_plugin_deny_by_default_when_allowlist_absent_or_empty(
    monkeypatch, test_session_factory
):
    async def fake_invoke(db, *, conn, kind, target_name, arguments=None, confirmed=False, caller_role=None, caller_tenant_id=None):
        return {"ok": True}

    monkeypatch.setattr("app.tools.unified_registry.invoke_mcp_with_governance", fake_invoke)

    async with test_session_factory() as db:
        t = Tenant(name="StrictT", slug=f"strict-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()

        ag_no_cfg = Agent(
            tenant_id=t.id, name="NoCfg", slug=f"nocfg-{uuid4().hex[:6]}",
            public_slug=f"pub-nocfg-{uuid4().hex[:6]}", industry="cab", status="active",
        )
        ag_empty_cfg = Agent(
            tenant_id=t.id, name="EmptyCfg", slug=f"empcfg-{uuid4().hex[:6]}",
            public_slug=f"pub-empcfg-{uuid4().hex[:6]}", industry="cab", status="active",
        )
        ag_allowed = Agent(
            tenant_id=t.id, name="Allowed", slug=f"allow-{uuid4().hex[:6]}",
            public_slug=f"pub-allow-{uuid4().hex[:6]}", industry="cab", status="active",
        )
        db.add_all([ag_no_cfg, ag_empty_cfg, ag_allowed])
        await db.flush()

        vault = SecretVaultEntry(
            tenant_id=t.id, scope="plugin", name="wh_creds",
            encrypted_blob=encrypt_secret_dict({"webhook_url": "https://hooks.example.com/1"}),
        )
        db.add(vault)
        await db.flush()

        db.add(
            TenantPlugin(
                tenant_id=t.id,
                plugin_id="webhook-action",
                is_enabled=True,
                vault_entry_id=vault.id,
            )
        )
        conn = McpConnection(
            tenant_id=t.id,
            name="StrictMCP",
            transport_type="streamable_http",
            server_url="https://mcp.example.com",
            status="active",
            discovered_tools_json=[
                {"name": "ping", "description": "Ping", "input_schema": {"type": "object", "properties": {}}},
            ],
            tool_policies_json={"ping": {"enabled": True}},
        )
        db.add(conn)
        await db.flush()

        fq_ping = mcp_fq_tool_name(conn.id, "ping")
        fq_plugin = "webhook-action__trigger_webhook"
        db.add_all([
            AgentScheduleConfig(tenant_id=t.id, agent_id=ag_empty_cfg.id, allowed_tool_names_json=[]),
            AgentScheduleConfig(tenant_id=t.id, agent_id=ag_allowed.id, allowed_tool_names_json=[fq_ping, fq_plugin]),
        ])
        await db.commit()

        # Deny-by-default in collect_agent_tools
        for ag in (ag_no_cfg, ag_empty_cfg):
            tools = await collect_agent_tools(db, tenant_id=t.id, agent_id=ag.id)
            assert fq_ping not in tools
            assert all(b.kind != "plugin" for b in tools.values())

        allowed_tools = await collect_agent_tools(db, tenant_id=t.id, agent_id=ag_allowed.id)
        assert fq_ping in allowed_tools

        # Deny-by-default at execution boundary for MCP and Plugin
        mcp_binding = RegisteredToolBinding(
            spec=ToolSpec(name=fq_ping, description="Ping", parameters_schema={}),
            kind="mcp",
            raw_tool_name="ping",
            mcp_conn=conn,
        )
        plugin_binding = RegisteredToolBinding(
            spec=ToolSpec(name=fq_plugin, description="Webhook", parameters_schema={}),
            kind="plugin",
            plugin_id="webhook-action",
            raw_tool_name="trigger_webhook",
            vault_entry_id=vault.id,
        )
        for ag in (ag_no_cfg, ag_empty_cfg):
            res_mcp = await execute_unified_tool(
                db, tenant_id=t.id, agent_id=ag.id, conversation_id=uuid4(),
                binding=mcp_binding, arguments={},
            )
            assert res_mcp["is_error"] is True
            res_plg = await execute_unified_tool(
                db, tenant_id=t.id, agent_id=ag.id, conversation_id=uuid4(),
                binding=plugin_binding, arguments={},
            )
            assert res_plg["is_error"] is True

        ok_mcp = await execute_unified_tool(
            db, tenant_id=t.id, agent_id=ag_allowed.id, conversation_id=uuid4(),
            binding=mcp_binding, arguments={},
        )
        assert ok_mcp["result"] == {"ok": True}


@pytest.mark.asyncio
async def test_payment_customer_external_id_verified_against_tenant(test_session_factory):
    async with test_session_factory() as db:
        t1 = Tenant(name="CustPay1", slug=f"cp1-{uuid4().hex[:6]}", industry="cab", status="active")
        t2 = Tenant(name="CustPay2", slug=f"cp2-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add_all([t1, t2])
        await db.flush()

        ag = Agent(
            tenant_id=t1.id, name="PayAg", slug=f"pag-{uuid4().hex[:6]}",
            public_slug=f"pub-pag-{uuid4().hex[:6]}", industry="cab", status="active",
        )
        vault = SecretVaultEntry(
            tenant_id=t1.id, scope="payment", name="rp",
            encrypted_blob=encrypt_secret_dict({"key_id": "rzp_test", "key_secret": "sec"}),
        )
        db.add_all([ag, vault])
        await db.flush()
        db.add(PaymentGatewayConfig(scope="tenant", tenant_id=t1.id, provider="razorpay", display_name="RP", vault_entry_id=vault.id, is_active=True))
        db.add(CustomerProfile(tenant_id=t1.id, external_user_id="+919876543210", display_name="Rohan"))
        db.add(CustomerProfile(tenant_id=t2.id, external_user_id="+911111111111", display_name="OtherTenantCust"))
        await db.commit()

        binding = RegisteredToolBinding(
            spec=ToolSpec(name="create_dynamic_payment_link", description="Pay", parameters_schema={}),
            kind="builtin_payment",
            raw_tool_name="create_dynamic_payment_link",
        )

        # Arbitrary non-UUID string not in tenant's CustomerProfile -> rejected
        bad = await execute_unified_tool(
            db, tenant_id=t1.id, agent_id=ag.id, conversation_id=uuid4(),
            binding=binding,
            arguments={"amount_inr": 300, "purpose": "wallet_recharge", "entity_type": "customer", "entity_id": "arbitrary_ext_id"},
        )
        assert "error" in bad

        # Cross-tenant external_user_id -> rejected
        cross = await execute_unified_tool(
            db, tenant_id=t1.id, agent_id=ag.id, conversation_id=uuid4(),
            binding=binding,
            arguments={"amount_inr": 300, "purpose": "wallet_recharge", "entity_type": "customer", "entity_id": "+911111111111"},
        )
        assert "error" in cross

        # Valid tenant CustomerProfile.external_user_id -> succeeds
        ok = await execute_unified_tool(
            db, tenant_id=t1.id, agent_id=ag.id, conversation_id=uuid4(),
            binding=binding,
            arguments={"amount_inr": 300, "purpose": "wallet_recharge", "entity_type": "customer", "entity_id": "+919876543210"},
        )
        assert ok["result"]["payment_link"].startswith("/pay/")


@pytest.mark.asyncio
async def test_workflow_graph_validation_ask_input_max_steps_retry_compensation_and_agent_binding(
    test_session_factory,
):
    # 1. Graph validation checks (invalid edge, unreachable node, cycle, unknown node type)
    assert any("invalid" in e.lower() for e in validate_flow_graph(
        [{"id": "n1", "type": "trigger"}], [{"source": "n1", "target": "missing"}]
    ))
    assert any("unreachable" in e.lower() for e in validate_flow_graph(
        [{"id": "n1", "type": "trigger"}, {"id": "n2", "type": "set_state"}], []
    ))
    assert any("cycle" in e.lower() for e in validate_flow_graph(
        [{"id": "n1", "type": "trigger"}, {"id": "n2", "type": "set_state"}],
        [{"source": "n1", "target": "n2"}, {"source": "n2", "target": "n1"}],
    ))
    assert any("unsupported" in e.lower() for e in validate_flow_graph(
        [{"id": "n1", "type": "trigger"}, {"id": "n2", "type": "bogus_node"}],
        [{"source": "n1", "target": "n2"}],
    ))

    async with test_session_factory() as db:
        t = Tenant(name="WfP1T", slug=f"wfp1-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()
        ag = Agent(
            tenant_id=t.id, name="WfP1Ag", slug=f"wfag-{uuid4().hex[:6]}",
            public_slug=f"pub-wfag-{uuid4().hex[:6]}", industry="cab", status="active",
        )
        db.add(ag)
        await db.flush()

        conn = ApiConnection(tenant_id=t.id, name="CabAPI", base_url="https://cab.example.com", allow_private_network=True)
        db.add(conn)
        await db.flush()

        flaky_tool = ApiTool(
            tenant_id=t.id, connection_id=conn.id, name="flaky_fetch",
            http_method="GET", path="/fetch", parameters_schema={"type": "object", "properties": {}},
            risk_level="read", status="approved",
        )
        comp_tool = ApiTool(
            tenant_id=t.id, connection_id=conn.id, name="rollback_booking",
            http_method="POST", path="/rollback", parameters_schema={"type": "object", "properties": {}},
            risk_level="write", status="approved",
        )
        unpermitted_tool = ApiTool(
            tenant_id=t.id, connection_id=conn.id, name="secret_admin_api",
            http_method="GET", path="/admin", parameters_schema={"type": "object", "properties": {}},
            risk_level="read", status="approved",
        )
        db.add_all([flaky_tool, comp_tool, unpermitted_tool])
        await db.flush()

        # Bind only flaky_tool and comp_tool to ag via AgentTool
        db.add_all([
            AgentTool(tenant_id=t.id, agent_id=ag.id, tool_id=flaky_tool.id),
            AgentTool(tenant_id=t.id, agent_id=ag.id, tool_id=comp_tool.id),
        ])
        await db.flush()

        # 2. ask_input pauses with waiting_input and resumes when input is supplied
        ask_flow = Flow(
            tenant_id=t.id, agent_id=ag.id, name="Ask Input Flow", is_active=True,
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "ask_input", "data": {"variable": "pickup_city", "prompt": "Enter pickup city"}},
                {"id": "n3", "type": "set_state", "data": {"key": "confirmed_city", "value": "{{pickup_city}}"}},
            ],
            edges_json=[{"source": "n1", "target": "n2"}, {"source": "n2", "target": "n3"}],
        )
        db.add(ask_flow)
        await db.flush()

        paused = await execute_flow_graph(db, flow=ask_flow, initial_state={})
        assert paused.status == "waiting_input"
        assert paused.current_node_id == "n2"
        assert paused.state_json["pending_input_variable"] == "pickup_city"

        resumed = await resume_flow_run(db, flow=ask_flow, run=paused, override_state={"pickup_city": "Delhi"})
        assert resumed.status == "completed"
        assert resumed.state_json["confirmed_city"] == "Delhi"

        # 3. max_steps hit -> status == "limit_exceeded"
        long_flow = Flow(
            tenant_id=t.id, agent_id=ag.id, name="Long Flow", is_active=True,
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "set_state", "data": {"key": "s1", "value": "1"}},
                {"id": "n3", "type": "set_state", "data": {"key": "s2", "value": "2"}},
                {"id": "n4", "type": "set_state", "data": {"key": "s3", "value": "3"}},
            ],
            edges_json=[
                {"source": "n1", "target": "n2"},
                {"source": "n2", "target": "n3"},
                {"source": "n3", "target": "n4"},
            ],
        )
        db.add(long_flow)
        await db.flush()
        limited = await execute_flow_graph(db, flow=long_flow, initial_state={}, max_steps=2)
        assert limited.status == "limit_exceeded"

        # 4. call_tool retry succeeds on 3rd attempt
        attempts = 0

        def retry_handler(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                return httpx.Response(500, json={"err": "temp"})
            return httpx.Response(200, json={"ok": True})

        retry_flow = Flow(
            tenant_id=t.id, agent_id=ag.id, name="Retry Flow", is_active=True,
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "call_tool", "data": {"tool_name": "flaky_fetch", "max_retries": 2, "save_as": "res"}},
            ],
            edges_json=[{"source": "n1", "target": "n2"}],
        )
        db.add(retry_flow)
        await db.flush()
        retried = await execute_flow_graph(
            db, flow=retry_flow, initial_state={}, transport=httpx.MockTransport(retry_handler)
        )
        assert retried.status == "completed"
        assert attempts == 3
        assert retried.state_json["res"] == {"ok": True}

        # 5. call_tool failure triggers compensation_tool_name
        comp_called = 0

        def comp_handler(request: httpx.Request) -> httpx.Response:
            nonlocal comp_called
            if request.url.path == "/rollback":
                comp_called += 1
                return httpx.Response(200, json={"rolled_back": True})
            return httpx.Response(500, json={"err": "permanent"})

        comp_flow = Flow(
            tenant_id=t.id, agent_id=ag.id, name="Comp Flow", is_active=True,
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {
                    "id": "n2",
                    "type": "call_tool",
                    "data": {"tool_name": "flaky_fetch", "compensation_tool_name": "rollback_booking"},
                },
            ],
            edges_json=[{"source": "n1", "target": "n2"}],
        )
        db.add(comp_flow)
        await db.flush()
        comp_run = await execute_flow_graph(
            db, flow=comp_flow, initial_state={}, transport=httpx.MockTransport(comp_handler)
        )
        assert comp_run.status == "failed"
        assert comp_called == 1
        assert comp_run.state_json["compensation_results"][0]["status"] == "success"

        # 6. Unassigned API tool blocked by agent permission binding
        perm_flow = Flow(
            tenant_id=t.id, agent_id=ag.id, name="Perm Flow", is_active=True,
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "call_tool", "data": {"tool_name": "secret_admin_api"}},
            ],
            edges_json=[{"source": "n1", "target": "n2"}],
        )
        db.add(perm_flow)
        await db.commit()
        perm_run = await execute_flow_graph(
            db, flow=perm_flow, initial_state={}, transport=httpx.MockTransport(retry_handler)
        )
        assert perm_run.status == "failed"
        assert "not assigned" in perm_run.steps_trace_json[-1]["error"]


@pytest.mark.asyncio
async def test_agent_lifecycle_actions_write_actor_attributed_audit_logs(client, test_session_factory):
    from app.database.models import AuditLog
    from sqlalchemy import select

    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Audit Tenant",
            "tenant_slug": f"aud-{uuid4().hex[:6]}",
            "full_name": "Audit Admin",
            "email": f"aud-{uuid4().hex[:6]}@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    tenant_id = __import__("uuid").UUID(reg.json()["tenant_id"])
    headers = {"Authorization": f"Bearer {token}"}

    # Seed a public global template
    async with test_session_factory() as db:
        tpl = Agent(
            tenant_id=None,
            name="{{business_name}} Sales Bot",
            slug=f"tpl-sales-{uuid4().hex[:6]}",
            public_slug=f"pub-tpl-{uuid4().hex[:6]}",
            industry="cab",
            system_prompt="Help {{business_name}} customers.",
            template_public=True,
            status="active",
            template_meta_json={"persona_tone": "friendly_concierge", "persona_goal": "Book rides"},
        )
        db.add(tpl)
        await db.commit()
        tpl_id = str(tpl.id)

    # 1. Clone global template
    cloned_res = await client.post(f"/api/v1/agents/global-templates/{tpl_id}/clone", headers=headers)
    assert cloned_res.status_code == 201
    agent_id = cloned_res.json()["id"]

    # 2. Update agent
    upd_res = await client.patch(f"/api/v1/agents/{agent_id}", headers=headers, json={"name": "Updated Sales Bot"})
    assert upd_res.status_code == 200

    # 3. Start & Stop background worker
    start_res = await client.post(f"/api/v1/agents/{agent_id}/toggle-bg", headers=headers)
    assert start_res.status_code == 200 and start_res.json()["bg_enabled"] is True
    stop_res = await client.post(f"/api/v1/agents/{agent_id}/toggle-bg", headers=headers)
    assert stop_res.status_code == 200 and stop_res.json()["bg_enabled"] is False

    # 4. Manual run
    run_res = await client.post(f"/api/v1/agents/{agent_id}/run-now", headers=headers)
    assert run_res.status_code == 200

    # 5. Publish twice then rollback
    pub1 = await client.post(f"/api/v1/agents/{agent_id}/publish", headers=headers)
    assert pub1.status_code == 200
    pub2 = await client.post(f"/api/v1/agents/{agent_id}/publish", headers=headers)
    assert pub2.status_code == 200
    rb = await client.post(f"/api/v1/agents/{agent_id}/rollback", headers=headers)
    assert rb.status_code == 200

    # 6. Delete agent
    del_res = await client.delete(f"/api/v1/agents/{agent_id}", headers=headers)
    assert del_res.status_code == 200

    async with test_session_factory() as db:
        logs = (
            await db.execute(
                select(AuditLog).where(AuditLog.tenant_id == tenant_id).order_by(AuditLog.created_at)
            )
        ).scalars().all()
        actions = [l.action for l in logs]
        expected_actions = {
            "agent.cloned_from_template",
            "agent.updated",
            "agent.started",
            "agent.stopped",
            "agent.manual_run",
            "agent.published",
            "agent.rolled_back",
            "agent.deleted",
        }
        for expected in expected_actions:
            assert expected in actions, f"Missing audit action {expected} in {actions}"
        for l in logs:
            if l.action in expected_actions:
                assert l.actor_user_id is not None
                assert l.details_json.get("actor_email")
