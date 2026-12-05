from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.database.models import Agent, AgentDelegationRule
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/delegation", tags=["agent-delegation"])


class CreateDelegationRuleRequest(BaseModel):
    source_agent_id: UUID
    target_agent_id: UUID
    task_trigger: str = Field(default="complex_quote_or_followup", max_length=255)
    max_depth: int = Field(default=2, ge=1, le=5)


@router.get("/rules")
async def list_delegation_rules(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    rules = (
        await db.execute(
            select(AgentDelegationRule).where(AgentDelegationRule.tenant_id == auth.tenant.id)
        )
    ).scalars().all()
    agents = {
        a.id: a
        for a in (await db.execute(select(Agent).where(Agent.tenant_id == auth.tenant.id))).scalars().all()
    }
    return [
        {
            "id": str(r.id),
            "source_agent_id": str(r.source_agent_id),
            "source_agent_name": agents[r.source_agent_id].name if r.source_agent_id in agents else "Unknown",
            "target_agent_id": str(r.target_agent_id),
            "target_agent_name": agents[r.target_agent_id].name if r.target_agent_id in agents else "Unknown",
            "task_trigger": r.task_trigger,
            "max_depth": r.max_depth,
            "is_active": r.is_active,
        }
        for r in rules
    ]


@router.post("/rules", status_code=status.HTTP_201_CREATED)
async def create_delegation_rule(
    body: CreateDelegationRuleRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    if body.source_agent_id == body.target_agent_id:
        raise HTTPException(status_code=400, detail="Source and target agent cannot be the same")
    rule = AgentDelegationRule(
        tenant_id=auth.tenant.id,
        source_agent_id=body.source_agent_id,
        target_agent_id=body.target_agent_id,
        task_trigger=body.task_trigger.strip(),
        max_depth=body.max_depth,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return {"id": str(rule.id), "status": "created"}


@router.delete("/rules/{rule_id}")
async def delete_delegation_rule(
    rule_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    rule = (
        await db.execute(
            select(AgentDelegationRule).where(
                AgentDelegationRule.id == rule_id,
                AgentDelegationRule.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=404, detail="Delegation rule not found")
    await db.delete(rule)
    await db.commit()
    return {"deleted": True}
