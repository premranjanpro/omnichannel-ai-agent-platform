from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import SecretVaultEntry

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
DEFAULT_SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/userinfo.email",
]


def create_google_oauth_state(*, tenant_id: UUID, user_id: UUID) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "purpose": "google_oauth",
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def verify_google_oauth_state(state: str) -> tuple[UUID, UUID]:
    settings = get_settings()
    payload = jwt.decode(state, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    if payload.get("purpose") != "google_oauth":
        raise ValueError("Invalid OAuth state purpose")
    return UUID(payload["tenant_id"]), UUID(payload["user_id"])


def build_google_auth_url(*, tenant_id: UUID, user_id: UUID) -> str:
    settings = get_settings()
    state = create_google_oauth_state(tenant_id=tenant_id, user_id=user_id)
    params = {
        "client_id": settings.google_oauth_client_id or "CONFIGURE_GOOGLE_CLIENT_ID",
        "redirect_uri": settings.google_oauth_redirect_uri,
        "response_type": "code",
        "scope": " ".join(DEFAULT_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


async def exchange_google_code(code: str) -> dict[str, Any]:
    settings = get_settings()
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_oauth_client_id,
                "client_secret": settings.google_oauth_client_secret,
                "redirect_uri": settings.google_oauth_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        resp.raise_for_status()
        tokens = resp.json()

        email = ""
        if tokens.get("access_token"):
            u_resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
            if u_resp.is_success:
                email = str(u_resp.json().get("email") or "")
        return {**tokens, "email": email}


async def refresh_google_access_token(refresh_token: str) -> dict[str, Any]:
    settings = get_settings()
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": settings.google_oauth_client_id,
                "client_secret": settings.google_oauth_client_secret,
                "grant_type": "refresh_token",
            },
        )
        resp.raise_for_status()
        return resp.json()


async def get_valid_google_credentials(
    db: AsyncSession,
    vault_entry: SecretVaultEntry,
) -> dict[str, Any]:
    """Decrypt Google credentials and auto-refresh access_token if expired."""
    creds = decrypt_secret_dict(vault_entry.encrypted_blob)
    expires_at_raw = creds.get("expires_at")
    refresh_tok = creds.get("refresh_token")

    if expires_at_raw and refresh_tok:
        now_ts = datetime.now(UTC).timestamp()
        if float(expires_at_raw) <= now_ts + 60:
            refreshed = await refresh_google_access_token(str(refresh_tok))
            new_access = refreshed.get("access_token")
            if new_access:
                creds["access_token"] = new_access
                expires_in = int(refreshed.get("expires_in", 3600))
                creds["expires_at"] = now_ts + expires_in
                vault_entry.encrypted_blob = encrypt_secret_dict(creds)
                await db.commit()
    return creds
