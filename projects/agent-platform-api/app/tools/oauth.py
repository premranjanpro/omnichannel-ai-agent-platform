import time
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import ApiConnection, SecretVaultEntry
from app.tools.ssrf import validate_outbound_url


async def get_valid_oauth2_token(
    db: AsyncSession,
    connection: ApiConnection,
    vault: SecretVaultEntry,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Return a valid OAuth2 access token, refreshing automatically via refresh_token or client_credentials when expired."""
    secrets = decrypt_secret_dict(vault.encrypted_blob)
    token = (secrets.get("access_token") or secrets.get("token") or "").strip()
    expires_at = float(secrets.get("expires_at") or 0)
    token_url = (secrets.get("token_url") or "").strip()

    # Valid & not within 60s expiry window
    if token and (expires_at == 0 or time.time() < (expires_at - 60)):
        return token

    if not token_url:
        return token

    validate_outbound_url(token_url, allow_private_network=connection.allow_private_network)

    form_data: dict[str, Any] = {}
    if secrets.get("refresh_token"):
        form_data = {
            "grant_type": "refresh_token",
            "refresh_token": secrets["refresh_token"],
        }
        if secrets.get("client_id"):
            form_data["client_id"] = secrets["client_id"]
        if secrets.get("client_secret"):
            form_data["client_secret"] = secrets["client_secret"]
    elif secrets.get("client_id") and secrets.get("client_secret"):
        form_data = {
            "grant_type": "client_credentials",
            "client_id": secrets["client_id"],
            "client_secret": secrets["client_secret"],
        }
        if secrets.get("scope"):
            form_data["scope"] = secrets["scope"]
    else:
        return token

    async with httpx.AsyncClient(
        timeout=15.0,
        follow_redirects=False,
        transport=transport,
    ) as client:
        resp = await client.post(token_url, data=form_data)
        resp.raise_for_status()
        payload = resp.json()

    new_token = str(payload.get("access_token") or "").strip()
    if not new_token:
        return token

    expires_in = int(payload.get("expires_in") or 3600)
    secrets["access_token"] = new_token
    secrets["token"] = new_token
    secrets["expires_at"] = str(int(time.time()) + expires_in)
    if payload.get("refresh_token"):
        secrets["refresh_token"] = str(payload["refresh_token"])

    vault.encrypted_blob = encrypt_secret_dict(secrets)
    await db.commit()
    return new_token
