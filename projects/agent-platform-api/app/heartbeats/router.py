from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.database.models import Agent, AgentRoutine, AgentScheduleConfig
from app.database.session import get_db
from app.heartbeats.service import wake_agent

router = APIRouter(prefix="/api/v1/heartbeats", tags=["heartbeats-and-routines"])


class WakeAgentRequest(BaseModel):
    trigger_type: str = Field(default="assigned_work", pattern=r"^(assigned_work|follow_up|heartbeat_timer|routine|mention_only)$")
    task_text: str = Field(default="", max_length=2000)
    is_mention_only: bool = False


class CreateRoutineRequest(BaseModel):
    agent_id: UUID
    name: str = Field(min_length=2, max_length=120)
    interval_minutes: int = Field(default=60, ge=1, le=10080)
    task_prompt: str = Field(min_length=3, max_length=2000)


class UpdateHeartbeatConfigRequest(BaseModel):
    heartbeat_interval_minutes: int = Field(default=0, ge=0, le=1440)
    runner_type: str = Field(default="internal", pattern=r"^(internal|external_webhook)$")
    external_webhook_url: str = Field(default="", max_length=500)
    external_secret: str = Field(default="", max_length=255)


@router.post("/agents/{agent_id}/wake")
async def wake_agent_endpoint(
    agent_id: UUID,
    body: WakeAgentRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    agent = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return await wake_agent(
        db,
        agent=agent,
        trigger_type=body.trigger_type,
        task_text=body.task_text,
        is_mention_only=body.is_mention_only,
    )


@router.put("/agents/{agent_id}/config")
async def update_heartbeat_config(
    agent_id: UUID,
    body: UpdateHeartbeatConfigRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    agent = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()
    if cfg is None:
        cfg = AgentScheduleConfig(agent_id=agent.id, tenant_id=auth.tenant.id)
        db.add(cfg)
    cfg.heartbeat_interval_minutes = body.heartbeat_interval_minutes
    cfg.runner_type = body.runner_type
    cfg.external_webhook_url = body.external_webhook_url.strip()
    if body.external_secret.strip():
        cfg.external_secret = body.external_secret.strip()
    await db.commit()
    return {
        "agent_id": str(agent.id),
        "heartbeat_interval_minutes": cfg.heartbeat_interval_minutes,
        "runner_type": cfg.runner_type,
        "external_webhook_url": cfg.external_webhook_url,
    }


@router.get("/routines")
async def list_routines(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(AgentRoutine)
            .where(AgentRoutine.tenant_id == auth.tenant.id)
            .order_by(desc(AgentRoutine.created_at))
        )
    ).scalars().all()
    return [
        {
            "id": str(r.id),
            "agent_id": str(r.agent_id),
            "name": r.name,
            "interval_minutes": r.interval_minutes,
            "task_prompt": r.task_prompt,
            "is_active": r.is_active,
            "last_run_at": r.last_run_at.isoformat() if r.last_run_at else None,
        }
        for r in rows
    ]


@router.post("/routines", status_code=status.HTTP_201_CREATED)
async def create_routine(
    body: CreateRoutineRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    routine = AgentRoutine(
        tenant_id=auth.tenant.id,
        agent_id=body.agent_id,
        name=body.name.strip(),
        interval_minutes=body.interval_minutes,
        task_prompt=body.task_prompt.strip(),
    )
    db.add(routine)
    await db.commit()
    await db.refresh(routine)
    return {"id": str(routine.id), "name": routine.name, "interval_minutes": routine.interval_minutes}


@router.delete("/routines/{routine_id}")
async def delete_routine(
    routine_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    routine = (
        await db.execute(
            select(AgentRoutine).where(
                AgentRoutine.id == routine_id, AgentRoutine.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if routine is None:
        raise HTTPException(status_code=404, detail="Routine not found")
    await db.delete(routine)
    await db.commit()
    return {"deleted": True}
