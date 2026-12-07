from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.autopilot.actions import (
    ACTION_REGISTRY,
    execute_action,
    register_builtin_actions,
    undo_registered_action,
)
from app.autopilot.schemas import ActionContext
from app.database.models import (
    Agent,
    AgentScheduleConfig,
    ApiConnection,
    ApiTool,
    AuditLog,
    KnowledgeBase,
    PlatformIncident,
    Tenant,
    TenantRole,
)
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, LLMToolResponse, StreamChunk, ToolSpec
from app.llm.structured import BudgetExceededError, generate_structured
from app.main import app
from app.orchestration.runtime import CanonicalMessage, run_agent_turn
from app.tools.effects import EffectClass, ToolStatus, classify_tool_effect, raise_effect_class
from app.tools.executor import execute_api_tool


class _ScriptedProvider(LLMProvider):
    def __init__(self, name: str, responses: list[str | Exception]):
        self.provider_name = name
        self._responses = list(responses)
        self.calls = 0

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2) -> LLMResponse:
        self.calls += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMResponse(content=item, provider=self.provider_name, model=model, input_tokens=20, output_tokens=15)

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        model: str,
        temperature: float = 0.2,
    ) -> LLMToolResponse:
        self.calls += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMToolResponse(content=item, provider=self.provider_name, model=model, input_tokens=20, output_tokens=15, tool_calls=[])

    async def stream(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2):
        yield StreamChunk(delta="", done=True)


def test_no_duplicate_routes_in_fastapi_app():
    seen: dict[tuple[str, str], str] = {}
    duplicates: list[tuple[str, str]] = []
    for route in app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None) or set()
        if not path:
            continue
        for method in methods:
            if method in {"HEAD", "OPTIONS"}:
                continue
            key = (method, path)
            if key in seen:
                duplicates.append(key)
            else:
                seen[key] = getattr(route, "name", "")
    assert duplicates == [], f"Duplicate routes found: {duplicates}"


def test_multi_signal_tool_effect_classifier():
    pure_read = classify_tool_effect(http_method="GET", name="list_classes", path="/classes")
    assert pure_read.effect_class == EffectClass.READ
    assert pure_read.requires_confirmation is False

    mutating_get = classify_tool_effect(http_method="GET", name="confirm_booking", path="/bookings/confirm")
    assert mutating_get.effect_class == EffectClass.EXTERNAL_SIDE_EFFECT
    assert mutating_get.requires_confirmation is True

    pay = classify_tool_effect(http_method="POST", name="charge_card", path="/payments/charge")
    assert pay.effect_class == EffectClass.FINANCIAL
    assert pay.requires_confirmation is True

    delete_op = classify_tool_effect(http_method="DELETE", name="remove_member", path="/members/{id}")
    assert delete_op.effect_class == EffectClass.DESTRUCTIVE
    assert delete_op.requires_confirmation is True

    # LLM hint can raise severity, never lower it
    assert raise_effect_class(EffectClass.FINANCIAL, EffectClass.READ) == EffectClass.FINANCIAL
    assert raise_effect_class(EffectClass.READ, EffectClass.WRITE) == EffectClass.WRITE


@pytest.mark.asyncio
async def test_onboarding_pipeline_canonical_tool_status_and_custom_industry(client, test_session_factory):
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Iron Gym",
            "tenant_slug": f"iron-gym-{uuid4().hex[:6]}",
            "full_name": "Gym Owner",
            "email": f"gym-{uuid4().hex[:6]}@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    gym_spec = {
        "openapi": "3.0.0",
        "info": {"title": "Gym API", "version": "1.0.0"},
        "servers": [{"url": "https://gym.example.com"}],
        "paths": {
            "/classes": {
                "get": {
                    "operationId": "list_gym_classes",
                    "summary": "List available fitness classes",
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/memberships/enroll": {
                "post": {
                    "operationId": "enroll_member",
                    "summary": "Enroll a new gym member",
                    "responses": {"201": {"description": "Created"}},
                }
            },
        },
    }

    res = await client.post(
        "/api/v1/tenants/me/onboarding-pipeline",
        headers=headers,
        json={
            "template_key": "gym",  # Not in the old 6-industry regex!
            "api_name": "Gym Core API",
            "auth_type": "bearer",
            "spec_json": gym_spec,
            "rag_text": "Monthly membership is 2000 INR. Open 6 AM to 10 PM.",
            "test_prompt": "What is the monthly membership fee?",
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["status"] == "completed"

    async with test_session_factory() as db:
        tools = (
            await db.execute(select(ApiTool).where(ApiTool.tenant_id == tenant_id))
        ).scalars().all()
        by_name = {t.name: t for t in tools}
        # Zero 'active' legacy statuses anywhere
        assert all(t.status in {s.value for s in ToolStatus} for t in tools)
        assert by_name["list_gym_classes"].status == ToolStatus.APPROVED.value
        assert by_name["enroll_member"].status == ToolStatus.PENDING_REVIEW.value

        conn = await db.get(ApiConnection, by_name["list_gym_classes"].connection_id)
        assert conn is not None and conn.auth_type == "bearer"
        conn.auth_type = "none"
        conn.allow_private_network = True
        await db.commit()

        # Approved READ tool executes immediately
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"classes": ["HIIT", "Yoga"]}))
        ok_run = await execute_api_tool(
            db,
            tenant_id=tenant_id,
            tool=by_name["list_gym_classes"],
            connection=conn,
            arguments={},
            transport=transport,
        )
        assert ok_run.status == "success"
        assert ok_run.data == {"classes": ["HIIT", "Yoga"]}

        # Unapproved WRITE tool is blocked
        blocked_run = await execute_api_tool(
            db,
            tenant_id=tenant_id,
            tool=by_name["enroll_member"],
            connection=conn,
            arguments={},
            transport=transport,
        )
        assert blocked_run.status == "blocked"


@pytest.mark.asyncio
async def test_generate_structured_repair_failover_and_budget(test_session_factory):
    class SamplePlan(BaseModel):
        business: str = Field(min_length=2)
        count: int = Field(ge=1)

    async with test_session_factory() as db:
        t = Tenant(name="StructT", slug=f"struct-{uuid4().hex[:6]}", autopilot_budget_inr=50.0)
        db.add(t)
        await db.commit()

        # 1. Fenced JSON + repair loop (attempt 1 invalid -> attempt 2 valid)
        p_repair = _ScriptedProvider(
            "groq",
            [
                '```json\n{"business": "A", "count": 0}\n```',
                '```json\n{"business": "Metro Gym", "count": 3}\n```',
            ],
        )
        res = await generate_structured(
            db,
            tenant_id=t.id,
            schema=SamplePlan,
            system="Produce plan",
            user="Metro Gym",
            providers_override=[(p_repair, "llama-3.3", "global")],
        )
        assert res.value == SamplePlan(business="Metro Gym", count=3)
        assert res.attempts == 2

        # 2. Provider 1 fails with 401 -> automatic failover to Provider 2
        p_fail = _ScriptedProvider("openai", [RuntimeError("401 invalid_api_key")])
        p_ok = _ScriptedProvider("gemini", ['{"business": "Sunrise Clinic", "count": 2}'])
        res2 = await generate_structured(
            db,
            tenant_id=t.id,
            schema=SamplePlan,
            system="Produce plan",
            user="Sunrise Clinic",
            providers_override=[
                (p_fail, "gpt-4o", "tenant_byok"),
                (p_ok, "gemini-2.0-flash", "global"),
            ],
        )
        assert res2.value.business == "Sunrise Clinic"
        assert res2.provider_used == "gemini"

        # 3. Over-budget tenant is rejected cleanly
        t.autopilot_budget_inr = 0.000001
        await db.commit()
        with pytest.raises(BudgetExceededError):
            await generate_structured(
                db,
                tenant_id=t.id,
                schema=SamplePlan,
                system="Produce plan",
                user="Over budget",
                providers_override=[(p_ok, "gemini-2.0-flash", "global")],
            )


@pytest.mark.asyncio
async def test_runtime_llm_failover_recovers_turn_and_logs_incident(monkeypatch, test_session_factory):
    p_bad = _ScriptedProvider("openai", [RuntimeError("401 Unauthorized: bad key")])
    p_good = _ScriptedProvider("groq", ["Recovered via fallback model!"])

    async def fake_chain(db, **_kwargs):
        return [
            (p_bad, "gpt-4o", "tenant_byok"),
            (p_good, "llama-3.3-70b", "global"),
        ]

    monkeypatch.setattr("app.orchestration.runtime.resolve_llm_with_failover", fake_chain)

    async with test_session_factory() as db:
        t = Tenant(name="FailoverT", slug=f"fo-{uuid4().hex[:6]}")
        db.add(t)
        await db.flush()
        ag = Agent(
            tenant_id=t.id,
            name="FailoverAg",
            slug=f"foag-{uuid4().hex[:6]}",
            public_slug=f"pub-foag-{uuid4().hex[:6]}",
            status="active",
        )
        db.add(ag)
        await db.commit()

        turn = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=t.id,
                agent_id=ag.id,
                text="Hello there",
                channel="web_public",
            ),
        )
        assert turn.reply == "Recovered via fallback model!"
        assert any(a.get("tool_name") == "llm_failover" for a in turn.actions_performed)
        incs = (
            await db.execute(select(PlatformIncident).where(PlatformIncident.tenant_id == t.id))
        ).scalars().all()
        assert any("API Key / Auth Error" in inc.title for inc in incs)


@pytest.mark.asyncio
async def test_action_registry_dry_run_apply_idempotent_audit_and_undo(test_session_factory):
    register_builtin_actions()
    assert {"create_roles", "create_agent", "create_kb"}.issubset(ACTION_REGISTRY.keys())

    async with test_session_factory() as db:
        t = Tenant(name="ActT", slug=f"act-{uuid4().hex[:6]}")
        db.add(t)
        await db.commit()

        # Dry run writes nothing
        dry_ctx = ActionContext(db=db, tenant_id=t.id, dry_run=True)
        dry_res = await execute_action(
            dry_ctx,
            "create_roles",
            {"roles": [{"role_key": "member", "display_name": "Gym Member"}]},
        )
        assert dry_res.status == "dry_run"
        assert (await db.execute(select(TenantRole).where(TenantRole.tenant_id == t.id))).scalars().all() == []

        # Live apply creates roles + agent + kb + AuditLog
        ctx = ActionContext(db=db, tenant_id=t.id, actor_kind="ai_autopilot", dry_run=False)
        r_res = await execute_action(
            ctx,
            "create_roles",
            {"roles": [{"role_key": "member", "display_name": "Gym Member"}]},
            action_key="roles.init",
        )
        assert r_res.status == "applied"

        # Idempotent re-apply skips
        r_again = await execute_action(
            ctx,
            "create_roles",
            {"roles": [{"role_key": "member", "display_name": "Gym Member"}]},
        )
        assert r_again.status == "skipped"

        a_res = await execute_action(
            ctx,
            "create_agent",
            {
                "name": "Gym Desk AI",
                "slug": "gym-desk",
                "industry": "fitness",
                "system_prompt": "Help gym members with classes and memberships.",
                "is_public": True,  # Hard rule: create_agent keeps is_public=False
            },
            action_key="agent.desk",
        )
        assert a_res.status == "applied"
        ag = await db.get(Agent, UUID(a_res.applied["agent_id"]))
        assert ag is not None and ag.is_public is False

        kb_res = await execute_action(
            ctx,
            "create_kb",
            {
                "name": "Gym Rules",
                "starter_doc_title": "rules.txt",
                "starter_doc_text": "Bring clean indoor shoes.",
                "attach_agent_id": a_res.applied["agent_id"],
            },
            action_key="kb.rules",
        )
        assert kb_res.status == "applied"
        await db.commit()

        # Audit logs recorded with actor_kind="ai_autopilot"
        audits = (
            await db.execute(select(AuditLog).where(AuditLog.tenant_id == t.id))
        ).scalars().all()
        assert {"autopilot.create_roles", "autopilot.create_agent", "autopilot.create_kb"}.issubset(
            {a.action for a in audits}
        )

        # Undo restores clean state
        await undo_registered_action(ctx, "create_kb", kb_res.undo or {})
        await undo_registered_action(ctx, "create_agent", a_res.undo or {})
        await undo_registered_action(ctx, "create_roles", r_res.undo or {})
        await db.commit()

        assert await db.get(KnowledgeBase, UUID(kb_res.applied["knowledge_base_id"])) is None
        assert await db.get(Agent, UUID(a_res.applied["agent_id"])) is None
        assert (await db.execute(select(TenantRole).where(TenantRole.tenant_id == t.id))).scalars().all() == []
