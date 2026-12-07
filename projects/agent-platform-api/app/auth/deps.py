from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import jwt
from app.core.governance import build_menu_permissions, enforce_tenant_governance, extract_client_ip
from app.core.rate_limit import tenant_api_limiter
from app.core.security import decode_access_token
from app.database.models import Tenant, TenantMembership, TenantRole, TenantUsageQuota, User
from app.database.session import get_db, set_tenant_rls_context
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class AuthContext:
    user: User
    tenant: Tenant | None
    role: str | None
    impersonated_by: UUID | None = None
    allowed_menus: list[str] = field(default_factory=lambda: ["*"])
    menu_permissions: dict[str, list[str]] = field(
        default_factory=lambda: {"*": ["read", "add", "edit", "delete"]}
    )
    role_limits: dict[str, Any] = field(default_factory=dict)
    role_display_name: str = ""


async def get_current_auth(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    """Resolve authenticated user and active tenant context from Bearer JWT."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
        )

    from app.core.security import is_access_token_revoked

    if is_access_token_revoked(credentials.credentials):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has been revoked",
        )
    try:
        payload = decode_access_token(credentials.credentials)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        ) from exc

    user_id_raw = payload.get("sub")
    if not user_id_raw:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject")

    user = await db.get(User, UUID(user_id_raw))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive or missing")

    tenant: Tenant | None = None
    role: str | None = payload.get("role")
    tenant_id_raw = payload.get("tenant_id")
    impersonated_by_raw = payload.get("impersonated_by")
    impersonated_by = UUID(impersonated_by_raw) if impersonated_by_raw else None

    allowed_menus: list[str] = ["*"]
    menu_permissions: dict[str, list[str]] = {"*": ["read", "add", "edit", "delete"]}
    role_limits: dict[str, Any] = {}
    role_display_name: str = ""
    client_ip = extract_client_ip(request)
    if tenant_id_raw:
        tenant = await db.get(Tenant, UUID(tenant_id_raw))
        if tenant is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant not found")

        enforce_tenant_governance(
            tenant,
            client_ip=client_ip,
            method=request.method,
            is_superadmin=user.is_superadmin,
            allow_read_only_auth=(request.url.path.endswith("/auth/logout")),
        )

        # Bind RLS context BEFORE querying TenantMembership so default-deny RLS does not block auth lookup
        await set_tenant_rls_context(
            db,
            tenant_id=tenant.id,
            is_superadmin=bool(user.is_superadmin),
        )

        if impersonated_by is None and not user.is_superadmin:
            membership_res = await db.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant.id,
                    TenantMembership.user_id == user.id,
                )
            )
            membership = membership_res.scalar_one_or_none()
            if membership is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User is not a member of this tenant",
                )
            role = membership.role
            t_role = (
                await db.execute(
                    select(TenantRole).where(
                        TenantRole.tenant_id == tenant.id,
                        TenantRole.role_key == role,
                    )
                )
            ).scalar_one_or_none()
            if t_role is not None:
                if not t_role.is_active:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=f"Role '{role}' is deactivated by tenant administrator",
                    )
                role_limits = dict(t_role.limits_json or {})
                role_display_name = t_role.display_name or role

            raw_role_perms = (dict(t_role.menu_permissions_json or {}) if t_role else {})
            explicit_member_perms = dict(membership.menu_permissions_json or {}) or None
            if explicit_member_perms is None and raw_role_perms:
                explicit_member_perms = raw_role_perms

            if role == "owner":
                allowed_menus = ["*"]
            elif membership.allowed_menus_json and membership.allowed_menus_json != ["*"]:
                allowed_menus = list(membership.allowed_menus_json)
            elif explicit_member_perms and "*" not in explicit_member_perms:
                allowed_menus = list(explicit_member_perms.keys())
            else:
                allowed_menus = list(membership.allowed_menus_json or ["*"])

            menu_permissions = build_menu_permissions(
                role=role,
                allowed_menus=allowed_menus,
                explicit_perms=explicit_member_perms,
            )

            # Enforce role ceiling: if TenantRole defines explicit limits, strip exceeding actions
            if role != "owner" and t_role is not None:
                if role_limits.get("can_delete_records") is False:
                    menu_permissions = {
                        k: [a for a in acts if a != "delete"]
                        for k, acts in menu_permissions.items()
                    }
                if role_limits.get("can_modify_rag") is False and "rag" in menu_permissions:
                    menu_permissions["rag"] = [a for a in menu_permissions["rag"] if a == "read"]

    request.state.audit_tenant_id = tenant.id if tenant else None
    request.state.audit_user_id = user.id
    request.state.audit_user_email = user.email

    return AuthContext(
        user=user,
        tenant=tenant,
        role=role,
        impersonated_by=impersonated_by,
        allowed_menus=allowed_menus,
        menu_permissions=menu_permissions,
        role_limits=role_limits,
        role_display_name=role_display_name,
    )


async def require_tenant(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    """Require an active tenant context and enforce per-tenant API hit rate limits."""
    if auth.tenant is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant context required. Login with tenant or impersonate a tenant.",
        )
    q_res = await db.execute(
        select(TenantUsageQuota.api_rpm_limit).where(TenantUsageQuota.tenant_id == auth.tenant.id)
    )
    rpm_limit = q_res.scalar_one_or_none() or 120
    if not tenant_api_limiter.allow_with_limit(f"tenant_api:{auth.tenant.id}", int(rpm_limit)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Tenant API rate limit exceeded ({rpm_limit} requests/min)",
        )
    await set_tenant_rls_context(
        db,
        tenant_id=auth.tenant.id,
        is_superadmin=bool(auth.user.is_superadmin),
    )
    return auth


async def require_superadmin(
    auth: AuthContext = Depends(get_current_auth),
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    """Restrict endpoint to platform superuser (premranjan.pro@gmail.com)."""
    if not auth.user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform superadmin access required",
        )
    await set_tenant_rls_context(db, tenant_id=None, is_superadmin=True)
    return auth


def require_permission(menu_key: str, action: str = "read"):
    """Enforce per-menu granular action permission (`read`, `add`, `edit`, or `delete`) + role limits."""

    async def _dependency(auth: AuthContext = Depends(require_tenant)) -> AuthContext:
        if auth.user.is_superadmin or auth.role == "owner":
            return auth
        limits = auth.role_limits or {}
        if action == "delete" and limits.get("can_delete_records") is False:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Role limit: record deletion is disabled for this role",
            )
        if menu_key == "rag" and action in {"add", "edit", "delete"} and limits.get("can_modify_rag") is False:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Role limit: RAG knowledge modification is disabled for this role",
            )
        if menu_key == "roles" and action in {"add", "edit", "delete"} and limits.get("can_manage_roles") is False:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Role limit: role management is disabled for this role",
            )

        perms = auth.menu_permissions or {}
        if "*" in perms:
            actions = perms["*"]
            if action in actions or "*" in actions:
                return auth
        if menu_key in perms and (action in perms[menu_key] or "*" in perms[menu_key]):
            return auth
        # Backward compatibility if only allowed_menus was populated
        if not perms and ("*" in (auth.allowed_menus or []) or menu_key in (auth.allowed_menus or [])):
            if auth.role == "viewer" and action == "read":
                return auth
            if auth.role != "viewer" and action in {"read", "add", "edit"}:
                return auth
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing permission: {menu_key}:{action}",
        )

    return _dependency


def require_menu(menu_key: str):
    """Enforce that the authenticated tenant user has read access to `menu_key`."""
    return require_permission(menu_key, "read")
