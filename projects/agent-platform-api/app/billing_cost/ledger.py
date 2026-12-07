from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis_client import get_sync_redis
from app.database.models import AIModelConfig, CostLedgerEntry, TenantUsageQuota

USD_TO_INR = 84.0
DEFAULT_FAST_IN_USD = 0.00015
DEFAULT_FAST_OUT_USD = 0.00060
DEFAULT_DEEP_IN_USD = 0.00250
DEFAULT_DEEP_OUT_USD = 0.01000


def compute_cost_inr(
    *,
    input_tokens: int,
    output_tokens: int,
    in_per_1k_usd: float,
    out_per_1k_usd: float,
) -> float:
    usd = (input_tokens / 1000.0) * in_per_1k_usd + (output_tokens / 1000.0) * out_per_1k_usd
    return round(usd * USD_TO_INR, 6)


async def record_cost_entry(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID | None,
    model_tier: str,
    model_id: str,
    input_tokens: int,
    output_tokens: int,
    used_cfg: AIModelConfig | None = None,
    deep_cfg: AIModelConfig | None = None,
    idempotency_key: str | None = None,
    provider: str = "",
    channel: str = "",
    category: str = "llm",
    plan_id: UUID | None = None,
    tool_name: str = "",
    correlation_id: str = "",
) -> CostLedgerEntry | None:
    """Persist a CostLedgerEntry comparing actual tier cost against Deep tier baseline."""
    if idempotency_key:
        r = get_sync_redis()
        if r is not None:
            dedup_key = f"agentos:cost_idem:{tenant_id}:{idempotency_key}"
            try:
                if not r.set(dedup_key, "1", ex=86400, nx=True):
                    return None
            except Exception:
                pass
        existing = (
            await db.execute(
                select(CostLedgerEntry).where(
                    CostLedgerEntry.tenant_id == tenant_id,
                    CostLedgerEntry.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return None
    if model_tier == "fast":
        in_usd = used_cfg.input_cost_per_1k_usd if used_cfg else DEFAULT_FAST_IN_USD
        out_usd = used_cfg.output_cost_per_1k_usd if used_cfg else DEFAULT_FAST_OUT_USD
    else:
        in_usd = used_cfg.input_cost_per_1k_usd if used_cfg else DEFAULT_DEEP_IN_USD
        out_usd = used_cfg.output_cost_per_1k_usd if used_cfg else DEFAULT_DEEP_OUT_USD

    deep_in_usd = deep_cfg.input_cost_per_1k_usd if deep_cfg else DEFAULT_DEEP_IN_USD
    deep_out_usd = deep_cfg.output_cost_per_1k_usd if deep_cfg else DEFAULT_DEEP_OUT_USD

    actual_inr = compute_cost_inr(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        in_per_1k_usd=in_usd,
        out_per_1k_usd=out_usd,
    )
    baseline_inr = compute_cost_inr(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        in_per_1k_usd=deep_in_usd,
        out_per_1k_usd=deep_out_usd,
    )
    saved_inr = round(max(0.0, baseline_inr - actual_inr), 6) if model_tier == "fast" else 0.0

    entry = CostLedgerEntry(
        tenant_id=tenant_id,
        agent_id=agent_id,
        model_tier=model_tier,
        model_id=model_id,
        provider=provider,
        channel=channel,
        category=category,
        plan_id=plan_id,
        tool_name=tool_name,
        correlation_id=correlation_id,
        idempotency_key=idempotency_key,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        actual_cost_inr=actual_inr,
        baseline_deep_cost_inr=baseline_inr,
        saved_inr=saved_inr,
    )
    db.add(entry)
    await db.flush()
    return entry


async def get_today_cost_inr(db: AsyncSession, *, tenant_id: UUID, agent_id: UUID | None = None) -> float:
    today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    stmt = select(func.coalesce(func.sum(CostLedgerEntry.actual_cost_inr), 0.0)).where(
        CostLedgerEntry.tenant_id == tenant_id,
        CostLedgerEntry.created_at >= today_start,
    )
    if agent_id is not None:
        stmt = stmt.where(CostLedgerEntry.agent_id == agent_id)
    return float((await db.execute(stmt)).scalar() or 0.0)


async def get_cost_summary(db: AsyncSession, *, tenant_id: UUID, days: int = 7) -> dict:
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (
        await db.execute(
            select(CostLedgerEntry).where(
                CostLedgerEntry.tenant_id == tenant_id,
                CostLedgerEntry.created_at >= since,
            )
        )
    ).scalars().all()

    total_actual = round(sum(r.actual_cost_inr for r in rows), 4)
    total_saved = round(sum(r.saved_inr for r in rows), 4)
    fast_cnt = sum(1 for r in rows if r.model_tier == "fast")
    deep_cnt = sum(1 for r in rows if r.model_tier != "fast")
    total_cnt = fast_cnt + deep_cnt
    fast_pct = round((fast_cnt / total_cnt) * 100) if total_cnt > 0 else 0

    return {
        "days": days,
        "total_actual_inr": total_actual,
        "total_saved_inr": total_saved,
        "total_actual_usd": round(total_actual / USD_TO_INR, 4),
        "total_saved_usd": round(total_saved / USD_TO_INR, 4),
        "fast_queries": fast_cnt,
        "deep_queries": deep_cnt,
        "fast_pct": fast_pct,
        "headline": f"Saved ₹{total_saved:.2f} in the last {days} days by routing {fast_pct}% queries to Fast Tier",
    }


async def enforce_tenant_budget_quota(db: AsyncSession, *, tenant_id: UUID) -> None:
    """Hard-stop expensive execution when a tenant exceeds its monthly token quota."""
    quota = (
        await db.execute(select(TenantUsageQuota).where(TenantUsageQuota.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if quota is None or not quota.monthly_token_limit or quota.monthly_token_limit <= 0:
        return
    month_start = datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used_tokens = int(
        (
            await db.execute(
                select(
                    func.coalesce(
                        func.sum(CostLedgerEntry.input_tokens + CostLedgerEntry.output_tokens), 0
                    )
                ).where(
                    CostLedgerEntry.tenant_id == tenant_id,
                    CostLedgerEntry.created_at >= month_start,
                )
            )
        ).scalar()
        or 0
    )
    if used_tokens >= int(quota.monthly_token_limit):
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Tenant monthly token quota exceeded ({used_tokens}/{quota.monthly_token_limit})",
        )


def evaluate_subscription_state(
    *,
    status: str,
    trial_ends_at: datetime | None = None,
    grace_ends_at: datetime | None = None,
    now: datetime | None = None,
) -> str:
    """Evaluate deterministic SaaS subscription lifecycle state: trial, active, grace, suspended, or cancelled."""
    cur = now or datetime.now(UTC)
    st = (status or "trial").strip().lower()
    if st in {"cancelled", "suspended", "active"}:
        return st
    if st == "trial":
        if trial_ends_at is not None:
            t_end = trial_ends_at if trial_ends_at.tzinfo is not None else trial_ends_at.replace(tzinfo=UTC)
            if cur > t_end:
                return "grace"
        return "trial"
    if st == "grace":
        if grace_ends_at is not None:
            g_end = grace_ends_at if grace_ends_at.tzinfo is not None else grace_ends_at.replace(tzinfo=UTC)
            if cur > g_end:
                return "suspended"
        return "grace"
    return st


async def reconcile_provider_usage(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    provider_reported_tokens: int,
    days: int = 30,
) -> dict:
    """Reconcile internal CostLedgerEntry token usage against external provider billing totals."""
    since = datetime.now(UTC) - timedelta(days=days)
    internal_tokens = int(
        (
            await db.execute(
                select(
                    func.coalesce(
                        func.sum(CostLedgerEntry.input_tokens + CostLedgerEntry.output_tokens), 0
                    )
                ).where(
                    CostLedgerEntry.tenant_id == tenant_id,
                    CostLedgerEntry.created_at >= since,
                )
            )
        ).scalar()
        or 0
    )
    drift = provider_reported_tokens - internal_tokens
    return {
        "tenant_id": str(tenant_id),
        "days": days,
        "internal_tokens": internal_tokens,
        "provider_reported_tokens": provider_reported_tokens,
        "drift_tokens": drift,
        "reconciled": abs(drift) == 0,
    }


PLAN_DEFINITIONS: dict[str, dict[str, float | int]] = {
    "starter": {"included_tokens": 250_000, "overage_per_1k_inr": 0.25, "monthly_base_inr": 999.0},
    "growth": {"included_tokens": 2_000_000, "overage_per_1k_inr": 0.18, "monthly_base_inr": 4999.0},
    "enterprise": {"included_tokens": 20_000_000, "overage_per_1k_inr": 0.10, "monthly_base_inr": 19999.0},
}


def calculate_plan_overage_inr(plan_name: str, total_tokens: int) -> dict[str, float | int | str]:
    """Compute included tokens, overage tokens, and overage billing amount in INR."""
    plan_key = (plan_name or "starter").strip().lower()
    cfg = PLAN_DEFINITIONS.get(plan_key, PLAN_DEFINITIONS["starter"])
    included = int(cfg["included_tokens"])
    overage_tokens = max(0, int(total_tokens) - included)
    overage_inr = round((overage_tokens / 1000.0) * float(cfg["overage_per_1k_inr"]), 4)
    return {
        "plan": plan_key,
        "included_tokens": included,
        "total_tokens": int(total_tokens),
        "overage_tokens": overage_tokens,
        "overage_inr": overage_inr,
    }


async def create_usage_invoice_preview(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    plan_name: str,
    days: int = 30,
) -> dict[str, float | int | str]:
    """Compute a deterministic monthly invoice preview from verified CostLedgerEntry records."""
    since = datetime.now(UTC) - timedelta(days=days)
    total_tokens = int(
        (
            await db.execute(
                select(
                    func.coalesce(
                        func.sum(CostLedgerEntry.input_tokens + CostLedgerEntry.output_tokens), 0
                    )
                ).where(
                    CostLedgerEntry.tenant_id == tenant_id,
                    CostLedgerEntry.created_at >= since,
                )
            )
        ).scalar()
        or 0
    )
    overage = calculate_plan_overage_inr(plan_name, total_tokens)
    cfg = PLAN_DEFINITIONS.get(str(overage["plan"]), PLAN_DEFINITIONS["starter"])
    base_inr = float(cfg["monthly_base_inr"])
    total_inr = round(base_inr + float(overage["overage_inr"]), 2)
    return {
        **overage,
        "base_inr": base_inr,
        "total_invoice_inr": total_inr,
    }
