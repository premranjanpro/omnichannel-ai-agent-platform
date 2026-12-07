import json
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select

from app.autopilot.actions import execute_action, register_builtin_actions
from app.autopilot.executor import PlanLockConflictError, acquire_setup_lock, apply_plan, release_setup_lock
from app.autopilot.schemas import ActionContext
from app.database.models import ApiConnection, ApiTool, ApprovalRequest, Flow, SetupPlan
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, LLMToolResponse, StreamChunk, ToolSpec
from app.tools.effects import ToolStatus
from app.workflows.flow_engine import execute_flow_graph, resume_flow_run


class _SliceMockLLM(LLMProvider):
    def __init__(self, payload: dict):
        self.provider_name = "mock-slice"
        self._payload = json.dumps(payload)

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2) -> LLMResponse:
        return LLMResponse(content=self._payload, provider=self.provider_name, model=model, input_tokens=50, output_tokens=90)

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


_SLICES = [
    (
        "cab",
        "Metro Cabs",
        "We operate airport and city cab rides with instant fare quotes and bookings. Free cancel 15 mins prior.",
        {
            "openapi": "3.0.0",
            "info": {"title": "Cab API", "version": "1.0.0"},
            "servers": [{"url": "https://cab.example.com"}],
            "paths": {
                "/fares/quote": {
                    "get": {
                        "operationId": "quote_fare",
                        "summary": "Calculate cab fare quote",
                        "parameters": [{"name": "pickup", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "OK"}},
                    }
                },
                "/bookings": {
                    "post": {
                        "operationId": "create_booking",
                        "summary": "Create a cab booking",
                        "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"quote_id": {"type": "string"}}, "required": ["quote_id"]}}}},
                        "responses": {"201": {"description": "Created"}},
                    }
                },
            },
        },
        {
            "business_name": "Metro Cabs",
            "industry": "cab",
            "languages": ["en", "hi"],
            "tone": "friendly_concierge",
            "user_types": [{"role_key": "customer", "display_name": "Rider", "description": "Books rides"}],
            "offerings": [{"name": "Airport Sedan", "description": "Fixed fare airport cab", "price_hint": "1200 INR", "requires_live_action": True}],
            "capabilities": [
                {"key": "quote_fare", "title": "Quote Fare", "description": "Calculate cab fare", "mode": "live_api", "confidence": 0.9, "evidence": [{"kind": "swagger", "ref": "GET /fares/quote"}]},
                {"key": "create_booking", "title": "Create Booking", "description": "Book a cab", "mode": "live_api", "depends_on": ["quote_fare"], "confidence": 0.9, "evidence": [{"kind": "swagger", "ref": "POST /bookings"}]},
                {"key": "live_availability", "title": "Live Fleet Availability", "description": "Check live fleet", "mode": "live_api", "confidence": 0.8, "evidence": [{"kind": "owner_text", "ref": "desc"}]},
            ],
            "entities": [{"name": "Booking", "fields": ["quote_id", "pickup"], "source": "api", "id_field": "booking_id"}],
            "rules": [{"key": "cancel", "text": "Free cancel 15 mins prior.", "kind": "policy", "evidence": [{"kind": "owner_text", "ref": "desc"}], "enforceable_by": "prompt_only"}],
            "data_sources": [{"field": "fare", "origin": "api", "ref": "quote_fare", "freshness": "live"}],
            "journeys": [{"key": "book_cab", "trigger_examples": ["book cab"], "steps": [{"capability": "quote_fare", "on_fail": "handoff"}, {"capability": "create_booking", "on_fail": "handoff"}]}],
            "channels_wanted": ["web_chat"],
            "unknowns": ["What is the waiting charge per minute?"],
            "overall_confidence": 0.85,
        },
        {"pickup": "Noida", "input_text": "Noida to Airport"},
        lambda req: httpx.Response(200, json={"quote_id": "Q-101", "fare": 1200}) if req.url.path == "/fares/quote" else httpx.Response(201, json={"booking_id": "BK-101"}),
    ),
    (
        "hospital",
        "Sunrise Clinic",
        "Multi-specialty hospital offering doctor lookup and OPD appointment booking. Never diagnose medical conditions.",
        {
            "openapi": "3.0.0",
            "info": {"title": "Hospital API", "version": "1.0.0"},
            "servers": [{"url": "https://clinic.example.com"}],
            "paths": {
                "/doctors": {
                    "get": {
                        "operationId": "list_doctors",
                        "summary": "List doctors by department",
                        "parameters": [{"name": "department", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "OK"}},
                    }
                },
                "/appointments": {
                    "post": {
                        "operationId": "book_appointment",
                        "summary": "Book a patient appointment",
                        "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"doctor_id": {"type": "string"}}, "required": ["doctor_id"]}}}},
                        "responses": {"201": {"description": "Created"}},
                    }
                },
            },
        },
        {
            "business_name": "Sunrise Clinic",
            "industry": "hospital",
            "languages": ["en"],
            "tone": "empathetic_concierge",
            "user_types": [{"role_key": "patient", "display_name": "Patient", "description": "Books OPD slots"}],
            "offerings": [{"name": "OPD Consultation", "description": "Specialist consultation", "price_hint": "600 INR", "requires_live_action": True}],
            "capabilities": [
                {"key": "list_doctors", "title": "List Doctors", "description": "Find doctors", "mode": "live_api", "confidence": 0.9, "evidence": [{"kind": "swagger", "ref": "GET /doctors"}]},
                {"key": "book_appointment", "title": "Book Appointment", "description": "Book OPD slot", "mode": "live_api", "depends_on": ["list_doctors"], "confidence": 0.9, "evidence": [{"kind": "swagger", "ref": "POST /appointments"}]},
                {"key": "lab_report_status", "title": "Live Lab Report Status", "description": "Fetch live lab results", "mode": "live_api", "confidence": 0.7, "evidence": [{"kind": "owner_text", "ref": "desc"}]},
            ],
            "entities": [{"name": "Appointment", "fields": ["doctor_id", "department"], "source": "api", "id_field": "appointment_id"}],
            "rules": [{"key": "no_diagnosis", "text": "Never provide medical diagnosis; escalate emergencies.", "kind": "safety", "evidence": [{"kind": "owner_text", "ref": "desc"}], "enforceable_by": "guardrail"}],
            "data_sources": [{"field": "doctors", "origin": "api", "ref": "list_doctors", "freshness": "live"}],
            "journeys": [{"key": "book_opd", "trigger_examples": ["book doctor"], "steps": [{"capability": "list_doctors", "on_fail": "handoff"}, {"capability": "book_appointment", "on_fail": "handoff"}]}],
            "channels_wanted": ["web_chat", "whatsapp"],
            "unknowns": ["Which insurance TPAs are accepted?"],
            "overall_confidence": 0.86,
        },
        {"department": "cardiology", "input_text": "Book cardiology OPD"},
        lambda req: httpx.Response(200, json={"doctor_id": "DR-7", "name": "Dr. Mehta"}) if req.url.path == "/doctors" else httpx.Response(201, json={"appointment_id": "APT-7"}),
    ),
    (
        "gym",
        "Iron Pulse Gym",
        "Fitness studio with group classes and monthly memberships. Open 6 AM to 10 PM.",
        {
            "openapi": "3.0.0",
            "info": {"title": "Gym API", "version": "1.0.0"},
            "servers": [{"url": "https://gym.example.com"}],
            "paths": {
                "/classes": {
                    "get": {
                        "operationId": "list_classes",
                        "summary": "List fitness classes",
                        "parameters": [{"name": "day", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "OK"}},
                    }
                },
                "/enroll": {
                    "post": {
                        "operationId": "enroll_class",
                        "summary": "Enroll member in a class",
                        "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"class_id": {"type": "string"}}, "required": ["class_id"]}}}},
                        "responses": {"201": {"description": "Created"}},
                    }
                },
            },
        },
        {
            "business_name": "Iron Pulse Gym",
            "industry": "gym",
            "languages": ["en", "hi"],
            "tone": "energetic_coach",
            "user_types": [{"role_key": "member", "display_name": "Member", "description": "Attends fitness classes"}],
            "offerings": [{"name": "Monthly Membership", "description": "Unlimited gym & classes", "price_hint": "2000 INR", "requires_live_action": True}],
            "capabilities": [
                {"key": "list_classes", "title": "List Classes", "description": "View class schedule", "mode": "live_api", "confidence": 0.9, "evidence": [{"kind": "swagger", "ref": "GET /classes"}]},
                {"key": "enroll_class", "title": "Enroll Class", "description": "Book class spot", "mode": "live_api", "depends_on": ["list_classes"], "confidence": 0.9, "evidence": [{"kind": "swagger", "ref": "POST /enroll"}]},
                {"key": "trainer_calendar", "title": "Live Trainer Availability", "description": "Check trainer calendar", "mode": "live_api", "confidence": 0.7, "evidence": [{"kind": "owner_text", "ref": "desc"}]},
            ],
            "entities": [{"name": "ClassEnrollment", "fields": ["class_id", "day"], "source": "api", "id_field": "enrollment_id"}],
            "rules": [{"key": "hours", "text": "Open 6 AM to 10 PM daily.", "kind": "hours", "evidence": [{"kind": "owner_text", "ref": "desc"}], "enforceable_by": "prompt_only"}],
            "data_sources": [{"field": "classes", "origin": "api", "ref": "list_classes", "freshness": "live"}],
            "journeys": [{"key": "join_class", "trigger_examples": ["join yoga"], "steps": [{"capability": "list_classes", "on_fail": "handoff"}, {"capability": "enroll_class", "on_fail": "handoff"}]}],
            "channels_wanted": ["web_chat"],
            "unknowns": ["Do you offer trial passes?"],
            "overall_confidence": 0.88,
        },
        {"day": "monday", "input_text": "Join Monday yoga"},
        lambda req: httpx.Response(200, json={"class_id": "CLS-9", "name": "Yoga"}) if req.url.path == "/classes" else httpx.Response(201, json={"enrollment_id": "ENR-9"}),
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("slice_key,biz_name,desc,swagger,bp_payload,wf_state,mock_handler", _SLICES)
async def test_vertical_slice_g1_end_to_end_across_three_industries(
    client,
    test_session_factory,
    monkeypatch,
    slice_key,
    biz_name,
    desc,
    swagger,
    bp_payload,
    wf_state,
    mock_handler,
):
    async def fake_chain(db, **_kwargs):
        return [(_SliceMockLLM(bp_payload), "mock-deep", "global")]

    monkeypatch.setattr("app.llm.structured.resolve_llm_with_failover", fake_chain)

    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": biz_name,
            "tenant_slug": f"{slice_key}-{uuid4().hex[:6]}",
            "full_name": "Owner",
            "email": f"{slice_key}-{uuid4().hex[:6]}@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    # 1. Create BusinessBlueprint + SetupPlan + Questions via /api/v1/autopilot/blueprint
    bp_res = await client.post(
        "/api/v1/autopilot/blueprint",
        headers=headers,
        json={"text": desc, "swagger_spec": swagger, "api_name": f"{biz_name} API"},
    )
    assert bp_res.status_code == 201, bp_res.text
    bp_data = bp_res.json()
    plan_id = bp_data["plan_id"]

    # Honesty check: the unbacked 3rd capability was downgraded to unavailable
    matrix_by_key = {m["capability_key"]: m for m in bp_data["capability_matrix"]}
    assert any(m["mode"] == "unavailable" for m in matrix_by_key.values())
    assert sum(1 for m in matrix_by_key.values() if m["mode"] == "live_api") == 2

    # 2. Preview plan (dry_run)
    prev_res = await client.get(f"/api/v1/autopilot/plans/{plan_id}", headers=headers)
    assert prev_res.status_code == 200
    assert len(prev_res.json()["actions"]) >= 5

    # 3. Apply safe actions first -> risky actions pause in waiting_approval
    safe_res = await client.post(
        f"/api/v1/autopilot/plans/{plan_id}/apply",
        headers=headers,
        json={"approve_risky": False},
    )
    assert safe_res.status_code == 200
    assert safe_res.json()["status"] == "waiting_approval"

    # 4. Resume with explicit approval -> completes plan (including API import, tool bind, workflow, eval suite)
    full_res = await client.post(
        f"/api/v1/autopilot/plans/{plan_id}/resume",
        headers=headers,
        json={"approve_risky": True},
    )
    assert full_res.status_code == 200
    assert full_res.json()["status"] == "completed"

    # 5. Idempotent re-apply skips everything cleanly
    idem_res = await client.post(
        f"/api/v1/autopilot/plans/{plan_id}/apply",
        headers=headers,
        json={"approve_risky": True},
    )
    assert idem_res.status_code == 200
    assert all(a.get("idempotent") for a in idem_res.json()["actions"])

    # 6. Execute the auto-generated workflow against mock-from-Swagger transport!
    async with test_session_factory() as db:
        # Approve tools explicitly (simulating owner batch approval) & allow mock transport
        tools = (await db.execute(select(ApiTool).where(ApiTool.tenant_id == tenant_id))).scalars().all()
        assert len(tools) == 2
        for t in tools:
            t.status = ToolStatus.APPROVED.value
        conns = (await db.execute(select(ApiConnection).where(ApiConnection.tenant_id == tenant_id))).scalars().all()
        for c in conns:
            c.allow_private_network = True
        flow = (await db.execute(select(Flow).where(Flow.tenant_id == tenant_id))).scalar_one()
        await db.commit()

        transport = httpx.MockTransport(mock_handler)
        # First step (GET) executes; second step (POST write_confirm) pauses for approval!
        run = await execute_flow_graph(db, flow=flow, initial_state=wf_state, transport=transport)
        assert run.status == "waiting_approval"
        appr = await db.get(ApprovalRequest, UUID(run.state_json["approval_request_id"]))
        assert appr is not None and appr.status == "pending"

        # Approve and resume -> workflow completes end-to-end!
        appr.status = "approved"
        await db.commit()
        done_run = await resume_flow_run(db, flow=flow, run=run, transport=transport)
        assert done_run.status == "completed"
        assert "step_1_out" in done_run.state_json
        assert "step_2_out" in done_run.state_json

    # 7. Autopilot Home returns summary
    home = await client.get("/api/v1/autopilot/home", headers=headers)
    assert home.status_code == 200
    assert len(home.json()["ai_did"]) >= 4

    # 8. Rollback cleanly undoes reversible actions
    rb = await client.post(f"/api/v1/autopilot/plans/{plan_id}/rollback", headers=headers)
    assert rb.status_code == 200
    assert rb.json()["status"] == "rolled_back"
    assert len(rb.json()["undone"]) >= 4


@pytest.mark.asyncio
async def test_concurrency_lock_plan_diff_and_publish_gate_enforcement(client, test_session_factory):
    register_builtin_actions()
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Lock Corp",
            "tenant_slug": f"lock-{uuid4().hex[:6]}",
            "full_name": "Admin",
            "email": f"lock-{uuid4().hex[:6]}@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    async with test_session_factory() as db:
        # 1. Concurrency lock rejects second concurrent plan
        p1_id, p2_id = uuid4(), uuid4()
        holder = await acquire_setup_lock(db, tenant_id=tenant_id, plan_id=p1_id)
        with pytest.raises(PlanLockConflictError):
            await acquire_setup_lock(db, tenant_id=tenant_id, plan_id=p2_id)
        await release_setup_lock(db, tenant_id=tenant_id, holder=holder)

        # 2. publish_agent refuses to publish without a passing EvalSuite
        ctx = ActionContext(db=db, tenant_id=tenant_id)
        await execute_action(
            ctx,
            "create_agent",
            {"name": "Gate Agent", "slug": "gate-agent", "system_prompt": "Helpful test agent."},
        )
        pub_res = await execute_action(ctx, "publish_agent", {"agent_slug": "gate-agent"})
        assert pub_res.status == "failed"
        assert "evaluation suite" in (pub_res.error or "").lower()

    # 3. Settings endpoint updates automation_level & ui_mode
    st = await client.patch(
        "/api/v1/autopilot/settings",
        headers=headers,
        json={"automation_level": "autopilot", "ui_mode": "advanced", "autopilot_budget_inr": 100.0},
    )
    assert st.status_code == 200
    assert st.json()["automation_level"] == "autopilot"
    assert st.json()["ui_mode"] == "advanced"
