from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_superadmin, require_tenant
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    ApiRequestLog,
    AuditLog,
    Conversation,
    EvalSuite,
    Flow,
    KnowledgeBase,
    Message,
    PlatformDefaultConfig,
    Tenant,
    TenantControlConfig,
    TenantUsageQuota,
)
from app.database.session import get_db
from app.llm.base import ChatMessage
from app.llm.factory import get_llm_provider
from app.ops.blueprints import INDUSTRY_BLUEPRINTS
from app.orchestration.runtime import CanonicalMessage, run_agent_turn
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", tags=["fde-ops-evals-quotas"])


class SetQuotaRequest(BaseModel):
    plan: str = Field(default="pro", max_length=64)
    is_unlimited: bool = False
    monthly_token_limit: int = Field(default=500_000, ge=0)
    daily_token_limit: int = Field(default=25_000, ge=0)
    voice_minutes_limit: int = Field(default=300, ge=0)
    api_rpm_limit: int = Field(default=120, ge=1, le=10000)
    max_agents: int = Field(default=10, ge=1, le=1000)
    max_knowledge_bases: int = Field(default=20, ge=1, le=1000)
    features: dict[str, bool] = Field(
        default_factory=lambda: {
            "allow_public_chat": True,
            "allow_whatsapp": True,
            "allow_voice": True,
            "allow_custom_plugins": True,
            "require_human_approval_for_email": False,
        }
    )
    admin_notes: str = Field(default="", max_length=2000)
    apply_default: bool = False


DEFAULT_FEATURES = {
    "allow_public_chat": True,
    "allow_whatsapp": True,
    "allow_voice": True,
    "allow_custom_plugins": True,
    "require_human_approval_for_email": False,
}


async def _get_or_create_platform_default(db: AsyncSession) -> PlatformDefaultConfig:
    cfg = (
        await db.execute(
            select(PlatformDefaultConfig).where(PlatformDefaultConfig.key == "default")
        )
    ).scalar_one_or_none()
    if cfg is None:
        cfg = PlatformDefaultConfig(key="default", features_json=dict(DEFAULT_FEATURES))
        db.add(cfg)
        await db.commit()
        await db.refresh(cfg)
    return cfg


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


@router.get("/admin/default-quota")
async def get_default_quota(
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Superadmin: get platform-wide default quota & control template."""
    cfg = await _get_or_create_platform_default(db)
    return {
        "plan": cfg.plan,
        "is_unlimited": cfg.is_unlimited,
        "monthly_token_limit": cfg.monthly_token_limit,
        "daily_token_limit": cfg.daily_token_limit,
        "voice_minutes_limit": cfg.voice_minutes_limit,
        "api_rpm_limit": cfg.api_rpm_limit,
        "max_agents": cfg.max_agents,
        "max_knowledge_bases": cfg.max_knowledge_bases,
        "features": {**DEFAULT_FEATURES, **(cfg.features_json or {})},
    }


@router.put("/admin/default-quota")
async def update_default_quota(
    body: SetQuotaRequest,
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Superadmin: update platform-wide default quota & control template."""
    cfg = await _get_or_create_platform_default(db)
    cfg.plan = body.plan
    cfg.is_unlimited = body.is_unlimited
    cfg.monthly_token_limit = body.monthly_token_limit
    cfg.daily_token_limit = body.daily_token_limit
    cfg.voice_minutes_limit = body.voice_minutes_limit
    cfg.api_rpm_limit = body.api_rpm_limit
    cfg.max_agents = body.max_agents
    cfg.max_knowledge_bases = body.max_knowledge_bases
    cfg.features_json = {**DEFAULT_FEATURES, **(body.features or {})}
    db.add(
        AuditLog(
            tenant_id=None,
            actor_user_id=auth.user.id,
            action="superadmin.default_quota_updated",
            target_type="platform_default_config",
            target_id="default",
            details_json={"plan": cfg.plan, "is_unlimited": cfg.is_unlimited},
        )
    )
    await db.commit()
    return {
        "plan": cfg.plan,
        "is_unlimited": cfg.is_unlimited,
        "monthly_token_limit": cfg.monthly_token_limit,
        "daily_token_limit": cfg.daily_token_limit,
        "voice_minutes_limit": cfg.voice_minutes_limit,
        "api_rpm_limit": cfg.api_rpm_limit,
        "max_agents": cfg.max_agents,
        "max_knowledge_bases": cfg.max_knowledge_bases,
        "features": cfg.features_json,
    }


@router.get("/admin/tenants/{tenant_id}/quota-usage")
async def get_tenant_quota_and_usage(
    tenant_id: UUID,
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Superadmin: inspect tenant's current quota, controls, today/month used vs remaining, and 7-day breakdown."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    default_cfg = await _get_or_create_platform_default(db)
    quota = (
        await db.execute(select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == tenant_id))
    ).scalar_one_or_none()
    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant_id))
    ).scalar_one_or_none()

    is_unlimited = ctrl.is_unlimited if ctrl else default_cfg.is_unlimited
    plan = quota.plan if quota else (tenant.plan or default_cfg.plan)
    monthly_limit = quota.monthly_token_limit if quota else default_cfg.monthly_token_limit
    daily_limit = ctrl.daily_token_limit if ctrl else default_cfg.daily_token_limit
    voice_limit = quota.voice_minutes_limit if quota else default_cfg.voice_minutes_limit
    rpm_limit = quota.api_rpm_limit if quota else default_cfg.api_rpm_limit
    max_agents = ctrl.max_agents if ctrl else default_cfg.max_agents
    max_kbs = ctrl.max_knowledge_bases if ctrl else default_cfg.max_knowledge_bases
    features = {**DEFAULT_FEATURES, **((ctrl.features_json if ctrl else default_cfg.features_json) or {})}
    admin_notes = ctrl.admin_notes if ctrl else ""

    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    seven_days_ago = today_start - timedelta(days=6)

    msgs = (
        await db.execute(
            select(Message.created_at, Message.input_tokens, Message.output_tokens)
            .where(Message.tenant_id == tenant_id, Message.created_at >= min(month_start, seven_days_ago))
        )
    ).all()
    reqs = (
        await db.execute(
            select(ApiRequestLog.created_at)
            .where(ApiRequestLog.tenant_id == tenant_id, ApiRequestLog.created_at >= min(month_start, seven_days_ago))
        )
    ).scalars().all()

    agents_count = int(
        (await db.execute(select(func.count(Agent.id)).where(Agent.tenant_id == tenant_id))).scalar() or 0
    )
    kbs_count = int(
        (await db.execute(select(func.count(KnowledgeBase.id)).where(KnowledgeBase.tenant_id == tenant_id))).scalar() or 0
    )

    tokens_today = 0
    messages_today = 0
    tokens_month = 0
    day_buckets: dict[str, dict[str, int]] = {}
    for i in range(7):
        d_key = (today_start - timedelta(days=6 - i)).strftime("%Y-%m-%d")
        day_buckets[d_key] = {"tokens": 0, "messages": 0, "requests": 0}

    for created_at, in_tok, out_tok in msgs:
        dt = created_at if created_at.tzinfo else created_at.replace(tzinfo=UTC)
        tok = int(in_tok or 0) + int(out_tok or 0)
        if dt >= month_start:
            tokens_month += tok
        if dt >= today_start:
            tokens_today += tok
            messages_today += 1
        d_key = dt.strftime("%Y-%m-%d")
        if d_key in day_buckets:
            day_buckets[d_key]["tokens"] += tok
            day_buckets[d_key]["messages"] += 1

    requests_today = 0
    requests_month = 0
    for r_dt in reqs:
        dt = r_dt if r_dt.tzinfo else r_dt.replace(tzinfo=UTC)
        if dt >= month_start:
            requests_month += 1
        if dt >= today_start:
            requests_today += 1
        d_key = dt.strftime("%Y-%m-%d")
        if d_key in day_buckets:
            day_buckets[d_key]["requests"] += 1

    recorded_tokens_month = max(tokens_month, quota.tokens_used if quota else 0)
    voice_used = quota.voice_minutes_used if quota else 0

    return {
        "tenant": {"id": str(tenant.id), "name": tenant.name, "slug": tenant.slug, "status": tenant.status},
        "quota": {
            "plan": plan,
            "is_unlimited": is_unlimited,
            "monthly_token_limit": monthly_limit,
            "daily_token_limit": daily_limit,
            "voice_minutes_limit": voice_limit,
            "api_rpm_limit": rpm_limit,
            "max_agents": max_agents,
            "max_knowledge_bases": max_kbs,
            "features": features,
            "admin_notes": admin_notes,
            "is_using_default": quota is None and ctrl is None,
        },
        "usage": {
            "tokens_used_month": recorded_tokens_month,
            "tokens_remaining_month": None if is_unlimited else max(0, monthly_limit - recorded_tokens_month),
            "tokens_used_today": tokens_today,
            "tokens_remaining_today": None if is_unlimited else max(0, daily_limit - tokens_today),
            "voice_minutes_used": voice_used,
            "voice_minutes_remaining": None if is_unlimited else max(0, voice_limit - voice_used),
            "agents_count": agents_count,
            "knowledge_bases_count": kbs_count,
            "messages_today": messages_today,
            "requests_today": requests_today,
            "requests_month": requests_month,
        },
        "daily_breakdown": [
            {"date": d_key, **vals} for d_key, vals in day_buckets.items()
        ],
    }


@router.post("/admin/tenants/{tenant_id}/quota")
async def set_tenant_quota(
    tenant_id: UUID,
    body: SetQuotaRequest,
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Superuser configures tenant token, daily, voice, RPM, feature flags & controls."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    if body.apply_default:
        d = await _get_or_create_platform_default(db)
        plan = d.plan
        is_unlimited = d.is_unlimited
        monthly_limit = d.monthly_token_limit
        daily_limit = d.daily_token_limit
        voice_limit = d.voice_minutes_limit
        rpm_limit = d.api_rpm_limit
        max_agents = d.max_agents
        max_kbs = d.max_knowledge_bases
        features = {**DEFAULT_FEATURES, **(d.features_json or {})}
        notes = body.admin_notes
    else:
        plan = body.plan
        is_unlimited = body.is_unlimited
        monthly_limit = body.monthly_token_limit
        daily_limit = body.daily_token_limit
        voice_limit = body.voice_minutes_limit
        rpm_limit = body.api_rpm_limit
        max_agents = body.max_agents
        max_kbs = body.max_knowledge_bases
        features = {**DEFAULT_FEATURES, **(body.features or {})}
        notes = body.admin_notes

    res = await db.execute(
        select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == tenant_id)
    )
    quota = res.scalar_one_or_none()
    if quota is None:
        quota = TenantUsageQuota(
            tenant_id=tenant_id,
            plan=plan,
            monthly_token_limit=monthly_limit,
            voice_minutes_limit=voice_limit,
            api_rpm_limit=rpm_limit,
        )
        db.add(quota)
    else:
        quota.plan = plan
        quota.monthly_token_limit = monthly_limit
        quota.voice_minutes_limit = voice_limit
        quota.api_rpm_limit = rpm_limit

    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if ctrl is None:
        ctrl = TenantControlConfig(
            tenant_id=tenant_id,
            is_unlimited=is_unlimited,
            daily_token_limit=daily_limit,
            max_agents=max_agents,
            max_knowledge_bases=max_kbs,
            features_json=features,
            admin_notes=notes,
        )
        db.add(ctrl)
    else:
        ctrl.is_unlimited = is_unlimited
        ctrl.daily_token_limit = daily_limit
        ctrl.max_agents = max_agents
        ctrl.max_knowledge_bases = max_kbs
        ctrl.features_json = features
        ctrl.admin_notes = notes

    tenant.plan = plan
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=auth.user.id,
            action="superadmin.quota_updated",
            target_type="tenant_usage_quota",
            target_id=str(tenant_id),
            details_json={
                "plan": plan,
                "is_unlimited": is_unlimited,
                "monthly_token_limit": monthly_limit,
                "daily_token_limit": daily_limit,
                "api_rpm_limit": rpm_limit,
            },
        )
    )
    await db.commit()
    return {
        "tenant_id": str(tenant_id),
        "plan": quota.plan,
        "is_unlimited": ctrl.is_unlimited,
        "monthly_token_limit": quota.monthly_token_limit,
        "daily_token_limit": ctrl.daily_token_limit,
        "voice_minutes_limit": quota.voice_minutes_limit,
        "api_rpm_limit": quota.api_rpm_limit,
        "max_agents": ctrl.max_agents,
        "max_knowledge_bases": ctrl.max_knowledge_bases,
        "features": ctrl.features_json,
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


@router.get("/ops/orchestration-metrics")
async def get_orchestration_metrics(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return DAG orchestration run counts by status and planner fallback rate for observability."""
    from app.database.models import AgentExecutionRun

    assert auth.tenant is not None
    runs = (
        await db.execute(
            select(AgentExecutionRun).where(AgentExecutionRun.tenant_id == auth.tenant.id)
        )
    ).scalars().all()
    by_status: dict[str, int] = {}
    fallback_count = 0
    for r in runs:
        by_status[r.status] = by_status.get(r.status, 0) + 1
        if isinstance(r.context_json, dict) and r.context_json.get("planner_fallback_reason"):
            fallback_count += 1
    total = len(runs)
    return {
        "total_runs": total,
        "by_status": by_status,
        "planner_fallback_count": fallback_count,
        "planner_fallback_rate": round(fallback_count / total, 4) if total else 0.0,
    }


@router.get("/ops/traces")
async def list_recent_otel_traces(
    trace_id: str | None = Query(default=None),
    limit: int = Query(default=40, ge=1, le=200),
    auth: AuthContext = Depends(require_tenant),
) -> list[dict[str, Any]]:
    """Return recent W3C TraceContext / OpenTelemetry spans scoped to the active tenant."""
    from app.core.telemetry import get_recent_traces

    assert auth.tenant is not None
    return get_recent_traces(tenant_id=auth.tenant.id, trace_id=trace_id, limit=limit)
