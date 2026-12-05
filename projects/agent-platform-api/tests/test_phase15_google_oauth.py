from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import pytest
from sqlalchemy import select

from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import SecretVaultEntry
from app.integrations.google_oauth import get_valid_google_credentials


@pytest.mark.asyncio
async def test_google_oauth_connect_and_auto_token_refresh(
    client, test_session_factory, monkeypatch
) -> None:
    async def fake_exchange(code: str):
        return {
            "access_token": f"mock_initial_access_{code}",
            "refresh_token": "mock_refresh_token_xyz",
            "expires_in": 3600,
            "email": "clinic@gmail.com",
        }

    async def fake_refresh(refresh_token: str):
        return {
            "access_token": f"mock_refreshed_from_{refresh_token}",
            "expires_in": 3600,
        }

    monkeypatch.setattr("app.integrations.router.exchange_google_code", fake_exchange)
    monkeypatch.setattr("app.integrations.google_oauth.refresh_google_access_token", fake_refresh)

    # 1. Register tenant
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "OAuth Clinic",
            "tenant_slug": "oauth-clinic",
            "full_name": "Owner",
            "email": "owner@oauthclinic.com",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    # 2. Get 1-click Google auth URL
    auth_res = await client.get("/api/v1/integrations/google/auth-url", headers=headers)
    assert auth_res.status_code == 200
    auth_url = auth_res.json()["auth_url"]
    state = parse_qs(urlparse(auth_url).query)["state"][0]

    # Tampered state rejected
    bad_cb = await client.get(
        "/api/v1/integrations/google/callback",
        params={"code": "abc123", "state": "tampered.state.token"},
    )
    assert bad_cb.status_code == 400

    # 3. Valid OAuth callback connects both google-calendar and gmail
    ok_cb = await client.get(
        "/api/v1/integrations/google/callback",
        params={"code": "google_code_999", "state": state},
    )
    assert ok_cb.status_code == 200
    assert ok_cb.json()["status"] == "connected"
    assert ok_cb.json()["email"] == "clinic@gmail.com"
    assert set(ok_cb.json()["enabled_plugins"]) == {"google-calendar", "gmail"}

    # 4. Simulate expired token -> get_valid_google_credentials auto-refreshes & updates Vault
    async with test_session_factory() as session:
        v_entry = (
            await session.execute(
                select(SecretVaultEntry).where(
                    SecretVaultEntry.tenant_id == tenant_id,
                    SecretVaultEntry.name == "google-calendar",
                )
            )
        ).scalar_one()

        creds = decrypt_secret_dict(v_entry.encrypted_blob)
        creds["expires_at"] = datetime.now(UTC).timestamp() - 120  # expired 2 mins ago
        v_entry.encrypted_blob = encrypt_secret_dict(creds)
        await session.commit()

        fresh = await get_valid_google_credentials(session, v_entry)
        assert fresh["access_token"] == "mock_refreshed_from_mock_refresh_token_xyz"
