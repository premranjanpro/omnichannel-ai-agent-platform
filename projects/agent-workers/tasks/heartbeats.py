"""Background ARQ Heartbeat & Routine runner with incident reporting."""

from datetime import UTC, datetime
from sqlalchemy import select

from app.database.models import Agent, AgentRoutine, AgentScheduleConfig
from app.database.session import AsyncSessionLocal, set_tenant_rls_context
from app.heartbeats.service import wake_agent
from app.incidents.service import report_incident


async def run_scheduled_heartbeats(_ctx: dict) -> dict[str, int]:
    """Periodic ARQ cron job checking agent heartbeats & routines with fault isolation."""
    woken = 0
    errors = 0
    async with AsyncSessionLocal() as db:
        await set_tenant_rls_context(db, tenant_id=None, is_superadmin=True)
        cfgs = (
            await db.execute(
                select(AgentScheduleConfig).where(AgentScheduleConfig.heartbeat_interval_minutes > 0)
            )
        ).scalars().all()
        for cfg in cfgs:
            try:
                gap = cfg.heartbeat_interval_minutes * 60
                last = cfg.last_run_at if (cfg.last_run_at and cfg.last_run_at.tzinfo) else (
                    cfg.last_run_at.replace(tzinfo=UTC) if cfg.last_run_at else None
                )
                if last is not None and (datetime.now(UTC) - last).total_seconds() < gap:
                    continue
                ag = await db.get(Agent, cfg.agent_id)
                if ag is not None and ag.status == "active":
                    await wake_agent(db, agent=ag, trigger_type="heartbeat_timer")
                    woken += 1
            except Exception as exc:
                errors += 1
                await report_incident(
                    db,
                    tenant_id=cfg.tenant_id,
                    source="worker",
                    title="Worker Heartbeat Execution Failed",
                    detail=str(exc),
                    target_page="agents",
                    fingerprint_key=f"worker-hb:{cfg.agent_id}",
                )
                await db.commit()

        routines = (
            await db.execute(select(AgentRoutine).where(AgentRoutine.is_active.is_(True)))
        ).scalars().all()
        for rt in routines:
            try:
                last_r = rt.last_run_at if (rt.last_run_at and rt.last_run_at.tzinfo) else (
                    rt.last_run_at.replace(tzinfo=UTC) if rt.last_run_at else None
                )
                if last_r is not None and (datetime.now(UTC) - last_r).total_seconds() < rt.interval_minutes * 60:
                    continue
                ag = await db.get(Agent, rt.agent_id)
                if ag is not None and ag.status == "active":
                    await wake_agent(db, agent=ag, trigger_type="routine", task_text=rt.task_prompt)
                    rt.last_run_at = datetime.now(UTC)
                    await db.commit()
                    woken += 1
            except Exception as exc:
                errors += 1
                await report_incident(
                    db,
                    tenant_id=rt.tenant_id,
                    source="worker",
                    title=f"Routine Failed: {rt.name}",
                    detail=str(exc),
                    target_page="agents",
                    fingerprint_key=f"worker-rt:{rt.id}",
                )
                await db.commit()

    return {"woken": woken, "errors": errors}
