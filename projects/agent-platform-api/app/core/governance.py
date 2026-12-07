import ipaddress
from datetime import UTC, datetime
from typing import Any

from app.database.models import Tenant
from fastapi import HTTPException, Request, status

SENSITIVE_KEYS = {
    "password",
    "new_password",
    "current_password",
    "password_hash",
    "api_key",
    "access_token",
    "refresh_token",
    "token",
    "secret",
    "client_secret",
    "otp",
    "credentials",
    "encrypted_blob",
}


def extract_client_ip(request: Request) -> str:
    """Extract real client IP from X-Forwarded-For, X-Real-IP, or request.client."""
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    xri = request.headers.get("x-real-ip", "").strip()
    if xri:
        return xri
    if request.client and request.client.host:
        return request.client.host
    return "127.0.0.1"


def ip_matches_list(client_ip: str, rules: list[str] | None) -> bool:
    """Check if client_ip matches any exact IP or CIDR network in rules."""
    if not rules:
        return False
    try:
        addr = ipaddress.ip_address(client_ip.strip())
    except ValueError:
        return client_ip.strip() in [r.strip() for r in rules]

    for raw in rules:
        rule = (raw or "").strip()
        if not rule:
            continue
        try:
            if "/" in rule:
                if addr in ipaddress.ip_network(rule, strict=False):
                    return True
            else:
                if addr == ipaddress.ip_address(rule):
                    return True
        except ValueError:
            continue
    return False


def enforce_tenant_governance(
    tenant: Tenant,
    *,
    client_ip: str,
    method: str,
    is_superadmin: bool = False,
    allow_read_only_auth: bool = False,
) -> None:
    """Enforce IP allow/block rules, timed blocks, permanent blocks, and read-only mode."""
    if not is_superadmin:
        if ip_matches_list(client_ip, tenant.superadmin_blocked_ips_json):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"IP {client_ip} is blocked by platform administrator",
            )
        if tenant.superadmin_allowed_ips_json and not ip_matches_list(
            client_ip, tenant.superadmin_allowed_ips_json
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"IP {client_ip} is not in platform allowlist for this tenant",
            )
        if ip_matches_list(client_ip, tenant.blocked_ips_json):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"IP {client_ip} is blocked by tenant policy",
            )
        if tenant.allowed_ips_json and not ip_matches_list(client_ip, tenant.allowed_ips_json):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"IP {client_ip} is not in tenant allowlist",
            )

        if tenant.blocked_until is not None:
            now = datetime.now(UTC)
            bu = tenant.blocked_until
            if bu.tzinfo is None:
                bu = bu.replace(tzinfo=UTC)
            if bu > now:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Tenant is temporarily blocked until {bu.isoformat()}",
                )

        if tenant.status in {"blocked", "suspended"}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Tenant is {tenant.status}",
            )

        if (
            tenant.status == "read_only"
            and not allow_read_only_auth
            and method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tenant is in read-only mode; write operations are disabled",
            )


def mask_sensitive_payload(data: Any, *, depth: int = 0) -> Any:
    """Recursively mask passwords, API keys, tokens, and secrets for safe audit logging."""
    if depth > 6:
        return "..."
    if isinstance(data, dict):
        out: dict[str, Any] = {}
        for k, v in list(data.items())[:40]:
            kl = str(k).lower()
            if any(s in kl for s in SENSITIVE_KEYS):
                out[str(k)] = "***MASKED***"
            else:
                out[str(k)] = mask_sensitive_payload(v, depth=depth + 1)
        return out
    if isinstance(data, list):
        return [mask_sensitive_payload(x, depth=depth + 1) for x in data[:25]]
    if isinstance(data, str) and len(data) > 600:
        return data[:600] + "...[truncated]"
    return data


def build_menu_permissions(
    *,
    role: str,
    allowed_menus: list[str] | None = None,
    explicit_perms: dict[str, list[str]] | None = None,
) -> dict[str, list[str]]:
    """Resolve normalized {menu_key: [read, add, edit, delete]} permissions map."""
    if explicit_perms:
        normalized: dict[str, list[str]] = {}
        for k, actions in explicit_perms.items():
            clean = [a for a in actions if a in {"read", "add", "edit", "delete"}]
            if clean:
                normalized[str(k)] = sorted(set(clean))
        if normalized:
            return normalized

    if role == "owner":
        return {"*": ["read", "add", "edit", "delete"]}

    menus = allowed_menus or ["*"]
    if role == "viewer":
        default_actions = ["read"]
    elif role == "admin":
        default_actions = ["read", "add", "edit", "delete"]
    else:
        default_actions = ["read", "add", "edit"]
    return {m: list(default_actions) for m in menus}
