from datetime import UTC, datetime
import time
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.database.models import (
    Agent,
    AgentRunLog,
    AgentScheduleConfig,
    AIModelConfig,
    ApprovalRequest,
    AuditLog,
    Conversation,
    LeadRecord,
)
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/agents", tags=["agents"])


class CreateAgentRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=2, max_length=80, pattern=r"^[a-z0-9-]+$")
    industry: str = Field(default="general", max_length=64)
    system_prompt: str = Field(
        default="You are a helpful AI assistant.", min_length=1, max_length=8000
    )
    llm_provider: str = Field(default="mock", max_length=64)
    llm_model: str = Field(default="mock-gpt-4o", max_length=120)
    model_config_id: UUID | None = None
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    is_public: bool = False
    persona_tone: str = Field(default="problem_solver", max_length=64)
    persona_goal: str = Field(default="", max_length=2000)
    guardrails: str = Field(default="", max_length=2000)
    fast_model_id: UUID | None = None
    deep_model_id: UUID | None = None
    short_query_max_words: int = Field(default=15, ge=3, le=100)
    bg_enabled: bool = False
    schedule_frequency: str = Field(default="daily", pattern=r"^(hourly|daily|weekly|manual)$")
    active_start_time: str = Field(default="15:00", max_length=16)
    active_end_time: str = Field(default="17:00", max_length=16)
    bg_task_prompt: str = Field(default="", max_length=2000)


class UpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    industry: str | None = Field(default=None, max_length=64)
    system_prompt: str | None = Field(default=None, min_length=1, max_length=8000)
    llm_provider: str | None = Field(default=None, max_length=64)
    llm_model: str | None = Field(default=None, max_length=120)
    model_config_id: UUID | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    is_public: bool | None = None
    status: str | None = Field(default=None, pattern=r"^(active|paused)$")
    persona_tone: str | None = Field(default=None, max_length=64)
    persona_goal: str | None = Field(default=None, max_length=2000)
    guardrails: str | None = Field(default=None, max_length=2000)
    fast_model_id: UUID | None = None
    deep_model_id: UUID | None = None
    short_query_max_words: int | None = Field(default=None, ge=3, le=100)
    bg_enabled: bool | None = None
    schedule_frequency: str | None = Field(default=None, pattern=r"^(hourly|daily|weekly|manual)$")
    active_start_time: str | None = Field(default=None, max_length=16)
    active_end_time: str | None = Field(default=None, max_length=16)
    bg_task_prompt: str | None = Field(default=None, max_length=2000)


class AgentOut(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    slug: str
    public_slug: str
    industry: str
    system_prompt: str
    llm_provider: str
    llm_model: str
    model_config_id: UUID | None = None
    temperature: float
    is_public: bool
    status: str
    persona_tone: str = "problem_solver"
    persona_goal: str = ""
    guardrails: str = ""
    fast_model_id: UUID | None = None
    deep_model_id: UUID | None = None
    short_query_max_words: int = 15
    bg_enabled: bool = False
    schedule_frequency: str = "daily"
    active_start_time: str = "15:00"
    active_end_time: str = "17:00"
    bg_task_prompt: str = ""
    is_running: bool = False
    started_at: datetime | None = None
    last_run_at: datetime | None = None
    total_runs: int = 0
    total_errors: int = 0
    created_at: datetime


def _to_out(a: Agent, cfg: AgentScheduleConfig | None = None) -> AgentOut:
    return AgentOut(
        id=a.id,
        tenant_id=a.tenant_id,
        name=a.name,
        slug=a.slug,
        public_slug=a.public_slug,
        industry=a.industry,
        system_prompt=a.system_prompt,
        llm_provider=a.llm_provider,
        llm_model=a.llm_model,
        model_config_id=a.model_config_id,
        temperature=a.temperature,
        is_public=a.is_public,
        status=a.status,
        persona_tone=cfg.persona_tone if cfg else "problem_solver",
        persona_goal=cfg.persona_goal if cfg else "",
        guardrails=cfg.guardrails if cfg else "",
        fast_model_id=cfg.fast_model_id if cfg else None,
        deep_model_id=cfg.deep_model_id if cfg else None,
        short_query_max_words=cfg.short_query_max_words if cfg else 15,
        bg_enabled=cfg.bg_enabled if cfg else False,
        schedule_frequency=cfg.schedule_frequency if cfg else "daily",
        active_start_time=cfg.active_start_time if cfg else "15:00",
        active_end_time=cfg.active_end_time if cfg else "17:00",
        bg_task_prompt=cfg.bg_task_prompt if cfg else "",
        is_running=cfg.is_running if cfg else False,
        started_at=cfg.started_at if cfg else None,
        last_run_at=cfg.last_run_at if cfg else None,
        total_runs=cfg.total_runs if cfg else 0,
        total_errors=cfg.total_errors if cfg else 0,
        created_at=a.created_at,
    )


async def execute_autonomous_agent_task(
    db: AsyncSession,
    *,
    agent: Agent,
    cfg: AgentScheduleConfig | None,
    trigger_type: str = "manual",
) -> AgentRunLog:
    """Run an autonomous background agent cycle: inspect live leads, conversations & approvals, log actions/errors."""
    t0 = time.perf_counter()
    now = datetime.now(UTC)
    if cfg is None:
        cfg = AgentScheduleConfig(agent_id=agent.id, tenant_id=agent.tenant_id)
        db.add(cfg)
        await db.flush()

    cfg.is_running = True
    if cfg.started_at is None:
        cfg.started_at = now
    await db.flush()

    actions: list[str] = []
    status_val = "success"
    error_detail = ""
    summary = ""

    try:
        hot_leads = int(
            (
                await db.execute(
                    select(func.count(LeadRecord.id)).where(
                        LeadRecord.tenant_id == agent.tenant_id,
                        LeadRecord.ai_score == "hot",
                        LeadRecord.status != "skipped",
                    )
                )
            ).scalar()
            or 0
        )
        pending_followups = int(
            (
                await db.execute(
                    select(func.count(LeadRecord.id)).where(
                        LeadRecord.tenant_id == agent.tenant_id,
                        LeadRecord.status == "new",
                    )
                )
            ).scalar()
            or 0
        )
        active_convs = int(
            (
                await db.execute(
                    select(func.count(Conversation.id)).where(
                        Conversation.tenant_id == agent.tenant_id,
                        Conversation.status == "ai_active",
                    )
                )
            ).scalar()
            or 0
        )
        pending_approvals = int(
            (
                await db.execute(
                    select(func.count(ApprovalRequest.id)).where(
                        ApprovalRequest.tenant_id == agent.tenant_id,
                        ApprovalRequest.status == "pending",
                    )
                )
            ).scalar()
            or 0
        )

        actions.append(f"Scanned {hot_leads} hot lead(s) & {pending_followups} new lead(s)")
        actions.append(f"Checked {active_convs} active conversation(s) & {pending_approvals} pending approval(s)")
        if cfg.bg_task_prompt.strip():
            actions.append(f"Applied task directive: {cfg.bg_task_prompt.strip()[:120]}")
        summary = (
            f"{agent.name} completed autonomous check ({trigger_type}): "
            f"{hot_leads} hot leads, {pending_followups} new leads, {active_convs} active chats, {pending_approvals} approvals."
        )
        cfg.total_runs = (cfg.total_runs or 0) + 1
    except Exception as exc:
        status_val = "error"
        error_detail = str(exc)
        summary = f"{agent.name} encountered an issue during {trigger_type} run."
        cfg.total_errors = (cfg.total_errors or 0) + 1
    finally:
        cfg.last_run_at = datetime.now(UTC)
        cfg.is_running = bool(cfg.bg_enabled)

    duration_ms = int((time.perf_counter() - t0) * 1000)
    log = AgentRunLog(
        agent_id=agent.id,
        tenant_id=agent.tenant_id,
        trigger_type=trigger_type,
        status=status_val,
        duration_ms=duration_ms,
        actions_taken_json=actions,
        summary=summary,
        error_detail=error_detail,
    )
    db.add(log)
    await db.commit()
    await db.refresh(log)
    return log


@router.post("", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: CreateAgentRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> AgentOut:
    """Create a new AI agent scoped to the active tenant."""
    assert auth.tenant is not None
    existing = await db.execute(
        select(Agent).where(Agent.tenant_id == auth.tenant.id, Agent.slug == body.slug)
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Agent slug already exists in this tenant",
        )

    if body.model_config_id is not None:
        m_res = await db.execute(
            select(AIModelConfig).where(
                AIModelConfig.id == body.model_config_id,
                or_(
                    AIModelConfig.tenant_id.is_(None),
                    AIModelConfig.tenant_id == auth.tenant.id,
                ),
            )
        )
        if m_res.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Model config not found for this tenant",
            )

    public_slug = f"{auth.tenant.slug}-{body.slug}"
    agent = Agent(
        tenant_id=auth.tenant.id,
        name=body.name.strip(),
        slug=body.slug,
        public_slug=public_slug,
        industry=body.industry,
        system_prompt=body.system_prompt,
        llm_provider=body.llm_provider,
        llm_model=body.llm_model,
        model_config_id=body.model_config_id,
        temperature=body.temperature,
        is_public=body.is_public,
        status="active",
    )
    db.add(agent)
    await db.flush()
    cfg = AgentScheduleConfig(
        agent_id=agent.id,
        tenant_id=auth.tenant.id,
        persona_tone=body.persona_tone,
        persona_goal=body.persona_goal.strip(),
        guardrails=body.guardrails.strip(),
        fast_model_id=body.fast_model_id,
        deep_model_id=body.deep_model_id,
        short_query_max_words=body.short_query_max_words,
        bg_enabled=body.bg_enabled,
        schedule_frequency=body.schedule_frequency,
        active_start_time=body.active_start_time,
        active_end_time=body.active_end_time,
        bg_task_prompt=body.bg_task_prompt.strip(),
        is_running=body.bg_enabled,
        started_at=datetime.now(UTC) if body.bg_enabled else None,
    )
    db.add(cfg)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="agent.created",
            target_type="agent",
            target_id=str(agent.id),
            details_json={"slug": agent.slug, "public_slug": agent.public_slug, "bg_enabled": body.bg_enabled},
        )
    )
    await db.commit()
    await db.refresh(agent)
    await db.refresh(cfg)
    return _to_out(agent, cfg)


@router.get("", response_model=list[AgentOut])
async def list_agents(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[AgentOut]:
    """List all agents belonging to the active tenant with persona, dual-model & schedule info."""
    assert auth.tenant is not None
    result = await db.execute(
        select(Agent).where(Agent.tenant_id == auth.tenant.id).order_by(desc(Agent.created_at))
    )
    agents = list(result.scalars().all())
    cfgs = {
        c.agent_id: c
        for c in (
            await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.tenant_id == auth.tenant.id))
        )
        .scalars()
        .all()
    }
    return [_to_out(a, cfgs.get(a.id)) for a in agents]


@router.get("/{agent_id}", response_model=AgentOut)
async def get_agent(
    agent_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> AgentOut:
    """Get a single agent, enforcing strict tenant ownership."""
    assert auth.tenant is not None
    result = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id)
    )
    agent = result.scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()
    return _to_out(agent, cfg)


@router.patch("/{agent_id}", response_model=AgentOut)
@router.put("/{agent_id}", response_model=AgentOut)
async def update_agent(
    agent_id: UUID,
    body: UpdateAgentRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> AgentOut:
    """Update agent configuration, persona, dual-model routing, and background schedule."""
    assert auth.tenant is not None
    result = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id)
    )
    agent = result.scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()
    if cfg is None:
        cfg = AgentScheduleConfig(agent_id=agent.id, tenant_id=auth.tenant.id)
        db.add(cfg)

    cfg_fields = {
        "persona_tone", "persona_goal", "guardrails", "fast_model_id", "deep_model_id",
        "short_query_max_words", "bg_enabled", "schedule_frequency", "active_start_time",
        "active_end_time", "bg_task_prompt",
    }
    for field, value in body.model_dump(exclude_unset=True).items():
        if field in cfg_fields:
            setattr(cfg, field, value)
        else:
            setattr(agent, field, value)

    if body.bg_enabled is True:
        cfg.is_running = True
        if cfg.started_at is None:
            cfg.started_at = datetime.now(UTC)
    elif body.bg_enabled is False:
        cfg.is_running = False

    await db.commit()
    await db.refresh(agent)
    await db.refresh(cfg)
    return _to_out(agent, cfg)


@router.post("/{agent_id}/run-now")
async def run_agent_now(
    agent_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    agent = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()
    log = await execute_autonomous_agent_task(db, agent=agent, cfg=cfg, trigger_type="manual")
    return {
        "id": str(log.id),
        "status": log.status,
        "duration_ms": log.duration_ms,
        "actions_taken": log.actions_taken_json,
        "summary": log.summary,
        "error_detail": log.error_detail,
        "created_at": log.created_at.isoformat(),
    }


@router.post("/{agent_id}/toggle-bg")
async def toggle_agent_background(
    agent_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    agent = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()
    if cfg is None:
        cfg = AgentScheduleConfig(agent_id=agent.id, tenant_id=auth.tenant.id)
        db.add(cfg)
    cfg.bg_enabled = not cfg.bg_enabled
    cfg.is_running = cfg.bg_enabled
    if cfg.bg_enabled and cfg.started_at is None:
        cfg.started_at = datetime.now(UTC)
    await db.commit()
    return {"bg_enabled": cfg.bg_enabled, "is_running": cfg.is_running}


@router.get("/{agent_id}/logs")
async def get_agent_run_logs(
    agent_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(AgentRunLog)
            .where(AgentRunLog.agent_id == agent_id, AgentRunLog.tenant_id == auth.tenant.id)
            .order_by(desc(AgentRunLog.created_at))
            .limit(40)
        )
    ).scalars().all()
    return [
        {
            "id": str(l.id),
            "trigger_type": l.trigger_type,
            "status": l.status,
            "duration_ms": l.duration_ms,
            "actions_taken": l.actions_taken_json,
            "summary": l.summary,
            "error_detail": l.error_detail,
            "created_at": l.created_at.isoformat(),
        }
        for l in rows
    ]


@router.post("/specialist-pack", response_model=list[AgentOut], status_code=status.HTTP_201_CREATED)
async def create_specialist_agents_pack(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[AgentOut]:
    """1-click provision connected Specialist Agents (Sales, Follow-Up, Support) for this tenant."""
    assert auth.tenant is not None
    t_slug = auth.tenant.slug
    specs = [
        (
            "Puruva Sales & Lead Qualifier",
            "sales-qualifier",
            f"{t_slug}-sales",
            "Capture leads, qualify budget/intent (hot/warm/cold), analyze requirements, and hand off hot leads.",
        ),
        (
            "Puruva Follow-Up & Outreach",
            "followup-outreach",
            f"{t_slug}-followup",
            "Send automated follow-up emails/SMS/WhatsApp to warm/hot leads, schedule callbacks, and skip cold leads.",
        ),
        (
            "Puruva Support & Booking",
            "support-booking",
            f"{t_slug}-support",
            "Answer RAG questions, book appointments/services/orders, and generate payment links.",
        ),
    ]
    created: list[Agent] = []
    for name, slug, pub_slug, prompt in specs:
        existing = (
            await db.execute(
                select(Agent).where(Agent.tenant_id == auth.tenant.id, Agent.slug == slug)
            )
        ).scalar_one_or_none()
        if existing is not None:
            created.append(existing)
            continue
        ag = Agent(
            tenant_id=auth.tenant.id,
            name=name,
            slug=slug,
            public_slug=pub_slug,
            industry="general",
            system_prompt=prompt,
            is_public=False,
            status="active",
        )
        db.add(ag)
        await db.flush()
        created.append(ag)
    await db.commit()
    return [_to_out(a) for a in created]
