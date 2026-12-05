from uuid import UUID

import pytest


@pytest.mark.asyncio
async def test_embedded_signup_shadow_replay_and_billing_webhook(client, monkeypatch) -> None:
    async def fake_exchange(*, code: str, app_id: str, app_secret: str):
        return {"access_token": f"EAAG_exchanged_{code}"}

    from app.core.config import Settings

    monkeypatch.setattr(
        "app.channels.whatsapp.router.get_settings",
        lambda: Settings(meta_app_id="test_meta_app_id", meta_app_secret="test_meta_app_secret"),
    )
    monkeypatch.setattr(
        "app.channels.whatsapp.router.exchange_embedded_signup_code", fake_exchange
    )

    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Growth Co",
            "tenant_slug": "growth-co",
            "full_name": "Founder",
            "email": "founder@growthco.com",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = reg.json()["tenant_id"]

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Growth Bot", "slug": "growth-bot", "is_public": True},
    )
    agent_id = ag.json()["id"]

    # 1. 1-Click Embedded Signup WhatsApp connect
    emb = await client.post(
        "/api/v1/channels/whatsapp/embedded-signup",
        headers=headers,
        json={
            "agent_id": agent_id,
            "code": "oauth_code_abc123",
            "waba_id": "waba_growth_1",
            "phone_number_id": "9988776655",
        },
    )
    assert emb.status_code == 201
    assert emb.json()["webhook_url"] == "/webhooks/whatsapp/growth-co"

    # 2. Seed a chat message then run Shadow Replay against candidate prompt
    await client.post(
        f"/api/v1/agents/{agent_id}/chat",
        headers=headers,
        json={"message": "Tell me about pricing"},
    )
    replay = await client.post(
        "/api/v1/ops/shadow-replay",
        headers=headers,
        json={
            "agent_id": agent_id,
            "candidate_system_prompt": "You are a concise pricing expert.",
            "limit": 5,
        },
    )
    assert replay.status_code == 200
    assert replay.json()["replayed_count"] >= 1
    assert len(replay.json()["results"][0]["candidate_reply"]) > 0

    # 3. Billing Webhook updates tenant plan & quota
    bill = await client.post(
        "/api/v1/ops/billing/webhook",
        json={
            "tenant_id": tenant_id,
            "plan": "pro",
            "monthly_token_limit": 5_000_000,
            "voice_minutes_limit": 1200,
            "event_id": "evt_rzp_001",
        },
    )
    assert bill.status_code == 200
    assert bill.json()["plan"] == "pro"

    usage = await client.get("/api/v1/ops/usage", headers=headers)
    assert usage.status_code == 200
    assert usage.json()["monthly_token_limit"] == 5_000_000
