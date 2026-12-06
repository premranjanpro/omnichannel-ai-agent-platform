from uuid import uuid4

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_agent_channel_map_endpoint(client: AsyncClient):
    email = f"ch_{uuid4().hex[:8]}@example.com"
    slug = f"ch-{uuid4().hex[:8]}"
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": "Channel Owner",
            "tenant_name": "Channel Biz",
            "tenant_slug": slug,
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Public Bot", "slug": "pub-bot", "is_public": True},
    )
    assert ag.status_code == 201

    cmap = await client.get("/api/v1/agents/channel-map", headers=headers)
    assert cmap.status_code == 200
    rows = cmap.json()
    assert len(rows) == 1
    assert rows[0]["web_chat"]["enabled"] is True
    assert rows[0]["web_chat"]["path"] == f"/chat/{slug}-pub-bot"
    assert rows[0]["whatsapp"] == []
    assert rows[0]["voice"] == []
