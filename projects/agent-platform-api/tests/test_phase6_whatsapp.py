import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest

from app.channels.whatsapp.client import is_within_24h_window


def _sign_payload(raw_body: bytes, app_secret: str) -> str:
    digest = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


@pytest.mark.asyncio
async def test_whatsapp_connect_verify_signature_and_agent_reply(client, monkeypatch) -> None:
    sent_whatsapp: list[dict] = []

    async def fake_send_wa(*, phone_number_id: str, access_token: str, to_wa_id: str, text: str):
        sent_whatsapp.append(
            {
                "phone_number_id": phone_number_id,
                "to": to_wa_id,
                "text": text,
                "has_token": bool(access_token),
            }
        )
        return {"messages": [{"id": "wamid.out.123"}]}

    monkeypatch.setattr("app.channels.whatsapp.router.send_whatsapp_text", fake_send_wa)

    # 1. Register tenant & create agent
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "City Clinic",
            "tenant_slug": "city-clinic",
            "full_name": "Dr. Mehta",
            "email": "dr@cityclinic.com",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Clinic Receptionist",
            "slug": "reception",
            "industry": "hospital",
            "system_prompt": "You are City Clinic Receptionist.",
        },
    )
    agent_id = ag.json()["id"]

    # 2. Connect Meta WhatsApp account
    app_secret = "meta_app_secret_xyz_999"
    verify_token = "verify_city_clinic_2026"
    phone_number_id = "109876543210"
    conn = await client.post(
        "/api/v1/channels/whatsapp/connect",
        headers=headers,
        json={
            "agent_id": agent_id,
            "waba_id": "waba_555666",
            "phone_number_id": phone_number_id,
            "display_phone_number": "+919876543210",
            "access_token": "EAAG_real_meta_token_secret",
            "app_secret": app_secret,
            "verify_token": verify_token,
        },
    )
    assert conn.status_code == 201
    assert conn.json()["webhook_url"] == "/webhooks/whatsapp/city-clinic"

    # 3. Webhook GET verification handshake
    bad_ver = await client.get(
        "/webhooks/whatsapp/city-clinic",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "999"},
    )
    assert bad_ver.status_code == 403

    ok_ver = await client.get(
        "/webhooks/whatsapp/city-clinic",
        params={"hub.mode": "subscribe", "hub.verify_token": verify_token, "hub.challenge": "12345"},
    )
    assert ok_ver.status_code == 200
    assert ok_ver.text == "12345"

    # 4. Inbound WhatsApp webhook payload
    webhook_payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba_555666",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": phone_number_id},
                            "messages": [
                                {
                                    "from": "919111222333",
                                    "id": "wamid.in.001",
                                    "type": "text",
                                    "text": {"body": "What are Dr. Mehta timings?"},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
    raw_bytes = json.dumps(webhook_payload).encode("utf-8")

    # Bad signature rejected
    bad_sig = await client.post(
        "/webhooks/whatsapp/city-clinic",
        content=raw_bytes,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=deadbeef"},
    )
    assert bad_sig.status_code == 401

    # Valid signature succeeds and sends AI reply
    good_sig = _sign_payload(raw_bytes, app_secret)
    ok_hook = await client.post(
        "/webhooks/whatsapp/city-clinic",
        content=raw_bytes,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": good_sig},
    )
    assert ok_hook.status_code == 200
    assert ok_hook.json()["processed_messages"] == 1
    assert len(sent_whatsapp) == 1
    assert sent_whatsapp[0]["to"] == "919111222333"
    assert "What are Dr. Mehta timings?" in sent_whatsapp[0]["text"]

    # Conversation & Q&A logs persisted for tenant
    convs = await client.get("/api/v1/conversations", headers=headers)
    assert convs.status_code == 200
    assert len(convs.json()) == 1
    assert convs.json()[0]["channel"] == "whatsapp"

    # 5. 24-hour window helper check
    now = datetime.now(UTC)
    assert is_within_24h_window(now - timedelta(hours=2), now=now) is True
    assert is_within_24h_window(now - timedelta(hours=25), now=now) is False
