import base64
import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_permission, require_superadmin, require_tenant
from app.core.config import get_settings
from app.core.governance import mask_sensitive_payload
from app.database.models import Agent, ApprovalRequest, AuditLog, EmailDraft, Flow, FlowRun
from app.database.session import get_db
from app.email.service import create_email_draft_with_approval, execute_approved_email
from app.workflows.conversational_flow import FLOW_NODE_HANDLERS
from app.workflows.flow_engine import (
    SUPPORTED_NODE_TYPES,
    execute_flow_graph,
    resume_flow_run,
    validate_flow_graph,
)
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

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

    graph_errors = validate_flow_graph(
        body.nodes,
        body.edges,
        allowed_node_types=SUPPORTED_NODE_TYPES | set(FLOW_NODE_HANDLERS.keys()),
    )
    if graph_errors:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="; ".join(graph_errors))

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


@router.get("/flows/global-templates")
async def list_global_flow_templates(
    industry: str | None = Query(default=None),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List Public+Active Global Flow Templates for the tenant's industry with {{business_name}} replaced."""
    from app.core.global_agent_templates import render_template_text

    assert auth.tenant is not None
    target_ind = (industry or auth.tenant.industry or "general").strip().lower()
    stmt = select(Flow).where(Flow.tenant_id.is_(None), Flow.template_public.is_(True), Flow.is_active.is_(True))
    if target_ind != "general":
        stmt = stmt.where(Flow.industry == target_ind)
    rows = (await db.execute(stmt.order_by(Flow.name))).scalars().all()
    b_name = auth.tenant.name
    return [
        {
            "id": str(f.id),
            "name": render_template_text(f.name, business_name=b_name, industry=f.industry),
            "description": render_template_text(f.description, business_name=b_name, industry=f.industry),
            "industry": f.industry,
            "nodes_json": f.nodes_json,
            "edges_json": f.edges_json,
        }
        for f in rows
    ]


@router.post("/flows/global-templates/{flow_id}/clone", response_model=FlowOut, status_code=status.HTTP_201_CREATED)
async def clone_global_flow_template(
    flow_id: UUID,
    agent_id: UUID | None = Query(default=None),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> FlowOut:
    """Copy a Superadmin Global Flow Template into the tenant's account."""
    from app.core.global_agent_templates import render_template_text

    assert auth.tenant is not None
    tpl = (
        await db.execute(
            select(Flow).where(Flow.id == flow_id, Flow.tenant_id.is_(None), Flow.template_public.is_(True))
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Global flow template not found")

    target_agent = None
    if agent_id is not None:
        target_agent = (
            await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
        ).scalar_one_or_none()
    if target_agent is None:
        target_agent = (
            await db.execute(select(Agent).where(Agent.tenant_id == auth.tenant.id).limit(1))
        ).scalar_one_or_none()
    if target_agent is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Create or clone an agent first before adding a flow")

    b_name = auth.tenant.name
    cloned = Flow(
        tenant_id=auth.tenant.id,
        agent_id=target_agent.id,
        name=render_template_text(tpl.name, business_name=b_name, industry=tpl.industry),
        description=render_template_text(tpl.description, business_name=b_name, industry=tpl.industry),
        nodes_json=tpl.nodes_json,
        edges_json=tpl.edges_json,
        is_active=True,
        audience_role=tpl.audience_role,
        industry=tpl.industry,
        template_public=False,
    )
    db.add(cloned)
    await db.commit()
    await db.refresh(cloned)
    return FlowOut(
        id=cloned.id,
        agent_id=cloned.agent_id,
        name=cloned.name,
        description=cloned.description,
        audience_role=cloned.audience_role,
        nodes=cloned.nodes_json,
        edges=cloned.edges_json,
        version=cloned.version,
        created_at=cloned.created_at,
    )


@router.get("/flows/admin/global-templates")
async def list_admin_global_flow_templates(
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(select(Flow).where(Flow.tenant_id.is_(None)).order_by(Flow.industry, Flow.name))
    ).scalars().all()
    return [
        {
            "id": str(f.id),
            "name": f.name,
            "description": f.description,
            "industry": f.industry,
            "template_public": bool(f.template_public),
            "is_active": bool(f.is_active),
        }
        for f in rows
    ]


@router.patch("/flows/admin/global-templates/{flow_id}")
async def update_admin_global_flow_template(
    flow_id: UUID,
    template_public: bool | None = None,
    is_active: bool | None = None,
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tpl = (await db.execute(select(Flow).where(Flow.id == flow_id, Flow.tenant_id.is_(None)))).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Global flow template not found")
    if template_public is not None:
        tpl.template_public = template_public
    if is_active is not None:
        tpl.is_active = is_active
    await db.commit()
    return {"id": str(tpl.id), "template_public": tpl.template_public, "is_active": tpl.is_active}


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
    if body.nodes is not None or body.edges is not None:
        graph_errors = validate_flow_graph(
            flow.nodes_json or [],
            flow.edges_json or [],
            allowed_node_types=SUPPORTED_NODE_TYPES | set(FLOW_NODE_HANDLERS.keys()),
        )
        if graph_errors:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="; ".join(graph_errors))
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
    auth: AuthContext = Depends(require_permission("flows", "delete")),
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


@router.get("/workflows/runs")
async def list_flow_runs(
    limit: int = Query(default=25, ge=1, le=100),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List recent deterministic FlowRun executions for visual step replay."""
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(FlowRun, Flow.name)
            .join(Flow, Flow.id == FlowRun.flow_id, isouter=True)
            .where(FlowRun.tenant_id == auth.tenant.id)
            .order_by(desc(FlowRun.created_at))
            .limit(limit)
        )
    ).all()
    out: list[dict[str, Any]] = []
    for run, flow_name in rows:
        trace = list(run.steps_trace_json or [])
        last_err = next((str(s.get("error") or "") for s in reversed(trace) if s.get("error")), "")
        out.append(
            {
                "flow_run_id": str(run.id),
                "flow_id": str(run.flow_id),
                "flow_name": flow_name or "Workflow",
                "status": run.status,
                "current_node_id": run.current_node_id,
                "steps_count": len(trace),
                "last_error": last_err,
                "created_at": run.created_at.isoformat() if run.created_at else "",
                "updated_at": run.updated_at.isoformat() if run.updated_at else "",
            }
        )
    return out


@router.get("/workflows/runs/{run_id}")
async def get_flow_run(
    run_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Inspect a workflow execution run, graph topology, redacted state, and step-by-step trace."""
    assert auth.tenant is not None
    run = (
        await db.execute(
            select(FlowRun).where(FlowRun.id == run_id, FlowRun.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="FlowRun not found")
    flow = await db.get(Flow, run.flow_id)
    safe_state = mask_sensitive_payload(dict(run.state_json or {}))
    return {
        "flow_run_id": str(run.id),
        "flow_id": str(run.flow_id),
        "flow_name": flow.name if flow else "Workflow",
        "nodes": list(flow.nodes_json or []) if flow else [],
        "edges": list(flow.edges_json or []) if flow else [],
        "status": run.status,
        "current_node_id": run.current_node_id,
        "state": safe_state,
        "steps_trace": run.steps_trace_json,
        "created_at": run.created_at.isoformat() if run.created_at else "",
        "updated_at": run.updated_at.isoformat() if run.updated_at else "",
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
            "one_tap_approve_url": (
                f"/api/v1/approvals/one-tap/{sign_approval_action_token(a.id, a.tenant_id, 'approve')}"
                if a.status == "pending" and a.tenant_id
                else None
            ),
            "one_tap_reject_url": (
                f"/api/v1/approvals/one-tap/{sign_approval_action_token(a.id, a.tenant_id, 'reject')}"
                if a.status == "pending" and a.tenant_id
                else None
            ),
            "created_at": a.created_at.isoformat(),
        }
        for a in res.scalars().all()
    ]


def sign_approval_action_token(
    approval_id: UUID,
    tenant_id: UUID,
    decision: str,
    *,
    ttl_seconds: int = 86400,
) -> str:
    """Create an HMAC-signed, time-limited token for 1-tap WhatsApp/Email approval."""
    payload = {
        "aid": str(approval_id),
        "tid": str(tenant_id),
        "dec": decision,
        "exp": int(time.time()) + max(60, int(ttl_seconds)),
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    secret = get_settings().jwt_secret_key.encode()
    sig = hmac.new(secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_approval_action_token(token: str) -> tuple[UUID, UUID, str]:
    """Verify a 1-tap approval token and return (approval_id, tenant_id, decision)."""
    if "." not in token:
        raise HTTPException(status_code=401, detail="Invalid approval token format")
    b64, sig = token.split(".", 1)
    secret = get_settings().jwt_secret_key.encode()
    expected = hmac.new(secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(status_code=401, detail="Invalid approval token signature")
    padded = b64 + "=" * (-len(b64) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode())
        aid = UUID(str(data["aid"]))
        tid = UUID(str(data["tid"]))
        dec = str(data["dec"])
        exp = int(data["exp"])
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Malformed approval token") from exc
    if dec not in {"approve", "reject"}:
        raise HTTPException(status_code=401, detail="Invalid approval decision in token")
    if time.time() > exp:
        raise HTTPException(status_code=401, detail="Approval token expired")
    return aid, tid, dec


async def _apply_one_tap_decision(
    db: AsyncSession,
    *,
    approval: ApprovalRequest,
    decision: str,
) -> dict[str, Any]:
    if approval.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval request already {approval.status}",
        )
    if decision == "reject":
        approval.status = "rejected"
        approval.review_note = "Rejected via 1-tap link"
        approval.reviewed_at = datetime.now(UTC)
        extra_res: dict[str, Any] = {}
        if approval.action_type == "quotation_discount_or_threshold":
            from app.commerce.quotation_service import handle_quotation_approval_decision

            extra_res = await handle_quotation_approval_decision(db, approval=approval, decision="reject")
        else:
            await db.commit()
        return {"status": "rejected", "approval_id": str(approval.id), "via": "one_tap", **extra_res}

    if approval.action_type == "email_send":
        d_res = await db.execute(select(EmailDraft).where(EmailDraft.approval_request_id == approval.id))
        draft = d_res.scalar_one_or_none()
        if draft is None:
            raise HTTPException(status_code=404, detail="Linked email draft not found")
        exec_res = await execute_approved_email(
            db,
            approval=approval,
            draft=draft,
            reviewer_user_id=approval.tenant_id,
        )
        return {"status": approval.status, "approval_id": str(approval.id), "via": "one_tap", **exec_res}

    approval.status = "approved"
    approval.review_note = "Approved via 1-tap link"
    approval.reviewed_at = datetime.now(UTC)
    if approval.action_type == "quotation_discount_or_threshold":
        from app.commerce.quotation_service import handle_quotation_approval_decision

        quote_res = await handle_quotation_approval_decision(db, approval=approval, decision="approve")
        return {"status": "approved", "approval_id": str(approval.id), "via": "one_tap", **quote_res}
    await db.commit()
    return {"status": "approved", "approval_id": str(approval.id), "via": "one_tap"}


@router.get("/approvals/one-tap/{token}")
@router.post("/approvals/one-tap/{token}")
async def one_tap_decide_approval(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Execute a 1-tap approval/rejection from a signed WhatsApp or Email action link."""
    aid, tid, decision = verify_approval_action_token(token)
    approval = (
        await db.execute(
            select(ApprovalRequest).where(ApprovalRequest.id == aid, ApprovalRequest.tenant_id == tid)
        )
    ).scalar_one_or_none()
    if approval is None:
        raise HTTPException(status_code=404, detail="Approval request not found")
    return await _apply_one_tap_decision(db, approval=approval, decision=decision)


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
        extra_res: dict[str, Any] = {}
        if approval.action_type == "quotation_discount_or_threshold":
            from app.commerce.quotation_service import handle_quotation_approval_decision

            extra_res = await handle_quotation_approval_decision(db, approval=approval, decision="reject")
        else:
            await db.commit()
        return {"status": "rejected", "approval_id": str(approval.id), **extra_res}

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
    approval.review_note = body.note
    approval.reviewed_by_user_id = auth.user.id
    approval.reviewed_at = datetime.now(UTC)
    if approval.action_type == "quotation_discount_or_threshold":
        from app.commerce.quotation_service import handle_quotation_approval_decision

        quote_res = await handle_quotation_approval_decision(db, approval=approval, decision="approve")
        return {"status": "approved", "approval_id": str(approval.id), **quote_res}
    await db.commit()
    return {"status": "approved", "approval_id": str(approval.id)}
