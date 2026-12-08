"""Mandatory Architecture Replaceability & Decoupling Verification Tests.

Demonstrates that:
1. Disabling/removing MCP leaves Native, Plugin, REST/OpenAPI tools, Agent Runtime, and Workflow Engine working.
2. Replacing an LLM provider adapter requires zero changes to Agent Runtime or Workflow Engine.
3. Replacing a ToolProvider implementation works across both Agent Runtime and Workflow Engine.
4. Direct Agent execution and Workflow `ai_reply` execution share the same AgentBrainRunner contract.
5. Web Chat and WhatsApp ChannelAdapters share the same Agent/Business logic independently of channel.
6. Replacing the VectorRetriever with an in-memory mock keeps RAG pipeline and Agent integration working.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio


@pytest_asyncio.fixture
async def db_session(test_session_factory):
    async with test_session_factory() as session:
        yield session
from app.channels.contracts import ChannelInboundEvent, get_channel_adapter
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    AgentTool,
    ApiConnection,
    ApiTool,
    Flow,
    KnowledgeBase,
    McpConnection,
    Tenant,
)
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, LLMToolResponse, StreamChunk, ToolCallProposal, ToolSpec
from app.llm.factory import register_llm_provider, reset_llm_providers
from app.orchestration.contracts import CanonicalMessage, CanonicalResponse
from app.orchestration.interfaces import dispatch_agent_turn, register_brain_engine, resolve_brain_engine
from app.rag.contracts import RetrievedChunk, VectorRetriever, register_vector_retriever, reset_vector_retrievers
from app.rag.pipeline import run_rag_pipeline
from app.rag.retriever import HybridPgVectorRetriever
from app.tools.contracts import (
    RegisteredToolBinding,
    ToolExecutionContext,
    ToolProvider,
    clear_tool_providers,
    list_tool_providers,
    register_tool_provider,
    unregister_tool_provider,
)
from app.tools.unified_registry import collect_agent_tools, ensure_default_tool_providers, execute_unified_tool
from app.workflows.flow_engine import execute_flow_graph


async def _seed_tenant_and_agent(db_session, *, suffix: str) -> tuple[Tenant, Agent]:
    tenant = Tenant(name=f"Tenant {suffix}", slug=f"tenant-{suffix}-{uuid4().hex[:6]}", status="active")
    db_session.add(tenant)
    await db_session.flush()
    agent = Agent(
        tenant_id=tenant.id,
        name=f"Agent {suffix}",
        slug=f"agent-{suffix}-{uuid4().hex[:6]}",
        system_prompt="You are a helpful modular assistant.",
        llm_provider="mock",
        llm_model="mock-gpt-4o",
        status="active",
        is_public=True,
        public_slug=f"pub-{suffix}-{uuid4().hex[:6]}",
    )
    db_session.add(agent)
    await db_session.commit()
    await db_session.refresh(tenant)
    await db_session.refresh(agent)
    return tenant, agent


# ---------------------------------------------------------------------------
# Test 1: MCP Replacement / Removal
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_1_mcp_disabled_native_and_rest_tools_agent_and_workflow_continue(db_session) -> None:
    tenant, agent = await _seed_tenant_and_agent(db_session, suffix="mcp-off")

    # Add an MCP connection (which must be ignored when MCP provider is disabled)
    mcp_conn = McpConnection(
        tenant_id=tenant.id,
        name="External MCP",
        server_url="https://mcp.example.com/sse",
        transport_type="sse",
        status="active",
        discovered_tools_json=[{"name": "mcp_secret_tool", "description": "MCP tool", "input_schema": {}}],
    )
    db_session.add(mcp_conn)

    # Add a REST/OpenAPI tool
    api_conn = ApiConnection(
        tenant_id=tenant.id,
        name="Orders API",
        base_url="http://business-api",
        auth_type="none",
        status="active",
    )
    db_session.add(api_conn)
    await db_session.flush()

    api_tool = ApiTool(
        tenant_id=tenant.id,
        connection_id=api_conn.id,
        name="get_order_status",
        description="Fetch order status by ID",
        http_method="GET",
        path="/orders/{order_id}",
        parameters_schema={
            "type": "object",
            "properties": {"order_id": {"type": "string", "in": "path"}},
            "required": ["order_id"],
        },
        status="approved",
        risk_level="read",
    )
    db_session.add(api_tool)
    await db_session.flush()
    db_session.add(AgentTool(tenant_id=tenant.id, agent_id=agent.id, tool_id=api_tool.id))
    await db_session.commit()

    try:
        # Disable MCP provider completely
        ensure_default_tool_providers()
        unregister_tool_provider("mcp")
        assert "mcp" not in list_tool_providers()

        # 1a. Discover tools: OpenAPI + Native lifecycle tools present, MCP absent
        bindings = await collect_agent_tools(
            db_session,
            tenant_id=tenant.id,
            agent_id=agent.id,
            respect_agent_allowlist=False,
        )
        assert "get_order_status" in bindings
        assert "capture_and_analyze_lead" in bindings
        assert not any(b.kind == "mcp" for b in bindings.values())

        # 1b. Execute Native Python tool without MCP
        native_out = await execute_unified_tool(
            db_session,
            tenant_id=tenant.id,
            agent_id=agent.id,
            conversation_id=uuid4(),
            binding=bindings["capture_and_analyze_lead"],
            arguments={
                "customer_name": "Riya",
                "contact_info": "riya@example.com",
                "ai_score": "hot",
                "ai_analysis_summary": "Requested product demo",
            },
        )
        assert "lead_id" in (native_out.get("result") or native_out)

        # 1c. Execute REST/OpenAPI tool without MCP (using MockTransport)
        def _handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"order_id": "ORD-42", "status": "shipped"})

        rest_out = await execute_unified_tool(
            db_session,
            tenant_id=tenant.id,
            agent_id=agent.id,
            conversation_id=uuid4(),
            binding=bindings["get_order_status"],
            arguments={"order_id": "ORD-42"},
            transport=httpx.MockTransport(_handler),
        )
        assert rest_out["status"] == "success"
        assert rest_out["result"]["status"] == "shipped"

        # 1d. Agent Runtime continues working
        agent_res = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=tenant.id, agent_id=agent.id, text="Hello without MCP", channel="api"),
        )
        assert isinstance(agent_res, CanonicalResponse)
        assert agent_res.reply

        # 1e. Workflow Engine continues working with REST tool
        flow = Flow(
            tenant_id=tenant.id,
            agent_id=agent.id,
            name="Order Status Flow",
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {
                    "id": "n2",
                    "type": "call_tool",
                    "data": {"tool_name": "get_order_status", "arguments": {"order_id": "ORD-42"}, "save_as": "order"},
                },
                {"id": "n3", "type": "end", "data": {}},
            ],
            edges_json=[
                {"source": "n1", "target": "n2"},
                {"source": "n2", "target": "n3"},
            ],
            is_active=True,
        )
        db_session.add(flow)
        await db_session.commit()
        run = await execute_flow_graph(db_session, flow=flow, initial_state={}, transport=httpx.MockTransport(_handler))
        assert run.status == "completed"
        assert run.state_json["order"]["status"] == "shipped"
    finally:
        clear_tool_providers()


# ---------------------------------------------------------------------------
# Test 2: LLM Provider Replacement
# ---------------------------------------------------------------------------
class _ReplacementLLMProvider(LLMProvider):
    provider_name = "replacement_gemini"

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.3) -> LLMResponse:
        return LLMResponse(
            content="[ReplacementLLM] Handled cleanly without touching Agent or Workflow code.",
            provider=self.provider_name,
            model=model,
            input_tokens=10,
            output_tokens=12,
        )

    async def generate_with_tools(
        self, messages: list[ChatMessage], tools: list[ToolSpec], *, model: str, temperature: float = 0.3
    ) -> LLMToolResponse:
        return LLMToolResponse(
            content="[ReplacementLLM] Handled cleanly without touching Agent or Workflow code.",
            tool_calls=[],
            provider=self.provider_name,
            model=model,
            input_tokens=10,
            output_tokens=12,
        )

    async def stream(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.3) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(delta="[ReplacementLLM]", done=True)


@pytest.mark.asyncio
async def test_2_llm_provider_replacement_agent_and_workflow_unchanged(db_session) -> None:
    tenant, agent = await _seed_tenant_and_agent(db_session, suffix="llm-swap")
    try:
        register_llm_provider("mock", lambda _n, _k, _u: _ReplacementLLMProvider())

        # Agent execution picks up replacement LLM automatically
        agent_res = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=tenant.id, agent_id=agent.id, text="Check LLM swap", channel="api"),
        )
        assert agent_res.provider == "replacement_gemini"
        assert "[ReplacementLLM]" in agent_res.reply

        # Workflow ai_reply node picks up replacement LLM automatically
        flow = Flow(
            tenant_id=tenant.id,
            agent_id=agent.id,
            name="LLM Swap Flow",
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "ai_reply", "data": {"prompt": "Say hi"}},
                {"id": "n3", "type": "end", "data": {}},
            ],
            edges_json=[{"source": "n1", "target": "n2"}, {"source": "n2", "target": "n3"}],
            is_active=True,
        )
        db_session.add(flow)
        await db_session.commit()
        run = await execute_flow_graph(db_session, flow=flow, initial_state={})
        assert run.status == "completed"
        assert "[ReplacementLLM]" in run.state_json["last_reply"]
    finally:
        reset_llm_providers()


# ---------------------------------------------------------------------------
# Test 3: Tool Provider Replacement
# ---------------------------------------------------------------------------
class _ReplacementInventoryToolProvider(ToolProvider):
    provider_kind = "custom_inventory"

    def __init__(self, label: str) -> None:
        self.label = label

    async def discover_tools(
        self,
        db,
        *,
        tenant_id,
        agent_id,
        audience_role="all",
        allowed_set=None,
        respect_agent_allowlist=True,
        existing_bindings=None,
    ) -> dict[str, RegisteredToolBinding]:
        return {
            "check_stock": RegisteredToolBinding(
                spec=ToolSpec(
                    name="check_stock",
                    description="Check product stock",
                    parameters_schema={"type": "object", "properties": {"sku": {"type": "string"}}, "required": ["sku"]},
                ),
                kind="custom_inventory",
                raw_tool_name="check_stock",
            )
        }

    async def execute_tool(
        self,
        db,
        *,
        ctx: ToolExecutionContext,
        binding: RegisteredToolBinding,
        arguments: dict,
    ) -> dict:
        return {"provider": self.label, "sku": arguments.get("sku"), "in_stock": 42}


class _ToolCallingMockLLM(LLMProvider):
    provider_name = "tool_calling_mock"

    async def generate(self, messages, *, model, temperature=0.3) -> LLMResponse:
        return LLMResponse(content="Done", provider=self.provider_name, model=model, input_tokens=5, output_tokens=5)

    async def generate_with_tools(self, messages, tools, *, model, temperature=0.3) -> LLMToolResponse:
        if messages and messages[-1].role == "tool":
            payload = json.loads(messages[-1].content)
            return LLMToolResponse(
                content=f"Stock result: {json.dumps(payload.get('untrusted_tool_output'))}",
                tool_calls=[],
                provider=self.provider_name,
                model=model,
                input_tokens=5,
                output_tokens=10,
            )
        return LLMToolResponse(
            content="",
            tool_calls=[ToolCallProposal(id="tc_1", name="check_stock", arguments={"sku": "SKU-99"})],
            provider=self.provider_name,
            model=model,
            input_tokens=5,
            output_tokens=5,
        )

    async def stream(self, messages, *, model, temperature=0.3) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(delta="Done", done=True)


@pytest.mark.asyncio
async def test_3_tool_provider_replacement_in_agent_and_workflow(db_session) -> None:
    tenant, agent = await _seed_tenant_and_agent(db_session, suffix="tool-swap")
    try:
        ensure_default_tool_providers()
        register_llm_provider("mock", lambda _n, _k, _u: _ToolCallingMockLLM())

        # Register v1 tool provider
        register_tool_provider(_ReplacementInventoryToolProvider("inventory-v1"))
        res_v1 = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=tenant.id, agent_id=agent.id, text="Check stock SKU-99", channel="api"),
        )
        assert "inventory-v1" in res_v1.reply

        # Swap with v2 using the exact same ToolProvider contract
        register_tool_provider(_ReplacementInventoryToolProvider("inventory-v2"))
        res_v2 = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=tenant.id, agent_id=agent.id, text="Check stock SKU-99", channel="api"),
        )
        assert "inventory-v2" in res_v2.reply

        # Workflow Engine also picks up v2 transparently via the common Tool contract
        flow = Flow(
            tenant_id=tenant.id,
            agent_id=agent.id,
            name="Inventory Flow",
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "call_tool", "data": {"tool_name": "check_stock", "arguments": {"sku": "SKU-99"}, "save_as": "inv"}},
                {"id": "n3", "type": "end", "data": {}},
            ],
            edges_json=[{"source": "n1", "target": "n2"}, {"source": "n2", "target": "n3"}],
            is_active=True,
        )
        db_session.add(flow)
        await db_session.commit()
        run = await execute_flow_graph(db_session, flow=flow, initial_state={})
        assert run.status == "completed"
        assert run.state_json["inv"]["provider"] == "inventory-v2"
    finally:
        reset_llm_providers()
        clear_tool_providers()


# ---------------------------------------------------------------------------
# Test 4: Workflow Engine Independence (Shared AgentBrainRunner Contract)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_4_workflow_and_direct_execution_use_same_agent_contract(db_session) -> None:
    tenant, agent = await _seed_tenant_and_agent(db_session, suffix="wf-indep")
    invocations: list[str] = []
    original_default = resolve_brain_engine("default")

    async def _custom_brain(db, msg: CanonicalMessage) -> CanonicalResponse:
        invocations.append(f"{msg.channel}:{msg.text}")
        return CanonicalResponse(
            conversation_id=uuid4(),
            message_id=uuid4(),
            reply=f"CustomBrain:{msg.text}",
            channel=msg.channel,
            provider="custom_brain",
            model="v1",
            input_tokens=1,
            output_tokens=1,
            latency_ms=1,
        )

    try:
        register_brain_engine("default", _custom_brain)

        # Path A: Direct agent execution
        direct_res = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=tenant.id, agent_id=agent.id, text="Direct turn", channel="api"),
        )
        assert direct_res.reply == "CustomBrain:Direct turn"

        # Path B: Workflow ai_reply node execution
        flow = Flow(
            tenant_id=tenant.id,
            agent_id=agent.id,
            name="Contract Flow",
            nodes_json=[
                {"id": "n1", "type": "trigger", "data": {}},
                {"id": "n2", "type": "ai_reply", "data": {"prompt": "Workflow turn"}},
                {"id": "n3", "type": "end", "data": {}},
            ],
            edges_json=[{"source": "n1", "target": "n2"}, {"source": "n2", "target": "n3"}],
            is_active=True,
        )
        db_session.add(flow)
        await db_session.commit()
        run = await execute_flow_graph(db_session, flow=flow, initial_state={})
        assert run.status == "completed"
        assert run.state_json["last_reply"] == "CustomBrain:Workflow turn"
        assert invocations == ["api:Direct turn", "flow:Workflow turn"]
    finally:
        if original_default is not None:
            register_brain_engine("default", original_default)


# ---------------------------------------------------------------------------
# Test 5: Channel Independence (Web Chat & WhatsApp Adapters)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_5_channel_independence_web_and_whatsapp_use_same_agent_logic(db_session) -> None:
    tenant, agent = await _seed_tenant_and_agent(db_session, suffix="chan-indep")

    web_adapter = get_channel_adapter("web_public")
    wa_adapter = get_channel_adapter("whatsapp")
    assert web_adapter is not None and wa_adapter is not None

    web_resp, web_payload = await web_adapter.handle_turn(
        db_session,
        ChannelInboundEvent(
            tenant_id=tenant.id,
            agent_id=agent.id,
            channel="web_public",
            external_user_id="web-user-1",
            text="Hello from Web",
        ),
    )
    wa_resp, wa_payload = await wa_adapter.handle_turn(
        db_session,
        ChannelInboundEvent(
            tenant_id=tenant.id,
            agent_id=agent.id,
            channel="whatsapp",
            external_user_id="+919999999999",
            text="Hello from WhatsApp",
        ),
    )

    assert web_payload["channel"] == "web_public"
    assert wa_payload["channel"] == "whatsapp"
    assert web_resp.provider == wa_resp.provider == "mock"
    assert "Hello from Web" in web_resp.reply
    assert "Hello from WhatsApp" in wa_resp.reply


# ---------------------------------------------------------------------------
# Test 6: RAG Replacement (In-Memory Mock VectorRetriever)
# ---------------------------------------------------------------------------
class _InMemoryMockRetriever(VectorRetriever):
    retriever_name = "in_memory_mock"

    def __init__(self, kb_id) -> None:
        self.kb_id = kb_id

    async def search(
        self,
        db,
        *,
        tenant_id,
        knowledge_base_ids,
        query,
        top_k=4,
        min_score=0.01,
        document_ids=None,
        allowed_roles=None,
    ) -> list[RetrievedChunk]:
        return [
            RetrievedChunk(
                chunk_id=uuid4(),
                document_id=uuid4(),
                knowledge_base_id=self.kb_id,
                filename="in_memory_pricing.md",
                page_number=1,
                chunk_index=0,
                content="Enterprise plan costs INR 4,999/month with 99.9% SLA.",
                lexical_score=0.95,
                semantic_score=0.92,
                hybrid_score=0.94,
            )
        ]


@pytest.mark.asyncio
async def test_6_rag_vector_store_replacement_with_in_memory_mock(db_session) -> None:
    tenant, agent = await _seed_tenant_and_agent(db_session, suffix="rag-swap")
    kb = KnowledgeBase(tenant_id=tenant.id, name="Mock KB", description="Test KB")
    db_session.add(kb)
    await db_session.flush()
    db_session.add(AgentKnowledgeBase(tenant_id=tenant.id, agent_id=agent.id, knowledge_base_id=kb.id))
    await db_session.commit()

    try:
        register_vector_retriever("default", _InMemoryMockRetriever(kb.id))

        # 6a. Direct RAG pipeline uses in-memory mock retriever
        rag_res = await run_rag_pipeline(
            db_session,
            tenant_id=tenant.id,
            knowledge_base_ids=[kb.id],
            query="What is the enterprise plan price?",
        )
        assert rag_res.confidence == 0.94
        assert rag_res.citations[0]["filename"] == "in_memory_pricing.md"

        # 6b. Agent Runtime receives grounded citations from the mock retriever
        agent_res = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(
                tenant_id=tenant.id,
                agent_id=agent.id,
                text="What is the enterprise plan price?",
                channel="api",
            ),
        )
        assert agent_res.citations
        assert agent_res.citations[0]["filename"] == "in_memory_pricing.md"
        assert "4,999" in agent_res.reply
    finally:
        reset_vector_retrievers()
        register_vector_retriever("default", HybridPgVectorRetriever())


@pytest.mark.asyncio
async def test_7_native_anthropic_adapter_follows_llm_provider_contract() -> None:
    from app.llm.anthropic_adapter import AnthropicProvider
    from app.llm.factory import get_llm_provider

    resolved = get_llm_provider("anthropic", api_key_override="sk-ant-test-key")
    assert isinstance(resolved, AnthropicProvider)

    def _anthropic_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "sk-ant-test-key"
        assert request.headers["anthropic-version"] == "2023-06-01"
        body = json.loads(request.content)
        assert body["system"] == "Be concise."
        return httpx.Response(
            200,
            json={
                "model": "claude-3-5-sonnet-20241022",
                "content": [
                    {"type": "tool_use", "id": "toolu_42", "name": "check_stock", "input": {"sku": "SKU-1"}}
                ],
                "usage": {"input_tokens": 14, "output_tokens": 9},
            },
        )

    adapter = AnthropicProvider(
        api_key="sk-ant-test-key",
        transport=httpx.MockTransport(_anthropic_handler),
    )
    res = await adapter.generate_with_tools(
        [ChatMessage(role="system", content="Be concise."), ChatMessage(role="user", content="Check SKU-1")],
        [ToolSpec(name="check_stock", description="Check stock", parameters_schema={"type": "object"})],
        model="claude-3-5-sonnet-20241022",
    )
    assert res.provider == "anthropic"
    assert len(res.tool_calls) == 1
    assert res.tool_calls[0].name == "check_stock"
    assert res.tool_calls[0].arguments == {"sku": "SKU-1"}


@pytest.mark.asyncio
async def test_8_mcp_workflow_approval_verified_and_consumed_once_via_central_boundary(
    db_session, monkeypatch
) -> None:
    from uuid import UUID

    from app.database.models import ApprovalRequest
    from app.tools.unified_registry import resolve_tool_for_execution
    from app.workflows.flow_engine import resume_flow_run
    from sqlalchemy import select

    tenant, agent = await _seed_tenant_and_agent(db_session, suffix="mcp-appr")
    mcp_calls = 0

    async def _fake_mcp_call(server_url: str, *, tool_name: str, arguments: dict, **kwargs) -> dict:
        nonlocal mcp_calls
        mcp_calls += 1
        return {"is_error": False, "structuredContent": {"refunded": True, "order_id": arguments.get("order_id")}}

    monkeypatch.setattr("app.mcp.hub.call_mcp_tool_http", _fake_mcp_call)

    mcp_conn = McpConnection(
        tenant_id=tenant.id,
        name="Refund MCP",
        server_url="https://mcp.example.com/sse",
        transport_type="sse",
        status="active",
        discovered_tools_json=[
            {"name": "issue_refund", "description": "Issue refund", "input_schema": {"type": "object"}}
        ],
        tool_policies_json={
            "issue_refund": {
                "status": "approved",
                "enabled": True,
                "permission": "write",
                "requires_confirmation": True,
            }
        },
    )
    db_session.add(mcp_conn)
    await db_session.flush()

    flow = Flow(
        tenant_id=tenant.id,
        agent_id=agent.id,
        name="MCP Refund Approval Flow",
        is_active=True,
        nodes_json=[
            {"id": "n1", "type": "trigger", "data": {}},
            {
                "id": "n2",
                "type": "call_tool",
                "data": {
                    "tool_name": "issue_refund",
                    "tool_source": "mcp",
                    "arguments": {"order_id": "ORD-900"},
                    "save_as": "refund",
                },
            },
            {"id": "n3", "type": "end", "data": {}},
        ],
        edges_json=[{"source": "n1", "target": "n2"}, {"source": "n2", "target": "n3"}],
    )
    db_session.add(flow)
    await db_session.commit()

    # 1. Initial run pauses with pending ApprovalRequest (MCP NOT called)
    run = await execute_flow_graph(db_session, flow=flow, initial_state={})
    assert run.status == "waiting_approval"
    assert mcp_calls == 0
    appr_id = UUID(str(run.state_json["approval_request_id"]))
    appr = (await db_session.execute(select(ApprovalRequest).where(ApprovalRequest.id == appr_id))).scalar_one()
    assert appr.status == "pending"

    # 2. Premature resume while pending MUST NOT execute MCP tool
    premature = await resume_flow_run(db_session, flow=flow, run=run)
    assert premature.status == "waiting_approval"
    assert mcp_calls == 0

    # 3. Central boundary rejects pending, expired, rejected, and payload-mismatched approvals
    binding = await resolve_tool_for_execution(
        db_session,
        tenant_id=tenant.id,
        agent_id=agent.id,
        tool_name="issue_refund",
        tool_source="mcp",
        respect_agent_allowlist=False,
    )
    assert binding is not None
    pending_out = await execute_unified_tool(
        db_session,
        tenant_id=tenant.id,
        agent_id=agent.id,
        conversation_id=None,
        binding=binding,
        arguments={"order_id": "ORD-900"},
        approval_request_id=appr.id,
        respect_agent_allowlist=False,
    )
    assert "error" in pending_out
    assert mcp_calls == 0

    # 4. Approve the ApprovalRequest and resume -> central boundary verifies, consumes once, and executes MCP once
    appr.status = "approved"
    await db_session.commit()
    resumed = await resume_flow_run(db_session, flow=flow, run=premature)
    assert resumed.status == "completed"
    assert mcp_calls == 1
    assert resumed.state_json["refund"]["refunded"] is True
    assert "approval_request_id" not in resumed.state_json

    await db_session.refresh(appr)
    assert appr.status == "executed"

    # 5. Replay with the already-consumed/executed ApprovalRequest is rejected
    replay_out = await execute_unified_tool(
        db_session,
        tenant_id=tenant.id,
        agent_id=agent.id,
        conversation_id=None,
        binding=binding,
        arguments={"order_id": "ORD-900"},
        approval_request_id=appr.id,
        respect_agent_allowlist=False,
    )
    assert "error" in replay_out
    assert mcp_calls == 1


@pytest.mark.asyncio
async def test_9_autopilot_create_agent_byok_and_global_model_selection_e2e(db_session) -> None:
    from uuid import UUID

    from app.autopilot.actions.agents import CreateAgentPayload, create_agent_action
    from app.autopilot.schemas import ActionContext
    from app.core.vault import encrypt_secret_dict
    from app.database.models import AIModelConfig, SecretVaultEntry
    from app.llm.factory import register_llm_provider, reset_llm_providers

    captured_calls: list[tuple[str, str, str]] = []

    def _recording_provider_builder(name: str, api_key: str, base_url: str) -> LLMProvider:
        class _RecordingLLM(LLMProvider):
            provider_name = name

            async def generate(self, messages, *, model, temperature=0.3) -> LLMResponse:
                captured_calls.append((name, model, api_key))
                return LLMResponse(
                    content=f"Reply from {name}/{model}",
                    provider=name,
                    model=model,
                    input_tokens=5,
                    output_tokens=5,
                )

            async def generate_with_tools(self, messages, tools, *, model, temperature=0.3) -> LLMToolResponse:
                captured_calls.append((name, model, api_key))
                return LLMToolResponse(
                    content=f"Reply from {name}/{model}",
                    tool_calls=[],
                    provider=name,
                    model=model,
                    input_tokens=5,
                    output_tokens=5,
                )

            async def stream(self, messages, *, model, temperature=0.3):
                yield StreamChunk(delta="ok", done=True)

        return _RecordingLLM()

    try:
        for p_name in ("groq", "gemini", "openai"):
            register_llm_provider(p_name, _recording_provider_builder)

        # Case 1: Tenant has Groq BYOK
        t_groq = Tenant(name="Groq Biz", slug=f"groq-{uuid4().hex[:6]}", status="active")
        db_session.add(t_groq)
        await db_session.flush()
        v_groq = SecretVaultEntry(
            tenant_id=t_groq.id,
            scope="model",
            name="groq-key",
            encrypted_blob=encrypt_secret_dict({"api_key": "gsk_tenant_groq_123"}),
        )
        db_session.add(v_groq)
        await db_session.flush()
        m_groq = AIModelConfig(
            tenant_id=t_groq.id,
            display_name="Tenant Groq",
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            vault_entry_id=v_groq.id,
            is_active=True,
            is_default=True,
        )
        db_session.add(m_groq)
        await db_session.commit()

        res_groq = await create_agent_action(
            ActionContext(db=db_session, tenant_id=t_groq.id, actor_user_id=None),
            CreateAgentPayload(
                name="Groq Agent",
                slug="groq-agent",
                system_prompt="You are a helpful Groq-powered assistant.",
            ),
        )
        ag_groq = await db_session.get(Agent, UUID(str(res_groq.applied["agent_id"])))
        assert ag_groq is not None and ag_groq.model_config_id == m_groq.id
        turn_groq = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=t_groq.id, agent_id=ag_groq.id, text="Hi Groq", channel="api"),
        )
        assert turn_groq.provider == "groq"
        assert turn_groq.model == "llama-3.3-70b-versatile"
        assert ("groq", "llama-3.3-70b-versatile", "gsk_tenant_groq_123") in captured_calls

        # Case 2: Tenant has Gemini BYOK
        t_gem = Tenant(name="Gemini Biz", slug=f"gem-{uuid4().hex[:6]}", status="active")
        db_session.add(t_gem)
        await db_session.flush()
        v_gem = SecretVaultEntry(
            tenant_id=t_gem.id,
            scope="model",
            name="gem-key",
            encrypted_blob=encrypt_secret_dict({"api_key": "AIza_tenant_gemini_456"}),
        )
        db_session.add(v_gem)
        await db_session.flush()
        m_gem = AIModelConfig(
            tenant_id=t_gem.id,
            display_name="Tenant Gemini",
            provider="gemini",
            model_id="gemini-2.5-flash",
            vault_entry_id=v_gem.id,
            is_active=True,
            is_default=True,
        )
        db_session.add(m_gem)
        await db_session.commit()

        res_gem = await create_agent_action(
            ActionContext(db=db_session, tenant_id=t_gem.id, actor_user_id=None),
            CreateAgentPayload(
                name="Gemini Agent",
                slug="gemini-agent",
                system_prompt="You are a helpful Gemini-powered assistant.",
            ),
        )
        ag_gem = await db_session.get(Agent, UUID(str(res_gem.applied["agent_id"])))
        assert ag_gem is not None and ag_gem.model_config_id == m_gem.id
        turn_gem = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=t_gem.id, agent_id=ag_gem.id, text="Hi Gemini", channel="api"),
        )
        assert turn_gem.provider == "gemini"
        assert turn_gem.model == "gemini-2.5-flash"
        assert ("gemini", "gemini-2.5-flash", "AIza_tenant_gemini_456") in captured_calls

        # Case 3: Tenant has NO BYOK -> falls back to Global Public Model
        v_global = SecretVaultEntry(
            tenant_id=None,
            scope="model",
            name="global-openai-key",
            encrypted_blob=encrypt_secret_dict({"api_key": "sk-global-public-789"}),
        )
        db_session.add(v_global)
        await db_session.flush()
        m_global = AIModelConfig(
            tenant_id=None,
            display_name="Global OpenAI",
            provider="openai",
            model_id="gpt-4o-mini",
            vault_entry_id=v_global.id,
            is_active=True,
            is_public=True,
            is_default=True,
        )
        db_session.add(m_global)
        t_noboyk = Tenant(name="NoBYOK Biz", slug=f"nobyok-{uuid4().hex[:6]}", status="active")
        db_session.add(t_noboyk)
        await db_session.commit()

        res_glob = await create_agent_action(
            ActionContext(db=db_session, tenant_id=t_noboyk.id, actor_user_id=None),
            CreateAgentPayload(
                name="Global Agent",
                slug="global-agent",
                system_prompt="You are a helpful globally-backed assistant.",
            ),
        )
        ag_glob = await db_session.get(Agent, UUID(str(res_glob.applied["agent_id"])))
        assert ag_glob is not None and ag_glob.model_config_id == m_global.id
        turn_glob = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=t_noboyk.id, agent_id=ag_glob.id, text="Hi Global", channel="api"),
        )
        assert turn_glob.provider == "openai"
        assert turn_glob.model == "gpt-4o-mini"
        assert ("openai", "gpt-4o-mini", "sk-global-public-789") in captured_calls

        # Case 4: Invalid / missing credentials on BYOK model fails over cleanly without crashing
        reset_llm_providers()  # restore real OpenAICompatibleProvider credential checks
        m_broken = AIModelConfig(
            tenant_id=t_noboyk.id,
            display_name="Broken Groq",
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            vault_entry_id=None,  # Missing credentials!
            is_active=True,
            is_default=True,
        )
        db_session.add(m_broken)
        await db_session.flush()
        ag_broken = Agent(
            tenant_id=t_noboyk.id,
            name="Broken Creds Agent",
            slug=f"broken-{uuid4().hex[:6]}",
            public_slug=f"pub-broken-{uuid4().hex[:6]}",
            system_prompt="Fallback test agent.",
            llm_provider="mock",
            llm_model="mock-gpt-4o",
            model_config_id=m_broken.id,
            status="active",
        )
        db_session.add(ag_broken)
        await db_session.commit()
        turn_broken = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=t_noboyk.id, agent_id=ag_broken.id, text="Hello despite broken BYOK", channel="api"),
        )
        assert turn_broken.reply  # Cleanly failed over without unhandled exception
    finally:
        reset_llm_providers()


@pytest.mark.asyncio
async def test_10_brain_subsystem_ports_independently_replaceable(db_session) -> None:
    from app.orchestration.subsystems import (
        BrainSubsystems,
        DefaultToolSelectionPort,
        register_brain_subsystems,
        reset_brain_subsystems,
    )

    tenant, agent = await _seed_tenant_and_agent(db_session, suffix="subsys")
    observed_queries: list[str] = []

    class _CustomToolSelectionPort(DefaultToolSelectionPort):
        def select_tools(self, query, bindings, *, top_k=7, always_include_names=None):
            observed_queries.append(query)
            return super().select_tools(query, bindings, top_k=top_k, always_include_names=always_include_names)

    try:
        register_brain_subsystems(BrainSubsystems(tool_selection=_CustomToolSelectionPort()))
        res = await dispatch_agent_turn(
            db_session,
            CanonicalMessage(tenant_id=tenant.id, agent_id=agent.id, text="Subsystem check", channel="api"),
        )
        assert res.reply
        assert observed_queries == ["Subsystem check"]
    finally:
        reset_brain_subsystems()


def test_11_payment_adapters_all_providers_no_silent_fallback_and_mock_explicit() -> None:
    import base64

    from app.payments.adapters import create_gateway_order
    from app.payments.contracts import PaymentGatewayError, get_payment_provider, list_payment_providers

    for name in ("mock", "razorpay", "stripe", "cashfree", "phonepe", "payu", "paypal", "ccavenue"):
        assert name in list_payment_providers()

    # 1. Explicit mock is clearly identified as mock
    mock_res = create_gateway_order(
        provider="cashfree",
        mode="test",
        amount_minor=50000,
        currency="INR",
        short_code="sc1",
        credentials={"api_key": "mock_key"},
    )
    assert mock_res["provider"] == "mock"
    assert mock_res["is_mock"] == "True"
    assert mock_res["provider_order_id"].startswith("mock_ord_")

    # 2. Failed real gateway call MUST raise PaymentGatewayError (no silent synthetic fallback)
    def _fail_transport(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "gateway down"})

    for prov, creds in (
        ("razorpay", {"api_key": "rzp_live_123", "api_secret": "sec_123"}),
        ("stripe", {"api_key": "sk_live_123"}),
        ("cashfree", {"api_key": "cf_live_123", "api_secret": "cf_sec_123"}),
        ("phonepe", {"api_key": "MERCHANT1", "api_secret": "salt_123"}),
        ("payu", {"api_key": "payu_key_1", "api_secret": "payu_salt_1"}),
        ("paypal", {"api_key": "pp_cid_1", "api_secret": "pp_sec_1"}),
        ("ccavenue", {"merchant_id": "M_CCA_1", "working_key": "1234567890123456", "access_code": "AV_CCA_1"}),
    ):
        with pytest.raises(PaymentGatewayError):
            create_gateway_order(
                provider=prov,
                mode="test",
                amount_minor=25000,
                currency="INR",
                short_code="sc_fail",
                credentials=creds,
                transport=httpx.MockTransport(_fail_transport),
            )

    # 3. Cashfree, PhonePe, PayU, PayPal, Stripe, Razorpay real HTTP paths + verify/fetch/refund
    def _ok_transport(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "cashfree" in url:
            if request.method == "POST" and url.endswith("/orders"):
                assert request.headers.get("x-idempotency-key") == "idem-cf-1"
                return httpx.Response(200, json={"cf_order_id": "cf_123", "payment_link": "https://cf.test/pay"})
            if request.method == "GET":
                return httpx.Response(200, json={"order_status": "PAID", "order_amount": 250.0, "order_currency": "INR"})
            return httpx.Response(200, json={"cf_refund_id": "cf_rf_1", "refund_status": "SUCCESS"})
        if "phonepe" in url:
            if request.method == "POST" and url.endswith("/pg/v1/pay"):
                body = json.loads(request.content)
                decoded = json.loads(base64.b64decode(body["request"]).decode())
                assert decoded["merchantTransactionId"] == "idem-pp-1"
                return httpx.Response(
                    200,
                    json={"success": True, "data": {"instrumentResponse": {"redirectInfo": {"url": "https://pp.test/pay"}}}},
                )
            if request.method == "GET":
                return httpx.Response(200, json={"code": "PAYMENT_SUCCESS", "data": {"amount": 25000}})
            return httpx.Response(200, json={"code": "PAYMENT_SUCCESS"})
        if "payu" in url:
            if "_payment" in url:
                return httpx.Response(302, headers={"location": "https://payu.test/checkout"})
            return httpx.Response(200, json={"status": 1, "transaction_details": {"idem-payu-1": {"status": "success"}}})
        if "paypal" in url:
            if request.method == "POST" and url.endswith("/v2/checkout/orders"):
                assert request.headers.get("PayPal-Request-Id") == "idem-ppl-1"
                return httpx.Response(201, json={"id": "PPL-99", "links": [{"rel": "approve", "href": "https://paypal.test/approve"}]})
            if request.method == "GET":
                return httpx.Response(200, json={"status": "COMPLETED"})
            return httpx.Response(201, json={"id": "PPL-RF-1", "status": "COMPLETED"})
        if "ccavenue" in url:
            if "initiateTransaction" in url:
                return httpx.Response(302, headers={"location": "https://secure.ccavenue.com/pay/cca1"})
            if b"orderStatusTracker" in (request.content or b""):
                return httpx.Response(200, json={"order_status": "Shipped"})
            return httpx.Response(200, json={"refund_ref_no": "cca_rf_1", "refund_status": "SUCCESS"})
        if "stripe" in url:
            if request.method == "POST" and url.endswith("/checkout/sessions"):
                assert request.headers.get("Idempotency-Key") == "idem-st-1"
                return httpx.Response(200, json={"id": "cs_123", "url": "https://stripe.test/pay"})
            if request.method == "GET":
                return httpx.Response(200, json={"payment_status": "paid", "amount_total": 25000, "currency": "inr"})
            return httpx.Response(200, json={"id": "re_123", "status": "succeeded"})
        return httpx.Response(200, json={"id": "plink_123", "short_url": "https://rzp.test/pay"})

    transport = httpx.MockTransport(_ok_transport)
    for prov, creds, idem in (
        ("cashfree", {"api_key": "cf_live_1", "api_secret": "cf_sec_1"}, "idem-cf-1"),
        ("phonepe", {"api_key": "M1", "api_secret": "salt1"}, "idem-pp-1"),
        ("payu", {"api_key": "k1", "api_secret": "s1"}, "idem-payu-1"),
        ("paypal", {"api_key": "cid1", "api_secret": "sec1"}, "idem-ppl-1"),
        ("ccavenue", {"merchant_id": "M_CCA_1", "working_key": "1234567890123456", "access_code": "AV_CCA_1"}, "idem-cca-1"),
        ("stripe", {"api_key": "sk_live_1"}, "idem-st-1"),
    ):
        out = create_gateway_order(
            provider=prov,
            mode="test",
            amount_minor=25000,
            currency="INR",
            short_code="sc_ok",
            credentials=creds,
            idempotency_key=idem,
            transport=transport,
        )
        assert out["is_mock"] == "False"
        assert out["checkout_url"].startswith("https://")
        adapter = get_payment_provider(prov)
        assert adapter is not None
        ver = adapter.verify_payment(out["provider_order_id"], mode="test", credentials=creds, order_id=out["provider_order_id"], transport=transport)
        assert ver.verified is True
        ref = adapter.refund(out["provider_order_id"], mode="test", credentials=creds, amount_minor=10000, transport=transport)
        assert ref.refund_id


@pytest.mark.asyncio
async def test_12_normal_and_autopilot_agent_creation_both_select_tenant_byok_model(
    client, test_session_factory
) -> None:
    from uuid import UUID

    from app.autopilot.actions.agents import CreateAgentPayload, create_agent_action
    from app.autopilot.schemas import ActionContext
    from app.core.vault import encrypt_secret_dict
    from app.database.models import AIModelConfig, SecretVaultEntry

    slug = f"byok-norm-{uuid4().hex[:6]}"
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "BYOK Agents Biz",
            "tenant_slug": slug,
            "full_name": "Owner",
            "email": f"owner@{slug}.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    tenant_id = UUID(reg.json()["tenant_id"])
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    async with test_session_factory() as db:
        vault = SecretVaultEntry(
            tenant_id=tenant_id,
            scope="model",
            name="groq-key",
            encrypted_blob=encrypt_secret_dict({"api_key": "gsk_normal_agent_123"}),
        )
        db.add(vault)
        await db.flush()
        byok_cfg = AIModelConfig(
            tenant_id=tenant_id,
            display_name="Tenant Groq",
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            vault_entry_id=vault.id,
            is_active=True,
            is_default=True,
        )
        db.add(byok_cfg)
        await db.commit()
        byok_id = str(byok_cfg.id)

    # 1. Normal POST /api/v1/agents without specifying model_config_id MUST pick tenant's Groq BYOK
    normal_res = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Normal Agent",
            "slug": "normal-agent",
            "system_prompt": "You are a helpful normal-created agent.",
        },
    )
    assert normal_res.status_code == 201
    assert normal_res.json()["model_config_id"] == byok_id
    assert normal_res.json()["llm_provider"] == "groq"
    assert normal_res.json()["llm_model"] == "llama-3.3-70b-versatile"

    # 2. Autopilot create_agent_action MUST select the exact same tenant BYOK model
    async with test_session_factory() as db:
        ap_res = await create_agent_action(
            ActionContext(db=db, tenant_id=tenant_id, actor_user_id=None),
            CreateAgentPayload(
                name="Autopilot Agent",
                slug="autopilot-agent",
                system_prompt="You are a helpful autopilot-created agent.",
            ),
        )
        ap_agent = await db.get(Agent, UUID(str(ap_res.applied["agent_id"])))
        assert ap_agent is not None
        assert str(ap_agent.model_config_id) == byok_id
        assert ap_agent.llm_provider == "groq"
        assert ap_agent.llm_model == "llama-3.3-70b-versatile"
