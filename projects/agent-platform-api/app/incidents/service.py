from datetime import UTC, datetime
import hashlib
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import PlatformIncident


def make_fingerprint(tenant_id: UUID | None, source: str, key: str) -> str:
    raw = f"{tenant_id or 'platform'}:{source}:{key.strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:64]


async def report_incident(
    db: AsyncSession,
    *,
    tenant_id: UUID | None,
    source: str,
    title: str,
    detail: str = "",
    target_page: str = "dashboard",
    severity: str = "critical",
    fingerprint_key: str = "",
    error_code: str = "",
    repro_json: dict | None = None,
) -> PlatformIncident:
    """Create or deduplicate an open PlatformIncident by fingerprint."""
    fp = make_fingerprint(tenant_id, source, fingerprint_key or title)
    now = datetime.now(UTC)
    existing = (
        await db.execute(
            select(PlatformIncident).where(
                PlatformIncident.fingerprint == fp,
                PlatformIncident.status == "open",
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        existing.occurrence_count = (existing.occurrence_count or 1) + 1
        existing.last_seen_at = now
        if detail:
            existing.detail = detail[:2000]
        await db.flush()
        return existing

    inc = PlatformIncident(
        tenant_id=tenant_id,
        source=source,
        severity=severity,
        fingerprint=fp,
        title=title[:255],
        detail=detail[:2000],
        target_page=target_page,
        occurrence_count=1,
        status="open",
        error_code=error_code[:64],
        repro_json=repro_json,
        fix_state="detected",
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(inc)
    await db.flush()
    return inc


async def resolve_incident_by_key(
    db: AsyncSession,
    *,
    tenant_id: UUID | None,
    source: str,
    fingerprint_key: str,
) -> int:
    """Auto-resolve matching open incidents once the underlying check/call succeeds."""
    fp = make_fingerprint(tenant_id, source, fingerprint_key)
    rows = (
        await db.execute(
            select(PlatformIncident).where(
                PlatformIncident.fingerprint == fp,
                PlatformIncident.status == "open",
            )
        )
    ).scalars().all()
    now = datetime.now(UTC)
    for r in rows:
        r.status = "resolved"
        r.resolved_at = now
    if rows:
        await db.flush()
    return len(rows)


async def list_open_incidents(
    db: AsyncSession,
    *,
    tenant_id: UUID | None,
    include_resolved: bool = False,
) -> list[PlatformIncident]:
    stmt = select(PlatformIncident).order_by(desc(PlatformIncident.last_seen_at))
    if not include_resolved:
        stmt = stmt.where(PlatformIncident.status == "open")
    if tenant_id is not None:
        stmt = stmt.where(PlatformIncident.tenant_id == tenant_id)
    return list((await db.execute(stmt.limit(50))).scalars().all())
