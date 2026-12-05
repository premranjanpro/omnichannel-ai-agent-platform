from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.database.models import TenantRole
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/roles", tags=["multi-industry-roles"])

INDUSTRY_ROLE_PRESETS: dict[str, list[tuple[str, str, str]]] = {
    "cab": [
        ("customer", "Passenger / Customer", "Books rides, tracks cabs, recharges wallet"),
        ("driver", "Driver Partner", "Checks trips, payouts, documents, incentives"),
        ("vendor", "Fleet Vendor", "Manages fleet vehicles, driver settlements"),
        ("corporate", "Corporate Client", "Manages employee rides and monthly invoices"),
    ],
    "school": [
        ("student", "Student", "Timetable, notices, exam schedule, library"),
        ("parent", "Parent / Guardian", "Fee payment, attendance, bus tracking"),
        ("teacher", "Faculty / Teacher", "Class roster, leave, exam grading"),
    ],
    "hospital": [
        ("patient", "Patient", "Appointment booking, lab reports, prescriptions"),
        ("doctor", "Doctor", "OPD schedule, patient history"),
        ("staff", "Hospital Staff", "Ward coordination, pharmacy inventory"),
    ],
    "ecommerce": [
        ("customer", "Shopper / Customer", "Order tracking, returns, refunds"),
        ("vendor", "Seller / Merchant", "Catalog, payouts, order fulfillment"),
        ("driver", "Delivery Partner", "Pickup/drop routes and COD settlement"),
    ],
}


class CreateRoleRequest(BaseModel):
    role_key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    display_name: str = Field(min_length=2, max_length=120)
    industry: str = Field(default="general", max_length=64)
    description: str = Field(default="", max_length=500)


class SeedIndustryRolesRequest(BaseModel):
    industry: str = Field(pattern=r"^(cab|school|hospital|ecommerce)$")


@router.get("")
async def list_tenant_roles(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    res = await db.execute(
        select(TenantRole).where(TenantRole.tenant_id == auth.tenant.id).order_by(TenantRole.created_at)
    )
    return [
        {
            "id": str(r.id),
            "role_key": r.role_key,
            "display_name": r.display_name,
            "industry": r.industry,
            "description": r.description,
        }
        for r in res.scalars().all()
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_tenant_role(
    body: CreateRoleRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    dup = await db.execute(
        select(TenantRole).where(
            TenantRole.tenant_id == auth.tenant.id, TenantRole.role_key == body.role_key
        )
    )
    if dup.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="Role key already exists for tenant")
    role = TenantRole(
        tenant_id=auth.tenant.id,
        role_key=body.role_key,
        display_name=body.display_name.strip(),
        industry=body.industry,
        description=body.description.strip(),
    )
    db.add(role)
    await db.commit()
    await db.refresh(role)
    return {
        "id": str(role.id),
        "role_key": role.role_key,
        "display_name": role.display_name,
        "industry": role.industry,
        "description": role.description,
    }


@router.post("/seed-industry", status_code=status.HTTP_201_CREATED)
async def seed_industry_roles(
    body: SeedIndustryRolesRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """1-click seed standard end-user roles for an industry (cab, school, hospital, ecommerce)."""
    assert auth.tenant is not None
    existing = {
        r.role_key
        for r in (
            await db.execute(select(TenantRole).where(TenantRole.tenant_id == auth.tenant.id))
        )
        .scalars()
        .all()
    }
    created: list[dict[str, Any]] = []
    for key, name, desc in INDUSTRY_ROLE_PRESETS[body.industry]:
        if key in existing:
            continue
        r = TenantRole(
            tenant_id=auth.tenant.id,
            role_key=key,
            display_name=name,
            industry=body.industry,
            description=desc,
        )
        db.add(r)
        await db.flush()
        created.append({"id": str(r.id), "role_key": r.role_key, "display_name": r.display_name})
    await db.commit()
    return created
