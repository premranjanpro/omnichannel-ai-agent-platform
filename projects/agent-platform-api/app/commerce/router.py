"""Phase 1 Universal Commerce, Catalog, Business Rules, AgentVersion, and Scoped TenantApiKey APIs."""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_permission, require_tenant
from app.commerce.rules_engine import (
    calculate_commission_split,
    calculate_emi,
    calculate_line_totals,
    evaluate_business_rules,
)
from app.database.models import (
    Agent,
    AgentScheduleConfig,
    AgentVersion,
    AuditLog,
    BusinessRule,
    CatalogItem,
    TenantApiKey,
)
from app.database.session import get_db
from app.domains.registry import DOMAIN_ADAPTERS, validate_domain_payload
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/commerce", tags=["commerce-catalog-rules"])


# --- Schemas ---


class CatalogItemCreateRequest(BaseModel):
    item_type: str = Field(default="product", pattern=r"^(product|service|app|subscription|rate_card|package)$")
    sku_code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    name: str = Field(min_length=2, max_length=200)
    category: str = Field(default="general", max_length=80)
    description: str = Field(default="", max_length=4000)
    unit: str = Field(default="unit", max_length=32)
    base_price_minor: int = Field(ge=0)
    currency: str = Field(default="INR", max_length=8)
    tax_rate_bps: int = Field(default=0, ge=0, le=5000)
    hsn_sac_code: str = Field(default="", max_length=32)
    stock_qty: int | None = Field(default=None, ge=0)
    checkout_mode: str = Field(default="quote_first", pattern=r"^(instant_pay|quote_first|booking_advance|app_install)$")
    install_url_android: str = Field(default="", max_length=500)
    install_url_ios: str = Field(default="", max_length=500)
    attributes_json: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class CatalogItemUpdateRequest(BaseModel):
    item_type: str | None = Field(default=None, pattern=r"^(product|service|app|subscription|rate_card|package)$")
    name: str | None = Field(default=None, min_length=2, max_length=200)
    category: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=4000)
    unit: str | None = Field(default=None, max_length=32)
    base_price_minor: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=8)
    tax_rate_bps: int | None = Field(default=None, ge=0, le=5000)
    hsn_sac_code: str | None = Field(default=None, max_length=32)
    stock_qty: int | None = Field(default=None, ge=0)
    checkout_mode: str | None = Field(default=None, pattern=r"^(instant_pay|quote_first|booking_advance|app_install)$")
    install_url_android: str | None = Field(default=None, max_length=500)
    install_url_ios: str | None = Field(default=None, max_length=500)
    attributes_json: dict[str, Any] | None = None
    is_active: bool | None = None


class BulkCatalogRequest(BaseModel):
    items: list[CatalogItemCreateRequest] = Field(min_length=1, max_length=200)


class BusinessRuleCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    rule_type: str = Field(
        pattern=r"^(service_zone|advance_policy|bulk_discount|max_negotiable_discount|working_hours|tax_policy|approval_threshold)$"
    )
    applies_to_item_type: str = Field(default="all", max_length=32)
    description: str = Field(default="", max_length=500)
    condition_json: dict[str, Any] = Field(default_factory=dict)
    action_json: dict[str, Any] = Field(default_factory=dict)
    priority: int = Field(default=100, ge=1, le=1000)
    is_active: bool = True


class BusinessRuleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    applies_to_item_type: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=500)
    condition_json: dict[str, Any] | None = None
    action_json: dict[str, Any] | None = None
    priority: int | None = Field(default=None, ge=1, le=1000)
    is_active: bool | None = None


class SeedStarterRequest(BaseModel):
    domain: str = Field(pattern=r"^(commerce|app_sell|cab|clinic|b2b_service|finance|real_estate)$")


class EvaluateRequest(BaseModel):
    domain_adapter: str = Field(default="general", max_length=32)
    item_type: str = Field(default="all", max_length=32)
    context: dict[str, Any] = Field(default_factory=dict)
    line_items: list[dict[str, Any]] = Field(default_factory=list)
    buyer_state: str = ""
    seller_state: str = ""


class CalculateRequest(BaseModel):
    mode: str = Field(pattern=r"^(quote_totals|emi|commission_split)$")
    params: dict[str, Any] = Field(default_factory=dict)


class CreateApiKeyRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    role_scope: str = Field(default="operator", pattern=r"^(read|operator|admin)$")
    scopes: list[str] = Field(default_factory=lambda: ["mcp:read", "commerce:read"])


class CreateAgentVersionRequest(BaseModel):
    domain_adapter: str = Field(default="general", max_length=32)
    notes: str = Field(default="", max_length=500)
    activate_immediately: bool = False


# --- Helpers ---


def _serialize_item(it: CatalogItem) -> dict[str, Any]:
    return {
        "id": str(it.id),
        "item_type": it.item_type,
        "sku_code": it.sku_code,
        "name": it.name,
        "category": it.category,
        "description": it.description,
        "unit": it.unit,
        "base_price_minor": it.base_price_minor,
        "price_major": round(it.base_price_minor / 100.0, 2),
        "currency": it.currency,
        "tax_rate_bps": it.tax_rate_bps,
        "tax_pct": round(it.tax_rate_bps / 100.0, 2),
        "hsn_sac_code": it.hsn_sac_code,
        "stock_qty": it.stock_qty,
        "checkout_mode": it.checkout_mode,
        "install_url_android": it.install_url_android,
        "install_url_ios": it.install_url_ios,
        "attributes_json": it.attributes_json or {},
        "is_active": it.is_active,
        "created_at": it.created_at.isoformat(),
    }


def _serialize_rule(r: BusinessRule) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "name": r.name,
        "rule_type": r.rule_type,
        "applies_to_item_type": r.applies_to_item_type,
        "description": r.description,
        "condition_json": r.condition_json or {},
        "action_json": r.action_json or {},
        "priority": r.priority,
        "is_active": r.is_active,
        "created_at": r.created_at.isoformat(),
    }


STARTER_PACKS: dict[str, dict[str, Any]] = {
    "commerce": {
        "items": [
            {
                "item_type": "product",
                "sku_code": "SHOE-AIR-PRO",
                "name": "AeroRun Pro Running Shoes",
                "category": "footwear",
                "description": "Breathable mesh running shoes with cushioned sole.",
                "unit": "pair",
                "base_price_minor": 249900,
                "tax_rate_bps": 1200,
                "hsn_sac_code": "6404",
                "stock_qty": 120,
                "checkout_mode": "instant_pay",
                "attributes_json": {"sizes": ["7", "8", "9", "10"], "colors": ["Black", "White", "Blue"]},
            },
            {
                "item_type": "product",
                "sku_code": "SHOE-URBAN-LITE",
                "name": "UrbanStride Casual Sneakers",
                "category": "footwear",
                "description": "Everyday lightweight sneakers for street wear.",
                "unit": "pair",
                "base_price_minor": 179900,
                "tax_rate_bps": 1200,
                "hsn_sac_code": "6404",
                "stock_qty": 80,
                "checkout_mode": "quote_first",
                "attributes_json": {"sizes": ["6", "7", "8", "9", "10"], "colors": ["Grey", "Navy"]},
            },
        ],
        "rules": [
            {
                "name": "Bulk Order 10+ Pairs Discount",
                "rule_type": "bulk_discount",
                "applies_to_item_type": "product",
                "description": "Automatic 12% discount when ordering 10 or more pairs.",
                "condition_json": {"min_qty": 10},
                "action_json": {"discount_pct": 12},
                "priority": 10,
            },
            {
                "name": "AI Max Negotiation Cap (5%)",
                "rule_type": "max_negotiable_discount",
                "applies_to_item_type": "all",
                "description": "AI may offer up to 5% extra discount; higher discounts require owner approval.",
                "condition_json": {},
                "action_json": {"max_discount_pct": 5},
                "priority": 20,
            },
        ],
    },
    "app_sell": {
        "items": [
            {
                "item_type": "app",
                "sku_code": "APP-PRO-ANNUAL",
                "name": "Mobile App Pro License (Annual)",
                "category": "mobile_app",
                "description": "Full mobile app access with priority cloud sync & analytics.",
                "unit": "license",
                "base_price_minor": 199900,
                "tax_rate_bps": 1800,
                "hsn_sac_code": "998314",
                "checkout_mode": "app_install",
                "install_url_android": "https://play.google.com/store/apps/details?id=com.example.app",
                "install_url_ios": "https://apps.apple.com/app/id000000000",
                "attributes_json": {"platforms": ["Android", "iOS", "Web"], "trial_days": 7},
            },
        ],
        "rules": [
            {
                "name": "Team License Bulk Discount (5+ Seats)",
                "rule_type": "bulk_discount",
                "applies_to_item_type": "app",
                "description": "15% off for 5+ team licenses.",
                "condition_json": {"min_qty": 5},
                "action_json": {"discount_pct": 15},
                "priority": 10,
            },
        ],
    },
    "cab": {
        "items": [
            {
                "item_type": "rate_card",
                "sku_code": "CAB-SEDAN-KM",
                "name": "Sedan Outstation (Dzire / Etios)",
                "category": "outstation",
                "description": "AC Sedan cab with experienced driver (min 250 km/day).",
                "unit": "km",
                "base_price_minor": 1400,
                "tax_rate_bps": 500,
                "hsn_sac_code": "996412",
                "checkout_mode": "booking_advance",
                "attributes_json": {"seats": 4, "driver_allowance_inr": 300, "min_km_per_day": 250},
            },
            {
                "item_type": "rate_card",
                "sku_code": "CAB-SUV-KM",
                "name": "SUV Outstation (Ertiga / Innova)",
                "category": "outstation",
                "description": "Spacious 6-7 seater AC SUV for family & corporate trips.",
                "unit": "km",
                "base_price_minor": 1900,
                "tax_rate_bps": 500,
                "hsn_sac_code": "996412",
                "checkout_mode": "booking_advance",
                "attributes_json": {"seats": 6, "driver_allowance_inr": 400, "min_km_per_day": 250},
            },
        ],
        "rules": [
            {
                "name": "Delhi NCR Pickup Zone Only",
                "rule_type": "service_zone",
                "applies_to_item_type": "rate_card",
                "description": "Accept bookings originating in Delhi, Noida, Gurgaon, Ghaziabad, Faridabad.",
                "condition_json": {"allowed_cities": ["Delhi", "New Delhi", "Noida", "Gurgaon", "Gurugram", "Ghaziabad", "Faridabad"]},
                "action_json": {"message": "We currently provide pickups only in Delhi NCR."},
                "priority": 10,
            },
            {
                "name": "Mandatory ₹500 Booking Advance",
                "rule_type": "advance_policy",
                "applies_to_item_type": "rate_card",
                "description": "Collect ₹500 booking advance before confirming the cab.",
                "condition_json": {"min_total_minor": 50000},
                "action_json": {"advance_minor": 50000},
                "priority": 20,
            },
        ],
    },
    "clinic": {
        "items": [
            {
                "item_type": "package",
                "sku_code": "CLINIC-OPD-CONS",
                "name": "Specialist OPD Consultation",
                "category": "consultation",
                "description": "In-person specialist doctor consultation with digital prescription.",
                "unit": "visit",
                "base_price_minor": 80000,
                "tax_rate_bps": 0,
                "hsn_sac_code": "9993",
                "checkout_mode": "booking_advance",
                "attributes_json": {"duration_mins": 20, "cashless_tpa": True},
            },
        ],
        "rules": [
            {
                "name": "OPD Deposit ₹200",
                "rule_type": "advance_policy",
                "applies_to_item_type": "package",
                "description": "Collect ₹200 booking token to lock slot.",
                "condition_json": {"min_total_minor": 50000},
                "action_json": {"advance_minor": 20000},
                "priority": 10,
            },
        ],
    },
    "b2b_service": {
        "items": [
            {
                "item_type": "service",
                "sku_code": "SVC-AMC-PRO",
                "name": "Annual Maintenance & Support Contract",
                "category": "amc",
                "description": "Quarterly preventive inspection + 24h SLA support.",
                "unit": "year",
                "base_price_minor": 1500000,
                "tax_rate_bps": 1800,
                "hsn_sac_code": "9987",
                "checkout_mode": "quote_first",
                "attributes_json": {"visits_per_year": 4},
            },
        ],
        "rules": [
            {
                "name": "40% Kickoff Milestone Advance",
                "rule_type": "advance_policy",
                "applies_to_item_type": "service",
                "description": "40% advance to start work; 60% on completion.",
                "condition_json": {"min_total_minor": 100000},
                "action_json": {"advance_pct": 40},
                "priority": 10,
            },
        ],
    },
    "finance": {
        "items": [
            {
                "item_type": "package",
                "sku_code": "FIN-HEALTH-10L",
                "name": "Family Floater Health Plan (₹10L Cover)",
                "category": "health_insurance",
                "description": "Cashless hospitalization, no room-rent cap, annual health checkup.",
                "unit": "year",
                "base_price_minor": 1450000,
                "tax_rate_bps": 1800,
                "hsn_sac_code": "997133",
                "checkout_mode": "quote_first",
                "attributes_json": {"sum_insured_inr": 1000000, "waiting_period_years": 2},
            },
        ],
        "rules": [],
    },
    "real_estate": {
        "items": [
            {
                "item_type": "package",
                "sku_code": "RE-3BHK-PRIME",
                "name": "3BHK Prime Metro Residence (1650 sq.ft)",
                "category": "residential",
                "description": "RERA registered 3BHK apartment near metro station.",
                "unit": "unit",
                "base_price_minor": 920000000,
                "tax_rate_bps": 500,
                "hsn_sac_code": "9954",
                "checkout_mode": "booking_advance",
                "attributes_json": {"bhk": 3, "area_sqft": 1650},
            },
        ],
        "rules": [
            {
                "name": "Site Visit & Token ₹25,000",
                "rule_type": "advance_policy",
                "applies_to_item_type": "package",
                "description": "Refundable ₹25,000 unit hold token.",
                "condition_json": {"min_total_minor": 1000000},
                "action_json": {"advance_minor": 2500000},
                "priority": 10,
            },
        ],
    },
}


# --- Catalog Endpoints ---


@router.get("/domains")
async def list_domain_adapters(_auth: AuthContext = Depends(require_tenant)) -> list[dict[str, Any]]:
    return [spec.to_dict() for spec in DOMAIN_ADAPTERS.values()]


@router.get("/catalog")
async def list_catalog_items(
    q: str = Query(default=""),
    item_type: str | None = Query(default=None),
    category: str | None = Query(default=None),
    active_only: bool = Query(default=False),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    stmt = select(CatalogItem).where(CatalogItem.tenant_id == auth.tenant.id)
    if item_type and item_type != "all":
        stmt = stmt.where(CatalogItem.item_type == item_type.strip().lower())
    if category and category != "all":
        stmt = stmt.where(CatalogItem.category == category.strip().lower())
    if active_only:
        stmt = stmt.where(CatalogItem.is_active.is_(True))
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                CatalogItem.name.ilike(pat),
                CatalogItem.sku_code.ilike(pat),
                CatalogItem.description.ilike(pat),
                CatalogItem.category.ilike(pat),
            )
        )
    rows = (await db.execute(stmt.order_by(desc(CatalogItem.created_at)))).scalars().all()
    return [_serialize_item(r) for r in rows]


@router.post("/catalog", status_code=status.HTTP_201_CREATED)
async def create_catalog_item(
    body: CatalogItemCreateRequest,
    auth: AuthContext = Depends(require_permission("catalog", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    sku = body.sku_code.strip().upper()
    dup = (
        await db.execute(
            select(CatalogItem).where(
                CatalogItem.tenant_id == auth.tenant.id,
                CatalogItem.sku_code == sku,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=409, detail=f"Catalog SKU '{sku}' already exists")

    item = CatalogItem(
        tenant_id=auth.tenant.id,
        item_type=body.item_type,
        sku_code=sku,
        name=body.name.strip(),
        category=body.category.strip().lower() or "general",
        description=body.description.strip(),
        unit=body.unit.strip() or "unit",
        base_price_minor=body.base_price_minor,
        currency=body.currency.strip().upper() or "INR",
        tax_rate_bps=body.tax_rate_bps,
        hsn_sac_code=body.hsn_sac_code.strip(),
        stock_qty=body.stock_qty,
        checkout_mode=body.checkout_mode,
        install_url_android=body.install_url_android.strip(),
        install_url_ios=body.install_url_ios.strip(),
        attributes_json=dict(body.attributes_json or {}),
        is_active=body.is_active,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return _serialize_item(item)


@router.post("/catalog/bulk", status_code=status.HTTP_201_CREATED)
async def bulk_upsert_catalog_items(
    body: BulkCatalogRequest,
    auth: AuthContext = Depends(require_permission("catalog", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    created = 0
    updated = 0
    for row in body.items:
        sku = row.sku_code.strip().upper()
        existing = (
            await db.execute(
                select(CatalogItem).where(
                    CatalogItem.tenant_id == auth.tenant.id,
                    CatalogItem.sku_code == sku,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            db.add(
                CatalogItem(
                    tenant_id=auth.tenant.id,
                    item_type=row.item_type,
                    sku_code=sku,
                    name=row.name.strip(),
                    category=row.category.strip().lower() or "general",
                    description=row.description.strip(),
                    unit=row.unit.strip() or "unit",
                    base_price_minor=row.base_price_minor,
                    currency=row.currency.strip().upper() or "INR",
                    tax_rate_bps=row.tax_rate_bps,
                    hsn_sac_code=row.hsn_sac_code.strip(),
                    stock_qty=row.stock_qty,
                    checkout_mode=row.checkout_mode,
                    install_url_android=row.install_url_android.strip(),
                    install_url_ios=row.install_url_ios.strip(),
                    attributes_json=dict(row.attributes_json or {}),
                    is_active=row.is_active,
                )
            )
            created += 1
        else:
            existing.name = row.name.strip()
            existing.base_price_minor = row.base_price_minor
            existing.tax_rate_bps = row.tax_rate_bps
            existing.stock_qty = row.stock_qty
            existing.attributes_json = dict(row.attributes_json or {})
            existing.is_active = row.is_active
            updated += 1
    await db.commit()
    return {"created": created, "updated": updated}


@router.patch("/catalog/{item_id}")
async def update_catalog_item(
    item_id: UUID,
    body: CatalogItemUpdateRequest,
    auth: AuthContext = Depends(require_permission("catalog", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    item = (
        await db.execute(
            select(CatalogItem).where(CatalogItem.id == item_id, CatalogItem.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Catalog item not found")
    for field, val in body.model_dump(exclude_unset=True).items():
        setattr(item, field, val)
    await db.commit()
    await db.refresh(item)
    return _serialize_item(item)


@router.delete("/catalog/{item_id}")
async def delete_catalog_item(
    item_id: UUID,
    auth: AuthContext = Depends(require_permission("catalog", "delete")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    item = (
        await db.execute(
            select(CatalogItem).where(CatalogItem.id == item_id, CatalogItem.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Catalog item not found")
    await db.delete(item)
    await db.commit()
    return {"deleted": True, "id": str(item_id)}


# --- Business Rules Endpoints ---


@router.get("/rules")
async def list_business_rules(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(BusinessRule)
            .where(BusinessRule.tenant_id == auth.tenant.id)
            .order_by(BusinessRule.priority, BusinessRule.created_at)
        )
    ).scalars().all()
    return [_serialize_rule(r) for r in rows]


@router.post("/rules", status_code=status.HTTP_201_CREATED)
async def create_business_rule(
    body: BusinessRuleCreateRequest,
    auth: AuthContext = Depends(require_permission("catalog", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    rule = BusinessRule(
        tenant_id=auth.tenant.id,
        name=body.name.strip(),
        rule_type=body.rule_type,
        applies_to_item_type=body.applies_to_item_type.strip().lower() or "all",
        description=body.description.strip(),
        condition_json=dict(body.condition_json or {}),
        action_json=dict(body.action_json or {}),
        priority=body.priority,
        is_active=body.is_active,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return _serialize_rule(rule)


@router.patch("/rules/{rule_id}")
async def update_business_rule(
    rule_id: UUID,
    body: BusinessRuleUpdateRequest,
    auth: AuthContext = Depends(require_permission("catalog", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    rule = (
        await db.execute(
            select(BusinessRule).where(BusinessRule.id == rule_id, BusinessRule.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=404, detail="Business rule not found")
    for field, val in body.model_dump(exclude_unset=True).items():
        setattr(rule, field, val)
    await db.commit()
    await db.refresh(rule)
    return _serialize_rule(rule)


@router.delete("/rules/{rule_id}")
async def delete_business_rule(
    rule_id: UUID,
    auth: AuthContext = Depends(require_permission("catalog", "delete")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    rule = (
        await db.execute(
            select(BusinessRule).where(BusinessRule.id == rule_id, BusinessRule.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=404, detail="Business rule not found")
    await db.delete(rule)
    await db.commit()
    return {"deleted": True, "id": str(rule_id)}


@router.post("/catalog/seed-starter", status_code=status.HTTP_201_CREATED)
async def seed_commerce_starter(
    body: SeedStarterRequest,
    auth: AuthContext = Depends(require_permission("catalog", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """1-click seed domain starter CatalogItems + BusinessRules for quick onboarding."""
    assert auth.tenant is not None
    pack = STARTER_PACKS[body.domain]
    items_created = 0
    rules_created = 0

    for item_spec in pack["items"]:
        sku = item_spec["sku_code"].upper()
        dup = (
            await db.execute(
                select(CatalogItem.id).where(
                    CatalogItem.tenant_id == auth.tenant.id,
                    CatalogItem.sku_code == sku,
                )
            )
        ).scalar_one_or_none()
        if dup is None:
            db.add(CatalogItem(tenant_id=auth.tenant.id, **item_spec))
            items_created += 1

    existing_rule_names = {
        r.name
        for r in (
            await db.execute(select(BusinessRule).where(BusinessRule.tenant_id == auth.tenant.id))
        ).scalars().all()
    }
    for rule_spec in pack["rules"]:
        if rule_spec["name"] not in existing_rule_names:
            db.add(BusinessRule(tenant_id=auth.tenant.id, **rule_spec))
            rules_created += 1

    await db.commit()
    return {"domain": body.domain, "items_created": items_created, "rules_created": rules_created}


@router.post("/evaluate")
async def evaluate_commerce_scenario(
    body: EvaluateRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Deterministic end-to-end rules + domain payload + pricing evaluation preview."""
    assert auth.tenant is not None
    rule_rows = (
        await db.execute(
            select(BusinessRule).where(
                BusinessRule.tenant_id == auth.tenant.id,
                BusinessRule.is_active.is_(True),
            )
        )
    ).scalars().all()
    rules_dicts = [_serialize_rule(r) for r in rule_rows]

    prelim_totals = (
        calculate_line_totals(body.line_items, buyer_state=body.buyer_state, seller_state=body.seller_state)
        if body.line_items
        else {"total_minor": int(body.context.get("total_minor") or 0)}
    )
    eval_ctx = {**body.context, "total_minor": prelim_totals["total_minor"]}
    if body.line_items and "qty" not in eval_ctx:
        eval_ctx["qty"] = sum(float(li.get("qty", 1)) for li in body.line_items)

    rule_result = evaluate_business_rules(rules_dicts, item_type=body.item_type, context=eval_ctx)
    final_totals = (
        calculate_line_totals(
            body.line_items,
            buyer_state=body.buyer_state,
            seller_state=body.seller_state,
            extra_discount_pct=rule_result["bulk_discount_pct"] + float(body.context.get("requested_discount_pct") or 0.0),
            extra_discount_minor=rule_result["bulk_discount_minor"],
            advance_minor=rule_result["advance_policy"]["advance_minor"],
            advance_pct=rule_result["advance_policy"]["advance_pct"],
        )
        if body.line_items
        else None
    )
    domain_check = validate_domain_payload(body.domain_adapter, body.context)
    return {
        "domain_validation": domain_check,
        "rules_evaluation": rule_result,
        "pricing": final_totals,
    }


@router.post("/calculate")
async def deterministic_calculate(
    body: CalculateRequest,
    _auth: AuthContext = Depends(require_tenant),
) -> dict[str, Any]:
    """Pure deterministic math endpoint (EMI, quote totals, commission split)."""
    p = body.params
    if body.mode == "emi":
        return calculate_emi(
            principal_inr=float(p.get("principal_inr", 0)),
            annual_rate_pct=float(p.get("annual_rate_pct", 0)),
            tenure_months=int(p.get("tenure_months", 12)),
        )
    if body.mode == "commission_split":
        return calculate_commission_split(
            gross_minor=int(p.get("gross_minor", 0)),
            commission_pct=float(p.get("commission_pct", 0)),
            fixed_fee_minor=int(p.get("fixed_fee_minor", 0)),
        )
    return calculate_line_totals(
        list(p.get("line_items") or []),
        buyer_state=str(p.get("buyer_state") or ""),
        seller_state=str(p.get("seller_state") or ""),
        extra_discount_pct=float(p.get("extra_discount_pct", 0)),
        extra_discount_minor=int(p.get("extra_discount_minor", 0)),
        advance_minor=p.get("advance_minor"),
        advance_pct=p.get("advance_pct"),
    )


# --- Scoped TenantApiKey Management (MCP & External A2A Auth) ---


@router.get("/api-keys")
async def list_tenant_api_keys(
    auth: AuthContext = Depends(require_permission("team", "read")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(TenantApiKey)
            .where(TenantApiKey.tenant_id == auth.tenant.id)
            .order_by(desc(TenantApiKey.created_at))
        )
    ).scalars().all()
    return [
        {
            "id": str(k.id),
            "name": k.name,
            "key_prefix": k.key_prefix,
            "role_scope": k.role_scope,
            "scopes": k.scopes_json or [],
            "is_active": k.is_active,
            "last_used_at": k.last_used_at.isoformat() if k.last_used_at else None,
            "created_at": k.created_at.isoformat(),
        }
        for k in rows
    ]


@router.post("/api-keys", status_code=status.HTTP_201_CREATED)
async def create_tenant_api_key(
    body: CreateApiKeyRequest,
    auth: AuthContext = Depends(require_permission("team", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    raw_secret = f"ag_mcp_live_{secrets.token_urlsafe(24)}"
    key_prefix = raw_secret[:18]
    key_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

    key_row = TenantApiKey(
        tenant_id=auth.tenant.id,
        name=body.name.strip(),
        key_prefix=key_prefix,
        key_hash=key_hash,
        role_scope=body.role_scope,
        scopes_json=body.scopes,
        is_active=True,
        created_by_user_id=auth.user.id,
    )
    db.add(key_row)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="api_key.created",
            target_type="tenant_api_key",
            target_id=key_prefix,
            details_json={"name": key_row.name, "role_scope": key_row.role_scope},
        )
    )
    await db.commit()
    await db.refresh(key_row)
    return {
        "id": str(key_row.id),
        "name": key_row.name,
        "key_prefix": key_prefix,
        "api_key": raw_secret,  # Returned ONCE on creation
        "role_scope": key_row.role_scope,
        "scopes": key_row.scopes_json,
    }


@router.delete("/api-keys/{key_id}")
async def revoke_tenant_api_key(
    key_id: UUID,
    auth: AuthContext = Depends(require_permission("team", "delete")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    row = (
        await db.execute(
            select(TenantApiKey).where(TenantApiKey.id == key_id, TenantApiKey.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="API key not found")
    row.is_active = False
    await db.commit()
    return {"revoked": True, "id": str(key_id)}


# --- Immutable AgentVersion Snapshots ---


@router.get("/agents/{agent_id}/versions")
async def list_agent_versions(
    agent_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(AgentVersion)
            .where(AgentVersion.tenant_id == auth.tenant.id, AgentVersion.agent_id == agent_id)
            .order_by(desc(AgentVersion.version))
        )
    ).scalars().all()
    return [
        {
            "id": str(v.id),
            "version": v.version,
            "status": v.status,
            "domain_adapter": v.domain_adapter,
            "spec_json": v.spec_json,
            "activated_at": v.activated_at.isoformat() if v.activated_at else None,
            "created_at": v.created_at.isoformat(),
        }
        for v in rows
    ]


@router.post("/agents/{agent_id}/versions", status_code=status.HTTP_201_CREATED)
async def create_agent_version_snapshot(
    agent_id: UUID,
    body: CreateAgentVersionRequest,
    auth: AuthContext = Depends(require_permission("agents", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Snapshot an Agent's validated configuration into an immutable AgentVersion."""
    assert auth.tenant is not None
    ag = (
        await db.execute(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if ag is None:
        raise HTTPException(status_code=404, detail="Agent not found")

    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == ag.id))
    ).scalar_one_or_none()
    existing_versions = (
        await db.execute(
            select(AgentVersion)
            .where(AgentVersion.agent_id == ag.id, AgentVersion.tenant_id == auth.tenant.id)
            .order_by(desc(AgentVersion.version))
        )
    ).scalars().all()
    next_ver = (existing_versions[0].version + 1) if existing_versions else 1

    spec = {
        "name": ag.name,
        "slug": ag.slug,
        "industry": ag.industry,
        "system_prompt": ag.system_prompt,
        "llm_provider": ag.llm_provider,
        "llm_model": ag.llm_model,
        "temperature": ag.temperature,
        "persona_tone": cfg.persona_tone if cfg else "problem_solver",
        "persona_goal": cfg.persona_goal if cfg else "",
        "guardrails": cfg.guardrails if cfg else "",
        "allowed_tool_names": list(cfg.allowed_tool_names_json or []) if cfg else [],
        "notes": body.notes.strip(),
    }

    if body.activate_immediately:
        for prev in existing_versions:
            if prev.status == "active":
                prev.status = "archived"

    ver = AgentVersion(
        tenant_id=auth.tenant.id,
        agent_id=ag.id,
        version=next_ver,
        status="active" if body.activate_immediately else "draft",
        domain_adapter=body.domain_adapter,
        spec_json=spec,
        created_by_user_id=auth.user.id,
        activated_at=datetime.now(UTC) if body.activate_immediately else None,
    )
    db.add(ver)
    await db.commit()
    await db.refresh(ver)
    return {
        "id": str(ver.id),
        "version": ver.version,
        "status": ver.status,
        "domain_adapter": ver.domain_adapter,
        "spec_json": ver.spec_json,
    }


@router.post("/agents/{agent_id}/versions/{version_id}/activate")
async def activate_agent_version(
    agent_id: UUID,
    version_id: UUID,
    auth: AuthContext = Depends(require_permission("agents", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(AgentVersion).where(
                AgentVersion.tenant_id == auth.tenant.id,
                AgentVersion.agent_id == agent_id,
            )
        )
    ).scalars().all()
    target = next((v for v in rows if v.id == version_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Agent version not found")
    for v in rows:
        if v.id != target.id and v.status == "active":
            v.status = "archived"
    target.status = "active"
    target.activated_at = datetime.now(UTC)
    await db.commit()
    return {"id": str(target.id), "version": target.version, "status": target.status}


# --- Universal Quotations & GST/Tax Invoices (Phase 2) ---


class CreateQuotationRequest(BaseModel):
    domain_adapter: str = Field(default="general", max_length=32)
    customer_name: str = Field(default="", max_length=255)
    customer_email: str = Field(default="", max_length=255)
    customer_phone: str = Field(default="", max_length=64)
    buyer_state: str = Field(default="", max_length=64)
    seller_state: str = Field(default="", max_length=64)
    currency: str = Field(default="INR", min_length=3, max_length=8)
    items: list[dict[str, Any]] = Field(min_length=1)
    context: dict[str, Any] = Field(default_factory=dict)
    requested_discount_pct: float = Field(default=0.0, ge=0.0, le=90.0)
    valid_hours: int = Field(default=72, ge=1, le=720)
    terms_text: str = Field(default="Standard terms & taxes apply.", max_length=2000)
    lead_record_id: UUID | None = None
    customer_profile_id: UUID | None = None
    replaces_quotation_id: UUID | None = None
    create_payment_link: bool = True
    send_email: bool = False


class MarkQuotePaidRequest(BaseModel):
    amount_minor: int | None = Field(default=None, gt=0)
    reference_note: str = Field(default="Offline / UPI settlement", max_length=200)


@router.get("/quotations")
async def list_quotations(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    from app.commerce.quotation_service import build_signed_file_url
    from app.database.models import PaymentLink, Quotation

    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(Quotation)
            .where(Quotation.tenant_id == auth.tenant.id)
            .order_by(desc(Quotation.created_at))
            .limit(100)
        )
    ).scalars().all()
    out: list[dict[str, Any]] = []
    for q in rows:
        pay_url = ""
        if q.payment_link_id:
            pl = await db.get(PaymentLink, q.payment_link_id)
            if pl:
                pay_url = f"/pay/{pl.short_code}"
        out.append(
            {
                "id": str(q.id),
                "quote_number": q.quote_number,
                "version": q.version,
                "status": q.status,
                "domain_adapter": q.domain_adapter,
                "customer_name": q.customer_name,
                "customer_email": q.customer_email,
                "customer_phone": q.customer_phone,
                "currency": q.currency,
                "subtotal_minor": q.subtotal_minor,
                "discount_minor": q.discount_minor,
                "tax_minor": q.tax_minor,
                "total_minor": q.total_minor,
                "advance_due_minor": q.advance_due_minor,
                "valid_until": q.valid_until.isoformat() if q.valid_until else None,
                "pdf_url": build_signed_file_url(file_id=q.pdf_file_id, tenant_id=auth.tenant.id),
                "payment_url": pay_url,
                "sent_channels": q.sent_channels_json or [],
                "created_at": q.created_at.isoformat(),
            }
        )
    return out


@router.post("/quotations", status_code=status.HTTP_201_CREATED)
async def create_quotation_endpoint(
    body: CreateQuotationRequest,
    auth: AuthContext = Depends(require_permission("catalog", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from app.commerce.quotation_service import create_or_revise_quotation

    assert auth.tenant is not None
    try:
        result = await create_or_revise_quotation(
            db,
            tenant=auth.tenant,
            domain_adapter=body.domain_adapter,
            customer_name=body.customer_name,
            customer_email=body.customer_email,
            customer_phone=body.customer_phone,
            buyer_state=body.buyer_state,
            seller_state=body.seller_state,
            currency=body.currency,
            items_input=body.items,
            context=body.context,
            requested_discount_pct=body.requested_discount_pct,
            valid_hours=body.valid_hours,
            terms_text=body.terms_text,
            lead_record_id=body.lead_record_id,
            customer_profile_id=body.customer_profile_id,
            replaces_quotation_id=body.replaces_quotation_id,
            create_payment_link_flag=body.create_payment_link,
            send_email_flag=body.send_email,
            actor_user_id=auth.user.id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    if result.get("blocked"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"message": "Blocked by business rules", "reasons": result.get("block_reasons", [])},
        )
    return result


@router.post("/quotations/{quote_id}/mark-paid")
async def mark_quotation_paid_manual(
    quote_id: UUID,
    body: MarkQuotePaidRequest,
    auth: AuthContext = Depends(require_permission("catalog", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Manually settle a quotation (cash/UPI/bank transfer) -> auto-closes Lead & issues Tax Invoice PDF."""
    from app.commerce.quotation_service import ensure_quotation_approved_for_payment, settle_commerce_payment_for_link
    from app.database.models import PaymentLink, Quotation
    from app.payments.service import create_dynamic_payment_link

    assert auth.tenant is not None
    q = (
        await db.execute(
            select(Quotation).where(Quotation.id == quote_id, Quotation.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if q is None:
        raise HTTPException(status_code=404, detail="Quotation not found")

    try:
        await ensure_quotation_approved_for_payment(db, quote=q)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    link: PaymentLink | None = await db.get(PaymentLink, q.payment_link_id) if q.payment_link_id else None
    if link is None:
        link = await create_dynamic_payment_link(
            db,
            scope="tenant",
            tenant_id=auth.tenant.id,
            purpose="quotation",
            entity_type="quotation",
            entity_id=str(q.id),
            amount_minor=body.amount_minor or q.advance_due_minor or q.total_minor,
            currency=q.currency,
            description=body.reference_note,
            payer_name=q.customer_name,
            payer_email=q.customer_email,
            payer_phone=q.customer_phone,
            created_by="manual_admin",
            metadata_json={"quotation_id": str(q.id), "lead_record_id": str(q.lead_record_id) if q.lead_record_id else None},
        )
        q.payment_link_id = link.id

    link.status = "paid"
    settled = await settle_commerce_payment_for_link(
        db,
        link=link,
        tx=None,
        paid_amount_minor=body.amount_minor or link.amount_minor,
    )
    await db.commit()
    return {"settled": True, **(settled or {})}


@router.get("/invoices")
async def list_business_invoices(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    from app.commerce.quotation_service import build_signed_file_url
    from app.database.models import BusinessInvoice

    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(BusinessInvoice)
            .where(BusinessInvoice.tenant_id == auth.tenant.id)
            .order_by(desc(BusinessInvoice.issued_at))
            .limit(100)
        )
    ).scalars().all()
    return [
        {
            "id": str(inv.id),
            "invoice_number": inv.invoice_number,
            "invoice_type": inv.invoice_type,
            "domain_adapter": inv.domain_adapter,
            "status": inv.status,
            "buyer": inv.buyer_details_json or {},
            "currency": inv.currency,
            "subtotal_minor": inv.subtotal_minor,
            "discount_minor": inv.discount_minor,
            "tax_minor": inv.tax_minor,
            "tax_breakup": inv.tax_breakup_json or {},
            "total_minor": inv.total_minor,
            "paid_minor": inv.paid_minor,
            "balance_due_minor": inv.balance_due_minor,
            "pdf_url": build_signed_file_url(file_id=inv.pdf_file_id, tenant_id=auth.tenant.id),
            "issued_at": inv.issued_at.isoformat(),
        }
        for inv in rows
    ]


@router.get("/invoices/export/gst-csv")
async def export_gst_invoices_csv(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Generate a downloadable GST invoice summary CSV via GeneratedFile."""
    import csv
    import io

    from app.core.storage import storage_backend
    from app.database.models import BusinessInvoice, GeneratedFile
    from app.files.router import _sign_download_token

    assert auth.tenant is not None
    rows = (
        await db.execute(
            select(BusinessInvoice)
            .where(BusinessInvoice.tenant_id == auth.tenant.id)
            .order_by(desc(BusinessInvoice.issued_at))
        )
    ).scalars().all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Invoice No", "Date", "Buyer", "Status", "Subtotal", "Discount", "CGST", "SGST", "IGST", "Total", "Paid", "Balance"])
    for inv in rows:
        tb = inv.tax_breakup_json or {}
        writer.writerow([
            inv.invoice_number,
            inv.issued_at.strftime("%Y-%m-%d"),
            (inv.buyer_details_json or {}).get("name", ""),
            inv.status,
            f"{inv.subtotal_minor / 100.0:.2f}",
            f"{inv.discount_minor / 100.0:.2f}",
            f"{int(tb.get('cgst_minor', 0)) / 100.0:.2f}",
            f"{int(tb.get('sgst_minor', 0)) / 100.0:.2f}",
            f"{int(tb.get('igst_minor', 0)) / 100.0:.2f}",
            f"{inv.total_minor / 100.0:.2f}",
            f"{inv.paid_minor / 100.0:.2f}",
            f"{inv.balance_due_minor / 100.0:.2f}",
        ])
    raw = buf.getvalue().encode("utf-8")
    fname = f"gst_invoices_{datetime.now(UTC).strftime('%Y%m%d')}.csv"
    path = storage_backend.save_document(tenant_id=auth.tenant.id, kb_id=auth.tenant.id, filename=fname, data=raw)
    gf = GeneratedFile(tenant_id=auth.tenant.id, filename=fname, content_type="text/csv", storage_path=path)
    db.add(gf)
    await db.commit()
    await db.refresh(gf)
    tok = _sign_download_token(file_id=gf.id, tenant_id=auth.tenant.id, ttl_seconds=3600)
    return {"filename": fname, "count": len(rows), "download_url": f"/api/v1/files/download/{tok}"}


# --- Sprint B: Unified Deal Inbox & Customer Self-Service Deal Portal ---


class DealHandoffRequest(BaseModel):
    mode: str = Field(pattern=r"^(human_takeover|ai_active)$")
    note: str = Field(default="", max_length=500)


class PortalRevisionRequest(BaseModel):
    note: str = Field(min_length=2, max_length=1000)
    customer_name: str = Field(default="", max_length=255)


@router.get("/deal-inbox")
async def get_unified_deal_inbox(
    stage: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Unified Operator Inbox aggregating Leads, Conversations, Quotations, Approvals, and Invoices."""
    from app.commerce.quotation_service import build_signed_file_url
    from app.database.models import (
        ApprovalRequest,
        BusinessInvoice,
        Conversation,
        LeadRecord,
        Message,
        PaymentLink,
        Quotation,
    )
    from app.workflows.router import sign_approval_action_token

    assert auth.tenant is not None
    tid = auth.tenant.id
    q = select(LeadRecord).where(LeadRecord.tenant_id == tid)
    if stage:
        q = q.where(LeadRecord.workflow_stage == stage)
    leads = (await db.execute(q.order_by(desc(LeadRecord.updated_at)).limit(limit))).scalars().all()

    inbox: list[dict[str, Any]] = []
    for lead in leads:
        quotes = (
            await db.execute(
                select(Quotation)
                .where(Quotation.tenant_id == tid, Quotation.lead_record_id == lead.id)
                .order_by(desc(Quotation.version), desc(Quotation.created_at))
            )
        ).scalars().all()
        latest_q = quotes[0] if quotes else None

        pending_approval: dict[str, Any] | None = None
        if latest_q is not None:
            ap = (
                await db.execute(
                    select(ApprovalRequest).where(
                        ApprovalRequest.tenant_id == tid,
                        ApprovalRequest.idempotency_key == f"quote_approval:{latest_q.id}",
                    )
                )
            ).scalar_one_or_none()
            if ap is not None:
                pending_approval = {
                    "id": str(ap.id),
                    "status": ap.status,
                    "reasons": (ap.payload_json or {}).get("reasons", []),
                    "one_tap_approve_url": (
                        f"/api/v1/approvals/one-tap/{sign_approval_action_token(ap.id, tid, 'approve')}"
                        if ap.status == "pending"
                        else None
                    ),
                    "one_tap_reject_url": (
                        f"/api/v1/approvals/one-tap/{sign_approval_action_token(ap.id, tid, 'reject')}"
                        if ap.status == "pending"
                        else None
                    ),
                }

        link = (
            await db.get(PaymentLink, latest_q.payment_link_id)
            if latest_q is not None and latest_q.payment_link_id
            else None
        )
        invoice = (
            (
                await db.execute(
                    select(BusinessInvoice)
                    .where(BusinessInvoice.tenant_id == tid, BusinessInvoice.quotation_id == latest_q.id)
                    .order_by(desc(BusinessInvoice.issued_at))
                )
            ).scalar_one_or_none()
            if latest_q is not None
            else None
        )

        conv = await db.get(Conversation, lead.conversation_id) if lead.conversation_id else None
        recent_msgs: list[dict[str, Any]] = []
        if conv is not None:
            msgs = (
                await db.execute(
                    select(Message)
                    .where(Message.conversation_id == conv.id)
                    .order_by(desc(Message.created_at))
                    .limit(5)
                )
            ).scalars().all()
            recent_msgs = [
                {"role": m.role, "content": m.content, "created_at": m.created_at.isoformat()}
                for m in reversed(msgs)
            ]

        inbox.append(
            {
                "lead_id": str(lead.id),
                "customer_name": lead.customer_name,
                "contact_info": lead.contact_info,
                "source_channel": lead.source_channel,
                "workflow_stage": lead.workflow_stage,
                "status": lead.status,
                "amount_minor": lead.amount_minor,
                "currency": lead.currency,
                "conversation": (
                    {
                        "id": str(conv.id),
                        "channel": conv.channel,
                        "status": conv.status,
                        "recent_messages": recent_msgs,
                    }
                    if conv
                    else None
                ),
                "latest_quotation": (
                    {
                        "id": str(latest_q.id),
                        "quote_number": latest_q.quote_number,
                        "version": latest_q.version,
                        "status": latest_q.status,
                        "total_minor": latest_q.total_minor,
                        "currency": latest_q.currency,
                        "pdf_url": build_signed_file_url(file_id=latest_q.pdf_file_id, tenant_id=tid),
                    }
                    if latest_q
                    else None
                ),
                "approval": pending_approval,
                "payment": (
                    {
                        "short_code": link.short_code,
                        "status": link.status,
                        "portal_url": f"/api/v1/commerce/portal/{link.short_code}",
                        "checkout_url": f"/pay/{link.short_code}",
                    }
                    if link
                    else None
                ),
                "invoice": (
                    {
                        "id": str(invoice.id),
                        "invoice_number": invoice.invoice_number,
                        "status": invoice.status,
                        "pdf_url": build_signed_file_url(file_id=invoice.pdf_file_id, tenant_id=tid),
                    }
                    if invoice
                    else None
                ),
            }
        )
    return inbox


@router.post("/deal-inbox/{lead_id}/handoff")
async def toggle_deal_handoff(
    lead_id: UUID,
    body: DealHandoffRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Toggle human takeover vs AI-active mode on a deal's conversation."""
    from app.database.models import AuditLog, Conversation, LeadRecord

    assert auth.tenant is not None
    lead = (
        await db.execute(
            select(LeadRecord).where(LeadRecord.id == lead_id, LeadRecord.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=404, detail="Deal/Lead not found")

    conv = await db.get(Conversation, lead.conversation_id) if lead.conversation_id else None
    if conv is not None:
        conv.status = body.mode
    if body.note:
        payload = dict(lead.domain_payload_json or {})
        payload["handoff_note"] = body.note
        lead.domain_payload_json = payload

    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action=f"deal.{body.mode}",
            target_type="lead_record",
            target_id=str(lead.id),
            details_json={"mode": body.mode, "note": body.note},
        )
    )
    await db.commit()
    return {
        "lead_id": str(lead.id),
        "conversation_id": str(conv.id) if conv else None,
        "mode": body.mode,
    }


@router.get("/portal/{short_code}")
async def get_customer_deal_portal(
    short_code: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Customer Self-Service Deal Portal showing Quote versions, PDF, Payment Gateways, and Invoice."""
    from app.commerce.quotation_service import build_signed_file_url
    from app.database.models import (
        BusinessInvoice,
        PaymentGatewayConfig,
        PaymentLink,
        Quotation,
        QuotationLineItem,
        Tenant,
    )

    link = (
        await db.execute(select(PaymentLink).where(PaymentLink.short_code == short_code))
    ).scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="Deal portal link not found")

    tenant = await db.get(Tenant, link.tenant_id) if link.tenant_id else None
    meta = dict(link.metadata_json or {})
    quote: Quotation | None = None
    if meta.get("quotation_id"):
        try:
            quote = await db.get(Quotation, UUID(str(meta["quotation_id"])))
        except ValueError:
            quote = None
    if quote is None and link.tenant_id is not None:
        quote = (
            await db.execute(
                select(Quotation).where(
                    Quotation.tenant_id == link.tenant_id,
                    Quotation.payment_link_id == link.id,
                )
            )
        ).scalar_one_or_none()

    lines: list[dict[str, Any]] = []
    invoice_data: dict[str, Any] | None = None
    if quote is not None:
        q_lines = (
            await db.execute(select(QuotationLineItem).where(QuotationLineItem.quotation_id == quote.id))
        ).scalars().all()
        lines = [
            {
                "sku_code": ln.sku_code,
                "title": ln.title,
                "qty": ln.qty,
                "unit": ln.unit,
                "unit_price_minor": ln.unit_price_minor,
                "discount_minor": ln.discount_minor,
                "tax_minor": ln.tax_minor,
                "line_total_minor": ln.line_total_minor,
            }
            for ln in q_lines
        ]
        inv = (
            await db.execute(
                select(BusinessInvoice).where(
                    BusinessInvoice.tenant_id == quote.tenant_id,
                    BusinessInvoice.quotation_id == quote.id,
                )
            )
        ).scalar_one_or_none()
        if inv is not None:
            invoice_data = {
                "id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "status": inv.status,
                "total_minor": inv.total_minor,
                "paid_minor": inv.paid_minor,
                "balance_due_minor": inv.balance_due_minor,
                "pdf_url": build_signed_file_url(file_id=inv.pdf_file_id, tenant_id=quote.tenant_id),
            }

    gw_conds = [PaymentGatewayConfig.scope == link.scope, PaymentGatewayConfig.is_active.is_(True)]
    gw_conds.append(
        PaymentGatewayConfig.tenant_id.is_(None)
        if link.tenant_id is None
        else PaymentGatewayConfig.tenant_id == link.tenant_id
    )
    gws = (await db.execute(select(PaymentGatewayConfig).where(*gw_conds))).scalars().all()

    return {
        "short_code": link.short_code,
        "business_name": tenant.name if tenant else "Business",
        "payment_status": link.status,
        "amount_minor": link.amount_minor,
        "currency": link.currency,
        "checkout_pay_url": f"/api/v1/payments/checkout/{link.short_code}/pay",
        "available_gateways": [
            {"id": str(g.id), "provider": g.provider, "display_name": g.display_name, "mode": g.mode}
            for g in gws
        ],
        "quotation": (
            {
                "id": str(quote.id),
                "quote_number": quote.quote_number,
                "version": quote.version,
                "status": quote.status,
                "customer_name": quote.customer_name,
                "subtotal_minor": quote.subtotal_minor,
                "discount_minor": quote.discount_minor,
                "tax_minor": quote.tax_minor,
                "total_minor": quote.total_minor,
                "advance_due_minor": quote.advance_due_minor,
                "valid_until": quote.valid_until.isoformat() if quote.valid_until else None,
                "pdf_url": build_signed_file_url(file_id=quote.pdf_file_id, tenant_id=quote.tenant_id),
                "line_items": lines,
            }
            if quote
            else None
        ),
        "invoice": invoice_data,
    }


@router.post("/portal/{short_code}/request-revision")
async def request_portal_quote_revision(
    short_code: str,
    body: PortalRevisionRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Allow a customer to request a quotation revision directly from the Self-Service Deal Portal."""
    from app.database.models import AuditLog, LeadRecord, PaymentLink, Quotation

    link = (
        await db.execute(select(PaymentLink).where(PaymentLink.short_code == short_code))
    ).scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="Deal portal link not found")
    if link.status == "paid":
        raise HTTPException(status_code=409, detail="Paid deal cannot be revised")

    meta = dict(link.metadata_json or {})
    quote = await db.get(Quotation, UUID(str(meta["quotation_id"]))) if meta.get("quotation_id") else None
    lead = await db.get(LeadRecord, quote.lead_record_id) if quote and quote.lead_record_id else None
    if lead is not None:
        lp = dict(lead.domain_payload_json or {})
        lp["customer_revision_request"] = body.note.strip()
        lead.domain_payload_json = lp
        lead.workflow_stage = "revision_requested"

    db.add(
        AuditLog(
            tenant_id=link.tenant_id,
            action="portal.revision_requested",
            target_type="payment_link",
            target_id=str(link.id),
            details_json={
                "short_code": short_code,
                "quotation_id": str(quote.id) if quote else None,
                "customer_name": body.customer_name or link.payer_name,
                "note": body.note.strip(),
            },
        )
    )
    await db.commit()
    return {
        "status": "revision_requested",
        "short_code": short_code,
        "quotation_id": str(quote.id) if quote else None,
        "note": body.note.strip(),
    }


# --- Sprint C: Balance Payments, Refunds & Credit Notes, Abandoned Quote Recovery, Funnel ROI ---


class BalanceLinkRequest(BaseModel):
    amount_minor: int | None = Field(default=None, gt=0)


class InvoiceRefundRequest(BaseModel):
    refund_amount_minor: int | None = Field(default=None, gt=0)
    reason: str = Field(default="Customer refund", max_length=500)
    restock: bool = True


class RecoverAbandonedRequest(BaseModel):
    min_age_hours: int = Field(default=24, ge=0, le=720)


@router.post("/invoices/{invoice_id}/balance-payment-link")
async def create_balance_payment_link_endpoint(
    invoice_id: UUID,
    body: BalanceLinkRequest,
    auth: AuthContext = Depends(require_permission("catalog", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a PaymentLink for the remaining balance due on a partially paid BusinessInvoice."""
    from app.commerce.quotation_service import create_invoice_balance_payment_link
    from app.database.models import BusinessInvoice

    assert auth.tenant is not None
    inv = (
        await db.execute(
            select(BusinessInvoice).where(
                BusinessInvoice.id == invoice_id,
                BusinessInvoice.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if inv is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    try:
        return await create_invoice_balance_payment_link(db, invoice=inv, amount_minor=body.amount_minor)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/invoices/{invoice_id}/refund")
async def refund_invoice_endpoint(
    invoice_id: UUID,
    body: InvoiceRefundRequest,
    auth: AuthContext = Depends(require_permission("catalog", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Refund a paid/partial BusinessInvoice via gateway, restock inventory, and issue Credit Note PDF."""
    from app.commerce.quotation_service import refund_business_invoice
    from app.database.models import BusinessInvoice

    assert auth.tenant is not None
    inv = (
        await db.execute(
            select(BusinessInvoice).where(
                BusinessInvoice.id == invoice_id,
                BusinessInvoice.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if inv is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    try:
        return await refund_business_invoice(
            db,
            invoice=inv,
            refund_amount_minor=body.refund_amount_minor,
            reason=body.reason,
            restock=body.restock,
            actor_user_id=auth.user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/quotations/recover-abandoned")
async def recover_abandoned_quotations_endpoint(
    body: RecoverAbandonedRequest,
    auth: AuthContext = Depends(require_permission("catalog", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Send idempotent recovery reminders for unpaid pending_payment quotations."""
    from app.commerce.quotation_service import recover_abandoned_quotations

    assert auth.tenant is not None
    return await recover_abandoned_quotations(
        db,
        tenant_id=auth.tenant.id,
        min_age_hours=body.min_age_hours,
    )


@router.get("/analytics/funnel-roi")
async def get_funnel_roi_analytics(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return Conversations -> Leads -> Quotes -> Paid Invoices -> Net Revenue ROI analytics."""
    from app.commerce.quotation_service import compute_funnel_roi_analytics

    assert auth.tenant is not None
    return await compute_funnel_roi_analytics(db, tenant_id=auth.tenant.id)
