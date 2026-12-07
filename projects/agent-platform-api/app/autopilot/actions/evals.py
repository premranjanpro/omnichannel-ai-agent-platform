from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.database.models import Agent, EvalSuite
from app.tools.effects import EffectClass


class CreateEvalSuitePayload(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    agent_slug: str = Field(min_length=2, max_length=120)
    test_cases: list[dict[str, Any]] = Field(min_length=1)
    min_pass_rate: float = Field(default=0.8, ge=0.0, le=1.0)


async def _undo_create_eval_suite(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    raw_id = undo.get("suite_id")
    if not raw_id:
        return {"deleted": False}
    suite = await ctx.db.get(EvalSuite, UUID(str(raw_id)))
    if suite is not None and suite.tenant_id == ctx.tenant_id:
        await ctx.db.delete(suite)
        await ctx.db.flush()
        return {"deleted": True, "suite_id": str(raw_id)}
    return {"deleted": False}


@register_action(
    "create_eval_suite",
    schema=CreateEvalSuitePayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_create_eval_suite,
)
async def create_eval_suite_action(ctx: ActionContext, p: CreateEvalSuitePayload) -> ActionResult:
    agent = (
        await ctx.db.execute(
            select(Agent).where(Agent.tenant_id == ctx.tenant_id, Agent.slug == p.agent_slug.strip().lower())
        )
    ).scalar_one_or_none()
    diff = {"name": p.name.strip(), "agent_slug": p.agent_slug, "case_count": len(p.test_cases)}

    if ctx.dry_run:
        return ActionResult(
            action_type="create_eval_suite",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if agent is None:
        return ActionResult(
            action_type="create_eval_suite",
            status="failed",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            error=f"Agent '{p.agent_slug}' not found",
        )

    existing = (
        await ctx.db.execute(
            select(EvalSuite).where(
                EvalSuite.tenant_id == ctx.tenant_id,
                EvalSuite.agent_id == agent.id,
                EvalSuite.name == p.name.strip(),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return ActionResult(
            action_type="create_eval_suite",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            applied={"suite_id": str(existing.id)},
            undo=None,
        )

    suite = EvalSuite(
        tenant_id=ctx.tenant_id,
        agent_id=agent.id,
        name=p.name.strip(),
        test_cases_json=list(p.test_cases),
        min_pass_rate=p.min_pass_rate,
    )
    ctx.db.add(suite)
    await ctx.db.flush()

    return ActionResult(
        action_type="create_eval_suite",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff=diff,
        applied={"suite_id": str(suite.id), "case_count": len(p.test_cases)},
        undo={"suite_id": str(suite.id)},
    )
