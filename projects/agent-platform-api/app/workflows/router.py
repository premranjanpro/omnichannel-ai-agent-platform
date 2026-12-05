from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_permission, require_tenant
from app.database.models import Agent, ApprovalRequest, AuditLog, EmailDraft, Flow, FlowRun
from app.database.session import get_db
from app.email.service import create_email_draft_with_approval, execute_approved_email
from app.workflows.flow_engine import execute_flow_graph, resume_flow_run

router = APIRouter(prefix="/api/v1", tags=["flows-email-approvals"])


class CreateFlowRequest(BaseModel):
    agent_id: UUID
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    audience_role: str = Field(default="all", max_length=64)
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]


class UpdateFlowRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    audience_role: str | None = Field(default=None, max_length=64)
    nodes: list[dict[str, Any]] | None = None
    edges: list[dict[str, Any]] | None = None


class FlowOut(BaseModel):
    id: UUID
    agent_id: UUID
    name: str
    description: str
    audience_role: str = "all"
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    version: int
    created_at: datetime


class RunFlowRequest(BaseModel):
    initial_state: dict[str, Any] = Field(default_factory=dict)


class CreateEmailDraftRequest(BaseModel):
    to_email: EmailStr
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=16000)
    agent_id: UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=120)


class ApprovalDecideRequest(BaseModel):
    decision: str = Field(pattern=r"^(approve|reject)$")
    note: str | None = Field(default=None, max_length=500)


@router.post("/flows", response_model=FlowOut, status_code=status.HTTP_201_CREATED)
async def create_flow(
    body: CreateFlowRequest,
    auth: AuthContext = Depends(require_permission("flows", "add")),
    db: AsyncSession = Depends(get_db),
) -> FlowOut:
    assert auth.tenant is not None
    a_res = await db.execute(
        select(Agent).where(Agent.id == body.agent_id, Agent.tenant_id == auth.tenant.id)
    )
    if a_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    flow = Flow(
        tenant_id=auth.tenant.id,
        agent_id=body.agent_id,
        name=body.name.strip(),
        description=body.description.strip(),
        audience_role=body.audience_role.strip() or "all",
        nodes_json=body.nodes,
        edges_json=body.edges,
    )
    db.add(flow)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="flow.created",
            target_type="flow",
            target_id=body.name.strip(),
            details_json={"agent_id": str(body.agent_id), "node_count": len(body.nodes)},
        )
    )
    await db.commit()
    await db.refresh(flow)
    return FlowOut(
        id=flow.id,
        agent_id=flow.agent_id,
        name=flow.name,
        description=flow.description,
        audience_role=flow.audience_role,
        nodes=flow.nodes_json,
        edges=flow.edges_json,
        version=flow.version,
        created_at=flow.created_at,
    )


@router.get("/flows", response_model=list[FlowOut])
async def list_flows(
    auth: AuthContext = Depends(require_permission("flows", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[FlowOut]:
    assert auth.tenant is not None
    res = await db.execute(
        select(Flow).where(Flow.tenant_id == auth.tenant.id).order_by(desc(Flow.created_at))
    )
    return [
        FlowOut(
            id=f.id,
            agent_id=f.agent_id,
            name=f.name,
            description=f.description,
            audience_role=f.audience_role,
            nodes=f.nodes_json,
            edges=f.edges_json,
            version=f.version,
            created_at=f.created_at,
        )
        for f in res.scalars().all()
    ]


@router.put("/flows/{flow_id}", response_model=FlowOut)
async def update_flow(
    flow_id: UUID,
    body: UpdateFlowRequest,
    auth: AuthContext = Depends(require_permission("flows", "edit")),
    db: AsyncSession = Depends(get_db),
) -> FlowOut:
    assert auth.tenant is not None
    res = await db.execute(
        select(Flow).where(Flow.id == flow_id, Flow.tenant_id == auth.tenant.id)
    )
    flow = res.scalar_one_or_none()
    if flow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Flow not found")
    if body.name is not None:
        flow.name = body.name.strip()
    if body.description is not None:
        flow.description = body.description.strip()
    if body.audience_role is not None:
        flow.audience_role = body.audience_role.strip() or "all"
    if body.nodes is not None:
        flow.nodes_json = body.nodes
    if body.edges is not None:
        flow.edges_json = body.edges
    flow.version = (flow.version or 1) + 1
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="flow.updated",
            target_type="flow",
            target_id=str(flow.id),
            details_json={"version": flow.version, "node_count": len(flow.nodes_json or [])},
        )
    )
    await db.commit()
    await db.refresh(flow)
    return FlowOut(
        id=flow.id,
        agent_id=flow.agent_id,
        name=flow.name,
        description=flow.description,
        audience_role=flow.audience_role,
        nodes=flow.nodes_json,
        edges=flow.edges_json,
        version=flow.version,
        created_at=flow.created_at,
    )


@router.delete("/flows/{flow_id}")
async def delete_flow(
    flow_id: UUID,
    auth: AuthContext = Depends(require_permission("flows", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    res = await db.execute(
        select(Flow).where(Flow.id == flow_id, Flow.tenant_id == auth.tenant.id)
    )
    flow = res.scalar_one_or_none()
    if flow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Flow not found")
    await db.delete(flow)
    await db.commit()
    return {"deleted": True, "id": str(flow_id)}


@router.post("/flows/{flow_id}/run")
async def run_flow(
    flow_id: UUID,
    body: RunFlowRequest,
    auth: AuthContext = Depends(require_permission("flows", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    res = await db.execute(
        select(Flow).where(Flow.id == flow_id, Flow.tenant_id == auth.tenant.id)
    )
    flow = res.scalar_one_or_none()
    if flow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Flow not found")

    run = await execute_flow_graph(db, flow=flow, initial_state=body.initial_state)
    return {
        "flow_run_id": str(run.id),
        "status": run.status,
        "current_node_id": run.current_node_id,
        "state": run.state_json,
        "steps_trace": run.steps_trace_json,
    }


@router.get("/workflows/runs/{run_id}")
async def get_flow_run(
    run_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Inspect a workflow execution run, its saved state, and step-by-step trace."""
    assert auth.tenant is not None
    run = (
        await db.execute(
            select(FlowRun).where(FlowRun.id == run_id, FlowRun.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="FlowRun not found")
    return {
        "flow_run_id": str(run.id),
        "flow_id": str(run.flow_id),
        "status": run.status,
        "current_node_id": run.current_node_id,
        "state": run.state_json,
        "steps_trace": run.steps_trace_json,
    }


@router.post("/workflows/runs/{run_id}/resume")
async def resume_workflow_run(
    run_id: UUID,
    body: RunFlowRequest | None = None,
    auth: AuthContext = Depends(require_permission("flows", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Resume a failed or waiting_approval workflow run from its saved checkpoint."""
    assert auth.tenant is not None
    run = (
        await db.execute(
            select(FlowRun).where(FlowRun.id == run_id, FlowRun.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="FlowRun not found")
    flow = await db.get(Flow, run.flow_id)
    if flow is None or flow.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Flow not found")
    try:
        resumed = await resume_flow_run(
            db,
            flow=flow,
            run=run,
            override_state=body.initial_state if body else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "flow_run_id": str(resumed.id),
        "status": resumed.status,
        "current_node_id": resumed.current_node_id,
        "state": resumed.state_json,
        "steps_trace": resumed.steps_trace_json,
    }


@router.post("/email/drafts", status_code=status.HTTP_201_CREATED)
async def create_email_draft(
    body: CreateEmailDraftRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    draft, approval = await create_email_draft_with_approval(
        db,
        tenant_id=auth.tenant.id,
        to_email=str(body.to_email),
        subject=body.subject,
        body=body.body,
        agent_id=body.agent_id,
        idempotency_key=body.idempotency_key,
    )
    return {
        "draft_id": str(draft.id),
        "approval_request_id": str(approval.id),
        "status": draft.status,
        "payload_hash": approval.payload_hash,
        "idempotency_key": approval.idempotency_key,
    }


@router.get("/approvals")
async def list_approvals(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    res = await db.execute(
        select(ApprovalRequest)
        .where(ApprovalRequest.tenant_id == auth.tenant.id)
        .order_by(desc(ApprovalRequest.created_at))
    )
    return [
        {
            "id": str(a.id),
            "action_type": a.action_type,
            "status": a.status,
            "payload": a.payload_json,
            "payload_hash": a.payload_hash,
            "idempotency_key": a.idempotency_key,
            "created_at": a.created_at.isoformat(),
        }
        for a in res.scalars().all()
    ]


@router.post("/approvals/{approval_id}/decide")
async def decide_approval(
    approval_id: UUID,
    body: ApprovalDecideRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    if auth.role not in {"owner", "admin", "manager", "platform_super_admin"} and not auth.user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient role to approve or reject actions",
        )

    res = await db.execute(
        select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.tenant_id == auth.tenant.id,
        )
    )
    approval = res.scalar_one_or_none()
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found")

    if body.decision == "reject":
        if approval.status == "executed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot reject an already executed action",
            )
        approval.status = "rejected"
        approval.review_note = body.note
        approval.reviewed_by_user_id = auth.user.id
        approval.reviewed_at = datetime.now(UTC)
        await db.commit()
        return {"status": "rejected", "approval_id": str(approval.id)}

    # Approve & execute if email_send
    if approval.action_type == "email_send":
        d_res = await db.execute(
            select(EmailDraft).where(EmailDraft.approval_request_id == approval.id)
        )
        draft = d_res.scalar_one_or_none()
        if draft is None:
            raise HTTPException(status_code=404, detail="Linked email draft not found")
        exec_res = await execute_approved_email(
            db,
            approval=approval,
            draft=draft,
            reviewer_user_id=auth.user.id,
        )
        return {
            "status": approval.status,
            "approval_id": str(approval.id),
            **exec_res,
        }

    approval.status = "approved"
    approval.reviewed_by_user_id = auth.user.id
    approval.reviewed_at = datetime.now(UTC)
    await db.commit()
    return {"status": "approved", "approval_id": str(approval.id)}
