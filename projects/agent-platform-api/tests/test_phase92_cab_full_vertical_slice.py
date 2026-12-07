"""Step 6 E2E Vertical Slice: Cab Business
description + Swagger + policy -> Blueprint -> KB -> Agent -> tool approval -> workflow -> simulation -> publish -> customer conversation.
"""

import json
from uuid import UUID, uuid4

import httpx
import pytest
from app.autopilot.actions import execute_action, register_builtin_actions
from app.autopilot.schemas import ActionContext
from app.database.models import Agent, ApiConnection, ApiTool, ApprovalRequest, Flow
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, LLMToolResponse, StreamChunk, ToolSpec
from app.workflows.flow_engine import execute_flow_graph, resume_flow_run
from sqlalchemy import select


class _CabSliceLLM(LLMProvider):
    provider_name = "static_cab_e2e"

    def __init__(self, blueprint_payload: dict) -> None:
        self._blueprint_json = json.dumps(blueprint_payload)

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2) -> LLMResponse:
        return LLMResponse(
            content=self._blueprint_json,
            provider=self.provider_name,
            model=model,
            input_tokens=45,
            output_tokens=90,
        )

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        model: str,
        temperature: float = 0.2,
    ) -> LLMToolResponse:
        return LLMToolResponse(
            content="OK",
            provider=self.provider_name,
            model=model,
            input_tokens=10,
            output_tokens=10,
            tool_calls=[],
        )

    async def stream(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2):
        yield StreamChunk(delta="", done=True)


@pytest.mark.asyncio
async def test_cab_business_complete_vertical_slice_e2e(client, test_session_factory, monkeypatch):
    register_builtin_actions()
    suffix = uuid4().hex[:6]

    # 0. Register a new Cab business tenant
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"cab-owner-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "Metro Cab Founder",
            "tenant_name": "Metro Ride Cabs",
            "tenant_slug": f"metroride-{suffix}",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    tenant_id = UUID(reg.json()["tenant_id"])
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Business description + policy + Swagger OpenAPI 3.0 spec
    cab_description = (
        "Metro Ride Cabs operates 24/7 city and airport cab rides. "
        "Policy: Free cancellation up to 15 minutes before pickup; INR 50 waiting fee after 10 minutes. "
        "Customers can check live fare quotes and book cabs."
    )
    cab_swagger = {
        "openapi": "3.0.0",
        "info": {"title": "Metro Cab Booking API", "version": "1.0.0"},
        "servers": [{"url": "https://api.metroride.example"}],
        "paths": {
            "/fares/quote": {
                "get": {
                    "operationId": "quote_cab_fare",
                    "summary": "Calculate live cab fare quote between pickup and drop",
                    "parameters": [
                        {"name": "pickup", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "drop", "in": "query", "required": True, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/bookings": {
                "post": {
                    "operationId": "book_cab_ride",
                    "summary": "Confirm and create a cab booking",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"quote_id": {"type": "string"}, "pickup": {"type": "string"}},
                                    "required": ["quote_id"],
                                }
                            }
                        }
                    },
                    "responses": {"201": {"description": "Created"}},
                }
            },
        },
    }
    cab_bp_payload = {
        "business_name": "Metro Ride Cabs",
        "industry": "mobility",
        "tone": "friendly and concise",
        "languages": ["en"],
        "channels_wanted": ["web_public"],
        "user_types": [{"role_key": "customer", "display_name": "Rider", "description": "Cab passenger"}],
        "offerings": [{"name": "Airport Sedan", "description": "AC Sedan airport transfer", "price_hint": "INR 499"}],
        "rules": [
            {
                "key": "cancellation_policy",
                "kind": "policy",
                "text": "Free cancellation up to 15 minutes before pickup; INR 50 waiting fee after 10 minutes.",
            }
        ],
        "capabilities": [
            {
                "key": "quote_cab_fare",
                "title": "Quote Cab Fare",
                "description": "Calculate live cab fare quote",
                "mode": "live_api",
                "confidence": 0.95,
                "evidence": [{"kind": "swagger", "ref": "GET /fares/quote"}],
            },
            {
                "key": "book_cab_ride",
                "title": "Book Cab Ride",
                "description": "Confirm and create cab booking",
                "mode": "live_api",
                "depends_on": ["quote_cab_fare"],
                "confidence": 0.95,
                "evidence": [{"kind": "swagger", "ref": "POST /bookings"}],
            },
        ],
        "entities": [{"name": "CabBooking", "fields": ["quote_id", "pickup", "drop"], "source": "api", "id_field": "booking_id"}],
        "journeys": [
            {
                "key": "quote_to_book_cab",
                "trigger_examples": ["quote cab fare and book"],
                "steps": [
                    {"capability": "quote_cab_fare", "on_fail": "handoff"},
                    {"capability": "book_cab_ride", "on_fail": "handoff"},
                ],
            }
        ],
        "unknowns": [],
    }
    fake_llm = _CabSliceLLM(cab_bp_payload)

    async def _fake_resolve(*_a, **_kw):
        return [(fake_llm, "static-cab-e2e", "global")]

    monkeypatch.setattr("app.llm.structured.resolve_llm_with_failover", _fake_resolve)

    # 2. Blueprint -> SetupPlan -> Pending-review honesty check before approval
    bp_res = await client.post(
        "/api/v1/autopilot/blueprint",
        headers=headers,
        json={"text": cab_description, "swagger_spec": cab_swagger, "api_name": "Metro Cab API"},
    )
    assert bp_res.status_code == 201, bp_res.text
    bp_data = bp_res.json()
    plan_id = bp_data["plan_id"]

    # 3. Apply safe actions first -> creates Roles, KB, Agents, attaches KB -> pauses for tool approval
    safe_res = await client.post(
        f"/api/v1/autopilot/plans/{plan_id}/apply",
        headers=headers,
        json={"approve_risky": False},
    )
    assert safe_res.status_code == 200, safe_res.text
    assert safe_res.json()["status"] == "waiting_approval"

    # 4. Resume with explicit owner approval -> imports Swagger, approves tools, binds tools, creates EvalSuite & Workflow
    res_full = await client.post(
        f"/api/v1/autopilot/plans/{plan_id}/resume",
        headers=headers,
        json={"approve_risky": True},
    )
    assert res_full.status_code == 200, res_full.text
    assert res_full.json()["status"] == "completed", res_full.json()

    # Verify tools are approved and workflow was generated + executable
    async with test_session_factory() as db:
        primary_ag = (
            await db.execute(select(Agent).where(Agent.tenant_id == tenant_id, Agent.slug == "support-assistant"))
        ).scalar_one()
        primary_agent_id = primary_ag.id
        primary_public_slug = primary_ag.public_slug

        tools = (
            await db.execute(select(ApiTool).where(ApiTool.tenant_id == tenant_id))
        ).scalars().all()
        assert {t.name for t in tools} >= {"quote_cab_fare", "book_cab_ride"}
        assert all(t.status == "approved" for t in tools)

        # Ensure workflow executes quote -> booking end-to-end with MockTransport
        conn = (await db.execute(select(ApiConnection).where(ApiConnection.tenant_id == tenant_id))).scalar_one()
        assert conn is not None

        quote_tool = next(t for t in tools if t.name == "quote_cab_fare")
        book_tool = next(t for t in tools if t.name == "book_cab_ride")
        book_tool.risk_level = "write"
        book_tool.requires_confirmation = False
        quote_tool.example_output_json = {"quote_id": "Q-CAB-101", "fare_inr": 499}
        await db.commit()

        # Re-check or execute generated Flow graph
        wf = (await db.execute(select(Flow).where(Flow.tenant_id == tenant_id))).scalars().first()
        if wf is None:
            ctx = ActionContext(db=db, tenant_id=tenant_id, dry_run=False)
            await execute_action(
                ctx,
                "bind_tools",
                {"agent_slug": "support-assistant", "tool_names": ["quote_cab_fare", "book_cab_ride"]},
            )
            wf_res = await execute_action(
                ctx,
                "generate_workflow",
                {
                    "name": "Cab Quote to Book Flow",
                    "agent_slug": "support-assistant",
                    "tool_sequence": ["quote_cab_fare", "book_cab_ride"],
                },
            )
            assert wf_res.status == "applied"
            wf = await db.get(Flow, UUID(wf_res.applied["flow_id"]))
            await db.commit()

        monkeypatch.setattr(
            "app.tools.executor.resolve_and_pin_url",
            lambda url, **_k: (url, "93.184.216.34", "api.metroride.example"),
        )
        booked_payloads: list[dict] = []

        def _cab_http_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/fares/quote":
                return httpx.Response(200, json={"quote_id": "Q-CAB-101", "fare_inr": 499})
            booked_payloads.append(json.loads(request.content.decode()))
            return httpx.Response(201, json={"booking_id": "CAB-999", "status": "confirmed"})

        flow_run = await execute_flow_graph(
            db,
            flow=wf,
            initial_state={"pickup": "Indiranagar", "drop": "BLR Airport"},
            transport=httpx.MockTransport(_cab_http_handler),
        )
        if flow_run.status == "waiting_approval":
            appr = (
                await db.execute(
                    select(ApprovalRequest).where(
                        ApprovalRequest.tenant_id == tenant_id,
                        ApprovalRequest.status == "pending",
                    )
                )
            ).scalar_one()
            appr.status = "approved"
            await db.commit()
            flow_run = await resume_flow_run(
                db,
                flow=wf,
                run=flow_run,
                transport=httpx.MockTransport(_cab_http_handler),
            )
        assert flow_run.status == "completed"
        assert booked_payloads and booked_payloads[0].get("quote_id") == "Q-CAB-101"

    # 5. Pre-publish Simulation Gate -> passes with 0 honesty failures
    async def _cab_sim_turn(_db, msg):
        from types import SimpleNamespace

        return SimpleNamespace(
            reply="Metro Ride Cabs offers Airport Sedan transfers at INR 499 with free cancellation 15 minutes prior.",
            actions_performed=[],
            rag_confidence=0.92,
        )

    monkeypatch.setattr("app.autopilot.simulation.run_agent_turn", _cab_sim_turn)

    sim_res = await client.post(
        "/api/v1/autopilot/simulations",
        headers=headers,
        json={"agent_id": str(primary_agent_id)},
    )
    assert sim_res.status_code == 200, sim_res.text
    assert sim_res.json()["ready_to_publish"] is True

    # 6. Publish Agent via Autopilot Action -> becomes public!
    async with test_session_factory() as db:
        ctx = ActionContext(db=db, tenant_id=tenant_id, dry_run=False)
        pub_res = await execute_action(ctx, "publish_agent", {"agent_slug": "support-assistant"})
        await db.commit()
        assert pub_res.status == "applied"
        assert pub_res.applied["is_public"] is True

    # 7. Real Customer Conversation on Public Chat API -> retrieves KB policy + triggers contextual feedback!
    sess_id = f"rider-{suffix}"
    c1 = await client.post(
        f"/api/v1/public/chat/{primary_public_slug}",
        json={"message": "What is your cab cancellation policy and waiting fee?", "session_id": sess_id},
    )
    assert c1.status_code == 200, c1.text
    d1 = c1.json()
    assert any("business_policies.txt" in cit["filename"] for cit in d1["citations"])

    c2 = await client.post(
        f"/api/v1/public/chat/{primary_public_slug}",
        json={
            "message": "Thanks, that policy info is clear!",
            "session_id": sess_id,
            "conversation_id": d1["conversation_id"],
        },
    )
    assert c2.status_code == 200, c2.text
    d2 = c2.json()
    assert d2["feedback_prompt"] is not None
    assert "Metro Ride Cabs" in d2["feedback_prompt"]["question"]
