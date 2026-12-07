from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_tenant
from app.core.correlation import get_correlation_id
from app.core.redaction import redact_value
from app.database.models import AuditLog
from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

ROLE_ACTIONS: dict[str, set[str]] = {
    "owner": {"read", "create", "update", "delete", "execute", "approve", "export", "administer"},
    "admin": {"read", "create", "update", "delete", "execute", "approve", "export", "administer"},
    "manager": {"read", "create", "update", "execute", "approve", "export"},
    "rag_editor": {"read", "create", "update", "execute"},
    "operator": {"read", "create", "update", "execute"},
    "auditor": {"read", "export"},
    "viewer": {"read"},
}

# Map canonical resource actions to menu permission verbs (delete stays strictly separate from edit)
_ACTION_TO_MENU_VERB = {
    "read": "read",
    "export": "read",
    "create": "add",
    "execute": "add",
    "update": "edit",
    "delete": "delete",
    "approve": "edit",
    "administer": "edit",
}


def has_resource_action(
    *,
    role: str | None,
    resource: str,
    action: str,
    is_superadmin: bool = False,
    menu_permissions: dict[str, list[str]] | None = None,
    role_limits: dict[str, Any] | None = None,
) -> bool:
    """Evaluate resource/action RBAC policy independently of frontend menu state."""
    if is_superadmin or role == "owner":
        return True
    limits = role_limits or {}
    if action == "delete" and limits.get("can_delete_records") is False:
        return False
    if resource == "rag" and action in {"create", "add", "update", "edit", "delete"} and limits.get("can_modify_rag") is False:
        return False
    if resource == "roles" and action != "read" and limits.get("can_manage_roles") is False:
        return False

    if menu_permissions and "*" not in menu_permissions:
        verb = _ACTION_TO_MENU_VERB.get(action, action)
        res_perms = menu_permissions.get(resource)
        if res_perms is not None:
            return action in res_perms or verb in res_perms or "*" in res_perms
        return False

    allowed_by_role = ROLE_ACTIONS.get((role or "viewer").lower(), {"read", "create", "update"})
    return action in allowed_by_role


def require_action(resource: str, action: str):
    """FastAPI dependency enforcing backend resource/action RBAC."""

    async def _dependency(auth: AuthContext = Depends(require_tenant)) -> AuthContext:
        if has_resource_action(
            role=auth.role,
            resource=resource,
            action=action,
            is_superadmin=bool(auth.user.is_superadmin),
            menu_permissions=auth.menu_permissions,
            role_limits=auth.role_limits,
        ):
            return auth
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: requires {resource}:{action}",
        )

    return _dependency


async def record_audit_event(
    db: AsyncSession,
    *,
    tenant_id: UUID | None,
    actor_user_id: UUID | None,
    action: str,
    target_type: str,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable, redacted audit event with active correlation ID."""
    safe_details = redact_value(details or {})
    cid = get_correlation_id()
    if cid:
        safe_details["correlation_id"] = cid
    row = AuditLog(
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details_json=safe_details,
    )
    db.add(row)
    await db.flush()
    return row
