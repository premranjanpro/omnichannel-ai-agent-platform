import pytest

from app.core.rate_limit import public_chat_limiter


@pytest.mark.asyncio
async def test_public_chat_visibility_and_rate_limiting(client, monkeypatch) -> None:
    public_chat_limiter.reset()

    # Register tenant
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Star Academy",
            "tenant_slug": "star-academy",
            "full_name": "Admin",
            "email": "admin@staracademy.edu",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 1. Private agent is NOT accessible via public URL
    priv_ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Internal Bot", "slug": "internal-bot", "is_public": False},
    )
    priv_slug = priv_ag.json()["public_slug"]
    assert (await client.get(f"/api/v1/public/agents/{priv_slug}")).status_code == 404

    # 2. Public agent IS accessible via /api/v1/public/agents/{slug} & /chat/{slug}
    pub_ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Star Helpdesk",
            "slug": "helpdesk",
            "industry": "school",
            "is_public": True,
        },
    )
    pub_slug = pub_ag.json()["public_slug"]
    assert pub_slug == "star-academy-helpdesk"

    meta = await client.get(f"/api/v1/public/agents/{pub_slug}")
    assert meta.status_code == 200
    assert meta.json()["name"] == "Star Helpdesk"
    assert meta.json()["tenant_name"] == "Star Academy"

    chat = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "What are school hours?", "session_id": "visitor-1"},
    )
    assert chat.status_code == 200
    assert "What are school hours?" in chat.json()["reply"]

    # 3. Rate limiter returns 429 when limit exceeded
    monkeypatch.setattr(public_chat_limiter, "max_requests", 2)
    public_chat_limiter.reset()

    r1 = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Msg 1", "session_id": "flood-user"},
    )
    r2 = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Msg 2", "session_id": "flood-user"},
    )
    r3 = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Msg 3", "session_id": "flood-user"},
    )
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 429
