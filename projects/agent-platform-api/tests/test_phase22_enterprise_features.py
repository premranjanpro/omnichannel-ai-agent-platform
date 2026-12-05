import hashlib
import hmac
import json

import pytest


def _sign_payload(raw_body: bytes, app_secret: str) -> str:
    digest = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


@pytest.mark.asyncio
async def test_branding_files_voice_stt_and_campaigns(client, monkeypatch) -> None:
    # 1. Register Tenant A & Tenant B
    reg_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Alpha Dental",
            "tenant_slug": "alpha-dental-22",
            "full_name": "Dr Alpha",
            "email": "alpha22@example.com",
            "password": "Password123!",
        },
    )
    assert reg_a.status_code == 201
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    reg_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Beta Clinic",
            "tenant_slug": "beta-clinic-22",
            "full_name": "Dr Beta",
            "email": "beta22@example.com",
            "password": "Password123!",
        },
    )
    assert reg_b.status_code == 201
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    ag = await client.post(
        "/api/v1/agents",
        headers=headers_a,
        json={
            "name": "Alpha Bot",
            "slug": "alpha-bot",
            "industry": "hospital",
            "system_prompt": "You help dental patients.",
            "is_public": True,
        },
    )
    assert ag.status_code == 201
    agent_data = ag.json()
    agent_id = agent_data["id"]
    public_slug = agent_data["public_slug"]

    # 2. White-Label Branding & Public Widget propagation
    brand_patch = await client.patch(
        "/api/v1/tenants/me/branding",
        headers=headers_a,
        json={
            "brand_color": "#0ea5e9",
            "brand_logo_url": "https://cdn.example.com/alpha-logo.png",
            "custom_domain": "chat.alphadental.example.com",
        },
    )
    assert brand_patch.status_code == 200
    assert brand_patch.json()["brand_color"] == "#0ea5e9"

    pub_meta = await client.get(f"/api/v1/public/agents/{public_slug}")
    assert pub_meta.status_code == 200
    assert pub_meta.json()["brand_color"] == "#0ea5e9"
    assert pub_meta.json()["brand_logo_url"] == "https://cdn.example.com/alpha-logo.png"

    # 3. CSV Report Generator + Signed URL Download + Isolation
    csv_res = await client.post(
        "/api/v1/files/generate-csv",
        headers=headers_a,
        json={
            "filename": "appointments_july.csv",
            "headers": ["Patient", "Time"],
            "rows": [["Rohan", "10:00 AM"], ["Meera", "11:30 AM"]],
        },
    )
    assert csv_res.status_code == 201
    file_id = csv_res.json()["file_id"]
    download_url = csv_res.json()["download_url"]

    dl_res = await client.get(download_url)
    assert dl_res.status_code == 200
    assert "Patient,Time" in dl_res.text
    assert "Rohan,10:00 AM" in dl_res.text

    # Tampered token must 401
    bad_dl = await client.get("/api/v1/files/download/invalid.jwt.token")
    assert bad_dl.status_code == 401

    # Cross-tenant signed URL request must 404
    cross_url = await client.get(f"/api/v1/files/{file_id}/signed-url", headers=headers_b)
    assert cross_url.status_code == 404

    # 4. WhatsApp Connect + Audio Voice-Note Auto-STT + Broadcast Campaign
    app_secret = "wa_secret_phase22"
    phone_number_id = "220011223344"
    conn = await client.post(
        "/api/v1/channels/whatsapp/connect",
        headers=headers_a,
        json={
            "agent_id": agent_id,
            "waba_id": "waba_22",
            "phone_number_id": phone_number_id,
            "access_token": "EAAB_mock_token_22",
            "app_secret": app_secret,
            "verify_token": "verify_22",
        },
    )
    assert conn.status_code == 201
    channel_id = conn.json()["channel_id"]
    webhook_url = conn.json()["webhook_url"]

    sent_wa_text: list[str] = []

    async def fake_fetch_media(*, media_id: str, access_token: str) -> bytes:
        return b"OggS_mock_voice_bytes"

    async def fake_transcribe(audio_bytes: bytes, *, mime_type: str = "audio/ogg") -> str:
        return "Hello, I want to book a dental checkup tomorrow"

    async def fake_send_wa_text(*, phone_number_id: str, access_token: str, to_wa_id: str, text: str):
        sent_wa_text.append(text)
        return {"messages": [{"id": "wamid.stt.reply"}]}

    monkeypatch.setattr("app.channels.whatsapp.router.fetch_whatsapp_media_bytes", fake_fetch_media)
    monkeypatch.setattr("app.channels.whatsapp.router.transcribe_whatsapp_audio", fake_transcribe)
    monkeypatch.setattr("app.channels.whatsapp.router.send_whatsapp_text", fake_send_wa_text)

    wa_audio_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": phone_number_id},
                                "contacts": [{"wa_id": "919876543210", "profile": {"name": "Aarav"}}],
                                "messages": [
                                    {
                                        "from": "919876543210",
                                        "id": "wamid.audio.1",
                                        "type": "audio",
                                        "audio": {"id": "media_999", "mime_type": "audio/ogg; codecs=opus"},
                                    }
                                ],
                            }
                        }
                    ]
                }
            ]
        }
    ).encode("utf-8")

    wh_res = await client.post(
        webhook_url,
        content=wa_audio_payload,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": _sign_payload(wa_audio_payload, app_secret),
        },
    )
    assert wh_res.status_code == 200
    assert wh_res.json()["processed_messages"] == 1
    assert len(sent_wa_text) == 1

    # Verify contact preview reflects transcribed voice note
    contacts_res = await client.get("/api/v1/contacts", headers=headers_a)
    assert contacts_res.status_code == 200
    assert any("book a dental checkup" in (c.get("last_message_preview") or "") for c in contacts_res.json())

    # 5. WhatsApp Broadcast Campaign
    tpl_res = await client.post(
        "/api/v1/channels/whatsapp/templates",
        headers=headers_a,
        json={
            "channel_id": channel_id,
            "name": "checkup_reminder",
            "category": "UTILITY",
            "language": "en",
            "body_text": "Reminder: your dental checkup is scheduled!",
        },
    )
    assert tpl_res.status_code == 201
    template_id = tpl_res.json()["id"]

    sent_templates: list[str] = []

    async def fake_send_template(*, phone_number_id: str, access_token: str, to_wa_id: str, template_name: str, **kwargs):
        sent_templates.append(to_wa_id)
        return {"messages": [{"id": f"wamid.tpl.{to_wa_id}"}]}

    monkeypatch.setattr("app.campaigns.router.send_whatsapp_template", fake_send_template)

    camp_res = await client.post(
        "/api/v1/campaigns/whatsapp",
        headers=headers_a,
        json={
            "name": "July Checkup Blast",
            "template_id": template_id,
            "recipients": [{"phone": "+919876543210"}, {"phone": "+919811112222"}],
        },
    )
    assert camp_res.status_code == 201
    assert camp_res.json()["sent_count"] == 2
    assert camp_res.json()["failed_count"] == 0
    assert len(sent_templates) == 2

    camp_list = await client.get("/api/v1/campaigns", headers=headers_a)
    assert camp_list.status_code == 200
    assert len(camp_list.json()) == 1
