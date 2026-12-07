from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.autopilot.actions import execute_action, register_builtin_actions, undo_registered_action
from app.autopilot.schemas import ActionContext, Reversibility
from app.database.models import SetupAction, SetupPlan, TenantSetupLock
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


class PlanLockConflictError(RuntimeError):
    """Raised when a setup plan is already actively executing for the same tenant (including same plan_id)."""


async def acquire_setup_lock(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    plan_id: UUID,
    lease_seconds: int = 120,
) -> str:
    """Atomically acquire an exclusive per-tenant setup lock (blocks concurrent same-plan and cross-plan runs)."""
    now = datetime.now(UTC)
    new_exp = now + timedelta(seconds=lease_seconds)
    holder = f"plan:{plan_id}:{uuid4().hex[:8]}"

    # 1. Atomically try to take over an *expired* lock row (only succeeds if lease_expires_at <= now)
    upd = await db.execute(
        update(TenantSetupLock)
        .where(
            TenantSetupLock.tenant_id == tenant_id,
            TenantSetupLock.lease_expires_at <= now,
        )
        .values(
            plan_id=plan_id,
            holder=holder,
            lease_expires_at=new_exp,
            acquired_at=now,
        )
    )
    if (upd.rowcount or 0) == 1:
        await db.commit()
        return holder

    # 2. No expired lock claimed -> atomically INSERT a new lock row; PK conflict means an active lock exists
    try:
        db.add(
            TenantSetupLock(
                tenant_id=tenant_id,
                plan_id=plan_id,
                holder=holder,
                lease_expires_at=new_exp,
                acquired_at=now,
            )
        )
        await db.commit()
        return holder
    except IntegrityError as exc:
        await db.rollback()
        existing = await db.get(TenantSetupLock, tenant_id)
        active_plan = existing.plan_id if existing is not None else plan_id
        raise PlanLockConflictError(
            f"Tenant already has an active setup plan executing ({active_plan})"
        ) from exc


async def renew_setup_lock(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    holder: str,
    lease_seconds: int = 120,
) -> bool:
    """Extend the lease for an active lock holder during long-running plan execution."""
    new_exp = datetime.now(UTC) + timedelta(seconds=lease_seconds)
    res = await db.execute(
        update(TenantSetupLock)
        .where(
            TenantSetupLock.tenant_id == tenant_id,
            TenantSetupLock.holder == holder,
        )
        .values(lease_expires_at=new_exp)
    )
    await db.commit()
    return (res.rowcount or 0) == 1


async def release_setup_lock(db: AsyncSession, *, tenant_id: UUID, holder: str) -> None:
    lock = await db.get(TenantSetupLock, tenant_id)
    if lock is not None and lock.holder == holder:
        await db.delete(lock)
        await db.commit()


async def preview_plan(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    plan_id: UUID,
) -> list[dict[str, Any]]:
    """Run dry_run=True on every action in a plan to generate diff previews."""
    register_builtin_actions()
    actions = (
        await db.execute(
            select(SetupAction)
            .where(SetupAction.tenant_id == tenant_id, SetupAction.plan_id == plan_id)
            .order_by(SetupAction.created_at)
        )
    ).scalars().all()

    ctx = ActionContext(db=db, tenant_id=tenant_id, dry_run=True, plan_id=plan_id)
    previews: list[dict[str, Any]] = []
    for act in actions:
        res = await execute_action(ctx, act.type, act.payload_json or {}, action_key=act.key)
        previews.append(
            {
                "id": str(act.id),
                "key": act.key,
                "type": act.type,
                "title": act.title,
                "why": act.why,
                "status": act.status,
                "risk": act.risk,
                "effect_class": act.effect_class,
                "reversibility": act.reversibility,
                "depends_on": act.depends_on_json,
                "diff": res.diff,
            }
        )
    return previews


async def apply_plan(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    plan_id: UUID,
    actor_user_id: UUID | None = None,
    action_keys: list[str] | None = None,
    approve_risky: bool = False,
) -> dict[str, Any]:
    """Execute a SetupPlan with per-tenant lock, dependency ordering, checkpoints, and approval gates."""
    register_builtin_actions()
    plan = await db.get(SetupPlan, plan_id)
    if plan is None or plan.tenant_id != tenant_id:
        raise ValueError("SetupPlan not found")

    holder = await acquire_setup_lock(db, tenant_id=tenant_id, plan_id=plan_id)
    try:
        plan.status = "running"
        await db.commit()

        actions = (
            await db.execute(
                select(SetupAction)
                .where(SetupAction.tenant_id == tenant_id, SetupAction.plan_id == plan_id)
                .order_by(SetupAction.created_at)
            )
        ).scalars().all()
        by_key = {a.key: a for a in actions}
        selected_set = set(action_keys) if action_keys else None

        ctx = ActionContext(
            db=db,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            actor_kind="ai_autopilot",
            dry_run=False,
            plan_id=plan_id,
        )

        summary: list[dict[str, Any]] = []
        for act in actions:
            if act.status in {"applied", "skipped"}:
                summary.append({"key": act.key, "status": act.status, "idempotent": True})
                continue
            if selected_set is not None and act.key not in selected_set:
                summary.append({"key": act.key, "status": act.status})
                continue

            # Dependency gate
            unmet = [
                dep for dep in (act.depends_on_json or [])
                if dep in by_key and by_key[dep].status not in {"applied", "skipped"}
            ]
            if unmet:
                summary.append({"key": act.key, "status": "blocked_by_dependency", "unmet": unmet})
                continue

            # Approval gate: risky actions require explicit approve_risky or explicit action_keys selection
            explicitly_approved = approve_risky or (selected_set is not None and act.key in selected_set)
            if act.risk == "needs_secret" and not explicitly_approved:
                act.status = "needs_input"
                await db.commit()
                summary.append({"key": act.key, "status": "needs_input"})
                continue
            if act.risk in {"review", "blocked"} and not explicitly_approved:
                act.status = "needs_approval"
                await db.commit()
                summary.append({"key": act.key, "status": "needs_approval"})
                continue

            act.status = "running"
            act.attempts = (act.attempts or 0) + 1
            await renew_setup_lock(db, tenant_id=tenant_id, holder=holder)

            try:
                res = await execute_action(ctx, act.type, act.payload_json or {}, action_key=act.key)
            except Exception as exc:
                act.status = "failed"
                act.error_code = "execution_error"
                act.error_message = str(exc)[:800]
                await db.commit()
                summary.append({"key": act.key, "status": "failed", "error": act.error_message})
                continue

            if res.status == "failed":
                act.status = "failed"
                act.error_code = "action_failed"
                act.error_message = str(res.error or "Action failed")[:800]
            else:
                act.status = res.status
                act.applied_json = res.applied
                act.undo_json = res.undo
                act.compensation_json = res.compensation
                act.applied_by_user_id = actor_user_id
                act.applied_at = datetime.now(UTC)
                act.error_code = ""
                act.error_message = ""
            await db.commit()
            summary.append({"key": act.key, "status": act.status, "applied": res.applied, "error": res.error})

        # Compute overall plan status
        statuses = {a.status for a in actions}
        if "failed" in statuses:
            plan.status = "failed"
        elif statuses & {"needs_approval", "needs_input", "pending"}:
            plan.status = "waiting_approval"
        else:
            plan.status = "completed"
        plan.revision = (plan.revision or 1) + 1
        await db.commit()
        return {"plan_id": str(plan.id), "status": plan.status, "revision": plan.revision, "actions": summary}
    finally:
        await release_setup_lock(db, tenant_id=tenant_id, holder=holder)


async def resume_plan(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    plan_id: UUID,
    actor_user_id: UUID | None = None,
    approve_risky: bool = False,
) -> dict[str, Any]:
    """Resume a paused or failed SetupPlan without re-running already-applied actions."""
    return await apply_plan(
        db,
        tenant_id=tenant_id,
        plan_id=plan_id,
        actor_user_id=actor_user_id,
        approve_risky=approve_risky,
    )


async def undo_plan_action(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    action_id: UUID,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    """Undo a single reversible SetupAction."""
    register_builtin_actions()
    act = await db.get(SetupAction, action_id)
    if act is None or act.tenant_id != tenant_id:
        raise ValueError("SetupAction not found")
    if act.status != "applied":
        raise ValueError(f"SetupAction in status '{act.status}' cannot be undone")
    if act.reversibility != Reversibility.REVERSIBLE.value:
        raise ValueError(f"SetupAction '{act.key}' is {act.reversibility} and cannot be undone directly")

    ctx = ActionContext(db=db, tenant_id=tenant_id, actor_user_id=actor_user_id, actor_kind="user", plan_id=act.plan_id)
    out = await undo_registered_action(ctx, act.type, act.undo_json or {})
    act.status = "undone"
    await db.commit()
    return {"action_id": str(act.id), "key": act.key, "status": "undone", "result": out}


async def rollback_plan(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    plan_id: UUID,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    """Undo all applied reversible actions in reverse order and list any non-reversible ones."""
    register_builtin_actions()
    plan = await db.get(SetupPlan, plan_id)
    if plan is None or plan.tenant_id != tenant_id:
        raise ValueError("SetupPlan not found")

    actions = list(
        (
            await db.execute(
                select(SetupAction).where(SetupAction.tenant_id == tenant_id, SetupAction.plan_id == plan_id)
            )
        ).scalars().all()
    )
    # Undo dependents first (reverse dependency depth), then newest first
    by_key = {a.key: a for a in actions}

    def _depth(key: str, seen: set[str] | None = None) -> int:
        seen = seen or set()
        if key in seen or key not in by_key:
            return 0
        seen.add(key)
        deps = by_key[key].depends_on_json or []
        return 1 + max((_depth(d, set(seen)) for d in deps), default=0)

    actions.sort(key=lambda a: (_depth(a.key), a.created_at), reverse=True)

    undone: list[str] = []
    non_reversible: list[str] = []
    ctx = ActionContext(db=db, tenant_id=tenant_id, actor_user_id=actor_user_id, actor_kind="user", plan_id=plan_id)

    for act in actions:
        if act.status != "applied":
            continue
        if act.reversibility != Reversibility.REVERSIBLE.value or not act.undo_json:
            non_reversible.append(act.key)
            continue
        await undo_registered_action(ctx, act.type, act.undo_json)
        act.status = "undone"
        undone.append(act.key)

    plan.status = "rolled_back"
    plan.revision = (plan.revision or 1) + 1
    await db.commit()
    return {
        "plan_id": str(plan.id),
        "status": plan.status,
        "undone": undone,
        "non_reversible": non_reversible,
    }


async def diff_plans(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    plan_id: UUID,
    against_plan_id: UUID,
) -> dict[str, Any]:
    """Compare two SetupPlan versions and report added, removed, and changed actions."""
    cur_actions = {
        a.key: a
        for a in (
            await db.execute(
                select(SetupAction).where(SetupAction.tenant_id == tenant_id, SetupAction.plan_id == plan_id)
            )
        ).scalars().all()
    }
    base_actions = {
        a.key: a
        for a in (
            await db.execute(
                select(SetupAction).where(SetupAction.tenant_id == tenant_id, SetupAction.plan_id == against_plan_id)
            )
        ).scalars().all()
    }

    added = [k for k in cur_actions if k not in base_actions]
    removed = [k for k in base_actions if k not in cur_actions]
    changed = [
        k
        for k in cur_actions
        if k in base_actions and cur_actions[k].idempotency_key != base_actions[k].idempotency_key
    ]
    return {
        "plan_id": str(plan_id),
        "against_plan_id": str(against_plan_id),
        "added": added,
        "removed": removed,
        "changed": changed,
    }
