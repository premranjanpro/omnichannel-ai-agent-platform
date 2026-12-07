"""Phase 6 Router: Readiness Gate, 15-Scenario Test Lab, Operations Timeline, & 1-Click Version Rollback."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_permission
from app.autopilot.readiness_and_testlab import (
    build_operations_timeline,
    evaluate_agent_readiness,
    run_15_scenario_test_lab,
)
from app.database.models import Agent, AgentVersion, AuditLog
from app.database.session import get_db
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/readiness", tags=["readiness-testlab-ops"])


def _tenant_id(auth: AuthContext) -> UUID:
    if auth.tenant is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Active tenant context required")
    return auth.tenant.id


class GatedActivateRequest(BaseModel):
    version_id: UUID | None = None
    force: bool = False


class TestLabRunRequest(BaseModel):
    version_id: UUID | None = None


@router.get("/agents/{agent_id}")
async def get_agent_readiness_gate(
    agent_id: UUID,
    auth: AuthContext = Depends(require_permission("agents", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tid = _tenant_id(auth)
    agent = await db.get(Agent, agent_id)
    if agent is None or agent.tenant_id != tid:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    return await evaluate_agent_readiness(db, tenant_id=tid, agent=agent)


@router.post("/agents/{agent_id}/test-lab/run")
async def run_agent_test_lab(
    agent_id: UUID,
    body: TestLabRunRequest | None = None,
    auth: AuthContext = Depends(require_permission("agents", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tid = _tenant_id(auth)
    agent = await db.get(Agent, agent_id)
    if agent is None or agent.tenant_id != tid:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    summary = await run_15_scenario_test_lab(
        db,
        tenant_id=tid,
        agent=agent,
        version_id=body.version_id if body else None,
    )
    await db.commit()
    return summary


@router.post("/agents/{agent_id}/activate-gated")
async def activate_agent_with_readiness_gate(
    agent_id: UUID,
    body: GatedActivateRequest | None = None,
    auth: AuthContext = Depends(require_permission("agents", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Enforce Readiness Gate before live activation; blocks with 409 if critical capabilities are missing."""
    tid = _tenant_id(auth)
    agent = await db.get(Agent, agent_id)
    if agent is None or agent.tenant_id != tid:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    readiness = await evaluate_agent_readiness(db, tenant_id=tid, agent=agent)
    force = bool(body.force) if body else False
    if not readiness["can_activate"] and not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Readiness Gate blocked live activation — resolve missing capabilities first.",
                "overall_status": readiness["overall_status"],
                "blocking_issues": readiness["blocking_issues"],
            },
        )

    versions = (
        await db.execute(
            select(AgentVersion)
            .where(AgentVersion.tenant_id == tid, AgentVersion.agent_id == agent.id)
            .order_by(desc(AgentVersion.version))
        )
    ).scalars().all()

    target: AgentVersion | None = None
    if body and body.version_id:
        target = next((v for v in versions if v.id == body.version_id), None)
    elif versions:
        target = versions[0]

    if target is None:
        target = AgentVersion(
            tenant_id=tid,
            agent_id=agent.id,
            version=1,
            status="active",
            domain_adapter=agent.industry or "general",
            spec_json={"system_prompt": agent.system_prompt or "", "industry": agent.industry},
            activated_at=datetime.now(UTC),
        )
        db.add(target)
        await db.flush()
    else:
        for v in versions:
            if v.id != target.id and v.status == "active":
                v.status = "archived"
        target.status = "active"
        target.activated_at = datetime.now(UTC)
        prompt_val = (target.spec_json or {}).get("system_prompt")
        if isinstance(prompt_val, str) and prompt_val:
            agent.system_prompt = prompt_val

    agent.status = "active"
    db.add(
        AuditLog(
            tenant_id=tid,
            actor_user_id=auth.user.id,
            action="readiness.version_activated",
            target_type="agent_version",
            target_id=str(target.id),
            details_json={"version": target.version, "forced": force, "score_pct": readiness["score_pct"]},
        )
    )
    await db.commit()
    return {
        "activated": True,
        "agent_id": str(agent.id),
        "version_id": str(target.id),
        "version": target.version,
        "readiness_score_pct": readiness["score_pct"],
    }


@router.post("/agents/{agent_id}/versions/{version_id}/rollback")
async def rollback_agent_version(
    agent_id: UUID,
    version_id: UUID,
    auth: AuthContext = Depends(require_permission("agents", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """1-click rollback to any immutable AgentVersion snapshot."""
    tid = _tenant_id(auth)
    agent = await db.get(Agent, agent_id)
    if agent is None or agent.tenant_id != tid:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    versions = (
        await db.execute(
            select(AgentVersion)
            .where(AgentVersion.tenant_id == tid, AgentVersion.agent_id == agent.id)
            .order_by(desc(AgentVersion.version))
        )
    ).scalars().all()
    target = next((v for v in versions if v.id == version_id), None)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AgentVersion not found")

    previous_active_version: int | None = None
    for v in versions:
        if v.id != target.id and v.status == "active":
            previous_active_version = v.version
            v.status = "rolled_back"

    target.status = "active"
    target.activated_at = datetime.now(UTC)
    restored_prompt = (target.spec_json or {}).get("system_prompt")
    if isinstance(restored_prompt, str) and restored_prompt:
        agent.system_prompt = restored_prompt

    db.add(
        AuditLog(
            tenant_id=tid,
            actor_user_id=auth.user.id,
            action="agent_version.rolled_back",
            target_type="agent_version",
            target_id=str(target.id),
            details_json={"restored_version": target.version, "previous_version": previous_active_version},
        )
    )
    await db.commit()
    return {
        "rolled_back": True,
        "agent_id": str(agent.id),
        "restored_version_id": str(target.id),
        "restored_version": target.version,
        "previous_version": previous_active_version,
    }


@router.get("/operations/timeline")
async def get_operations_timeline(
    limit: int = Query(default=40, ge=5, le=100),
    auth: AuthContext = Depends(require_permission("reports", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tid = _tenant_id(auth)
    events = await build_operations_timeline(db, tenant_id=tid, limit=limit)
    return {"count": len(events), "events": events}
