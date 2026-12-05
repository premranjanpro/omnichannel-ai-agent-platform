from typing import Any

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.database.models import TenantControlConfig, TenantRole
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
    is_default: bool = False


class SeedIndustryRolesRequest(BaseModel):
    industry: str = Field(pattern=r"^(cab|school|hospital|ecommerce)$")


async def _get_or_create_default_role_key(db: AsyncSession, tenant_id: UUID) -> str:
    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant_id))
    ).scalar_one_or_none()
    return ctrl.default_public_role if ctrl else "customer"


@router.get("")
async def list_tenant_roles(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    res = await db.execute(
        select(TenantRole).where(TenantRole.tenant_id == auth.tenant.id).order_by(TenantRole.created_at)
    )
    roles = list(res.scalars().all())
    if not roles:
        defaults = [
            TenantRole(
                tenant_id=auth.tenant.id,
                role_key="customer",
                display_name="Customer (Default Public)",
                industry="general",
                description="Default user type for public registration & general inquiries",
            ),
            TenantRole(
                tenant_id=auth.tenant.id,
                role_key="partner",
                display_name="Partner / Vendor",
                industry="general",
                description="External business partner or vendor",
            ),
        ]
        db.add_all(defaults)
        await db.commit()
        roles = defaults

    default_key = await _get_or_create_default_role_key(db, auth.tenant.id)
    return [
        {
            "id": str(r.id),
            "role_key": r.role_key,
            "display_name": r.display_name,
            "industry": r.industry,
            "description": r.description,
            "is_default": r.role_key == default_key,
        }
        for r in roles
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
    if body.is_default:
        ctrl = (
            await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == auth.tenant.id))
        ).scalar_one_or_none()
        if ctrl is None:
            ctrl = TenantControlConfig(tenant_id=auth.tenant.id, default_public_role=body.role_key)
            db.add(ctrl)
        else:
            ctrl.default_public_role = body.role_key
    await db.commit()
    await db.refresh(role)
    default_key = await _get_or_create_default_role_key(db, auth.tenant.id)
    return {
        "id": str(role.id),
        "role_key": role.role_key,
        "display_name": role.display_name,
        "industry": role.industry,
        "description": role.description,
        "is_default": role.role_key == default_key,
    }


@router.put("/{role_id}/set-default")
async def set_default_tenant_role(
    role_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Set which User Type is assigned by default when users register on the public chat page."""
    assert auth.tenant is not None
    role = (
        await db.execute(
            select(TenantRole).where(TenantRole.id == role_id, TenantRole.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=404, detail="User type not found")
    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if ctrl is None:
        ctrl = TenantControlConfig(tenant_id=auth.tenant.id, default_public_role=role.role_key)
        db.add(ctrl)
    else:
        ctrl.default_public_role = role.role_key
    await db.commit()
    return {"default_public_role": role.role_key}


@router.delete("/{role_id}")
async def delete_tenant_role(
    role_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    assert auth.tenant is not None
    role = (
        await db.execute(
            select(TenantRole).where(TenantRole.id == role_id, TenantRole.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=404, detail="User type not found")
    await db.delete(role)
    await db.commit()
    return {"deleted": True, "id": str(role_id)}


@router.post("/seed-industry", status_code=status.HTTP_201_CREATED)
async def seed_industry_roles(
    body: SeedIndustryRolesRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """1-click seed standard end-user roles for an industry (cab, school, hospital, ecommerce)."""
    assert auth.tenant is not None
    existing = {
        r.role_key: r
        for r in (
            await db.execute(select(TenantRole).where(TenantRole.tenant_id == auth.tenant.id))
        )
        .scalars()
        .all()
    }
    created: list[dict[str, Any]] = []
    for key, name, desc in INDUSTRY_ROLE_PRESETS[body.industry]:
        if key in existing:
            r = existing[key]
            created.append({"id": str(r.id), "role_key": r.role_key, "display_name": r.display_name})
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
