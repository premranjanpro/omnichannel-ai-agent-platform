from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.database.models import Agent, AgentExecutionRun
from app.database.session import get_db
from app.orchestration.planner import (
    build_run_replay,
    create_and_run_orchestration,
    resume_orchestration_run,
)

router = APIRouter(prefix="/api/v1/orchestration", tags=["orchestration-planner"])

ORCHESTRATION_TEMPLATES: dict[str, dict[str, Any]] = {
    "lead_qualification_booking": {
        "name": "Lead Qualification & Booking",
        "description": "Qualify inbound customer, check availability, confirm booking with approval, and send payment link.",
        "steps": [
            {"step_key": "s1_qualify", "title": "Qualify Customer Intent", "assigned_agent_slug": "sales"},
            {"step_key": "s2_book", "title": "Create Booking (Approval Gated)", "depends_on": ["s1_qualify"], "requires_confirmation": True},
        ],
    },
    "support_triage_escalation": {
        "name": "Support Triage & Escalation",
        "description": "Search knowledge base, attempt resolution, and escalate to human operator on low confidence.",
        "steps": [
            {"step_key": "s1_triage", "title": "Knowledge & Diagnostics Lookup", "assigned_agent_slug": "support"},
            {"step_key": "s2_verify", "title": "Verify Resolution", "depends_on": ["s1_triage"]},
        ],
    },
}


@router.get("/templates")
async def list_orchestration_templates(
    auth: AuthContext = Depends(require_tenant),
) -> list[dict[str, Any]]:
    """List tenant-configurable orchestration workflow templates."""
    assert auth.tenant is not None
    return [{"key": k, **v} for k, v in ORCHESTRATION_TEMPLATES.items()]


class PlanAndRunRequest(BaseModel):
    agent_id: UUID
    user_request: str = Field(min_length=2, max_length=4000)
    channel: str = Field(default="api", max_length=32)
    initial_context: dict[str, Any] = Field(default_factory=dict)


class ResumeRunRequest(BaseModel):
    approve_waiting: bool = False
    reject_waiting: bool = False


@router.post("/plan-and-run", status_code=status.HTTP_201_CREATED)
async def plan_and_run(
    body: PlanAndRunRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a dynamic multi-step execution plan and run durable checkpoints."""
    assert auth.tenant is not None
    agent = (
        await db.execute(
            select(Agent).where(Agent.id == body.agent_id, Agent.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")

    run = await create_and_run_orchestration(
        db,
        tenant_id=auth.tenant.id,
        agent_id=agent.id,
        user_request=body.user_request,
        channel=body.channel,
        initial_context=body.initial_context,
    )
    return await build_run_replay(db, run=run)


@router.get("/runs")
async def list_orchestration_runs(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List recent durable orchestration runs for Agent Run Replay."""
    assert auth.tenant is not None
    res = await db.execute(
        select(AgentExecutionRun)
        .where(AgentExecutionRun.tenant_id == auth.tenant.id)
        .order_by(desc(AgentExecutionRun.created_at))
        .limit(50)
    )
    return [
        {
            "run_id": str(r.id),
            "short_code": f"RUN-{str(r.id)[:6].upper()}",
            "intent": r.intent,
            "channel": r.channel,
            "status": r.status,
            "user_request": r.user_request,
            "total_cost_inr": r.total_cost_inr,
            "created_at": r.created_at.isoformat(),
        }
        for r in res.scalars().all()
    ]


@router.get("/runs/{run_id}/replay")
async def get_orchestration_run_replay(
    run_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return the chronological Agent Run Replay timeline with sensitive fields redacted."""
    assert auth.tenant is not None
    run = (
        await db.execute(
            select(AgentExecutionRun).where(
                AgentExecutionRun.id == run_id,
                AgentExecutionRun.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="Orchestration run not found")
    return await build_run_replay(db, run=run)


@router.post("/runs/{run_id}/resume")
async def resume_run_endpoint(
    run_id: UUID,
    body: ResumeRunRequest | None = None,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Resume a durable orchestration run from its saved PostgreSQL checkpoint."""
    assert auth.tenant is not None
    run = (
        await db.execute(
            select(AgentExecutionRun).where(
                AgentExecutionRun.id == run_id,
                AgentExecutionRun.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="Orchestration run not found")
    resumed = await resume_orchestration_run(
        db,
        run=run,
        approve_waiting=bool(body and body.approve_waiting),
        reject_waiting=bool(body and body.reject_waiting),
    )
    return await build_run_replay(db, run=resumed)


@router.post("/runs/{run_id}/cancel")
async def cancel_orchestration_run(
    run_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Cancel an active or waiting orchestration run."""
    assert auth.tenant is not None
    run = (
        await db.execute(
            select(AgentExecutionRun).where(
                AgentExecutionRun.id == run_id,
                AgentExecutionRun.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="Orchestration run not found")
    resumed = await resume_orchestration_run(db, run=run, reject_waiting=True)
    return await build_run_replay(db, run=resumed)
