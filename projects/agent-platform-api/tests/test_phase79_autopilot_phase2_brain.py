import json
from pathlib import Path
import re
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.autopilot.blueprint import analyze_business
from app.autopilot.planner import build_setup_plan
from app.autopilot.questions import generate_setup_questions
from app.database.models import (
    Agent,
    BusinessBlueprintRecord,
    CapabilityMatrixEntry,
    KnowledgeBase,
    Tenant,
)
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, LLMToolResponse, StreamChunk, ToolSpec
from app.orchestration.runtime import CanonicalMessage, run_agent_turn

_FORBIDDEN_INDUSTRY_WORDS = ("cab", "hospital", "gym", "hotel", "school", "salon", "pharmacy")


class _FixedJsonProvider(LLMProvider):
    def __init__(self, payload: dict | str, name: str = "mock-brain"):
        self.provider_name = name
        self._text = payload if isinstance(payload, str) else json.dumps(payload)

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2) -> LLMResponse:
        return LLMResponse(content=self._text, provider=self.provider_name, model=model, input_tokens=40, output_tokens=80)

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        model: str,
        temperature: float = 0.2,
    ) -> LLMToolResponse:
        return LLMToolResponse(content=self._text, provider=self.provider_name, model=model, input_tokens=40, output_tokens=80, tool_calls=[])

    async def stream(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2):
        yield StreamChunk(delta="", done=True)


def test_autopilot_engine_contains_zero_hardcoded_industry_literals():
    """CI Gate: app/autopilot/** must stay 100% industry-agnostic."""
    autopilot_dir = Path(__file__).resolve().parents[1] / "app" / "autopilot"
    pattern = re.compile(r"\b(" + "|".join(_FORBIDDEN_INDUSTRY_WORDS) + r")\b", re.IGNORECASE)
    violations: list[str] = []
    for py_file in autopilot_dir.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        for m in pattern.finditer(content):
            violations.append(f"{py_file.name}: matched '{m.group(0)}'")
    assert violations == [], f"Industry hardcoding found in autopilot engine: {violations}"


@pytest.mark.asyncio
async def test_business_brain_honesty_downgrade_planner_and_questions(test_session_factory):
    # Swagger has quote_fare and create_booking, but NO availability endpoint
    swagger = {
        "openapi": "3.0.0",
        "info": {"title": "Mobility API", "version": "1.0.0"},
        "servers": [{"url": "https://api.mobility.example.com"}],
        "paths": {
            "/fares/quote": {
                "get": {
                    "operationId": "quote_fare",
                    "summary": "Calculate fare quote for a route",
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/bookings": {
                "post": {
                    "operationId": "create_booking",
                    "summary": "Create a new ride booking",
                    "responses": {"201": {"description": "Created"}},
                }
            },
        },
    }

    # Mock LLM optimistically claims check_availability is live_api -> resolver MUST downgrade it!
    llm_blueprint = {
        "business_name": "Metro Mobility",
        "industry": "mobility",
        "languages": ["en", "hi"],
        "tone": "friendly_concierge",
        "user_types": [
            {"role_key": "customer", "display_name": "Rider", "description": "Books rides"},
            {"role_key": "driver", "display_name": "Driver", "description": "Fulfills rides"},
        ],
        "offerings": [
            {"name": "Airport Transfer", "description": "Fixed-rate airport rides", "price_hint": "1200 INR", "requires_live_action": True}
        ],
        "capabilities": [
            {
                "key": "quote_fare",
                "title": "Fare Quote",
                "description": "Calculate fare quote",
                "mode": "live_api",
                "confidence": 0.9,
                "evidence": [{"kind": "swagger", "ref": "GET /fares/quote"}],
            },
            {
                "key": "create_booking",
                "title": "Create Booking",
                "description": "Create a ride booking",
                "mode": "live_api",
                "depends_on": ["quote_fare"],
                "confidence": 0.9,
                "evidence": [{"kind": "swagger", "ref": "POST /bookings"}],
            },
            {
                "key": "check_availability",
                "title": "Live Availability Check",
                "description": "Check real-time fleet availability",
                "mode": "live_api",  # Hallucinated by LLM — no API exists!
                "confidence": 0.85,
                "evidence": [{"kind": "owner_text", "ref": "owner_description"}],
            },
            {
                "key": "cancellation_policy",
                "title": "Cancellation Policy",
                "description": "Explain refund and cancellation rules",
                "mode": "knowledge_only",
                "confidence": 0.8,
                "evidence": [{"kind": "document", "ref": "policy.pdf"}],
            },
        ],
        "entities": [{"name": "Booking", "fields": ["pickup", "drop", "fare"], "source": "api", "id_field": "booking_id"}],
        "rules": [
            {
                "key": "free_cancel_window",
                "text": "Free cancellation up to 15 minutes before pickup.",
                "kind": "policy",
                "evidence": [{"kind": "document", "ref": "policy.pdf"}],
                "enforceable_by": "prompt_only",
            }
        ],
        "data_sources": [{"field": "fare", "origin": "api", "ref": "quote_fare", "freshness": "live"}],
        "journeys": [
            {"key": "book_trip", "trigger_examples": ["book airport ride"], "steps": [{"capability": "quote_fare", "on_fail": "handoff"}, {"capability": "create_booking", "on_fail": "handoff"}]}
        ],
        "channels_wanted": ["web_chat", "whatsapp"],
        "unknowns": ["What are the night surcharge hours?", "Do you accept cash payments?"],
        "overall_confidence": 0.82,
    }

    async with test_session_factory() as db:
        t = Tenant(name="Metro Mobility", slug=f"mob-{uuid4().hex[:6]}")
        db.add(t)
        await db.flush()
        db.add(KnowledgeBase(tenant_id=t.id, name="Cancellation Policy & FAQ", description="Cancellation rules and refund policy"))
        await db.commit()

        rec, bp, matrix = await analyze_business(
            db,
            tenant_id=t.id,
            text="We run airport transfers in NCR with fixed fares and 15 min free cancellation.",
            swagger_spec=swagger,
            providers_override=[(_FixedJsonProvider(llm_blueprint), "mock-deep", "global")],
        )
        await db.commit()

        assert rec.version == 1
        by_key = {c.key: c for c in bp.capabilities}
        assert by_key["quote_fare"].mode == "live_api"
        assert by_key["create_booking"].mode == "live_api"
        assert by_key["cancellation_policy"].mode == "knowledge_only"
        # Code-enforced honesty downgrade!
        assert by_key["check_availability"].mode == "unavailable"
        assert by_key["check_availability"].missing

        # Tenant profile synced
        await db.refresh(t)
        assert t.industry == "mobility"
        assert "airport transfers" in t.description

        # CapabilityMatrix persisted
        db_matrix = (
            await db.execute(select(CapabilityMatrixEntry).where(CapabilityMatrixEntry.tenant_id == t.id))
        ).scalars().all()
        assert len(db_matrix) == 4

        # Planner builds roles + KB + Support & Booking archetypes (no Operations since no status/tracking tool)
        plan, actions = await build_setup_plan(
            db,
            tenant_id=t.id,
            blueprint_record=rec,
            blueprint=bp,
            matrix_rows=matrix,
            mode="copilot",
        )
        action_keys = [a.key for a in actions]
        assert "roles.init" in action_keys
        assert "kb.primary" in action_keys
        assert "agent.support-assistant" in action_keys
        assert "agent.booking-specialist" in action_keys
        assert "agent.operations-specialist" not in action_keys

        # Questions capped <= 5 and prioritize missing availability capability + unknowns
        questions = await generate_setup_questions(
            db, tenant_id=t.id, plan_id=plan.id, blueprint=bp, actions=actions, max_questions=5
        )
        assert 1 <= len(questions) <= 5
        assert any(q.key == "capability.check_availability" for q in questions)


@pytest.mark.asyncio
async def test_api_less_tenant_gets_single_support_agent_and_runtime_honesty_guard(monkeypatch, test_session_factory):
    hallucinating_llm = _FixedJsonProvider(
        "Yes! I checked live availability and a slot is available right now for 5 PM!",
        name="mock-hallucinator",
    )

    async def fake_chain(db, **_kwargs):
        return [(hallucinating_llm, "mock-deep", "global")]

    monkeypatch.setattr("app.orchestration.runtime.resolve_llm_with_failover", fake_chain)

    async with test_session_factory() as db:
        t = Tenant(name="DocsOnly Co", slug=f"docsonly-{uuid4().hex[:6]}")
        db.add(t)
        await db.flush()
        ag = Agent(
            tenant_id=t.id,
            name="DocsOnly AI",
            slug=f"docag-{uuid4().hex[:6]}",
            public_slug=f"pub-docag-{uuid4().hex[:6]}",
            status="active",
        )
        db.add(ag)
        db.add(
            CapabilityMatrixEntry(
                tenant_id=t.id,
                capability_key="check_availability",
                title="Live Availability Check",
                mode="unavailable",
                backing_json=[],
                missing_json=["availability API"],
                confidence=0.3,
            )
        )
        await db.commit()

        turn = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=t.id,
                agent_id=ag.id,
                text="Can you check live availability for 5 PM?",
                channel="web_public",
            ),
        )
        assert "cannot verify live status" in turn.reply.lower()
        assert any(a.get("tool_name") == "capability_honesty_guard" for a in turn.actions_performed)
