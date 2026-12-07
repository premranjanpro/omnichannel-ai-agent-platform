from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.database.models import Agent, AgentDelegationRule
from app.tools.effects import EffectClass


class DelegationLinkSpec(BaseModel):
    source_agent_slug: str = Field(min_length=2, max_length=120)
    target_agent_slug: str = Field(min_length=2, max_length=120)
    task_trigger: str = Field(min_length=2, max_length=255)
    max_depth: int = Field(default=2, ge=1, le=5)


class ConfigureDelegationPayload(BaseModel):
    rules: list[DelegationLinkSpec] = Field(min_length=1)


async def _undo_configure_delegation(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    deleted: list[str] = []
    for raw_id in undo.get("rule_ids") or []:
        rule = await ctx.db.get(AgentDelegationRule, UUID(str(raw_id)))
        if rule is not None and rule.tenant_id == ctx.tenant_id:
            await ctx.db.delete(rule)
            deleted.append(str(raw_id))
    await ctx.db.flush()
    return {"deleted_rule_ids": deleted}


@register_action(
    "configure_delegation",
    schema=ConfigureDelegationPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_configure_delegation,
)
async def configure_delegation_action(ctx: ActionContext, p: ConfigureDelegationPayload) -> ActionResult:
    diff = {
        "rules": [
            {
                "source": r.source_agent_slug,
                "target": r.target_agent_slug,
                "trigger": r.task_trigger,
            }
            for r in p.rules
        ]
    }
    if ctx.dry_run:
        return ActionResult(
            action_type="configure_delegation",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    agents_by_slug = {
        a.slug: a
        for a in (await ctx.db.execute(select(Agent).where(Agent.tenant_id == ctx.tenant_id))).scalars().all()
    }
    created_ids: list[str] = []
    for r in p.rules:
        src = agents_by_slug.get(r.source_agent_slug.strip().lower())
        tgt = agents_by_slug.get(r.target_agent_slug.strip().lower())
        if src is None or tgt is None or src.id == tgt.id:
            continue
        existing = (
            await ctx.db.execute(
                select(AgentDelegationRule).where(
                    AgentDelegationRule.tenant_id == ctx.tenant_id,
                    AgentDelegationRule.source_agent_id == src.id,
                    AgentDelegationRule.target_agent_id == tgt.id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            continue
        row = AgentDelegationRule(
            tenant_id=ctx.tenant_id,
            source_agent_id=src.id,
            target_agent_id=tgt.id,
            task_trigger=r.task_trigger.strip(),
            max_depth=r.max_depth,
            is_active=True,
        )
        ctx.db.add(row)
        await ctx.db.flush()
        created_ids.append(str(row.id))

    if not created_ids:
        return ActionResult(
            action_type="configure_delegation",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            applied={"rule_ids": []},
            undo=None,
        )

    return ActionResult(
        action_type="configure_delegation",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff=diff,
        applied={"rule_ids": created_ids},
        undo={"rule_ids": created_ids},
    )
