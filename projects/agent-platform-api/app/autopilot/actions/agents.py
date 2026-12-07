from typing import Any
from uuid import UUID

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.core.config import get_settings
from app.database.models import Agent, AgentScheduleConfig, Conversation, Tenant
from app.models_registry.router import get_preferred_model_for_tenant
from app.tools.effects import EffectClass
from pydantic import BaseModel, Field
from sqlalchemy import delete, select


class CreateAgentPayload(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    slug: str = Field(min_length=2, max_length=120)
    industry: str = Field(default="general", max_length=64)
    system_prompt: str = Field(min_length=10, max_length=16000)
    persona_tone: str = Field(default="friendly_concierge", max_length=64)
    persona_goal: str = Field(default="", max_length=1000)
    guardrails: str = Field(default="", max_length=4000)
    allowed_tool_names: list[str] = Field(default_factory=list)
    is_public: bool = False  # Never auto-public without eval gate


async def _undo_create_agent(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    raw_id = undo.get("agent_id")
    if not raw_id:
        return {"deleted": False}
    ag = await ctx.db.get(Agent, UUID(str(raw_id)))
    if ag is not None and ag.tenant_id == ctx.tenant_id:
        await ctx.db.execute(delete(Conversation).where(Conversation.agent_id == ag.id))
        await ctx.db.delete(ag)
        await ctx.db.flush()
        return {"deleted": True, "agent_id": str(raw_id)}
    return {"deleted": False}


@register_action(
    "create_agent",
    schema=CreateAgentPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_create_agent,
)
async def create_agent_action(ctx: ActionContext, p: CreateAgentPayload) -> ActionResult:
    slug = p.slug.strip().lower()
    existing = (
        await ctx.db.execute(
            select(Agent).where(Agent.tenant_id == ctx.tenant_id, Agent.slug == slug)
        )
    ).scalar_one_or_none()

    diff = {
        "slug": slug,
        "name": p.name.strip(),
        "already_exists": existing is not None,
        "allowed_tool_names": list(p.allowed_tool_names),
    }

    if ctx.dry_run:
        return ActionResult(
            action_type="create_agent",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if existing is not None:
        return ActionResult(
            action_type="create_agent",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            applied={"agent_id": str(existing.id)},
            undo=None,
        )

    tenant = await ctx.db.get(Tenant, ctx.tenant_id)
    tenant_slug = tenant.slug if tenant else str(ctx.tenant_id)[:8]
    preferred_model = await get_preferred_model_for_tenant(ctx.db, tenant_id=ctx.tenant_id)
    settings = get_settings()
    fallback_prov = (settings.llm_provider or "mock").strip() or "mock"
    fallback_mod = (settings.llm_model or "").strip() or "mock-gpt-4o"

    ag = Agent(
        tenant_id=ctx.tenant_id,
        name=p.name.strip(),
        slug=slug,
        public_slug=f"{tenant_slug}-{slug}"[:140],
        industry=p.industry.strip() or "general",
        system_prompt=p.system_prompt.strip(),
        llm_provider=preferred_model.provider if preferred_model else fallback_prov,
        llm_model=preferred_model.model_id if preferred_model else fallback_mod,
        model_config_id=preferred_model.id if preferred_model else None,
        is_public=False,  # Hard rule: publish only through publish_agent after eval
        status="active",
    )
    ctx.db.add(ag)
    await ctx.db.flush()

    cfg = AgentScheduleConfig(
        agent_id=ag.id,
        tenant_id=ctx.tenant_id,
        persona_tone=p.persona_tone.strip() or "friendly_concierge",
        persona_goal=p.persona_goal.strip(),
        guardrails=p.guardrails.strip(),
        allowed_tool_names_json=list(p.allowed_tool_names),
        fast_model_id=preferred_model.id if preferred_model else None,
        deep_model_id=preferred_model.id if preferred_model else None,
    )
    ctx.db.add(cfg)
    await ctx.db.flush()

    return ActionResult(
        action_type="create_agent",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff=diff,
        applied={"agent_id": str(ag.id), "slug": ag.slug},
        undo={"agent_id": str(ag.id)},
    )
