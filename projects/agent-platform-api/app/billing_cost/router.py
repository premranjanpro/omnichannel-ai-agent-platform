from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_tenant
from app.billing_cost.ledger import (
    create_usage_invoice_preview,
    enforce_tenant_budget_quota,
    evaluate_subscription_state,
    get_cost_summary,
    issue_metered_invoice,
    list_metered_invoices,
    mark_metered_invoice_paid,
)
from app.core.rbac import require_action
from app.database.session import get_db
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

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


class IssueInvoiceRequest(BaseModel):
    days: int = Field(default=30, ge=1, le=90)
    tax_rate_pct: float = Field(default=18.0, ge=0.0, le=50.0)


class MarkInvoicePaidRequest(BaseModel):
    payment_ref: str = Field(default="", max_length=120)


@router.get("/invoices")
async def cost_ledger_list_invoices(
    limit: int = Query(default=25, ge=1, le=100),
    auth: AuthContext = Depends(require_action("billing", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List durable metered subscription invoices for the active tenant."""
    assert auth.tenant is not None
    return await list_metered_invoices(db, tenant_id=auth.tenant.id, limit=limit)


@router.post("/invoices", status_code=201)
async def cost_ledger_issue_invoice(
    body: IssueInvoiceRequest,
    auth: AuthContext = Depends(require_action("billing", "create")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Generate and persist a metered invoice from verified CostLedgerEntry usage."""
    assert auth.tenant is not None
    return await issue_metered_invoice(
        db,
        tenant_id=auth.tenant.id,
        plan_name=auth.tenant.plan,
        days=body.days,
        tax_rate_pct=body.tax_rate_pct,
        actor_user_id=auth.user.id,
    )


@router.post("/invoices/{invoice_id}/mark-paid")
async def cost_ledger_mark_invoice_paid(
    invoice_id: UUID,
    body: MarkInvoicePaidRequest,
    auth: AuthContext = Depends(require_action("billing", "update")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Mark an issued metered invoice as paid with reconciliation reference."""
    assert auth.tenant is not None
    return await mark_metered_invoice_paid(
        db,
        tenant_id=auth.tenant.id,
        invoice_id=invoice_id,
        payment_ref=body.payment_ref,
        actor_user_id=auth.user.id,
    )
