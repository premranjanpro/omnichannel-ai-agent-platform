from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Flow, FlowRun
from app.workflows.flow_engine import resume_flow_run

_RETRYABLE_TRACE_STATUSES = {"error", "timeout", "http_error"}


async def recover_stuck_workflow_runs(
    db: AsyncSession,
    *,
    tenant_id: UUID | None = None,
    max_age_minutes: int = 30,
    limit: int = 10,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Find failed retryable FlowRuns within TTL and resume them from their saved checkpoint."""
    cutoff = datetime.now(UTC) - timedelta(minutes=max_age_minutes)
    stmt = (
        select(FlowRun)
        .where(FlowRun.status == "failed", FlowRun.updated_at >= cutoff)
        .order_by(FlowRun.updated_at.asc())
        .limit(limit)
    )
    if tenant_id is not None:
        stmt = stmt.where(FlowRun.tenant_id == tenant_id)

    runs = (await db.execute(stmt)).scalars().all()
    recovered: list[dict[str, Any]] = []

    for run in runs:
        trace = list(run.steps_trace_json or [])
        last_step = trace[-1] if trace else {}
        if str(last_step.get("status") or "") not in _RETRYABLE_TRACE_STATUSES:
            continue
        # Avoid infinite recovery loops: cap recovery attempts via state counter
        state = dict(run.state_json or {})
        recovery_count = int(state.get("_recovery_attempts") or 0)
        if recovery_count >= 2:
            continue

        flow = await db.get(Flow, run.flow_id)
        if flow is None or not flow.is_active:
            continue

        resumed = await resume_flow_run(
            db,
            flow=flow,
            run=run,
            override_state={"_recovery_attempts": recovery_count + 1},
            transport=transport,
        )
        recovered.append(
            {
                "flow_run_id": str(resumed.id),
                "flow_id": str(flow.id),
                "status": resumed.status,
                "recovery_attempt": recovery_count + 1,
            }
        )

    return recovered
