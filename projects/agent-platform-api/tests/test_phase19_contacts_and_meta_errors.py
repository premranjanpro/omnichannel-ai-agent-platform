import hashlib
import hmac
import json

import httpx
import pytest


@pytest.mark.asyncio
async def test_conditional_channels_status_contacts_and_meta_error_explainer(
    client, monkeypatch
) -> None:
    # Register tenant
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "CRM Clinic",
            "tenant_slug": "crm-clinic",
            "full_name": "Admin",
            "email": "admin@crmclinic.com",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 1. Before WhatsApp connect -> whatsapp_connected is False
    st0 = await client.get("/api/v1/channels/status", headers=headers)
    assert st0.status_code == 200
    assert st0.json()["whatsapp_connected"] is False

    # Create public agent and chat -> creates web_public contact automatically
    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Clinic Bot", "slug": "clinic-bot", "is_public": True},
    )
    pub_slug = ag.json()["public_slug"]

    await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "What are your fees?", "session_id": "visitor_99"},
    )
    web_contacts = await client.get("/api/v1/contacts?channel=web_public", headers=headers)
    assert web_contacts.status_code == 200
    assert len(web_contacts.json()) == 1
    assert web_contacts.json()[0]["external_id"] == "visitor_99"

    # 2. Connect WhatsApp -> whatsapp_connected becomes True
    app_secret = "wa_crm_secret_123"
    wa_conn = await client.post(
        "/api/v1/channels/whatsapp/connect",
        headers=headers,
        json={
            "agent_id": ag.json()["id"],
            "waba_id": "waba_crm_1",
            "phone_number_id": "555444333",
            "access_token": "EAAG_expired_token",
            "app_secret": app_secret,
            "verify_token": "verify_crm",
        },
    )
    channel_id = wa_conn.json()["channel_id"]

    st1 = await client.get("/api/v1/channels/status", headers=headers)
    assert st1.json()["whatsapp_connected"] is True

    # 3. Test Health with simulated Meta #190 expired token error -> plain-English explanation
    class FakeResp:
        is_success = False
        status_code = 401
        text = "Unauthorized"

        def json(self):
            return {
                "error": {
                    "message": "Session has expired",
                    "code": 190,
                    "error_subcode": 463,
                    "fbtrace_id": "AbCdEf123",
                }
            }

    async def fake_get(self, url, **_kwargs):
        return FakeResp()

    with monkeypatch.context() as m:
        m.setattr(httpx.AsyncClient, "get", fake_get)
        health = await client.post(
            f"/api/v1/channels/whatsapp/{channel_id}/test-health", headers=headers
        )
    assert health.status_code == 200
    assert health.json()["healthy"] is False
    assert health.json()["field"] == "access_token"
    assert "Permanent Token" in health.json()["summary"]

    # 4. Inbound WhatsApp webhook -> auto-creates whatsapp contact
    async def fake_send_wa(**_kwargs):
        return {"messages": [{"id": "wamid.1"}]}

    monkeypatch.setattr("app.channels.whatsapp.router.send_whatsapp_text", fake_send_wa)
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "metadata": {"phone_number_id": "555444333"},
                            "messages": [
                                {
                                    "from": "919876500001",
                                    "id": "wamid.in.1",
                                    "type": "text",
                                    "text": {"body": "Hi from WhatsApp"},
                                }
                            ],
                        }
                    }
                ]
            }
        ]
    }
    raw = json.dumps(payload).encode("utf-8")
    sig = "sha256=" + hmac.new(app_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    await client.post(
        "/webhooks/whatsapp/crm-clinic",
        content=raw,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    )

    wa_contacts = await client.get("/api/v1/contacts?channel=whatsapp", headers=headers)
    assert wa_contacts.status_code == 200
    assert len(wa_contacts.json()) == 1
    assert wa_contacts.json()[0]["phone_e164"] == "919876500001"
