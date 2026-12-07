from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.database.models import TenantRole
from app.tools.effects import EffectClass


class RoleSpec(BaseModel):
    role_key: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)


class CreateRolesPayload(BaseModel):
    roles: list[RoleSpec] = Field(min_length=1)


async def _undo_create_roles(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    deleted: list[str] = []
    for raw_id in undo.get("role_ids") or []:
        role = await ctx.db.get(TenantRole, UUID(str(raw_id)))
        if role is not None and role.tenant_id == ctx.tenant_id:
            await ctx.db.delete(role)
            deleted.append(str(raw_id))
    await ctx.db.flush()
    return {"deleted_role_ids": deleted}


@register_action(
    "create_roles",
    schema=CreateRolesPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_create_roles,
)
async def create_roles_action(ctx: ActionContext, p: CreateRolesPayload) -> ActionResult:
    existing = {
        r.role_key
        for r in (
            await ctx.db.execute(select(TenantRole).where(TenantRole.tenant_id == ctx.tenant_id))
        ).scalars().all()
    }
    to_create = [r for r in p.roles if r.role_key.strip().lower() not in existing]
    diff = {"create_roles": [r.role_key.strip().lower() for r in to_create], "already_present": [r.role_key for r in p.roles if r.role_key.strip().lower() in existing]}

    if ctx.dry_run:
        return ActionResult(
            action_type="create_roles",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if not to_create:
        return ActionResult(
            action_type="create_roles",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            applied={"role_ids": []},
            undo={"role_ids": []},
        )

    created_ids: list[str] = []
    for r in to_create:
        row = TenantRole(
            tenant_id=ctx.tenant_id,
            role_key=r.role_key.strip().lower(),
            display_name=r.display_name.strip(),
            description=r.description.strip(),
        )
        ctx.db.add(row)
        await ctx.db.flush()
        created_ids.append(str(row.id))

    return ActionResult(
        action_type="create_roles",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff=diff,
        applied={"role_ids": created_ids},
        undo={"role_ids": created_ids},
    )
