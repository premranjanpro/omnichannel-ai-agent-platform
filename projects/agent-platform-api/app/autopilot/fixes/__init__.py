from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.autopilot.schemas import Reversibility
from app.database.models import AuditLog, PlatformIncident

FixHandler = Callable[[AsyncSession, UUID, PlatformIncident], Awaitable[dict[str, Any]]]
VerifyHandler = Callable[[AsyncSession, UUID, PlatformIncident, dict[str, Any]], Awaitable[tuple[bool, str]]]
RollbackHandler = Callable[[AsyncSession, UUID, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class RegisteredFix:
    error_code: str
    title: str
    explanation: str
    risk: str  # safe | review | manual_only
    reversibility: Reversibility
    handler: FixHandler
    verifier: VerifyHandler
    rollback: RollbackHandler | None = None


FIX_REGISTRY: dict[str, RegisteredFix] = {}


def register_fix(
    error_code: str,
    *,
    title: str,
    explanation: str,
    risk: str = "safe",
    reversibility: Reversibility = Reversibility.REVERSIBLE,
    verifier: VerifyHandler,
    rollback: RollbackHandler | None = None,
) -> Callable[[FixHandler], FixHandler]:
    def _decorator(fn: FixHandler) -> FixHandler:
        FIX_REGISTRY[error_code] = RegisteredFix(
            error_code=error_code,
            title=title,
            explanation=explanation,
            risk=risk,
            reversibility=reversibility,
            handler=fn,
            verifier=verifier,
            rollback=rollback,
        )
        return fn

    return _decorator


def register_builtin_fixes() -> None:
    from app.autopilot.fixes import catalog  # noqa: F401


def infer_error_code(incident: PlatformIncident) -> str:
    if incident.error_code:
        return incident.error_code
    title_l = (incident.title or "").lower()
    src_l = (incident.source or "").lower()
    if src_l == "llm_model":
        if "rate" in title_l or "429" in title_l:
            return "llm.rate_limit"
        if "auth" in title_l or "key" in title_l or "401" in title_l:
            return "llm.auth_error"
    if "mock" in title_l and "embedding" in title_l:
        return "rag.mock_embeddings"
    if "mock" in title_l and "model" in title_l:
        return "config.mock_model"
    if "credential" in title_l or "vault" in title_l or "auth" in title_l:
        return "tool.auth_missing"
    return f"{src_l or 'platform'}.unknown"


async def diagnose_incident(
    db: AsyncSession,
    *,
    incident: PlatformIncident,
) -> dict[str, Any]:
    """Produce structured diagnosis and fix options for an incident without modifying external state."""
    register_builtin_fixes()
    code = infer_error_code(incident)
    incident.error_code = code
    reg = FIX_REGISTRY.get(code)

    if reg is not None:
        diagnosis = {
            "error_code": code,
            "summary": reg.explanation,
            "auto_fixable": reg.risk != "manual_only",
            "reversibility": reg.reversibility.value,
        }
        options = [
            {
                "code": code,
                "label": reg.title,
                "mode": "ai_fix" if reg.risk != "manual_only" else "manual",
                "risk": reg.risk,
            },
            {
                "code": "manual_override",
                "label": f"Fix manually in {incident.target_page}",
                "mode": "manual",
                "target_page": incident.target_page,
            },
        ]
        incident.fix_state = "fix_proposed" if reg.risk != "manual_only" else "diagnosed"
    else:
        diagnosis = {
            "error_code": code,
            "summary": incident.detail or incident.title,
            "auto_fixable": False,
            "reversibility": Reversibility.IRREVERSIBLE.value,
        }
        options = [
            {
                "code": "manual_override",
                "label": f"Fix manually in {incident.target_page}",
                "mode": "manual",
                "target_page": incident.target_page,
            }
        ]
        incident.fix_state = "diagnosed"

    incident.diagnosis_json = diagnosis
    incident.fix_options_json = options
    await db.commit()
    await db.refresh(incident)
    return {
        "incident_id": str(incident.id),
        "error_code": code,
        "fix_state": incident.fix_state,
        "diagnosis": diagnosis,
        "fix_options": options,
    }


async def apply_and_verify_fix(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    incident: PlatformIncident,
    actor_user_id: UUID | None = None,
    fixed_by: str = "ai",
) -> dict[str, Any]:
    """Apply a registered fix and transition to verified_fixed ONLY after the verifier passes."""
    register_builtin_fixes()
    code = infer_error_code(incident)
    incident.error_code = code
    reg = FIX_REGISTRY.get(code)
    if reg is None or reg.risk == "manual_only":
        incident.fix_state = "escalated"
        await db.commit()
        return {
            "incident_id": str(incident.id),
            "error_code": code,
            "fix_state": "escalated",
            "verified": False,
            "detail": reg.explanation if reg else "No automated fix registered; manual intervention required.",
        }

    # 1. Apply fix
    fix_meta = await reg.handler(db, tenant_id, incident)
    incident.fix_state = "fix_applied"
    await db.flush()

    # 2. Verify fix (mandatory — AI can never self-declare verified_fixed without passing verifier)
    incident.fix_state = "verifying"
    await db.flush()
    verified_ok, verify_detail = await reg.verifier(db, tenant_id, incident, fix_meta)

    now = datetime.now(UTC)
    rolled_back = False
    if verified_ok:
        incident.fix_state = "verified_fixed"
        incident.status = "resolved"
        incident.verified_at = now
        incident.resolved_at = now
        incident.fixed_by = fixed_by
    else:
        if reg.rollback is not None:
            await reg.rollback(db, tenant_id, fix_meta)
            rolled_back = True
        incident.fix_state = "escalated"
        incident.status = "open"
        incident.diagnosis_json = {
            **(incident.diagnosis_json or {}),
            "verification_failed": verify_detail,
            "rolled_back": rolled_back,
        }

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="autopilot.incident_fix_verified" if verified_ok else "autopilot.incident_fix_failed",
            target_type="platform_incident",
            target_id=str(incident.id),
            details_json={
                "error_code": code,
                "fixed_by": fixed_by,
                "verified": verified_ok,
                "verify_detail": verify_detail,
                "rolled_back": rolled_back,
            },
        )
    )
    await db.commit()
    await db.refresh(incident)
    return {
        "incident_id": str(incident.id),
        "error_code": code,
        "fix_state": incident.fix_state,
        "status": incident.status,
        "verified": verified_ok,
        "detail": verify_detail,
        "rolled_back": rolled_back,
    }
