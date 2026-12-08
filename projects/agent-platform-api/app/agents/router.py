from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_permission, require_superadmin, require_tenant
from app.database.models import (
    Agent,
    AgentRunLog,
    AgentScheduleConfig,
    AIModelConfig,
    AuditLog,
)
from app.database.session import get_db
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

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
    max_actions_per_run: int = Field(default=5, ge=1, le=50)
    daily_cost_cap_inr: float = Field(default=100.0, ge=0.0, le=100000.0)
    allowed_tool_names: list[str] = Field(default_factory=list)
    heartbeat_interval_minutes: int = Field(default=0, ge=0, le=1440)
    runner_type: str = Field(default="internal", pattern=r"^(internal|external_webhook)$")
    external_webhook_url: str = Field(default="", max_length=500)
    brain_engine: str = Field(default="default", max_length=64)
    tool_selector: str = Field(default="default", max_length=64)


class UpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    industry: str | None = Field(default=None, max_length=64)
    system_prompt: str | None = Field(default=None, min_length=1, max_length=8000)
    llm_provider: str | None = Field(default=None, max_length=64)
    llm_model: str | None = Field(default=None, max_length=120)
    model_config_id: UUID | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    is_public: bool | None = None
    status: str | None = Field(default=None, pattern=r"^(active|paused|draft)$")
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
    max_actions_per_run: int | None = Field(default=None, ge=1, le=50)
    daily_cost_cap_inr: float | None = Field(default=None, ge=0.0, le=100000.0)
    allowed_tool_names: list[str] | None = None
    heartbeat_interval_minutes: int | None = Field(default=None, ge=0, le=1440)
    runner_type: str | None = Field(default=None, pattern=r"^(internal|external_webhook)$")
    external_webhook_url: str | None = Field(default=None, max_length=500)
    brain_engine: str | None = Field(default=None, max_length=64)
    tool_selector: str | None = Field(default=None, max_length=64)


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
    published_version: int = 1
    has_previous_version: bool = False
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
    max_actions_per_run: int = 5
    daily_cost_cap_inr: float = 100.0
    allowed_tool_names: list[str] = Field(default_factory=list)
    heartbeat_interval_minutes: int = 0
    runner_type: str = "internal"
    external_webhook_url: str = ""
    brain_engine: str = "default"
    tool_selector: str = "default"
    created_at: datetime


def _record_agent_audit(
    db: AsyncSession,
    *,
    auth: AuthContext,
    action: str,
    target_id: str,
    details: dict[str, Any] | None = None,
) -> None:
    """Record an actor-attributed AuditLog entry for agent lifecycle and configuration changes."""
    assert auth.tenant is not None
    payload = {
        "actor_email": auth.user.email,
        "actor_name": auth.user.full_name,
        **(details or {}),
    }
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action=action,
            target_type="agent",
            target_id=target_id,
            details_json=payload,
        )
    )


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
        published_version=a.published_version,
        has_previous_version=bool(a.previous_snapshot_json),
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
        max_actions_per_run=cfg.max_actions_per_run if cfg else 5,
        daily_cost_cap_inr=cfg.daily_cost_cap_inr if cfg else 100.0,
        allowed_tool_names=list(cfg.allowed_tool_names_json or []) if cfg else [],
        heartbeat_interval_minutes=cfg.heartbeat_interval_minutes if cfg else 0,
        runner_type=cfg.runner_type if cfg else "internal",
        external_webhook_url=cfg.external_webhook_url if cfg else "",
        brain_engine=str((a.template_meta_json or {}).get("brain_engine") or "default"),
        tool_selector=str((a.template_meta_json or {}).get("tool_selector") or "default"),
        created_at=a.created_at,
    )


async def execute_autonomous_agent_task(
    db: AsyncSession,
    *,
    agent: Agent,
    cfg: AgentScheduleConfig | None,
    trigger_type: str = "manual",
) -> AgentRunLog:
    """Delegate autonomous background execution to app.autonomous.executor."""
    from app.autonomous.executor import run_autonomous_with_tools

    return await run_autonomous_with_tools(db, agent=agent, cfg=cfg, trigger_type=trigger_type)


@router.post("", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: CreateAgentRequest,
    auth: AuthContext = Depends(require_permission("agents", "add")),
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

    from app.llm.factory import resolve_default_agent_model

    chosen_model_config_id = body.model_config_id
    chosen_provider = body.llm_provider
    chosen_model = body.llm_model
    chosen_fast_id = body.fast_model_id
    chosen_deep_id = body.deep_model_id

    if chosen_model_config_id is None and chosen_provider == "mock":
        pref_id, pref_prov, pref_model = await resolve_default_agent_model(db, tenant_id=auth.tenant.id)
        if pref_id is not None:
            chosen_model_config_id = pref_id
            chosen_provider = pref_prov
            chosen_model = pref_model
            chosen_fast_id = chosen_fast_id or pref_id
            chosen_deep_id = chosen_deep_id or pref_id

    public_slug = f"{auth.tenant.slug}-{body.slug}"
    agent = Agent(
        tenant_id=auth.tenant.id,
        name=body.name.strip(),
        slug=body.slug,
        public_slug=public_slug,
        industry=body.industry,
        system_prompt=body.system_prompt,
        llm_provider=chosen_provider,
        llm_model=chosen_model,
        model_config_id=chosen_model_config_id,
        temperature=body.temperature,
        is_public=body.is_public,
        template_meta_json={
            "brain_engine": body.brain_engine.strip().lower() or "default",
            "tool_selector": body.tool_selector.strip().lower() or "default",
        },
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
        fast_model_id=chosen_fast_id,
        deep_model_id=chosen_deep_id,
        short_query_max_words=body.short_query_max_words,
        bg_enabled=body.bg_enabled,
        schedule_frequency=body.schedule_frequency,
        active_start_time=body.active_start_time,
        active_end_time=body.active_end_time,
        bg_task_prompt=body.bg_task_prompt.strip(),
        max_actions_per_run=body.max_actions_per_run,
        daily_cost_cap_inr=body.daily_cost_cap_inr,
        allowed_tool_names_json=body.allowed_tool_names,
        heartbeat_interval_minutes=body.heartbeat_interval_minutes,
        runner_type=body.runner_type,
        external_webhook_url=body.external_webhook_url.strip(),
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


@router.get("/admin/global-templates")
async def list_admin_global_templates(
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Superadmin lists all Global Agent Templates across all industries."""
    rows = (
        await db.execute(
            select(Agent).where(Agent.tenant_id.is_(None)).order_by(Agent.industry, Agent.name)
        )
    ).scalars().all()
    return [
        {
            "id": str(a.id),
            "name": a.name,
            "slug": a.slug,
            "industry": a.industry,
            "system_prompt": a.system_prompt,
            "template_public": bool(a.template_public),
            "status": a.status,
            "persona_tone": (a.template_meta_json or {}).get("persona_tone", "problem_solver"),
            "persona_goal": (a.template_meta_json or {}).get("persona_goal", ""),
            "guardrails": (a.template_meta_json or {}).get("guardrails", ""),
        }
        for a in rows
    ]


class GlobalTemplatePatchRequest(BaseModel):
    template_public: bool | None = None
    status: str | None = Field(default=None, pattern=r"^(active|paused)$")
    name: str | None = None
    system_prompt: str | None = None


@router.patch("/admin/global-templates/{template_id}")
async def update_admin_global_template(
    template_id: UUID,
    body: GlobalTemplatePatchRequest,
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Superadmin toggles Public/Private or Active/Paused on a Global Agent Template."""
    tpl = (
        await db.execute(select(Agent).where(Agent.id == template_id, Agent.tenant_id.is_(None)))
    ).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Global template not found")
    if body.template_public is not None:
        tpl.template_public = body.template_public
    if body.status is not None:
        tpl.status = body.status
    if body.name is not None:
        tpl.name = body.name.strip()
    if body.system_prompt is not None:
        tpl.system_prompt = body.system_prompt.strip()
    await db.commit()
    return {
        "id": str(tpl.id),
        "name": tpl.name,
        "industry": tpl.industry,
        "template_public": tpl.template_public,
        "status": tpl.status,
    }


@router.get("/global-templates")
async def list_tenant_global_templates(
    industry: str | None = Query(default=None),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List Public+Active Global Agent Templates for the tenant's selected industry, with {{business_name}} replaced."""
    from app.core.global_agent_templates import render_template_text

    assert auth.tenant is not None
    target_industry = (industry or auth.tenant.industry or "general").strip().lower()
    stmt = select(Agent).where(
        Agent.tenant_id.is_(None),
        Agent.template_public.is_(True),
        Agent.status == "active",
    )
    if target_industry and target_industry != "general":
        stmt = stmt.where(Agent.industry == target_industry)
    else:
        # When tenant hasn't picked a specific industry yet, show 1 concise starter set (max 6)
        stmt = stmt.limit(6)

    rows = (await db.execute(stmt.order_by(Agent.name))).scalars().all()
    b_name = auth.tenant.name
    return [
        {
            "id": str(a.id),
            "name": render_template_text(a.name, business_name=b_name, industry=a.industry),
            "slug": a.slug,
            "industry": a.industry,
            "system_prompt": render_template_text(a.system_prompt, business_name=b_name, industry=a.industry),
            "persona_tone": (a.template_meta_json or {}).get("persona_tone", "problem_solver"),
            "persona_goal": render_template_text(
                str((a.template_meta_json or {}).get("persona_goal", "")),
                business_name=b_name,
                industry=a.industry,
            ),
            "guardrails": render_template_text(
                str((a.template_meta_json or {}).get("guardrails", "")),
                business_name=b_name,
                industry=a.industry,
            ),
        }
        for a in rows
    ]


@router.post("/global-templates/{template_id}/clone", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
async def clone_global_template_to_tenant(
    template_id: UUID,
    auth: AuthContext = Depends(require_permission("agents", "add")),
    db: AsyncSession = Depends(get_db),
) -> AgentOut:
    """Copy a Superadmin Global Agent Template into the tenant's own account with {{business_name}} replaced."""
    from uuid import uuid4

    from app.core.global_agent_templates import render_template_text

    assert auth.tenant is not None
    tpl = (
        await db.execute(
            select(Agent).where(
                Agent.id == template_id,
                Agent.tenant_id.is_(None),
                Agent.template_public.is_(True),
                Agent.status == "active",
            )
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Global agent template not found or not public")

    from app.llm.factory import resolve_default_agent_model

    pref_id, pref_prov, pref_model = await resolve_default_agent_model(db, tenant_id=auth.tenant.id)
    b_name = auth.tenant.name
    meta = tpl.template_meta_json or {}
    short_suffix = uuid4().hex[:5]
    new_slug = f"{tpl.slug.replace('tpl-', '')}-{short_suffix}"[:80]

    cloned = Agent(
        tenant_id=auth.tenant.id,
        name=render_template_text(tpl.name, business_name=b_name, industry=tpl.industry),
        slug=new_slug,
        public_slug=f"{auth.tenant.slug}-{new_slug}"[:140],
        industry=tpl.industry,
        system_prompt=render_template_text(tpl.system_prompt, business_name=b_name, industry=tpl.industry),
        llm_provider=pref_prov,
        llm_model=pref_model,
        model_config_id=pref_id,
        is_public=False,
        template_public=False,
        status="active",
    )
    db.add(cloned)
    await db.flush()

    cfg = AgentScheduleConfig(
        agent_id=cloned.id,
        tenant_id=auth.tenant.id,
        persona_tone=str(meta.get("persona_tone") or "problem_solver"),
        persona_goal=render_template_text(str(meta.get("persona_goal") or ""), business_name=b_name, industry=tpl.industry),
        guardrails=render_template_text(str(meta.get("guardrails") or ""), business_name=b_name, industry=tpl.industry),
        fast_model_id=pref_id,
        deep_model_id=pref_id,
    )
    db.add(cfg)
    _record_agent_audit(
        db,
        auth=auth,
        action="agent.cloned_from_template",
        target_id=str(cloned.id),
        details={
            "template_id": str(template_id),
            "template_name": tpl.name,
            "agent_name": cloned.name,
            "slug": cloned.slug,
            "industry": cloned.industry,
        },
    )
    await db.commit()
    await db.refresh(cloned)
    return _to_out(cloned, cfg)


@router.get("/channel-map")
async def get_agent_channel_map(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Unified omnichannel mapping showing Web Chat, WhatsApp, and Voice channels per agent."""
    from app.database.models import VoiceChannel, WhatsAppChannel

    assert auth.tenant is not None
    tid = auth.tenant.id
    agents = (await db.execute(select(Agent).where(Agent.tenant_id == tid))).scalars().all()
    wa_rows = (await db.execute(select(WhatsAppChannel).where(WhatsAppChannel.tenant_id == tid))).scalars().all()
    voice_rows = (await db.execute(select(VoiceChannel).where(VoiceChannel.tenant_id == tid))).scalars().all()

    wa_by_agent: dict[UUID, list[dict[str, str]]] = {}
    for w in wa_rows:
        wa_by_agent.setdefault(w.agent_id, []).append(
            {"id": str(w.id), "phone": w.display_phone_number or w.phone_number_id, "status": w.status}
        )
    voice_by_agent: dict[UUID, list[dict[str, str]]] = {}
    for v in voice_rows:
        voice_by_agent.setdefault(v.agent_id, []).append(
            {"id": str(v.id), "phone_did": v.phone_did or v.provider, "status": v.status}
        )

    return [
        {
            "agent_id": str(a.id),
            "name": a.name,
            "public_slug": a.public_slug,
            "is_public": a.is_public,
            "status": a.status,
            "web_chat": {"enabled": bool(a.is_public), "path": f"/chat/{a.public_slug}"},
            "whatsapp": wa_by_agent.get(a.id, []),
            "voice": voice_by_agent.get(a.id, []),
        }
        for a in agents
    ]


@router.get("/available-capabilities")
async def list_available_capabilities(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List all tenant capabilities (OpenAPI, MCP, Plugins, Built-in) for agent assignment."""
    from app.tools.unified_registry import collect_agent_tools

    assert auth.tenant is not None
    bindings = await collect_agent_tools(
        db,
        tenant_id=auth.tenant.id,
        agent_id=auth.tenant.id,
        audience_role="all",
        respect_agent_allowlist=False,
    )
    return [
        {
            "name": name,
            "raw_name": b.raw_tool_name or name,
            "kind": b.kind,
            "description": b.spec.description,
            "risk_level": b.risk_level,
        }
        for name, b in bindings.items()
    ]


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
    auth: AuthContext = Depends(require_permission("agents", "edit")),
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
        "active_end_time", "bg_task_prompt", "max_actions_per_run", "daily_cost_cap_inr",
        "heartbeat_interval_minutes", "runner_type", "external_webhook_url",
    }
    prev_bg_enabled = bool(cfg.bg_enabled)
    changed_fields = list(body.model_dump(exclude_unset=True).keys())
    for field, value in body.model_dump(exclude_unset=True).items():
        if field == "allowed_tool_names":
            cfg.allowed_tool_names_json = list(value or [])
        elif field in {"brain_engine", "tool_selector"}:
            meta = dict(agent.template_meta_json or {})
            meta[field] = str(value or "default").strip().lower() or "default"
            agent.template_meta_json = meta
        elif field in cfg_fields:
            setattr(cfg, field, value)
        else:
            setattr(agent, field, value)

    if body.bg_enabled is True:
        cfg.is_running = True
        if cfg.started_at is None:
            cfg.started_at = datetime.now(UTC)
    elif body.bg_enabled is False:
        cfg.is_running = False

    _record_agent_audit(
        db,
        auth=auth,
        action="agent.updated",
        target_id=str(agent.id),
        details={
            "agent_name": agent.name,
            "changed_fields": changed_fields,
            "bg_enabled": cfg.bg_enabled,
            "is_running": cfg.is_running,
        },
    )
    if body.bg_enabled is not None and body.bg_enabled != prev_bg_enabled:
        _record_agent_audit(
            db,
            auth=auth,
            action="agent.started" if body.bg_enabled else "agent.stopped",
            target_id=str(agent.id),
            details={"agent_name": agent.name, "via": "update_agent"},
        )

    await db.commit()
    await db.refresh(agent)
    await db.refresh(cfg)
    return _to_out(agent, cfg)


@router.delete("/{agent_id}")
async def delete_tenant_agent(
    agent_id: UUID,
    auth: AuthContext = Depends(require_permission("agents", "delete")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Delete an agent owned by the current tenant (cannot delete Global Superadmin templates)."""
    assert auth.tenant is not None
    agent = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found for this tenant")
    agent_name = agent.name
    agent_slug = agent.slug
    await db.delete(agent)
    _record_agent_audit(
        db,
        auth=auth,
        action="agent.deleted",
        target_id=str(agent_id),
        details={"agent_name": agent_name, "slug": agent_slug},
    )
    await db.commit()
    return {"status": "deleted", "agent_id": str(agent_id)}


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
    _record_agent_audit(
        db,
        auth=auth,
        action="agent.manual_run",
        target_id=str(agent.id),
        details={"agent_name": agent.name, "run_log_id": str(log.id), "status": log.status},
    )
    await db.commit()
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
    _record_agent_audit(
        db,
        auth=auth,
        action="agent.started" if cfg.bg_enabled else "agent.stopped",
        target_id=str(agent.id),
        details={
            "agent_name": agent.name,
            "bg_enabled": cfg.bg_enabled,
            "is_running": cfg.is_running,
        },
    )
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
    _record_agent_audit(
        db,
        auth=auth,
        action="agent.specialist_pack_created",
        target_id=str(auth.tenant.id),
        details={"agent_ids": [str(a.id) for a in created], "count": len(created)},
    )
    await db.commit()
    return [_to_out(a) for a in created]


class PlaygroundChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: UUID | None = None
    audience_role: str = Field(default="customer", max_length=64)


@router.post("/{agent_id}/playground")
async def playground_chat_with_agent(
    agent_id: UUID,
    body: PlaygroundChatRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Live agent test playground running the full omnichannel runtime (RAG + Tools + Memory)."""
    from app.orchestration.interfaces import dispatch_agent_turn
    from app.orchestration.runtime import CanonicalMessage, QuotaExceededError

    assert auth.tenant is not None
    agent = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    try:
        res = await dispatch_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=auth.tenant.id,
                agent_id=agent.id,
                text=body.message,
                channel="playground",
                external_user_id=f"playground:{auth.user.id}",
                conversation_id=body.conversation_id,
                metadata={"audience_role": body.audience_role},
            ),
        )
    except QuotaExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc

    return {
        "conversation_id": str(res.conversation_id),
        "message_id": str(res.message_id),
        "reply": res.reply,
        "provider": res.provider,
        "model": res.model,
        "latency_ms": res.latency_ms,
        "actions_performed": res.actions_performed,
        "citations": res.citations,
        "rag_confidence": res.rag_confidence,
        "rag_low_confidence": res.rag_low_confidence,
    }


@router.post("/{agent_id}/publish", response_model=AgentOut)
async def publish_agent(
    agent_id: UUID,
    enforce_eval_gate: bool = False,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> AgentOut:
    """Publish current agent configuration as a versioned snapshot (with optional EvalSuite regression gate)."""
    assert auth.tenant is not None
    agent = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    if enforce_eval_gate:
        from app.database.models import EvalSuite
        from app.orchestration.runtime import CanonicalMessage, run_agent_turn

        suite = (
            await db.execute(
                select(EvalSuite)
                .where(EvalSuite.tenant_id == auth.tenant.id, EvalSuite.agent_id == agent.id)
                .order_by(EvalSuite.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if suite is not None and suite.test_cases_json:
            passed = 0
            cases = list(suite.test_cases_json)
            for tc in cases:
                prompt = str(tc.get("prompt") or tc.get("query") or "").strip()
                if not prompt:
                    continue
                turn = await run_agent_turn(
                    db,
                    msg=CanonicalMessage(
                        tenant_id=auth.tenant.id,
                        agent_id=agent.id,
                        channel="playground",
                        text=prompt,
                        external_user_id=f"eval-gate-{agent.id}",
                    ),
                )
                expected_kw = [str(k).lower() for k in (tc.get("expected_keywords") or [])]
                reply_low = (turn.reply or "").lower()
                if turn.reply and all(k in reply_low for k in expected_kw):
                    passed += 1
            pass_rate = passed / max(1, len(cases))
            suite.last_pass_rate = round(pass_rate, 4)
            suite.last_passed = pass_rate >= suite.min_pass_rate
            await db.commit()
            if not suite.last_passed:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Publish blocked by EvalSuite gate: pass_rate={pass_rate:.2f} < min_pass_rate={suite.min_pass_rate:.2f}",
                )

    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()

    snapshot = {
        "name": agent.name,
        "industry": agent.industry,
        "system_prompt": agent.system_prompt,
        "temperature": agent.temperature,
        "is_public": agent.is_public,
        "persona_tone": cfg.persona_tone if cfg else "problem_solver",
        "persona_goal": cfg.persona_goal if cfg else "",
        "guardrails": cfg.guardrails if cfg else "",
        "allowed_tool_names": list(cfg.allowed_tool_names_json or []) if cfg else [],
    }
    if agent.published_snapshot_json is not None:
        agent.previous_snapshot_json = agent.published_snapshot_json
        agent.published_version = (agent.published_version or 1) + 1
    agent.published_snapshot_json = snapshot
    agent.status = "active"
    _record_agent_audit(
        db,
        auth=auth,
        action="agent.published",
        target_id=str(agent.id),
        details={"agent_name": agent.name, "published_version": agent.published_version},
    )
    await db.commit()
    await db.refresh(agent)
    return _to_out(agent, cfg)


@router.post("/{agent_id}/rollback", response_model=AgentOut)
async def rollback_agent_version(
    agent_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> AgentOut:
    """Restore the previous published snapshot for an agent."""
    assert auth.tenant is not None
    agent = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    if not agent.previous_snapshot_json:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No previous published version to restore")

    snap = agent.previous_snapshot_json
    agent.name = str(snap.get("name") or agent.name)
    agent.industry = str(snap.get("industry") or agent.industry)
    agent.system_prompt = str(snap.get("system_prompt") or agent.system_prompt)
    agent.temperature = float(snap.get("temperature") if snap.get("temperature") is not None else agent.temperature)
    agent.is_public = bool(snap.get("is_public") if snap.get("is_public") is not None else agent.is_public)
    agent.published_snapshot_json, agent.previous_snapshot_json = snap, agent.published_snapshot_json

    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()
    if cfg is not None:
        cfg.persona_tone = str(snap.get("persona_tone") or cfg.persona_tone)
        cfg.persona_goal = str(snap.get("persona_goal") or "")
        cfg.guardrails = str(snap.get("guardrails") or "")
        cfg.allowed_tool_names_json = list(snap.get("allowed_tool_names") or [])

    _record_agent_audit(
        db,
        auth=auth,
        action="agent.rolled_back",
        target_id=str(agent.id),
        details={"agent_name": agent.name, "published_version": agent.published_version},
    )
    await db.commit()
    await db.refresh(agent)
    return _to_out(agent, cfg)


class PlaygroundVerifyRequest(BaseModel):
    prompts: list[str] = Field(
        default_factory=lambda: ["What services and pricing do you offer?"],
        min_length=1,
        max_length=10,
    )
    expected_keywords: list[str] = Field(default_factory=list)


@router.post("/{agent_id}/playground-verify")
async def playground_verify_agent(
    agent_id: UUID,
    body: PlaygroundVerifyRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Pre-publish verification runner: tests prompts and surfaces exact tools, args, RAG hits, and grounding."""
    from app.orchestration.runtime import CanonicalMessage, run_agent_turn

    assert auth.tenant is not None
    agent = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    results: list[dict[str, Any]] = []
    all_passed = True
    for idx, prompt in enumerate(body.prompts, start=1):
        turn = await run_agent_turn(
            db,
            msg=CanonicalMessage(
                tenant_id=auth.tenant.id,
                agent_id=agent.id,
                channel="playground",
                text=prompt,
                external_user_id=f"playground-verify-{agent.id}",
            ),
        )
        reply_low = (turn.reply or "").lower()
        keyword_ok = (
            all(k.lower() in reply_low for k in body.expected_keywords)
            if body.expected_keywords
            else True
        )
        passed = bool(turn.reply and not turn.rag_low_confidence and keyword_ok)
        if not passed:
            all_passed = False
        results.append(
            {
                "case": idx,
                "prompt": prompt,
                "reply": turn.reply,
                "tools_called": turn.actions_performed,
                "rag_citations": turn.citations,
                "rag_confidence": turn.rag_confidence,
                "low_confidence": turn.rag_low_confidence,
                "passed": passed,
            }
        )

    return {
        "agent_id": str(agent.id),
        "ready_to_publish": all_passed,
        "total_cases": len(results),
        "passed_cases": sum(1 for r in results if r["passed"]),
        "results": results,
    }
