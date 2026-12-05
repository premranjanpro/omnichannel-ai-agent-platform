from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_superadmin, require_tenant
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    AuditLog,
    Conversation,
    EvalSuite,
    Flow,
    KnowledgeBase,
    Message,
    Tenant,
    TenantUsageQuota,
)
from app.database.session import get_db
from app.llm.base import ChatMessage
from app.llm.factory import get_llm_provider
from app.ops.blueprints import INDUSTRY_BLUEPRINTS
from app.orchestration.runtime import CanonicalMessage, run_agent_turn

router = APIRouter(prefix="/api/v1", tags=["fde-ops-evals-quotas"])


class SetQuotaRequest(BaseModel):
    plan: str = Field(default="pro", max_length=64)
    monthly_token_limit: int = Field(ge=0)
    voice_minutes_limit: int = Field(default=600, ge=0)
    api_rpm_limit: int = Field(default=120, ge=1, le=10000)


class CreateEvalRequest(BaseModel):
    agent_id: UUID
    name: str = Field(min_length=2, max_length=120)
    min_pass_rate: float = Field(default=0.8, ge=0.0, le=1.0)
    test_cases: list[dict[str, Any]] = Field(min_length=1)


@router.get("/ops/usage")
async def get_tenant_usage(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return active tenant's token and voice usage vs configured quota."""
    assert auth.tenant is not None
    res = await db.execute(
        select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == auth.tenant.id)
    )
    quota = res.scalar_one_or_none()
    if quota is None:
        return {
            "tenant_id": str(auth.tenant.id),
            "plan": auth.tenant.plan,
            "monthly_token_limit": 100_000,
            "tokens_used": 0,
            "voice_minutes_limit": 60,
            "voice_minutes_used": 0,
        }
    return {
        "tenant_id": str(quota.tenant_id),
        "plan": quota.plan,
        "monthly_token_limit": quota.monthly_token_limit,
        "tokens_used": quota.tokens_used,
        "voice_minutes_limit": quota.voice_minutes_limit,
        "voice_minutes_used": quota.voice_minutes_used,
    }


@router.post("/admin/tenants/{tenant_id}/quota")
async def set_tenant_quota(
    tenant_id: UUID,
    body: SetQuotaRequest,
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Superuser (premranjan.pro@gmail.com) configures tenant token & voice quotas."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    res = await db.execute(
        select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == tenant_id)
    )
    quota = res.scalar_one_or_none()
    if quota is None:
        quota = TenantUsageQuota(
            tenant_id=tenant_id,
            plan=body.plan,
            monthly_token_limit=body.monthly_token_limit,
            voice_minutes_limit=body.voice_minutes_limit,
            api_rpm_limit=getattr(body, "api_rpm_limit", 120),
        )
        db.add(quota)
    else:
        quota.plan = body.plan
        quota.monthly_token_limit = body.monthly_token_limit
        quota.voice_minutes_limit = body.voice_minutes_limit
        quota.api_rpm_limit = getattr(body, "api_rpm_limit", quota.api_rpm_limit)

    tenant.plan = body.plan
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=auth.user.id,
            action="superadmin.quota_updated",
            target_type="tenant_usage_quota",
            target_id=str(tenant_id),
            details_json={"plan": body.plan, "monthly_token_limit": body.monthly_token_limit},
        )
    )
    await db.commit()
    return {
        "tenant_id": str(tenant_id),
        "plan": quota.plan,
        "monthly_token_limit": quota.monthly_token_limit,
        "voice_minutes_limit": quota.voice_minutes_limit,
        "api_rpm_limit": quota.api_rpm_limit,
        "tokens_used": quota.tokens_used,
    }


@router.post("/ops/evals", status_code=status.HTTP_201_CREATED)
async def create_eval_suite(
    body: CreateEvalRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    a_res = await db.execute(
        select(Agent).where(Agent.id == body.agent_id, Agent.tenant_id == auth.tenant.id)
    )
    if a_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    suite = EvalSuite(
        tenant_id=auth.tenant.id,
        agent_id=body.agent_id,
        name=body.name.strip(),
        min_pass_rate=body.min_pass_rate,
        test_cases_json=body.test_cases,
    )
    db.add(suite)
    await db.commit()
    await db.refresh(suite)
    return {"eval_id": str(suite.id), "name": suite.name, "cases": len(suite.test_cases_json)}


@router.post("/ops/evals/{eval_id}/run")
async def run_eval_suite(
    eval_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Run Golden Eval Gate test cases against an agent and compute pass rate."""
    assert auth.tenant is not None
    res = await db.execute(
        select(EvalSuite).where(EvalSuite.id == eval_id, EvalSuite.tenant_id == auth.tenant.id)
    )
    suite = res.scalar_one_or_none()
    if suite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Eval suite not found")

    results: list[dict[str, Any]] = []
    passed_count = 0
    for idx, case in enumerate(suite.test_cases_json):
        query = str(case.get("query", ""))
        expected = str(case.get("expected_contains", "")).lower()
        turn = await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=auth.tenant.id,
                agent_id=suite.agent_id,
                text=query,
                channel="eval",
                external_user_id=f"eval-{suite.id}-{idx}",
            ),
        )
        ok = bool(turn.reply) and (not expected or expected in turn.reply.lower())
        if ok:
            passed_count += 1
        results.append({"query": query, "passed": ok, "reply_preview": turn.reply[:160]})

    total = max(1, len(suite.test_cases_json))
    pass_rate = round(passed_count / total, 4)
    gate_passed = pass_rate >= suite.min_pass_rate
    suite.last_pass_rate = pass_rate
    suite.last_passed = gate_passed
    await db.commit()

    return {
        "eval_id": str(suite.id),
        "pass_rate": pass_rate,
        "min_pass_rate": suite.min_pass_rate,
        "gate_passed": gate_passed,
        "results": results,
    }


@router.post("/ops/blueprints/{industry}/provision", status_code=status.HTTP_201_CREATED)
async def provision_industry_blueprint(
    industry: str,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """One-click provision Agent + Knowledge Base + Starter Flow + Golden Eval Suite."""
    assert auth.tenant is not None
    key = industry.strip().lower()
    bp = INDUSTRY_BLUEPRINTS.get(key)
    if bp is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown blueprint '{industry}'. Available: {', '.join(INDUSTRY_BLUEPRINTS)}",
        )

    base_slug = bp["agent_slug"]
    public_slug = f"{auth.tenant.slug}-{base_slug}"
    existing = await db.execute(
        select(Agent).where(Agent.tenant_id == auth.tenant.id, Agent.slug == base_slug)
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Blueprint '{key}' already provisioned for this tenant",
        )

    agent = Agent(
        tenant_id=auth.tenant.id,
        name=bp["agent_name"],
        slug=base_slug,
        public_slug=public_slug,
        industry=key,
        system_prompt=bp["system_prompt"],
        is_public=True,
    )
    kb = KnowledgeBase(
        tenant_id=auth.tenant.id,
        name=bp["kb_name"],
        description=f"Auto-provisioned {key} knowledge base",
    )
    db.add_all([agent, kb])
    await db.flush()

    db.add(
        AgentKnowledgeBase(
            tenant_id=auth.tenant.id,
            agent_id=agent.id,
            knowledge_base_id=kb.id,
        )
    )
    flow = Flow(
        tenant_id=auth.tenant.id,
        agent_id=agent.id,
        name=f"{bp['agent_name']} Starter Flow",
        nodes_json=[
            {"id": "n1", "type": "trigger", "data": {}},
            {"id": "n2", "type": "ai_reply", "data": {"prompt": bp["system_prompt"]}},
        ],
        edges_json=[{"id": "e1", "source": "n1", "target": "n2"}],
    )
    eval_suite = EvalSuite(
        tenant_id=auth.tenant.id,
        agent_id=agent.id,
        name=f"{key.title()} Golden Eval",
        test_cases_json=bp["eval_cases"],
    )
    db.add_all([flow, eval_suite])
    await db.commit()
    return {
        "industry": key,
        "agent_id": str(agent.id),
        "public_slug": agent.public_slug,
        "knowledge_base_id": str(kb.id),
        "flow_id": str(flow.id),
        "eval_id": str(eval_suite.id),
    }


class ShadowReplayRequest(BaseModel):
    agent_id: UUID
    candidate_system_prompt: str = Field(min_length=1, max_length=8000)
    candidate_model: str | None = Field(default=None, max_length=120)
    limit: int = Field(default=5, ge=1, le=20)


class BillingWebhookRequest(BaseModel):
    tenant_id: UUID
    plan: str = Field(pattern=r"^(free|starter|pro|enterprise)$")
    monthly_token_limit: int = Field(ge=1000)
    voice_minutes_limit: int = Field(ge=0)
    event_id: str = Field(min_length=3, max_length=120)


@router.post("/ops/shadow-replay")
async def shadow_replay(
    body: ShadowReplayRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Replay recent user messages against a candidate prompt/model without affecting live users."""
    assert auth.tenant is not None
    a_res = await db.execute(
        select(Agent).where(Agent.id == body.agent_id, Agent.tenant_id == auth.tenant.id)
    )
    agent = a_res.scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    msg_res = await db.execute(
        select(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.tenant_id == auth.tenant.id,
            Conversation.agent_id == agent.id,
            Message.role == "user",
        )
        .order_by(Message.created_at.desc())
        .limit(body.limit)
    )
    user_msgs = list(msg_res.scalars().all())
    provider = get_llm_provider(agent.llm_provider)
    model_name = body.candidate_model or agent.llm_model

    comparisons: list[dict[str, Any]] = []
    for m in user_msgs:
        cand_res = await provider.generate(
            [
                ChatMessage(role="system", content=body.candidate_system_prompt),
                ChatMessage(role="user", content=m.content),
            ],
            model=model_name,
            temperature=agent.temperature,
        )
        comparisons.append(
            {
                "user_message": m.content,
                "candidate_reply": cand_res.content,
                "candidate_model": cand_res.model,
            }
        )

    return {"agent_id": str(agent.id), "replayed_count": len(comparisons), "results": comparisons}


@router.post("/ops/billing/webhook")
async def billing_webhook(
    body: BillingWebhookRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Process subscription/plan upgrade webhook and update tenant quotas."""
    tenant = await db.get(Tenant, body.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    q_res = await db.execute(
        select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == body.tenant_id)
    )
    quota = q_res.scalar_one_or_none()
    if quota is None:
        quota = TenantUsageQuota(
            tenant_id=body.tenant_id,
            plan=body.plan,
            monthly_token_limit=body.monthly_token_limit,
            voice_minutes_limit=body.voice_minutes_limit,
            api_rpm_limit=getattr(body, "api_rpm_limit", 120),
        )
        db.add(quota)
    else:
        quota.plan = body.plan
        quota.monthly_token_limit = body.monthly_token_limit
        quota.voice_minutes_limit = body.voice_minutes_limit
        quota.api_rpm_limit = getattr(body, "api_rpm_limit", quota.api_rpm_limit)

    tenant.plan = body.plan
    db.add(
        AuditLog(
            tenant_id=body.tenant_id,
            action="billing.plan_updated",
            target_type="tenant_usage_quota",
            target_id=body.event_id,
            details_json={"plan": body.plan, "monthly_token_limit": body.monthly_token_limit},
        )
    )
    await db.commit()
    return {"status": "updated", "tenant_id": str(body.tenant_id), "plan": body.plan}
