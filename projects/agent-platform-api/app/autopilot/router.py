from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from app.auth.deps import AuthContext, require_permission
from app.autopilot.blueprint import analyze_business
from app.autopilot.executor import (
    PlanLockConflictError,
    apply_plan,
    diff_plans,
    preview_plan,
    resume_plan,
    rollback_plan,
    undo_plan_action,
)
from app.autopilot.fixes import apply_and_verify_fix, diagnose_incident
from app.autopilot.knowledge_gaps import approve_knowledge_gap
from app.autopilot.planner import build_setup_plan
from app.autopilot.questions import generate_setup_questions
from app.autopilot.simulation import run_agent_simulation
from app.core.rate_limit import check_scoped_rate_limit
from app.database.models import (
    Agent,
    AuditLog,
    BusinessBlueprintRecord,
    CapabilityMatrixEntry,
    KnowledgeGap,
    PlatformIncident,
    SetupAction,
    SetupPlan,
    SetupQuestionRecord,
)
from app.database.session import get_db
from app.llm.structured import BudgetExceededError, StructuredGenerationError
from app.models_registry.router import get_preferred_model_for_tenant
from app.tools.ssrf import validate_outbound_url
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/autopilot", tags=["autopilot"])


class CreateBlueprintRequest(BaseModel):
    text: str = Field(min_length=5, max_length=8000)
    website_text: str | None = Field(default=None, max_length=16000)
    doc_texts: list[dict[str, str]] | None = None
    swagger_spec: dict[str, Any] | None = None
    swagger_url: str | None = Field(default=None, max_length=1000)
    api_name: str = Field(default="Business API", max_length=120)
    api_base_url: str = Field(default="", max_length=500)
    auth_type: str = Field(default="none", max_length=32)
    allow_private_network: bool = False


class ApplyPlanRequest(BaseModel):
    action_keys: list[str] | None = None
    approve_risky: bool = False


class AnswerQuestionRequest(BaseModel):
    answer: Any
    auth_type: str | None = Field(default=None, max_length=32)
    auth_header_name: str | None = Field(default=None, max_length=100)
    api_name: str | None = Field(default=None, max_length=120)
    connection_id: UUID | None = None


class AutopilotSettingsRequest(BaseModel):
    automation_level: str | None = Field(default=None, pattern=r"^(manual|copilot|autopilot)$")
    ui_mode: str | None = Field(default=None, pattern=r"^(simple|advanced)$")
    autopilot_budget_inr: float | None = Field(default=None, ge=0.0, le=50000.0)


@router.post("/blueprint", status_code=status.HTTP_201_CREATED)
async def create_business_blueprint(
    body: CreateBlueprintRequest,
    auth: AuthContext = Depends(require_permission("autopilot", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Analyze business input -> BusinessBlueprint v2 -> CapabilityMatrix -> SetupPlan + Questions."""
    assert auth.tenant is not None
    if not check_scoped_rate_limit(scope="autopilot_blueprint", identifier=str(auth.tenant.id), max_requests=20):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Autopilot blueprint rate limit exceeded")

    resolved_swagger = body.swagger_spec
    if resolved_swagger is None and body.swagger_url and body.swagger_url.strip():
        try:
            safe_url = validate_outbound_url(
                body.swagger_url.strip(),
                allow_private_network=body.allow_private_network,
            )
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as hc:
                s_resp = await hc.get(safe_url)
                s_resp.raise_for_status()
                fetched = s_resp.json()
            if not isinstance(fetched, dict) or ("paths" not in fetched and "openapi" not in fetched and "swagger" not in fetched):
                raise ValueError("Fetched URL did not return a valid OpenAPI/Swagger JSON object")
            resolved_swagger = fetched
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Could not load Swagger/OpenAPI URL: {exc}",
            ) from exc

    try:
        rec, bp, matrix = await analyze_business(
            db,
            tenant_id=auth.tenant.id,
            text=body.text,
            website_text=body.website_text,
            doc_texts=body.doc_texts,
            swagger_spec=resolved_swagger,
            actor_user_id=auth.user.id,
        )
    except BudgetExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except StructuredGenerationError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    plan, actions = await build_setup_plan(
        db,
        tenant_id=auth.tenant.id,
        blueprint_record=rec,
        blueprint=bp,
        matrix_rows=matrix,
        swagger_spec=resolved_swagger,
        api_name=body.api_name,
        api_base_url=body.api_base_url,
        auth_type=body.auth_type,
        mode=auth.tenant.automation_level,
    )
    questions = await generate_setup_questions(
        db,
        tenant_id=auth.tenant.id,
        plan_id=plan.id,
        blueprint=bp,
        actions=actions,
    )
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="autopilot.blueprint_created",
            target_type="business_blueprint",
            target_id=str(rec.id),
            details_json={"version": rec.version, "plan_id": str(plan.id), "action_count": len(actions)},
        )
    )
    await db.commit()

    return {
        "blueprint_id": str(rec.id),
        "version": rec.version,
        "blueprint": bp.model_dump(),
        "capability_matrix": matrix,
        "plan_id": str(plan.id),
        "plan_version": plan.version,
        "actions": [
            {
                "id": str(a.id),
                "key": a.key,
                "type": a.type,
                "title": a.title,
                "risk": a.risk,
                "reversibility": a.reversibility,
                "status": a.status,
                "depends_on": a.depends_on_json,
            }
            for a in actions
        ],
        "questions": [
            {
                "id": str(q.id),
                "key": q.key,
                "kind": q.kind,
                "text": q.text,
                "options": q.options_json,
                "priority": q.priority,
            }
            for q in questions
        ],
    }


@router.get("/blueprint/latest")
async def get_latest_blueprint(
    auth: AuthContext = Depends(require_permission("autopilot", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    rec = (
        await db.execute(
            select(BusinessBlueprintRecord)
            .where(BusinessBlueprintRecord.tenant_id == auth.tenant.id)
            .order_by(desc(BusinessBlueprintRecord.version))
            .limit(1)
        )
    ).scalar_one_or_none()
    if rec is None:
        return {"has_blueprint": False, "blueprint": None}
    return {
        "has_blueprint": True,
        "blueprint_id": str(rec.id),
        "version": rec.version,
        "overall_confidence": rec.overall_confidence,
        "blueprint": rec.blueprint_json,
        "created_at": rec.created_at.isoformat(),
    }


@router.get("/capabilities")
async def list_capability_matrix(
    auth: AuthContext = Depends(require_permission("autopilot", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(CapabilityMatrixEntry)
            .where(CapabilityMatrixEntry.tenant_id == auth.tenant.id)
            .order_by(CapabilityMatrixEntry.capability_key)
        )
    ).scalars().all()
    return [
        {
            "capability_key": r.capability_key,
            "title": r.title,
            "mode": r.mode,
            "backing": r.backing_json,
            "missing": r.missing_json,
            "confidence": r.confidence,
        }
        for r in rows
    ]


@router.get("/plans/{plan_id}")
async def get_plan_with_preview(
    plan_id: UUID,
    auth: AuthContext = Depends(require_permission("autopilot", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    plan = await db.get(SetupPlan, plan_id)
    if plan is None or plan.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SetupPlan not found")
    previews = await preview_plan(db, tenant_id=auth.tenant.id, plan_id=plan.id)
    return {
        "plan_id": str(plan.id),
        "version": plan.version,
        "status": plan.status,
        "mode": plan.mode,
        "revision": plan.revision,
        "actions": previews,
    }


@router.get("/plans/{plan_id}/diff")
async def get_plan_diff(
    plan_id: UUID,
    against: UUID = Query(...),
    auth: AuthContext = Depends(require_permission("autopilot", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    return await diff_plans(db, tenant_id=auth.tenant.id, plan_id=plan_id, against_plan_id=against)


@router.post("/plans/{plan_id}/apply")
async def apply_setup_plan(
    plan_id: UUID,
    body: ApplyPlanRequest | None = None,
    auth: AuthContext = Depends(require_permission("autopilot", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    req = body or ApplyPlanRequest()
    try:
        return await apply_plan(
            db,
            tenant_id=auth.tenant.id,
            plan_id=plan_id,
            actor_user_id=auth.user.id,
            action_keys=req.action_keys,
            approve_risky=req.approve_risky,
        )
    except PlanLockConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/plans/{plan_id}/resume")
async def resume_setup_plan(
    plan_id: UUID,
    body: ApplyPlanRequest | None = None,
    auth: AuthContext = Depends(require_permission("autopilot", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    req = body or ApplyPlanRequest()
    try:
        return await resume_plan(
            db,
            tenant_id=auth.tenant.id,
            plan_id=plan_id,
            actor_user_id=auth.user.id,
            approve_risky=req.approve_risky,
        )
    except PlanLockConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/plans/{plan_id}/rollback")
async def rollback_setup_plan(
    plan_id: UUID,
    auth: AuthContext = Depends(require_permission("autopilot", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    try:
        return await rollback_plan(db, tenant_id=auth.tenant.id, plan_id=plan_id, actor_user_id=auth.user.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/actions/{action_id}/undo")
async def undo_action_endpoint(
    action_id: UUID,
    auth: AuthContext = Depends(require_permission("autopilot", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    try:
        return await undo_plan_action(db, tenant_id=auth.tenant.id, action_id=action_id, actor_user_id=auth.user.id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/questions")
async def list_open_questions(
    auth: AuthContext = Depends(require_permission("autopilot", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(SetupQuestionRecord)
            .where(SetupQuestionRecord.tenant_id == auth.tenant.id, SetupQuestionRecord.status == "open")
            .order_by(desc(SetupQuestionRecord.priority))
        )
    ).scalars().all()
    return [
        {
            "id": str(q.id),
            "plan_id": str(q.plan_id),
            "key": q.key,
            "kind": q.kind,
            "text": q.text,
            "options": q.options_json,
            "priority": q.priority,
        }
        for q in rows
    ]


@router.post("/questions/{question_id}/answer")
async def answer_setup_question(
    question_id: UUID,
    body: AnswerQuestionRequest,
    auth: AuthContext = Depends(require_permission("autopilot", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    from app.core.vault import encrypt_secret_dict
    from app.database.models import ApiConnection, SecretVaultEntry
    from sqlalchemy.orm.attributes import flag_modified

    q = await db.get(SetupQuestionRecord, question_id)
    if q is None or q.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="SetupQuestion not found")

    if q.kind == "secret":
        secret_val = str(body.answer or "").strip()
        if not secret_val:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Secret value cannot be empty")
        vault_name = f"autopilot:{q.key}:{str(q.id)[:8]}"
        vault_entry = SecretVaultEntry(
            tenant_id=auth.tenant.id,
            scope="api_connection",
            name=vault_name[:120],
            encrypted_blob=encrypt_secret_dict({"api_key": secret_val, "token": secret_val}),
        )
        db.add(vault_entry)
        await db.flush()

        # Resolve target ApiConnection (explicit connection_id / api_name / affected import_openapi action)
        target_api_name = (body.api_name or "").strip()
        affected_keys = list(q.affects_actions_json or [])
        plan_actions = (
            await db.execute(
                select(SetupAction).where(
                    SetupAction.tenant_id == auth.tenant.id,
                    SetupAction.plan_id == q.plan_id,
                )
            )
        ).scalars().all()
        import_action: SetupAction | None = None
        for act in plan_actions:
            if act.type == "import_openapi" and (not affected_keys or act.key in affected_keys):
                import_action = act
                if not target_api_name:
                    target_api_name = str((act.payload_json or {}).get("api_name") or "").strip()
                break

        # If import_openapi has not run yet, inject vault_entry_id (reference only) into its payload
        if import_action is not None:
            new_payload = dict(import_action.payload_json or {})
            new_payload["vault_entry_id"] = str(vault_entry.id)
            if body.auth_type:
                new_payload["auth_type"] = body.auth_type.strip().lower()
            import_action.payload_json = new_payload
            flag_modified(import_action, "payload_json")

        conn: ApiConnection | None = None
        if body.connection_id is not None:
            cand = await db.get(ApiConnection, body.connection_id)
            if cand is not None and cand.tenant_id == auth.tenant.id:
                conn = cand
        elif target_api_name:
            conn = (
                await db.execute(
                    select(ApiConnection)
                    .where(ApiConnection.tenant_id == auth.tenant.id, ApiConnection.name == target_api_name)
                    .order_by(desc(ApiConnection.created_at))
                    .limit(1)
                )
            ).scalar_one_or_none()
        if conn is None and import_action is not None:
            conn = (
                await db.execute(
                    select(ApiConnection)
                    .where(ApiConnection.tenant_id == auth.tenant.id)
                    .order_by(desc(ApiConnection.created_at))
                    .limit(1)
                )
            ).scalar_one_or_none()

        linked_conn_id: str | None = None
        if conn is not None:
            conn.vault_entry_id = vault_entry.id
            resolved_auth = (
                body.auth_type
                or (conn.auth_type if conn.auth_type and conn.auth_type != "none" else None)
                or (str((import_action.payload_json or {}).get("auth_type") or "") if import_action else "")
                or "api_key"
            ).strip().lower()
            conn.auth_type = "api_key" if resolved_auth == "none" else resolved_auth
            if body.auth_header_name:
                conn.auth_header_name = body.auth_header_name.strip()
            linked_conn_id = str(conn.id)

        # Store ONLY vault reference in question record (never plaintext secret)
        q.answer_json = {
            "stored_in_vault": True,
            "vault_entry_id": str(vault_entry.id),
            "vault_name": vault_entry.name,
            "linked_connection_id": linked_conn_id,
        }
        q.status = "answered"
        q.answered_at = datetime.now(UTC)
        db.add(
            AuditLog(
                tenant_id=auth.tenant.id,
                actor_user_id=auth.user.id,
                action="autopilot.secret_stored",
                target_type="setup_question",
                target_id=str(q.id),
                details_json={
                    "key": q.key,
                    "vault_entry_id": str(vault_entry.id),
                    "linked_connection_id": linked_conn_id,
                },
            )
        )
        await db.commit()
        return {
            "id": str(q.id),
            "key": q.key,
            "status": q.status,
            "stored_in_vault": True,
            "vault_entry_id": str(vault_entry.id),
            "linked_connection_id": linked_conn_id,
        }

    # Normal (non-secret) question answer
    q.answer_json = {"value": body.answer}
    q.status = "answered"
    q.answered_at = datetime.now(UTC)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="autopilot.question_answered",
            target_type="setup_question",
            target_id=str(q.id),
            details_json={"key": q.key},
        )
    )
    await db.commit()
    return {"id": str(q.id), "key": q.key, "status": q.status}


@router.get("/home")
async def autopilot_home(
    auth: AuthContext = Depends(require_permission("autopilot", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Single payload for Autopilot Home: what AI did, what needs attention, and settings."""
    assert auth.tenant is not None
    tid = auth.tenant.id
    recent_actions = (
        await db.execute(
            select(SetupAction)
            .where(SetupAction.tenant_id == tid, SetupAction.status == "applied")
            .order_by(desc(SetupAction.applied_at))
            .limit(15)
        )
    ).scalars().all()
    open_questions = (
        await db.execute(
            select(SetupQuestionRecord)
            .where(SetupQuestionRecord.tenant_id == tid, SetupQuestionRecord.status == "open")
            .order_by(desc(SetupQuestionRecord.priority))
            .limit(10)
        )
    ).scalars().all()
    open_incidents = (
        await db.execute(
            select(PlatformIncident)
            .where(PlatformIncident.tenant_id == tid, PlatformIncident.status == "open")
            .order_by(desc(PlatformIncident.last_seen_at))
            .limit(10)
        )
    ).scalars().all()
    matrix = (
        await db.execute(
            select(CapabilityMatrixEntry).where(CapabilityMatrixEntry.tenant_id == tid)
        )
    ).scalars().all()
    latest_plan = (
        await db.execute(
            select(SetupPlan)
            .where(SetupPlan.tenant_id == tid)
            .order_by(desc(SetupPlan.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    tenant_agents = (
        await db.execute(
            select(Agent).where(Agent.tenant_id == tid).order_by(desc(Agent.created_at)).limit(20)
        )
    ).scalars().all()
    preferred_model = await get_preferred_model_for_tenant(db, tenant_id=tid)

    return {
        "settings": {
            "automation_level": auth.tenant.automation_level,
            "ui_mode": auth.tenant.ui_mode,
            "autopilot_budget_inr": auth.tenant.autopilot_budget_inr,
        },
        "latest_plan_id": str(latest_plan.id) if latest_plan else None,
        "active_model": (
            {
                "display_name": preferred_model.display_name,
                "provider": preferred_model.provider,
                "model_id": preferred_model.model_id,
                "scope": "global" if preferred_model.tenant_id is None else "tenant_byok",
            }
            if preferred_model
            else None
        ),
        "agents": [
            {
                "id": str(ag.id),
                "name": ag.name,
                "slug": ag.slug,
                "public_slug": ag.public_slug,
                "is_public": ag.is_public,
                "llm_provider": ag.llm_provider,
                "llm_model": ag.llm_model,
            }
            for ag in tenant_agents
        ],
        "ai_did": [
            {
                "id": str(a.id),
                "key": a.key,
                "title": a.title,
                "reversibility": a.reversibility,
                "applied_at": a.applied_at.isoformat() if a.applied_at else None,
            }
            for a in recent_actions
        ],
        "needs_attention": {
            "questions": [
                {"id": str(q.id), "key": q.key, "kind": q.kind, "text": q.text, "options": q.options_json}
                for q in open_questions
            ],
            "incidents": [
                {"id": str(i.id), "source": i.source, "title": i.title, "severity": i.severity}
                for i in open_incidents
            ],
        },
        "capability_summary": {
            "live_api": sum(1 for c in matrix if c.mode == "live_api"),
            "knowledge_only": sum(1 for c in matrix if c.mode == "knowledge_only"),
            "unavailable": sum(1 for c in matrix if c.mode == "unavailable"),
        },
    }


@router.post("/incidents/{incident_id}/diagnose")
async def diagnose_incident_endpoint(
    incident_id: UUID,
    auth: AuthContext = Depends(require_permission("autopilot", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    inc = await db.get(PlatformIncident, incident_id)
    if inc is None or inc.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    return await diagnose_incident(db, incident=inc)


@router.post("/incidents/{incident_id}/fix")
async def fix_incident_endpoint(
    incident_id: UUID,
    auth: AuthContext = Depends(require_permission("autopilot", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    inc = await db.get(PlatformIncident, incident_id)
    if inc is None or inc.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    return await apply_and_verify_fix(
        db,
        tenant_id=auth.tenant.id,
        incident=inc,
        actor_user_id=auth.user.id,
        fixed_by="ai",
    )


class ApproveKnowledgeGapRequest(BaseModel):
    answer_text: str = Field(default="", max_length=8000)
    knowledge_base_id: UUID | None = None


class RunSimulationRequest(BaseModel):
    agent_id: UUID
    scenarios: list[dict[str, Any]] | None = None


@router.get("/knowledge-gaps")
async def list_knowledge_gaps(
    auth: AuthContext = Depends(require_permission("autopilot", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(KnowledgeGap)
            .where(KnowledgeGap.tenant_id == auth.tenant.id)
            .order_by(desc(KnowledgeGap.occurrences), desc(KnowledgeGap.updated_at))
            .limit(50)
        )
    ).scalars().all()
    return [
        {
            "id": str(g.id),
            "question_text": g.question_text,
            "occurrences": g.occurrences,
            "source_reason": g.source_reason,
            "status": g.status,
            "draft_answer": g.draft_answer,
            "requires_owner_review": g.requires_owner_review,
            "resolved_document_id": str(g.resolved_document_id) if g.resolved_document_id else None,
        }
        for g in rows
    ]


@router.post("/knowledge-gaps/{gap_id}/approve")
async def approve_knowledge_gap_endpoint(
    gap_id: UUID,
    body: ApproveKnowledgeGapRequest,
    auth: AuthContext = Depends(require_permission("autopilot", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    try:
        return await approve_knowledge_gap(
            db,
            tenant_id=auth.tenant.id,
            gap_id=gap_id,
            answer_text=body.answer_text,
            knowledge_base_id=body.knowledge_base_id,
            actor_user_id=auth.user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/simulations")
async def run_simulation_endpoint(
    body: RunSimulationRequest,
    auth: AuthContext = Depends(require_permission("autopilot", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    try:
        return await run_agent_simulation(
            db,
            tenant_id=auth.tenant.id,
            agent_id=body.agent_id,
            scenarios=body.scenarios,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/agents/{agent_id}/go-live")
async def go_live_agent_endpoint(
    agent_id: UUID,
    auth: AuthContext = Depends(require_permission("autopilot", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Publish an Autopilot-created agent publicly ONLY after passing simulation & honesty EvalSuite gates."""
    from app.autopilot.actions.publish import PublishAgentPayload, publish_agent_action
    from app.autopilot.schemas import ActionContext

    assert auth.tenant is not None
    agent = await db.get(Agent, agent_id)
    if agent is None or agent.tenant_id != auth.tenant.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    res = await publish_agent_action(
        ActionContext(db=db, tenant_id=auth.tenant.id, actor_user_id=auth.user.id),
        PublishAgentPayload(agent_slug=agent.slug),
    )
    if res.status != "applied":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=res.error or "Publish blocked by evaluation honesty gate",
        )
    await db.commit()
    await db.refresh(agent)
    return {
        "agent_id": str(agent.id),
        "slug": agent.slug,
        "public_slug": agent.public_slug,
        "is_public": agent.is_public,
        "public_chat_path": f"/chat/{agent.public_slug}",
    }


@router.patch("/settings")
async def update_autopilot_settings(
    body: AutopilotSettingsRequest,
    auth: AuthContext = Depends(require_permission("autopilot", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    if body.automation_level is not None:
        auth.tenant.automation_level = body.automation_level
    if body.ui_mode is not None:
        auth.tenant.ui_mode = body.ui_mode
    if body.autopilot_budget_inr is not None:
        auth.tenant.autopilot_budget_inr = body.autopilot_budget_inr
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="autopilot.settings_updated",
            target_type="tenant",
            target_id=str(auth.tenant.id),
            details_json=body.model_dump(exclude_none=True),
        )
    )
    await db.commit()
    return {
        "automation_level": auth.tenant.automation_level,
        "ui_mode": auth.tenant.ui_mode,
        "autopilot_budget_inr": auth.tenant.autopilot_budget_inr,
    }
