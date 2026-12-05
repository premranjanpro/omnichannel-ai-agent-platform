from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.database.models import Agent, AIModelConfig, AuditLog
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


class UpdateAgentRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    system_prompt: str | None = Field(default=None, min_length=1, max_length=8000)
    llm_provider: str | None = Field(default=None, max_length=64)
    llm_model: str | None = Field(default=None, max_length=120)
    model_config_id: UUID | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    is_public: bool | None = None
    status: str | None = Field(default=None, pattern=r"^(active|paused)$")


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
    created_at: datetime


def _to_out(a: Agent) -> AgentOut:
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
        created_at=a.created_at,
    )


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
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="agent.created",
            target_type="agent",
            target_id=str(agent.id),
            details_json={"slug": agent.slug, "public_slug": agent.public_slug},
        )
    )
    await db.commit()
    await db.refresh(agent)
    return _to_out(agent)


@router.get("", response_model=list[AgentOut])
async def list_agents(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[AgentOut]:
    """List all agents belonging to the active tenant."""
    assert auth.tenant is not None
    result = await db.execute(
        select(Agent).where(Agent.tenant_id == auth.tenant.id).order_by(desc(Agent.created_at))
    )
    return [_to_out(a) for a in result.scalars().all()]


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
    return _to_out(agent)


@router.patch("/{agent_id}", response_model=AgentOut)
async def update_agent(
    agent_id: UUID,
    body: UpdateAgentRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> AgentOut:
    """Update agent configuration within the active tenant."""
    assert auth.tenant is not None
    result = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id)
    )
    agent = result.scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(agent, field, value)

    await db.commit()
    await db.refresh(agent)
    return _to_out(agent)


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
