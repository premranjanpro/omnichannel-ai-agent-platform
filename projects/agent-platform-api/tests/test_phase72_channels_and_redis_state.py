import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.core.redis_client import set_redis_clients_for_test
from app.database.models import WhatsAppSession
from app.tools.executor import is_http_circuit_open, record_http_circuit_outcome


@pytest.mark.asyncio
async def test_whatsapp_meta_submit_webhook_status_and_24h_fallback(
    client: AsyncClient, monkeypatch, test_session_factory
):
    sent_texts: list[dict] = []
    sent_templates: list[dict] = []

    async def fake_create_meta(**kwargs):
        return {"id": "meta_tpl_999", "status": "PENDING"}

    async def fake_send_text(**kwargs):
        sent_texts.append(kwargs)
        return {"messages": [{"id": "wamid.text.1"}]}

    async def fake_send_tpl(**kwargs):
        sent_templates.append(kwargs)
        return {"messages": [{"id": "wamid.tpl.1"}]}

    monkeypatch.setattr("app.channels.whatsapp.router.create_whatsapp_template_on_meta", fake_create_meta)
    monkeypatch.setattr("app.channels.whatsapp.router.send_whatsapp_text", fake_send_text)
    monkeypatch.setattr("app.channels.whatsapp.router.send_whatsapp_template", fake_send_tpl)

    slug = f"p72-{uuid4().hex[:6]}"
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Phase72 WA Co",
            "tenant_slug": slug,
            "full_name": "WA Owner",
            "industry": "cab",
            "email": f"p72_{uuid4().hex[:6]}@example.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "WABot", "slug": f"wa-bot-{uuid4().hex[:6]}"},
    )
    assert ag.status_code == 201, ag.text
    agent_id = ag.json()["id"]

    conn = await client.post(
        "/api/v1/channels/whatsapp/connect",
        headers=headers,
        json={
            "agent_id": agent_id,
            "waba_id": "waba_123",
            "phone_number_id": "pn_123",
            "display_phone_number": "+919999999999",
            "access_token": "wa_token_123456",
            "app_secret": "app_secret_12345",
            "verify_token": "verify_12345",
        },
    )
    assert conn.status_code == 201, conn.text
    channel_id = conn.json()["channel_id"]

    # 1. Create template -> pending, then submit to Meta
    tpl_res = await client.post(
        "/api/v1/channels/whatsapp/templates",
        headers=headers,
        json={
            "channel_id": channel_id,
            "name": "booking_alert",
            "category": "UTILITY",
            "language": "en_US",
            "body_text": "Your cab is confirmed.",
        },
    )
    assert tpl_res.status_code == 201
    assert tpl_res.json()["status"] == "pending"
    tpl_id = tpl_res.json()["id"]

    sub = await client.post(f"/api/v1/channels/whatsapp/templates/{tpl_id}/submit", headers=headers)
    assert sub.status_code == 200, sub.text
    assert sub.json()["meta_template_id"] == "meta_tpl_999"
    assert sub.json()["status"] == "pending"

    # 2. Outside 24h window & no approved template -> 400
    no_tpl_send = await client.post(
        "/api/v1/channels/whatsapp/send-message",
        headers=headers,
        json={"channel_id": channel_id, "to_wa_id": "919876543210", "text": "Hello!"},
    )
    assert no_tpl_send.status_code == 400

    # 3. Meta message_template_status_update webhook approves template
    wh_payload = {
        "entry": [
            {
                "changes": [
                    {
                        "field": "message_template_status_update",
                        "value": {
                            "message_template_name": "booking_alert",
                            "event": "APPROVED",
                        },
                    }
                ]
            }
        ]
    }
    wh = await client.post(f"/webhooks/whatsapp/{slug}", json=wh_payload)
    assert wh.status_code == 200, wh.text
    assert wh.json()["processed_messages"] == 1

    # 4. Outside 24h window now falls back to approved template
    fb_send = await client.post(
        "/api/v1/channels/whatsapp/send-message",
        headers=headers,
        json={"channel_id": channel_id, "to_wa_id": "919876543210", "text": "Hello!"},
    )
    assert fb_send.status_code == 200, fb_send.text
    assert fb_send.json()["mode"] == "template_fallback"
    assert fb_send.json()["template_name"] == "booking_alert"
    assert len(sent_templates) == 1

    # 5. Inside 24h window -> sends free-form text
    async with test_session_factory() as db:
        from uuid import UUID
        db.add(
            WhatsAppSession(
                tenant_id=UUID(reg.json()["tenant_id"]),
                channel_id=UUID(channel_id),
                customer_wa_id="919876543210",
                last_inbound_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
        await db.commit()

    ff_send = await client.post(
        "/api/v1/channels/whatsapp/send-message",
        headers=headers,
        json={"channel_id": channel_id, "to_wa_id": "919876543210", "text": "Your driver is arriving!"},
    )
    assert ff_send.status_code == 200, ff_send.text
    assert ff_send.json()["mode"] == "free_form"
    assert len(sent_texts) == 1


def test_redis_backed_http_circuit_breaker():
    class _FakeSyncRedis:
        def __init__(self):
            self.store: dict[str, int] = {}

        def get(self, k: str):
            return self.store.get(k)

        def incr(self, k: str) -> int:
            self.store[k] = self.store.get(k, 0) + 1
            return self.store[k]

        def expire(self, k: str, ttl: int) -> None:
            pass

        def delete(self, k: str) -> None:
            self.store.pop(k, None)

    fake = _FakeSyncRedis()
    set_redis_clients_for_test(sync_client=fake)
    try:
        cid = f"conn-{uuid4().hex[:6]}"
        assert is_http_circuit_open(cid, threshold=3) is False
        record_http_circuit_outcome(cid, success=False)
        record_http_circuit_outcome(cid, success=False)
        assert is_http_circuit_open(cid, threshold=3) is False
        record_http_circuit_outcome(cid, success=False)
        assert is_http_circuit_open(cid, threshold=3) is True
        record_http_circuit_outcome(cid, success=True)
        assert is_http_circuit_open(cid, threshold=3) is False
    finally:
        set_redis_clients_for_test(sync_client=None)
