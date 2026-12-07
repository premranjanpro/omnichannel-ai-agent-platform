import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.autopilot.schemas import ActionContext, ActionLayer, ActionResult, Reversibility
from app.database.models import AuditLog
from app.tools.effects import EffectClass
from pydantic import BaseModel

ActionHandler = Callable[[ActionContext, Any], Awaitable[ActionResult]]
UndoHandler = Callable[[ActionContext, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class RegisteredAction:
    action_type: str
    schema: type[BaseModel]
    effect_class: EffectClass
    reversibility: Reversibility
    layer: ActionLayer
    handler: ActionHandler
    undo_handler: UndoHandler | None = None


ACTION_REGISTRY: dict[str, RegisteredAction] = {}


def register_action(
    action_type: str,
    *,
    schema: type[BaseModel],
    effect_class: EffectClass = EffectClass.WRITE,
    reversibility: Reversibility = Reversibility.REVERSIBLE,
    layer: ActionLayer = ActionLayer.PLATFORM,
    undo_handler: UndoHandler | None = None,
) -> Callable[[ActionHandler], ActionHandler]:
    """Register a typed, schema-validated Platform or Runtime action."""

    def _decorator(fn: ActionHandler) -> ActionHandler:
        ACTION_REGISTRY[action_type] = RegisteredAction(
            action_type=action_type,
            schema=schema,
            effect_class=effect_class,
            reversibility=reversibility,
            layer=layer,
            handler=fn,
            undo_handler=undo_handler,
        )
        return fn

    return _decorator


def compute_action_idempotency_key(tenant_id: UUID, action_key: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"tenant_id": str(tenant_id), "action_key": action_key, "payload": payload},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def execute_action(
    ctx: ActionContext,
    action_type: str,
    payload: dict[str, Any],
    *,
    action_key: str = "",
) -> ActionResult:
    """Validate payload, execute registered action (or dry-run), and record AuditLog."""
    reg = ACTION_REGISTRY.get(action_type)
    if reg is None:
        raise ValueError(f"Unknown autopilot action '{action_type}'")

    validated = reg.schema.model_validate(payload)
    result = await reg.handler(ctx, validated)

    if not ctx.dry_run and result.status == "applied":
        ctx.db.add(
            AuditLog(
                tenant_id=ctx.tenant_id,
                actor_user_id=ctx.actor_user_id,
                action=f"autopilot.{action_type}",
                target_type=action_type,
                target_id=action_key or action_type,
                details_json={
                    "actor_kind": ctx.actor_kind,
                    "plan_id": str(ctx.plan_id) if ctx.plan_id else None,
                    "reversibility": result.reversibility.value,
                    "effect_class": result.effect_class.value,
                    "applied": result.applied,
                    "undo": result.undo,
                },
            )
        )
        await ctx.db.flush()

    return result


async def undo_registered_action(
    ctx: ActionContext,
    action_type: str,
    undo_payload: dict[str, Any],
) -> dict[str, Any]:
    """Undo a previously applied reversible action and record AuditLog."""
    reg = ACTION_REGISTRY.get(action_type)
    if reg is None:
        raise ValueError(f"Unknown autopilot action '{action_type}'")
    if reg.reversibility != Reversibility.REVERSIBLE or reg.undo_handler is None:
        raise ValueError(f"Action '{action_type}' is {reg.reversibility.value} and cannot be undone directly")

    out = await reg.undo_handler(ctx, undo_payload)
    ctx.db.add(
        AuditLog(
            tenant_id=ctx.tenant_id,
            actor_user_id=ctx.actor_user_id,
            action=f"autopilot.undo.{action_type}",
            target_type=action_type,
            target_id=action_type,
            details_json={"actor_kind": ctx.actor_kind, "undo_result": out},
        )
    )
    await ctx.db.flush()
    return out


def register_builtin_actions() -> None:
    """Import all built-in Platform Action modules to populate ACTION_REGISTRY."""
    from app.autopilot.actions import (  # noqa: F401
        agents,
        apis,
        channels,
        delegation,
        evals,
        knowledge,
        publish,
        roles,
        workflows,
    )
