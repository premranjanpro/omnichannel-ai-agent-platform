"""Deterministic Business Rules Evaluator and Exact Financial Math Engine (Zero LLM Guessing)."""

from __future__ import annotations

import math
from typing import Any


def evaluate_business_rules(
    rules: list[dict[str, Any]],
    *,
    item_type: str = "all",
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate active tenant BusinessRule rows deterministically in priority order."""
    ctx = dict(context or {})
    city = str(ctx.get("city") or ctx.get("pickup") or "").strip().lower()
    qty = float(ctx.get("qty") or 1)
    total_minor = int(ctx.get("total_minor") or 0)
    requested_discount_pct = float(ctx.get("requested_discount_pct") or 0.0)

    ordered = sorted(
        [r for r in rules if r.get("is_active", True)],
        key=lambda r: int(r.get("priority", 100)),
    )

    allowed = True
    block_reasons: list[str] = []
    applied_rules: list[dict[str, Any]] = []
    bulk_discount_pct = 0.0
    bulk_discount_minor = 0
    max_negotiable_discount_pct: float | None = None
    advance_minor: int | None = None
    advance_pct: float | None = None
    requires_human_approval = False
    approval_reasons: list[str] = []

    for rule in ordered:
        applies = str(rule.get("applies_to_item_type") or "all").strip().lower()
        if applies != "all" and item_type != "all" and applies != item_type.lower():
            continue

        rtype = str(rule.get("rule_type") or "").strip().lower()
        cond = dict(rule.get("condition_json") or {})
        act = dict(rule.get("action_json") or {})

        if rtype == "service_zone":
            allowed_cities = [str(c).strip().lower() for c in (cond.get("allowed_cities") or []) if str(c).strip()]
            blocked_cities = [str(c).strip().lower() for c in (cond.get("blocked_cities") or []) if str(c).strip()]
            if city:
                if blocked_cities and any(bc in city or city in bc for bc in blocked_cities):
                    allowed = False
                    block_reasons.append(
                        str(act.get("message") or f"Service is not available in '{city.title()}'.")
                    )
                    applied_rules.append({"rule": rule.get("name"), "type": rtype, "effect": "blocked"})
                elif allowed_cities and not any(ac in city or city in ac for ac in allowed_cities):
                    allowed = False
                    allowed_label = ", ".join(c.title() for c in allowed_cities)
                    block_reasons.append(
                        str(act.get("message") or f"We currently serve only: {allowed_label}.")
                    )
                    applied_rules.append({"rule": rule.get("name"), "type": rtype, "effect": "blocked"})

        elif rtype == "bulk_discount":
            min_qty = float(cond.get("min_qty") or 0)
            if qty >= min_qty > 0:
                pct = float(act.get("discount_pct") or 0.0)
                flat_minor = int(act.get("discount_minor") or 0)
                if pct > bulk_discount_pct:
                    bulk_discount_pct = pct
                if flat_minor > bulk_discount_minor:
                    bulk_discount_minor = flat_minor
                applied_rules.append(
                    {
                        "rule": rule.get("name"),
                        "type": rtype,
                        "discount_pct": pct,
                        "discount_minor": flat_minor,
                    }
                )

        elif rtype == "max_negotiable_discount":
            cap = float(act.get("max_discount_pct") if "max_discount_pct" in act else cond.get("max_discount_pct", 0.0))
            if max_negotiable_discount_pct is None or cap < max_negotiable_discount_pct:
                max_negotiable_discount_pct = cap
            if requested_discount_pct > cap:
                requires_human_approval = True
                approval_reasons.append(
                    f"Requested discount {requested_discount_pct:.1f}% exceeds AI auto-approval cap of {cap:.1f}%."
                )
                applied_rules.append({"rule": rule.get("name"), "type": rtype, "effect": "approval_required"})

        elif rtype == "advance_policy":
            min_order_minor = int(cond.get("min_total_minor") or 0)
            if total_minor >= min_order_minor:
                if act.get("advance_minor") is not None:
                    advance_minor = int(act["advance_minor"])
                if act.get("advance_pct") is not None:
                    advance_pct = float(act["advance_pct"])
                applied_rules.append(
                    {
                        "rule": rule.get("name"),
                        "type": rtype,
                        "advance_minor": advance_minor,
                        "advance_pct": advance_pct,
                    }
                )

        elif rtype == "approval_threshold":
            threshold = int(cond.get("min_total_minor") or act.get("min_total_minor") or 0)
            if threshold > 0 and total_minor >= threshold:
                requires_human_approval = True
                approval_reasons.append(
                    f"Order total exceeds automatic threshold ({threshold / 100:.2f}); owner approval required."
                )
                applied_rules.append({"rule": rule.get("name"), "type": rtype, "effect": "approval_required"})

    return {
        "allowed": allowed,
        "block_reasons": block_reasons,
        "requires_human_approval": requires_human_approval,
        "approval_reasons": approval_reasons,
        "bulk_discount_pct": bulk_discount_pct,
        "bulk_discount_minor": bulk_discount_minor,
        "max_negotiable_discount_pct": max_negotiable_discount_pct,
        "advance_policy": {
            "advance_minor": advance_minor,
            "advance_pct": advance_pct,
        },
        "applied_rules": applied_rules,
    }


def calculate_line_totals(
    line_items: list[dict[str, Any]],
    *,
    buyer_state: str = "",
    seller_state: str = "",
    extra_discount_pct: float = 0.0,
    extra_discount_minor: int = 0,
    advance_minor: int | None = None,
    advance_pct: float | None = None,
) -> dict[str, Any]:
    """Deterministic integer-minor-unit pricing, discount, GST (CGST/SGST vs IGST), and advance calculator."""
    computed_lines: list[dict[str, Any]] = []
    subtotal_minor = 0
    total_line_discount_minor = 0
    total_tax_minor = 0

    for item in line_items:
        qty = max(0.0, float(item.get("qty", 1)))
        unit_price_minor = max(0, int(item.get("unit_price_minor", 0)))
        tax_rate_bps = max(0, int(item.get("tax_rate_bps", 0)))  # 1800 = 18%
        line_gross = int(round(qty * unit_price_minor))
        line_disc = max(0, int(item.get("discount_minor", 0)))
        if extra_discount_pct > 0:
            line_disc += int(round((line_gross - line_disc) * (extra_discount_pct / 100.0)))
        line_disc = min(line_gross, line_disc)
        taxable = max(0, line_gross - line_disc)
        line_tax = int(round(taxable * (tax_rate_bps / 10000.0)))
        line_total = taxable + line_tax

        subtotal_minor += line_gross
        total_line_discount_minor += line_disc
        total_tax_minor += line_tax

        computed_lines.append(
            {
                "title": str(item.get("title") or "Item"),
                "sku_code": str(item.get("sku_code") or ""),
                "qty": qty,
                "unit": str(item.get("unit") or "unit"),
                "unit_price_minor": unit_price_minor,
                "discount_minor": line_disc,
                "tax_rate_bps": tax_rate_bps,
                "tax_minor": line_tax,
                "line_total_minor": line_total,
                "attributes": dict(item.get("attributes") or {}),
            }
        )

    flat_disc = min(max(0, subtotal_minor - total_line_discount_minor), max(0, int(extra_discount_minor)))
    total_discount_minor = total_line_discount_minor + flat_disc
    taxable_total_minor = max(0, subtotal_minor - total_discount_minor)
    grand_total_minor = taxable_total_minor + total_tax_minor

    # GST split: same state -> CGST + SGST (50/50); different state -> IGST (100%)
    inter_state = bool(
        buyer_state.strip()
        and seller_state.strip()
        and buyer_state.strip().lower() != seller_state.strip().lower()
    )
    if inter_state:
        tax_breakup = {"cgst_minor": 0, "sgst_minor": 0, "igst_minor": total_tax_minor}
    else:
        cgst = total_tax_minor // 2
        sgst = total_tax_minor - cgst
        tax_breakup = {"cgst_minor": cgst, "sgst_minor": sgst, "igst_minor": 0}

    advance_due_minor = grand_total_minor
    if advance_minor is not None and advance_minor > 0:
        advance_due_minor = min(grand_total_minor, int(advance_minor))
    elif advance_pct is not None and 0 < advance_pct <= 100:
        advance_due_minor = min(grand_total_minor, int(round(grand_total_minor * (advance_pct / 100.0))))

    return {
        "line_items": computed_lines,
        "subtotal_minor": subtotal_minor,
        "discount_minor": total_discount_minor,
        "taxable_minor": taxable_total_minor,
        "tax_minor": total_tax_minor,
        "tax_breakup": tax_breakup,
        "total_minor": grand_total_minor,
        "advance_due_minor": advance_due_minor,
        "balance_due_minor": max(0, grand_total_minor - advance_due_minor),
    }


def calculate_emi(*, principal_inr: float, annual_rate_pct: float, tenure_months: int) -> dict[str, Any]:
    """Deterministic standard reducing-balance EMI calculator."""
    p = max(0.0, float(principal_inr))
    n = max(1, int(tenure_months))
    r = max(0.0, float(annual_rate_pct)) / 12.0 / 100.0
    if r == 0:
        emi = p / n
    else:
        factor = math.pow(1.0 + r, n)
        emi = (p * r * factor) / (factor - 1.0)
    total_payable = emi * n
    total_interest = max(0.0, total_payable - p)
    return {
        "principal_inr": round(p, 2),
        "annual_rate_pct": round(annual_rate_pct, 2),
        "tenure_months": n,
        "monthly_emi_inr": round(emi, 2),
        "total_interest_inr": round(total_interest, 2),
        "total_payable_inr": round(total_payable, 2),
    }


def calculate_commission_split(
    *, gross_minor: int, commission_pct: float = 0.0, fixed_fee_minor: int = 0
) -> dict[str, Any]:
    """Deterministic platform/partner payout split (e.g. driver pays ₹100 claim fee, keeps ₹900)."""
    gross = max(0, int(gross_minor))
    fee = int(round(gross * (max(0.0, float(commission_pct)) / 100.0))) + max(0, int(fixed_fee_minor))
    fee = min(gross, fee)
    net = gross - fee
    return {
        "gross_minor": gross,
        "platform_fee_minor": fee,
        "partner_net_minor": net,
    }
