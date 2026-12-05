from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.billing_cost.ledger import get_cost_summary
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/cost-ledger", tags=["cost-ledger"])


@router.get("/summary")
async def cost_ledger_summary(
    days: int = Query(default=7, ge=1, le=90),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    return await get_cost_summary(db, tenant_id=auth.tenant.id, days=days)
