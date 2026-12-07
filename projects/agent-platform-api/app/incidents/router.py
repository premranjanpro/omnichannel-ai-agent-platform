from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, get_current_auth
from app.database.models import PlatformIncident
from app.database.session import get_db
from app.incidents.service import list_open_incidents, report_incident

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])


class ReportIncidentRequest(BaseModel):
    source: str = Field(min_length=2, max_length=32)
    title: str = Field(min_length=3, max_length=255)
    detail: str = Field(default="", max_length=2000)
    target_page: str = Field(default="dashboard", max_length=64)
    severity: str = Field(default="critical", pattern=r"^(critical|warning)$")
    fingerprint_key: str = Field(default="", max_length=120)


@router.get("")
async def get_incidents(
    include_resolved: bool = Query(default=False),
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    tid = auth.tenant.id if auth.tenant else None
    if tid is None and not auth.user.is_superadmin:
        raise HTTPException(status_code=403, detail="Tenant context required")
    rows = await list_open_incidents(db, tenant_id=tid, include_resolved=include_resolved)
    return [
        {
            "id": str(r.id),
            "tenant_id": str(r.tenant_id) if r.tenant_id else None,
            "source": r.source,
            "severity": r.severity,
            "title": r.title,
            "detail": r.detail,
            "target_page": r.target_page,
            "occurrence_count": r.occurrence_count,
            "status": r.status,
            "error_code": r.error_code,
            "fix_state": r.fix_state,
            "diagnosis": r.diagnosis_json,
            "fix_options": r.fix_options_json,
            "fixed_by": r.fixed_by,
            "verified_at": r.verified_at.isoformat() if r.verified_at else None,
            "first_seen_at": r.first_seen_at.isoformat(),
            "last_seen_at": r.last_seen_at.isoformat(),
            "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
        }
        for r in rows
    ]


@router.post("/report")
async def report_incident_endpoint(
    body: ReportIncidentRequest,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tid = auth.tenant.id if auth.tenant else None
    inc = await report_incident(
        db,
        tenant_id=tid,
        source=body.source,
        title=body.title,
        detail=body.detail,
        target_page=body.target_page,
        severity=body.severity,
        fingerprint_key=body.fingerprint_key,
    )
    await db.commit()
    return {"id": str(inc.id), "occurrence_count": inc.occurrence_count, "status": inc.status}


@router.post("/{incident_id}/resolve")
async def resolve_incident_endpoint(
    incident_id: UUID,
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(PlatformIncident).where(PlatformIncident.id == incident_id)
    if auth.tenant is not None:
        stmt = stmt.where(PlatformIncident.tenant_id == auth.tenant.id)
    elif not auth.user.is_superadmin:
        raise HTTPException(status_code=403, detail="Not authorized")

    inc = (await db.execute(stmt)).scalar_one_or_none()
    if inc is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    inc.status = "resolved"
    inc.resolved_at = datetime.now(UTC)
    await db.commit()
    return {"id": str(inc.id), "status": "resolved"}
