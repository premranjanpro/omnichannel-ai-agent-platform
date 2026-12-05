from datetime import UTC, datetime
from typing import Any

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.core.vault import encrypt_secret_dict
from app.database.models import AuditLog, SecretVaultEntry, TenantPlugin
from app.database.session import get_db
from app.integrations.google_oauth import (
    build_google_auth_url,
    exchange_google_code,
    verify_google_oauth_state,
)

router = APIRouter(prefix="/api/v1/integrations/google", tags=["google-oauth"])


@router.get("/auth-url")
async def get_google_auth_url(
    auth: AuthContext = Depends(require_tenant),
) -> dict[str, str]:
    """Generate 1-click Google OAuth2 consent URL for Calendar & Gmail."""
    assert auth.tenant is not None
    url = build_google_auth_url(tenant_id=auth.tenant.id, user_id=auth.user.id)
    return {"auth_url": url}


@router.get("/callback")
async def google_oauth_callback(
    code: str = Query(min_length=2),
    state: str = Query(min_length=10),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Handle Google OAuth2 callback, encrypt tokens in Vault, and enable Calendar + Gmail."""
    try:
        tenant_id, user_id = verify_google_oauth_state(state)
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired Google OAuth state",
        ) from exc

    token_data = await exchange_google_code(code)
    access_token = str(token_data.get("access_token") or "")
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Google OAuth did not return an access_token",
        )

    expires_in = int(token_data.get("expires_in", 3600))
    expires_at = datetime.now(UTC).timestamp() + expires_in
    sender_email = str(token_data.get("email") or "connected@gmail.com")

    secret_payload = {
        "access_token": access_token,
        "refresh_token": token_data.get("refresh_token", ""),
        "expires_at": expires_at,
        "calendar_id": "primary",
        "sender_email": sender_email,
    }
    encrypted = encrypt_secret_dict(secret_payload)

    enabled_plugins: list[str] = []
    for plugin_id in ("google-calendar", "gmail"):
        v_res = await db.execute(
            select(SecretVaultEntry).where(
                SecretVaultEntry.tenant_id == tenant_id,
                SecretVaultEntry.scope == "plugin",
                SecretVaultEntry.name == plugin_id,
            )
        )
        vault_entry = v_res.scalar_one_or_none()
        if vault_entry is None:
            vault_entry = SecretVaultEntry(
                tenant_id=tenant_id,
                scope="plugin",
                name=plugin_id,
                encrypted_blob=encrypted,
            )
            db.add(vault_entry)
            await db.flush()
        else:
            vault_entry.encrypted_blob = encrypted

        tp_res = await db.execute(
            select(TenantPlugin).where(
                TenantPlugin.tenant_id == tenant_id,
                TenantPlugin.plugin_id == plugin_id,
            )
        )
        tp = tp_res.scalar_one_or_none()
        if tp is None:
            db.add(
                TenantPlugin(
                    tenant_id=tenant_id,
                    plugin_id=plugin_id,
                    is_enabled=True,
                    config_json={"oauth_connected": True},
                    vault_entry_id=vault_entry.id,
                )
            )
        else:
            tp.is_enabled = True
            tp.vault_entry_id = vault_entry.id
        enabled_plugins.append(plugin_id)

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=user_id,
            action="integration.google_connected",
            target_type="tenant",
            target_id=str(tenant_id),
            details_json={"email": sender_email, "plugins": enabled_plugins},
        )
    )
    await db.commit()
    return {
        "status": "connected",
        "email": sender_email,
        "enabled_plugins": enabled_plugins,
    }
