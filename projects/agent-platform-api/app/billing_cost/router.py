from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.core.rbac import require_action
from app.billing_cost.ledger import (
    create_usage_invoice_preview,
    enforce_tenant_budget_quota,
    evaluate_subscription_state,
    get_cost_summary,
)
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


@router.get("/budget-check")
async def cost_ledger_budget_check(
    budget_limit_inr: float = Query(default=10000.0, gt=0),
    hard_stop: bool = Query(default=True),
    auth: AuthContext = Depends(require_action("billing", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Evaluate tenant budget quota and subscription lifecycle state."""
    assert auth.tenant is not None
    quota = await enforce_tenant_budget_quota(
        db,
        tenant_id=auth.tenant.id,
        budget_limit_inr=budget_limit_inr,
        hard_stop=hard_stop,
    )
    sub_state = evaluate_subscription_state(status=auth.tenant.status)
    return {**quota, "subscription": sub_state}


@router.get("/invoice-preview")
async def cost_ledger_invoice_preview(
    days: int = Query(default=30, ge=1, le=90),
    auth: AuthContext = Depends(require_action("billing", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Compute monthly usage-based invoice preview from CostLedgerEntry records."""
    assert auth.tenant is not None
    return await create_usage_invoice_preview(
        db,
        tenant_id=auth.tenant.id,
        plan_name=auth.tenant.plan,
        days=days,
    )
