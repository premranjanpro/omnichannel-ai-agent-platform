from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.database.models import Agent, EvalSuite
from app.tools.effects import EffectClass


class PublishAgentPayload(BaseModel):
    agent_slug: str = Field(min_length=2, max_length=120)


async def _undo_publish_agent(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    raw_id = undo.get("agent_id")
    if not raw_id:
        return {"reverted": False}
    ag = await ctx.db.get(Agent, UUID(str(raw_id)))
    if ag is not None and ag.tenant_id == ctx.tenant_id:
        ag.is_public = bool(undo.get("previous_is_public", False))
        await ctx.db.flush()
        return {"reverted": True, "agent_id": str(raw_id), "is_public": ag.is_public}
    return {"reverted": False}


@register_action(
    "publish_agent",
    schema=PublishAgentPayload,
    effect_class=EffectClass.EXTERNAL_SIDE_EFFECT,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_publish_agent,
)
async def publish_agent_action(ctx: ActionContext, p: PublishAgentPayload) -> ActionResult:
    agent = (
        await ctx.db.execute(
            select(Agent).where(Agent.tenant_id == ctx.tenant_id, Agent.slug == p.agent_slug.strip().lower())
        )
    ).scalar_one_or_none()
    diff = {"agent_slug": p.agent_slug, "set_is_public": True}

    if ctx.dry_run:
        return ActionResult(
            action_type="publish_agent",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.EXTERNAL_SIDE_EFFECT,
            dry_run=True,
            diff=diff,
        )

    if agent is None:
        return ActionResult(
            action_type="publish_agent",
            status="failed",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.EXTERNAL_SIDE_EFFECT,
            diff=diff,
            error=f"Agent '{p.agent_slug}' not found",
        )

    # Hard rule: never publish public without a passing EvalSuite
    suite = (
        await ctx.db.execute(
            select(EvalSuite)
            .where(EvalSuite.tenant_id == ctx.tenant_id, EvalSuite.agent_id == agent.id)
            .order_by(EvalSuite.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if suite is None or not suite.last_passed:
        return ActionResult(
            action_type="publish_agent",
            status="failed",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.EXTERNAL_SIDE_EFFECT,
            diff=diff,
            error="Publish blocked: agent has no passing evaluation suite.",
        )

    prev_public = bool(agent.is_public)
    agent.is_public = True
    agent.status = "active"
    await ctx.db.flush()

    return ActionResult(
        action_type="publish_agent",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.EXTERNAL_SIDE_EFFECT,
        diff=diff,
        applied={"agent_id": str(agent.id), "is_public": True},
        undo={"agent_id": str(agent.id), "previous_is_public": prev_public},
    )
