"""Tenant-scoped Admin APIs for Post-Chat Feedback Analytics and Returning Customer Session Journeys."""

from typing import Any

from app.auth.deps import AuthContext, require_tenant
from app.database.session import get_db
from app.feedback.service import get_customer_session_journey, get_feedback_analytics
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/feedback", tags=["feedback"])


@router.get("/analytics")
async def feedback_analytics(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return tenant-wide CSAT score, rating distribution, contextual tags, and low-rating alerts."""
    assert auth.tenant is not None
    return await get_feedback_analytics(db, tenant_id=auth.tenant.id)


@router.get("/customers/{external_user_id}/sessions")
async def customer_session_journey(
    external_user_id: str,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return all chronological chat sessions, summaries, and feedback for a returning customer."""
    assert auth.tenant is not None
    return await get_customer_session_journey(
        db, tenant_id=auth.tenant.id, external_user_id=external_user_id
    )
