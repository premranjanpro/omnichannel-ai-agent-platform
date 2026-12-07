from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_permission, require_superadmin, require_tenant
from app.core.role_catalog import (
    GLOBAL_INDUSTRY_ROLE_SPECS,
    default_audience_limits,
    ensure_global_role_templates,
    seed_roles_for_tenant,
)
from app.database.models import AuditLog, TenantControlConfig, TenantRole
from app.database.session import get_db
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1/roles", tags=["multi-industry-roles"])

# Backwards-compatible preset lookup exported for callers
INDUSTRY_ROLE_PRESETS: dict[str, list[tuple[str, str, str]]] = {
    ind: [(k, name, desc) for k, name, desc, _, _ in items]
    for ind, items in GLOBAL_INDUSTRY_ROLE_SPECS.items()
}


class CreateRoleRequest(BaseModel):
    role_key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    display_name: str = Field(min_length=2, max_length=120)
    role_scope: str = Field(default="audience", pattern=r"^(audience|staff|both)$")
    industry: str = Field(default="general", max_length=64)
    description: str = Field(default="", max_length=500)
    is_default: bool = False
    is_active: bool = True
    menu_permissions: dict[str, list[str]] = Field(default_factory=dict)
    limits: dict[str, Any] = Field(default_factory=dict)


class UpdateRoleRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=120)
    role_scope: str | None = Field(default=None, pattern=r"^(audience|staff|both)$")
    industry: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None
    is_default: bool | None = None
    menu_permissions: dict[str, list[str]] | None = None
    limits: dict[str, Any] | None = None


class SeedIndustryRolesRequest(BaseModel):
    industry: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_-]+$")


class AdminGlobalRoleCreateRequest(BaseModel):
    role_key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    display_name: str = Field(min_length=2, max_length=120)
    role_scope: str = Field(default="audience", pattern=r"^(audience|staff|both)$")
    industry: str = Field(default="general", max_length=64)
    description: str = Field(default="", max_length=500)
    is_default_public: bool = False
    is_active: bool = True
    template_public: bool = False
    menu_permissions: dict[str, list[str]] = Field(default_factory=dict)
    limits: dict[str, Any] = Field(default_factory=dict)


class AdminGlobalRolePatchRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    role_scope: str | None = Field(default=None, pattern=r"^(audience|staff|both)$")
    industry: str | None = Field(default=None, max_length=64)
    is_default_public: bool | None = None
    is_active: bool | None = None
    template_public: bool | None = None
    menu_permissions: dict[str, list[str]] | None = None
    limits: dict[str, Any] | None = None


def _normalize_menu_perms(raw: dict[str, list[str]] | None) -> dict[str, list[str]]:
    if not raw:
        return {}
    out: dict[str, list[str]] = {}
    for k, acts in raw.items():
        clean = sorted({str(a).strip().lower() for a in (acts or []) if a in {"read", "add", "edit", "delete", "*"}})
        if clean:
            out[str(k)] = clean
    return out


def _normalize_limits(role_key: str, role_scope: str, raw: dict[str, Any] | None) -> dict[str, Any]:
    if role_scope == "audience" and not raw:
        return default_audience_limits(role_key, allow_payment=True)
    base = {
        "can_modify_rag": role_scope in {"staff", "both"} and role_key in {"owner", "admin", "manager", "rag_editor"},
        "can_delete_records": role_key in {"owner", "admin"},
        "can_export_data": role_key in {"owner", "admin", "manager"},
        "can_manage_roles": role_key in {"owner", "admin"},
        "allowed_kb_roles": ["all", "*"] if role_scope == "staff" else ["all", role_key],
        "allowed_tool_risk_levels": ["read", "write", "admin"] if role_key in {"owner", "admin"} else ["read", "write"],
        "max_daily_messages": 0 if role_scope == "staff" else 250,
        "max_payment_inr": 0 if role_scope == "staff" else 100000,
    }
    if raw:
        for key in base:
            if key in raw and raw[key] is not None:
                base[key] = raw[key]
    # Guardrail: audience-only roles never modify RAG or delete business records
    if role_scope == "audience":
        base["can_modify_rag"] = False
        base["can_delete_records"] = False
        base["can_manage_roles"] = False
    return base


def _serialize_role(r: TenantRole, default_key: str | None = None) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "tenant_id": str(r.tenant_id) if r.tenant_id else None,
        "role_key": r.role_key,
        "display_name": r.display_name,
        "role_scope": r.role_scope,
        "industry": r.industry,
        "description": r.description,
        "is_default": bool(r.is_default_public or (default_key is not None and r.role_key == default_key and r.role_scope in {"audience", "both"})),
        "is_default_public": bool(r.is_default_public),
        "is_system": bool(r.is_system),
        "is_active": bool(r.is_active),
        "template_public": bool(r.template_public),
        "menu_permissions": r.menu_permissions_json or {},
        "limits": r.limits_json or {},
        "source_template_id": str(r.source_template_id) if r.source_template_id else None,
    }


async def _get_or_create_default_role_key(db: AsyncSession, tenant_id: UUID) -> str:
    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant_id))
    ).scalar_one_or_none()
    return ctrl.default_public_role if ctrl else "customer"


@router.get("")
async def list_tenant_roles(
    scope: str | None = Query(default=None, pattern=r"^(audience|staff|both|all)$"),
    include_inactive: bool = Query(default=True),
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List tenant roles (auto-seeding industry defaults & active public global roles on first access)."""
    assert auth.tenant is not None
    res = await db.execute(
        select(TenantRole).where(TenantRole.tenant_id == auth.tenant.id).order_by(TenantRole.created_at)
    )
    roles = list(res.scalars().all())
    if not roles:
        roles, _ = await seed_roles_for_tenant(
            db,
            tenant_id=auth.tenant.id,
            industry=auth.tenant.industry or "general",
            overwrite_default=False,
        )
        await db.commit()

    default_key = await _get_or_create_default_role_key(db, auth.tenant.id)
    out = []
    for r in roles:
        if not include_inactive and not r.is_active:
            continue
        if scope and scope != "all":
            if scope == "staff" and r.role_scope not in {"staff", "both"}:
                continue
            if scope == "audience" and r.role_scope not in {"audience", "both"}:
                continue
            if scope == "both" and r.role_scope != "both":
                continue
        out.append(_serialize_role(r, default_key))
    return out


@router.get("/global-templates")
async def list_public_global_role_templates(
    industry: str | None = Query(default=None),
    scope: str | None = Query(default=None),
    _auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List Admin-level Public active Global Role Templates curated by Superadmin."""
    await ensure_global_role_templates(db)
    stmt = select(TenantRole).where(
        TenantRole.tenant_id.is_(None),
        TenantRole.template_public.is_(True),
        TenantRole.is_active.is_(True),
    )
    if industry and industry != "all":
        stmt = stmt.where(TenantRole.industry == industry.strip().lower())
    if scope and scope != "all":
        stmt = stmt.where(TenantRole.role_scope == scope.strip().lower())
    rows = (await db.execute(stmt.order_by(TenantRole.role_scope, TenantRole.industry, TenantRole.role_key))).scalars().all()
    return [_serialize_role(r) for r in rows]


@router.post("/global-templates/{template_id}/import", status_code=status.HTTP_201_CREATED)
async def import_global_role_template(
    template_id: UUID,
    auth: AuthContext = Depends(require_permission("roles", "add")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Clone an Admin-level Public Global Role Template into the current tenant."""
    assert auth.tenant is not None
    tpl = (
        await db.execute(
            select(TenantRole).where(
                TenantRole.id == template_id,
                TenantRole.tenant_id.is_(None),
                TenantRole.template_public.is_(True),
                TenantRole.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(status_code=404, detail="Public role template not found")

    dup = (
        await db.execute(
            select(TenantRole).where(
                TenantRole.tenant_id == auth.tenant.id,
                TenantRole.role_key == tpl.role_key,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=409, detail=f"Role '{tpl.role_key}' already exists for this tenant")

    clone = TenantRole(
        tenant_id=auth.tenant.id,
        role_key=tpl.role_key,
        display_name=tpl.display_name,
        role_scope=tpl.role_scope,
        industry=tpl.industry,
        description=tpl.description,
        is_default_public=False,
        is_system=bool(tpl.is_system),
        is_active=True,
        template_public=False,
        menu_permissions_json=dict(tpl.menu_permissions_json or {}),
        limits_json=dict(tpl.limits_json or {}),
        source_template_id=tpl.id,
    )
    db.add(clone)
    await db.commit()
    await db.refresh(clone)
    default_key = await _get_or_create_default_role_key(db, auth.tenant.id)
    return _serialize_role(clone, default_key)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_tenant_role(
    body: CreateRoleRequest,
    auth: AuthContext = Depends(require_permission("roles", "add")),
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
    limits = _normalize_limits(body.role_key, body.role_scope, body.limits)
    perms = _normalize_menu_perms(body.menu_permissions)
    role = TenantRole(
        tenant_id=auth.tenant.id,
        role_key=body.role_key,
        display_name=body.display_name.strip(),
        role_scope=body.role_scope,
        industry=body.industry.strip().lower() or (auth.tenant.industry or "general"),
        description=body.description.strip(),
        is_default_public=bool(body.is_default and body.role_scope in {"audience", "both"}),
        is_active=body.is_active,
        menu_permissions_json=perms,
        limits_json=limits,
    )
    db.add(role)
    if body.is_default and body.role_scope in {"audience", "both"}:
        other_rows = (
            await db.execute(select(TenantRole).where(TenantRole.tenant_id == auth.tenant.id))
        ).scalars().all()
        for r in other_rows:
            if r.role_key != body.role_key:
                r.is_default_public = False
        ctrl = (
            await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == auth.tenant.id))
        ).scalar_one_or_none()
        if ctrl is None:
            ctrl = TenantControlConfig(tenant_id=auth.tenant.id, default_public_role=body.role_key)
            db.add(ctrl)
        else:
            ctrl.default_public_role = body.role_key
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="role.created",
            target_type="tenant_role",
            target_id=body.role_key,
            details_json={"role_scope": body.role_scope, "limits": limits},
        )
    )
    await db.commit()
    await db.refresh(role)
    default_key = await _get_or_create_default_role_key(db, auth.tenant.id)
    return _serialize_role(role, default_key)


@router.patch("/{role_id}")
async def update_tenant_role(
    role_id: UUID,
    body: UpdateRoleRequest,
    auth: AuthContext = Depends(require_permission("roles", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Rename display name, adjust limits/menu permissions, or toggle active status for a tenant role."""
    assert auth.tenant is not None
    role = (
        await db.execute(
            select(TenantRole).where(TenantRole.id == role_id, TenantRole.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=404, detail="Role not found")

    if body.display_name is not None:
        role.display_name = body.display_name.strip()
    if body.role_scope is not None and role.role_key != "owner":
        role.role_scope = body.role_scope
    if body.industry is not None:
        role.industry = body.industry.strip().lower() or "general"
    if body.description is not None:
        role.description = body.description.strip()
    if body.is_active is not None:
        if role.role_key == "owner" and not body.is_active:
            raise HTTPException(status_code=400, detail="Owner role cannot be deactivated")
        role.is_active = body.is_active
    if body.menu_permissions is not None and role.role_key != "owner":
        role.menu_permissions_json = _normalize_menu_perms(body.menu_permissions)
    if body.limits is not None and role.role_key != "owner":
        role.limits_json = _normalize_limits(role.role_key, role.role_scope, body.limits)
    if body.is_default and role.role_scope in {"audience", "both"}:
        other_rows = (
            await db.execute(select(TenantRole).where(TenantRole.tenant_id == auth.tenant.id))
        ).scalars().all()
        for r in other_rows:
            r.is_default_public = r.id == role.id
        ctrl = (
            await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == auth.tenant.id))
        ).scalar_one_or_none()
        if ctrl is None:
            ctrl = TenantControlConfig(tenant_id=auth.tenant.id, default_public_role=role.role_key)
            db.add(ctrl)
        else:
            ctrl.default_public_role = role.role_key

    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="role.updated",
            target_type="tenant_role",
            target_id=str(role.id),
            details_json={"role_key": role.role_key, "display_name": role.display_name, "limits": role.limits_json},
        )
    )
    await db.commit()
    await db.refresh(role)
    default_key = await _get_or_create_default_role_key(db, auth.tenant.id)
    return _serialize_role(role, default_key)


@router.put("/{role_id}/set-default")
async def set_default_tenant_role(
    role_id: UUID,
    auth: AuthContext = Depends(require_permission("roles", "edit")),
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
    if role.role_scope == "staff":
        raise HTTPException(status_code=400, detail="Staff-only roles cannot be public chat default")
    other_rows = (
        await db.execute(select(TenantRole).where(TenantRole.tenant_id == auth.tenant.id))
    ).scalars().all()
    for r in other_rows:
        r.is_default_public = r.id == role.id
    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == auth.tenant.id))
    ).scalar_one_or_none()
    if ctrl is None:
        ctrl = TenantControlConfig(tenant_id=auth.tenant.id, default_public_role=role.role_key)
        db.add(ctrl)
    else:
        ctrl.default_public_role = role.role_key
    await db.commit()
    return {"default_public_role": role.role_key, "display_name": role.display_name}


@router.delete("/{role_id}")
async def delete_tenant_role(
    role_id: UUID,
    auth: AuthContext = Depends(require_permission("roles", "delete")),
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
    if role.role_key == "owner":
        raise HTTPException(status_code=400, detail="System owner role cannot be deleted")
    default_key = await _get_or_create_default_role_key(db, auth.tenant.id)
    if role.is_default_public or (role.role_scope == "audience" and role.role_key == default_key):
        raise HTTPException(
            status_code=400,
            detail="Cannot delete the active default public role. Switch default to another role first.",
        )
    await db.delete(role)
    await db.commit()
    return {"deleted": True, "id": str(role_id)}


@router.post("/seed-industry", status_code=status.HTTP_201_CREATED)
async def seed_industry_roles(
    body: SeedIndustryRolesRequest,
    auth: AuthContext = Depends(require_permission("roles", "add")),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """1-click seed standard active Public roles for an industry."""
    assert auth.tenant is not None
    ind = body.industry.strip().lower()
    if ind not in GLOBAL_INDUSTRY_ROLE_SPECS:
        raise HTTPException(status_code=400, detail=f"Unsupported industry '{body.industry}'")

    await ensure_global_role_templates(db)
    global_audience = (
        await db.execute(
            select(TenantRole).where(
                TenantRole.tenant_id.is_(None),
                TenantRole.role_scope == "audience",
                TenantRole.industry == ind,
                TenantRole.template_public.is_(True),
                TenantRole.is_active.is_(True),
            )
        )
    ).scalars().all()

    existing = {
        r.role_key: r
        for r in (
            await db.execute(select(TenantRole).where(TenantRole.tenant_id == auth.tenant.id))
        )
        .scalars()
        .all()
    }
    created: list[dict[str, Any]] = []
    default_key: str | None = None
    for tpl in global_audience:
        if tpl.is_default_public:
            default_key = tpl.role_key
        if tpl.role_key in existing:
            r = existing[tpl.role_key]
            created.append({"id": str(r.id), "role_key": r.role_key, "display_name": r.display_name})
            continue
        r = TenantRole(
            tenant_id=auth.tenant.id,
            role_key=tpl.role_key,
            display_name=tpl.display_name,
            role_scope="audience",
            industry=ind,
            description=tpl.description,
            is_default_public=bool(tpl.is_default_public),
            is_system=bool(tpl.is_system),
            is_active=True,
            menu_permissions_json={},
            limits_json=dict(tpl.limits_json or default_audience_limits(tpl.role_key)),
            source_template_id=tpl.id,
        )
        db.add(r)
        await db.flush()
        created.append({"id": str(r.id), "role_key": r.role_key, "display_name": r.display_name})

    if default_key:
        ctrl = (
            await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == auth.tenant.id))
        ).scalar_one_or_none()
        if ctrl is not None:
            ctrl.default_public_role = default_key
    await db.commit()
    return created


# --- Superadmin Global Role Catalog Endpoints (Admin-level Public vs Private) ---


@router.get("/admin/global-templates")
async def list_admin_global_role_templates(
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Superadmin view of ALL Global Role Templates (Public + Private, Active + Inactive)."""
    await ensure_global_role_templates(db)
    rows = (
        await db.execute(
            select(TenantRole)
            .where(TenantRole.tenant_id.is_(None))
            .order_by(TenantRole.role_scope, TenantRole.industry, TenantRole.role_key)
        )
    ).scalars().all()
    return [_serialize_role(r) for r in rows]


@router.post("/admin/global-templates", status_code=status.HTTP_201_CREATED)
async def create_admin_global_role_template(
    body: AdminGlobalRoleCreateRequest,
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Superadmin creates a global Role Template and decides whether it is Admin-Public or Private."""
    ind = body.industry.strip().lower() or "general"
    dup = (
        await db.execute(
            select(TenantRole).where(
                TenantRole.tenant_id.is_(None),
                TenantRole.role_key == body.role_key,
                TenantRole.industry == ind,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=409, detail="Global role template already exists for this industry")

    tpl = TenantRole(
        tenant_id=None,
        role_key=body.role_key,
        display_name=body.display_name.strip(),
        role_scope=body.role_scope,
        industry=ind,
        description=body.description.strip(),
        is_default_public=bool(body.is_default_public),
        is_system=False,
        is_active=body.is_active,
        template_public=body.template_public,
        menu_permissions_json=_normalize_menu_perms(body.menu_permissions),
        limits_json=_normalize_limits(body.role_key, body.role_scope, body.limits),
    )
    db.add(tpl)
    await db.commit()
    await db.refresh(tpl)
    return _serialize_role(tpl)


@router.patch("/admin/global-templates/{template_id}")
async def update_admin_global_role_template(
    template_id: UUID,
    body: AdminGlobalRolePatchRequest,
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Superadmin toggles template_public (Admin-level Public/Private), active status, or limits."""
    tpl = (
        await db.execute(
            select(TenantRole).where(TenantRole.id == template_id, TenantRole.tenant_id.is_(None))
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(status_code=404, detail="Global role template not found")

    if body.display_name is not None:
        tpl.display_name = body.display_name.strip()
    if body.description is not None:
        tpl.description = body.description.strip()
    if body.role_scope is not None:
        tpl.role_scope = body.role_scope
    if body.industry is not None:
        tpl.industry = body.industry.strip().lower() or "general"
    if body.is_default_public is not None:
        tpl.is_default_public = body.is_default_public
    if body.is_active is not None:
        tpl.is_active = body.is_active
    if body.template_public is not None:
        tpl.template_public = body.template_public
    if body.menu_permissions is not None:
        tpl.menu_permissions_json = _normalize_menu_perms(body.menu_permissions)
    if body.limits is not None:
        tpl.limits_json = _normalize_limits(tpl.role_key, tpl.role_scope, body.limits)

    await db.commit()
    await db.refresh(tpl)
    return _serialize_role(tpl)


@router.delete("/admin/global-templates/{template_id}")
async def delete_admin_global_role_template(
    template_id: UUID,
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tpl = (
        await db.execute(
            select(TenantRole).where(TenantRole.id == template_id, TenantRole.tenant_id.is_(None))
        )
    ).scalar_one_or_none()
    if tpl is None:
        raise HTTPException(status_code=404, detail="Global role template not found")
    if tpl.is_system:
        raise HTTPException(status_code=400, detail="System baseline global role templates cannot be deleted")
    await db.delete(tpl)
    await db.commit()
    return {"deleted": True, "id": str(template_id)}
