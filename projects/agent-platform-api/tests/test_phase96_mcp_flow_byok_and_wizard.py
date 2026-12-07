import json
from uuid import UUID

import app.autopilot.actions.agents  # noqa: F401
import app.autopilot.actions.workflows  # noqa: F401
import pytest
from app.autopilot.actions import ACTION_REGISTRY
from app.autopilot.schemas import ActionContext
from app.core.security import create_access_token, hash_password
from app.core.vault import encrypt_secret_dict
from app.database.models import (
    Agent,
    AIModelConfig,
    Flow,
    McpConnection,
    SecretVaultEntry,
    Tenant,
    TenantMembership,
    User,
)
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, StreamChunk
from app.workflows.flow_engine import execute_flow_graph


class _StaticBpLLM(LLMProvider):
    provider_name = "static_wizard_test"

    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload)

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2) -> LLMResponse:
        return LLMResponse(
            content=self._raw,
            provider=self.provider_name,
            model=model,
            input_tokens=20,
            output_tokens=40,
        )

    async def stream(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2):
        yield StreamChunk(delta=self._raw, done=True, input_tokens=20, output_tokens=40)


@pytest.mark.asyncio
async def test_mcp_tool_execution_in_flow_and_byok_autopilot_wizard(
    client, test_session_factory, monkeypatch
) -> None:
    async with test_session_factory() as db:
        t = Tenant(name="Live Wizard Biz", slug="live-wiz", status="active", plan="pro")
        db.add(t)
        await db.flush()
        u = User(
            email="founder@livewiz.com",
            password_hash=hash_password("Pass123!"),
            full_name="Founder",
            is_active=True,
            is_superadmin=False,
        )
        db.add(u)
        await db.flush()
        db.add(TenantMembership(tenant_id=t.id, user_id=u.id, role="owner", allowed_menus_json=["*"]))

        vault = SecretVaultEntry(
            tenant_id=t.id,
            scope="model",
            name="groq-byok-key",
            encrypted_blob=encrypt_secret_dict({"api_key": "sk-byok-dummy"}),
        )
        db.add(vault)
        await db.flush()
        byok = AIModelConfig(
            tenant_id=t.id,
            display_name="Tenant Groq Llama",
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            base_url="https://api.groq.com/openai/v1",
            vault_entry_id=vault.id,
            is_active=True,
            is_default=True,
        )
        db.add(byok)

        ag = Agent(
            tenant_id=t.id,
            name="MCP Runner",
            slug="mcp-runner",
            public_slug="live-wiz-mcp-runner",
            industry="general",
            status="active",
        )
        db.add(ag)

        mcp_conn = McpConnection(
            tenant_id=t.id,
            name="crm-mcp",
            server_url="http://127.0.0.1:9111/mcp",
            transport_type="http",
            status="active",
            discovered_tools_json=[
                {"name": "lookup_order", "description": "Fetch live order", "input_schema": {"type": "object"}},
                {"name": "draft_refund", "description": "Pending tool", "input_schema": {"type": "object"}},
            ],
            tool_policies_json={
                "lookup_order": {"status": "approved", "enabled": True, "permission": "read"},
                "draft_refund": {"status": "pending_review", "enabled": True, "permission": "write"},
            },
        )
        db.add(mcp_conn)
        await db.commit()
        tid, uid, aid = t.id, u.id, ag.id

    async def _fake_mcp_call(server_url: str, *, tool_name: str, arguments: dict, **kwargs) -> dict:
        return {"is_error": False, "structuredContent": {"order_id": arguments.get("order_id"), "status": "dispatched"}}

    monkeypatch.setattr("app.mcp.hub.call_mcp_tool_http", _fake_mcp_call)

    # 1. Execute FlowRun containing MCP tool node (approved passes, pending_review blocked)
    async with test_session_factory() as db:
        fl_ok = Flow(
            tenant_id=tid,
            agent_id=aid,
            name="MCP Approved Flow",
            is_active=True,
            nodes_json=[
                {"id": "t1", "type": "trigger", "data": {}},
                {
                    "id": "m1",
                    "type": "call_tool",
                    "data": {
                        "tool_name": "lookup_order",
                        "tool_source": "mcp",
                        "arguments": {"order_id": "{{order_id}}"},
                        "save_as": "step_1_out",
                    },
                },
                {"id": "e1", "type": "end", "data": {"outcome": "done", "reply": "Order: {{step_1_out.status}}"}},
            ],
            edges_json=[
                {"id": "edge1", "source": "t1", "target": "m1"},
                {"id": "edge2", "source": "m1", "target": "e1"},
            ],
        )
        fl_pending = Flow(
            tenant_id=tid,
            agent_id=aid,
            name="MCP Pending Blocked Flow",
            is_active=True,
            nodes_json=[
                {"id": "t1", "type": "trigger", "data": {}},
                {"id": "m1", "type": "call_tool", "data": {"tool_name": "draft_refund", "tool_source": "mcp"}},
                {"id": "e1", "type": "end", "data": {"outcome": "done"}},
            ],
            edges_json=[
                {"id": "edge1", "source": "t1", "target": "m1"},
                {"id": "edge2", "source": "m1", "target": "e1"},
            ],
        )
        db.add(fl_ok)
        db.add(fl_pending)
        await db.flush()

        run_ok = await execute_flow_graph(db, flow=fl_ok, initial_state={"order_id": "ORD-77"})
        assert run_ok.status == "completed"
        assert run_ok.state_json.get("step_1_out", {}).get("status") == "dispatched"
        assert run_ok.state_json.get("last_reply") == "Order: dispatched"

        run_blk = await execute_flow_graph(db, flow=fl_pending, initial_state={})
        assert run_blk.status == "failed"

        # 2. create_agent_action selects Tenant BYOK model instead of falling back to mock
        ag_spec = ACTION_REGISTRY["create_agent"]
        res_ag = await ag_spec.handler(
            ActionContext(db=db, tenant_id=tid, actor_user_id=uid, plan_id=tid),
            ag_spec.schema(
                name="BYOK Concierge",
                slug="byok-concierge",
                industry="general",
                system_prompt="You are a live business concierge for Live Wizard Biz.",
            ),
        )
        await db.commit()
        assert res_ag.status == "applied"
        created_ag = await db.get(Agent, UUID(str(res_ag.applied["agent_id"])))
        assert created_ag is not None
        assert created_ag.llm_provider == "groq"
        assert created_ag.llm_model == "llama-3.3-70b-versatile"

    # 3. Verify Autopilot Home exposes latest_plan_id, active_model, agents, and go-live enforces eval gate
    token = create_access_token(user_id=uid, email="founder@livewiz.com", tenant_id=tid, is_superadmin=False)
    headers = {"Authorization": f"Bearer {token}"}

    # Patch resolve_llm_with_failover cleanly for blueprint endpoint call
    async def _static_failover(*args, **kwargs):
        return [
            (
                _StaticBpLLM(
                    {
                        "business_name": "Live Wizard Biz",
                        "industry": "retail",
                        "tone": "helpful",
                        "user_types": [{"role_key": "customer", "display_name": "Customer"}],
                        "offerings": [{"name": "Express Order Lookup", "description": "Live order tracking"}],
                        "capabilities": [],
                        "rules": [{"key": "refunds", "text": "Refunds within 7 days.", "kind": "policy"}],
                        "channels_wanted": ["web"],
                        "journeys": [],
                        "unknowns": [],
                    }
                ),
                "static-model",
                "test",
            )
        ]

    monkeypatch.setattr("app.llm.structured.resolve_llm_with_failover", _static_failover)

    r_bp = await client.post(
        "/api/v1/autopilot/blueprint",
        headers=headers,
        json={
            "text": "Retail store with 7-day refund policy and live API.",
            "api_name": "Store API",
            "api_base_url": "https://api.livewiz.com",
            "swagger_spec": {
                "openapi": "3.0.0",
                "paths": {"/orders": {"get": {"summary": "List orders"}}},
            },
        },
    )
    assert r_bp.status_code == 201
    plan_id = r_bp.json()["plan_id"]

    r_home = await client.get("/api/v1/autopilot/home", headers=headers)
    assert r_home.status_code == 200
    home = r_home.json()
    assert home["latest_plan_id"] == plan_id
    assert home["active_model"]["provider"] == "groq"
    assert len(home["agents"]) >= 2

    # Go-live blocked before simulation passes
    r_golive_blk = await client.post(f"/api/v1/autopilot/agents/{created_ag.id}/go-live", headers=headers)
    assert r_golive_blk.status_code == 400
