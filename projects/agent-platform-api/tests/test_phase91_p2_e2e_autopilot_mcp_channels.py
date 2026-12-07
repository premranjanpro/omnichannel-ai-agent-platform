"""End-to-end P2 integration tests: source-aware MCP binding & workflows, response-schema I/O mapping,
channel onboarding (`prepare_channel`), demo Sales/Support global model + KB binding, and full Autopilot apply -> RAG -> workflow run."""

import json
from uuid import UUID, uuid4

import httpx
import pytest
from app.autopilot.actions import execute_action, register_builtin_actions, undo_registered_action
from app.autopilot.schemas import ActionContext
from app.core.seed import _ensure_sales_and_support_demo_agents
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    AgentScheduleConfig,
    AIModelConfig,
    ApiConnection,
    ApiTool,
    Flow,
    KnowledgeBase,
    McpConnection,
    WhatsAppChannel,
)
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, LLMToolResponse, StreamChunk, ToolSpec
from app.orchestration.runtime import CanonicalMessage, run_agent_turn
from app.tools.effects import ToolStatus
from app.workflows.flow_engine import execute_flow_graph
from sqlalchemy import select


class _E2EBlueprintLLM(LLMProvider):
    provider_name = "static_e2e"

    def __init__(self, payload: dict) -> None:
        self._payload = json.dumps(payload)

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2) -> LLMResponse:
        return LLMResponse(content=self._payload, provider=self.provider_name, model=model, input_tokens=40, output_tokens=80)

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        model: str,
        temperature: float = 0.2,
    ) -> LLMToolResponse:
        return LLMToolResponse(content="OK", provider=self.provider_name, model=model, input_tokens=10, output_tokens=10, tool_calls=[])

    async def stream(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2):
        yield StreamChunk(delta="", done=True)


@pytest.mark.asyncio
async def test_full_autopilot_e2e_kb_mcp_openapi_workflow_and_channels(
    client, test_session_factory, monkeypatch
):
    register_builtin_actions()
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"p2-e2e-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "E2E Owner",
            "tenant_name": "SwiftFreight",
            "tenant_slug": f"swiftfreight-{suffix}",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    # Seed an approved MCP server tool
    async with test_session_factory() as db:
        mcp_conn = McpConnection(
            tenant_id=tenant_id,
            name="Warehouse MCP",
            transport_type="streamable_http",
            server_url="https://mcp.swiftfreight.example/mcp",
            status="active",
            discovered_tools_json=[
                {
                    "name": "dispatch_parcel",
                    "description": "Dispatch parcel from warehouse",
                    "input_schema": {
                        "type": "object",
                        "properties": {"parcel_code": {"type": "string"}},
                        "required": ["parcel_code"],
                    },
                }
            ],
            tool_policies_json={"dispatch_parcel": {"enabled": True, "permission": "write", "status": "approved"}},
        )
        db.add(mcp_conn)
        await db.commit()

    swagger = {
        "openapi": "3.0.0",
        "info": {"title": "SwiftFreight API", "version": "1.0.0"},
        "servers": [{"url": "https://api.swiftfreight.example"}],
        "paths": {
            "/quotes": {
                "get": {
                    "operationId": "quote_freight",
                    "summary": "Calculate freight quote",
                    "parameters": [{"name": "origin", "in": "query", "required": True, "schema": {"type": "string"}}],
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
    }
    bp_payload = {
        "business_name": "SwiftFreight",
        "industry": "logistics",
        "tone": "clear and helpful",
        "languages": ["en"],
        "channels_wanted": ["web_public", "whatsapp"],
        "user_types": [{"role_key": "customer", "display_name": "Customer", "description": "Shipper"}],
        "offerings": [{"name": "Express Cargo", "description": "Next-day freight delivery", "price_hint": "$29"}],
        "rules": [
            {
                "key": "insurance_policy",
                "kind": "policy",
                "text": "Every SwiftFreight shipment includes $500 complimentary transit insurance.",
            }
        ],
        "capabilities": [
            {
                "key": "quote_freight",
                "title": "Quote Freight",
                "description": "Calculate freight quote",
                "mode": "live_api",
                "confidence": 0.9,
                "evidence": [{"kind": "swagger", "ref": "GET /quotes"}],
            }
        ],
        "entities": [],
        "journeys": [],
        "unknowns": [],
    }
    fake_llm = _E2EBlueprintLLM(bp_payload)

    async def _fake_resolve(*_a, **_kw):
        return [(fake_llm, "static-e2e", "global")]

    monkeypatch.setattr("app.llm.structured.resolve_llm_with_failover", _fake_resolve)

    # 1. Compile blueprint & setup plan (includes KB, attach_kb, OpenAPI import+approve, channels web_public + whatsapp)
    bp_res = await client.post(
        "/api/v1/autopilot/blueprint",
        headers=headers,
        json={
            "text": "SwiftFreight delivers express cargo with $500 complimentary transit insurance on web and WhatsApp.",
            "swagger_spec": swagger,
            "api_name": "SwiftFreight API",
        },
    )
    assert bp_res.status_code == 201, bp_res.text
    bp_data = bp_res.json()
    plan_id = bp_data["plan_id"]
    action_types = {a["type"] for a in bp_data["actions"]}
    assert {"create_kb", "create_agent", "attach_kb", "prepare_channel", "import_openapi", "approve_tools"} <= action_types

    # 2. Apply full plan with explicit approval
    app_res = await client.post(
        f"/api/v1/autopilot/plans/{plan_id}/apply",
        headers=headers,
        json={"approve_risky": True},
    )
    assert app_res.status_code == 200, app_res.text
    assert app_res.json()["status"] == "completed"

    # 3. Verify: (a) Agent reads attached KB via RAG, (b) WhatsApp channel stub created, (c) Source-aware MCP+OpenAPI binding,
    #    (d) Explicit response-schema workflow I/O mapping + real HTTP workflow execution
    async with test_session_factory() as db:
        agent = (
            await db.execute(select(Agent).where(Agent.tenant_id == tenant_id, Agent.slug == "support-assistant"))
        ).scalar_one()

        # (a) Real RAG retrieval from Autopilot-created KB
        turn = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=tenant_id,
                agent_id=agent.id,
                text="Does SwiftFreight include transit insurance on shipments?",
                channel="web_public",
                external_user_id="e2e-user-1",
            ),
        )
        assert len(turn.citations) >= 1
        assert any("business_policies.txt" in c["filename"] for c in turn.citations)

        # (b) Channel onboarding created WhatsAppChannel stub
        wa = (
            await db.execute(select(WhatsAppChannel).where(WhatsAppChannel.tenant_id == tenant_id))
        ).scalar_one_or_none()
        assert wa is not None
        assert wa.status == "pending_credentials"

        # (c) Source-aware bind_tools binds BOTH approved OpenAPI tool AND approved MCP tool
        ctx = ActionContext(db=db, tenant_id=tenant_id, dry_run=False)
        bind_res = await execute_action(
            ctx,
            "bind_tools",
            {"agent_slug": "support-assistant", "tool_names": ["quote_freight", "mcp:dispatch_parcel"]},
        )
        assert bind_res.status == "applied"
        assert "quote_freight" in bind_res.applied["bound_tools"]
        assert any("dispatch_parcel" in n for n in bind_res.applied["bound_tools"])
        assert bind_res.applied["bound_sources"]["quote_freight"] == "openapi"
        assert any(v == "mcp" for v in bind_res.applied["bound_sources"].values())

        cfg = (
            await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
        ).scalar_one()
        assert "quote_freight" in cfg.allowed_tool_names_json
        assert any("dispatch_parcel" in n for n in cfg.allowed_tool_names_json)

        # (d) Explicit response-schema I/O mapping (non-*_id field `quote_ref` mapped directly from upstream schema!)
        conn = (
            await db.execute(select(ApiConnection).where(ApiConnection.tenant_id == tenant_id))
        ).scalar_one()
        quote_tool = (
            await db.execute(select(ApiTool).where(ApiTool.tenant_id == tenant_id, ApiTool.name == "quote_freight"))
        ).scalar_one()
        quote_tool.example_output_json = {"quote_ref": "Q-900", "price_usd": 29}

        confirm_tool = ApiTool(
            tenant_id=tenant_id,
            connection_id=conn.id,
            name="confirm_freight",
            description="Confirm freight booking using quote_ref",
            http_method="POST",
            path="/bookings",
            parameters_schema={
                "type": "object",
                "properties": {"quote_ref": {"type": "string"}},
                "required": ["quote_ref"],
            },
            risk_level="write",
            requires_confirmation=False,
            status=ToolStatus.APPROVED.value,
        )
        db.add(confirm_tool)
        await db.commit()
        await execute_action(
            ctx,
            "bind_tools",
            {"agent_slug": "support-assistant", "tool_names": ["confirm_freight"]},
        )
        await db.commit()

        wf_res = await execute_action(
            ctx,
            "generate_workflow",
            {
                "name": "Quote To Confirm Freight",
                "agent_slug": "support-assistant",
                "tool_sequence": ["quote_freight", "confirm_freight", "mcp:dispatch_parcel"],
            },
        )
        assert wf_res.status == "applied"
        flow = await db.get(Flow, UUID(wf_res.applied["flow_id"]))
        assert flow is not None
        tool_nodes = [n for n in flow.nodes_json if n["type"] == "call_tool"]
        assert len(tool_nodes) == 3
        assert tool_nodes[2]["data"]["tool_source"] == "mcp"
        # Step 2 mapped `quote_ref` via explicit response_schema_exact (NOT *_id heuristic!)
        assert tool_nodes[1]["data"]["arguments"]["quote_ref"] == "{{step_1_out.quote_ref}}"
        assert tool_nodes[1]["data"]["io_mappings"][0]["source"] == "response_schema_exact"

        # Execute the first 2 OpenAPI steps of a generated workflow with real MockTransport
        wf2_res = await execute_action(
            ctx,
            "generate_workflow",
            {
                "name": "Quote To Confirm Executable",
                "agent_slug": "support-assistant",
                "tool_sequence": ["quote_freight", "confirm_freight"],
            },
        )
        exec_flow = await db.get(Flow, UUID(wf2_res.applied["flow_id"]))
        await db.commit()

        monkeypatch.setattr(
            "app.tools.executor.resolve_and_pin_url",
            lambda url, **_k: (url, "93.184.216.34", "api.swiftfreight.example"),
        )
        captured_booking_body: dict = {}

        def _http_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/quotes":
                return httpx.Response(200, json={"quote_ref": "Q-900", "price_usd": 29})
            captured_booking_body.update(json.loads(request.content.decode()))
            return httpx.Response(201, json={"booking_id": "BK-777", "quote_ref": "Q-900"})

        run = await execute_flow_graph(
            db,
            flow=exec_flow,
            initial_state={"origin": "DEL"},
            transport=httpx.MockTransport(_http_handler),
        )
        assert run.status == "completed"
        assert captured_booking_body.get("quote_ref") == "Q-900"

        # (e) Undo prepare_channel cleanly removes WhatsApp stub
        undo_res = await undo_registered_action(
            ctx, "prepare_channel", {"channel": "whatsapp", "channel_id": str(wa.id)}
        )
        assert undo_res["reverted"] is True


@pytest.mark.asyncio
async def test_demo_sales_and_support_agents_bind_default_global_model_and_kb(client, test_session_factory):
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"demo-seed-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "Demo Owner",
            "tenant_name": "Demo Studio",
            "tenant_slug": f"demostudio-{suffix}",
        },
    )
    assert reg.status_code == 201
    tenant_id = UUID(reg.json()["tenant_id"])

    async with test_session_factory() as db:
        # Seed a default public global model + a tenant KB
        gmodel = AIModelConfig(
            tenant_id=None,
            display_name="Global Test Model",
            provider="openai",
            model_id="gpt-4o-mini",
            is_default=True,
            is_active=True,
            is_public=True,
        )
        kb = KnowledgeBase(tenant_id=tenant_id, name="Demo Pricing KB", audience_role="customer")
        db.add_all([gmodel, kb])
        await db.flush()

        await _ensure_sales_and_support_demo_agents(db, tenant_id)
        await db.commit()

        sales_ag = (
            await db.execute(select(Agent).where(Agent.public_slug == "sales-executive"))
        ).scalar_one()
        support_ag = (
            await db.execute(select(Agent).where(Agent.public_slug == "support-resolver"))
        ).scalar_one()

        assert sales_ag.model_config_id == gmodel.id
        assert sales_ag.llm_provider == "openai"
        assert support_ag.model_config_id == gmodel.id
        assert support_ag.llm_provider == "openai"

        sales_kbs = (
            await db.execute(select(AgentKnowledgeBase.knowledge_base_id).where(AgentKnowledgeBase.agent_id == sales_ag.id))
        ).scalars().all()
        support_kbs = (
            await db.execute(select(AgentKnowledgeBase.knowledge_base_id).where(AgentKnowledgeBase.agent_id == support_ag.id))
        ).scalars().all()
        assert kb.id in sales_kbs
        assert kb.id in support_kbs
