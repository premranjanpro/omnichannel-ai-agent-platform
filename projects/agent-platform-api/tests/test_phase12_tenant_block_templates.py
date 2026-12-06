import pytest

from app.core.config import get_settings


@pytest.mark.asyncio
async def test_tenant_block_silent_login_exit_and_meta_templates(client, monkeypatch) -> None:
    sent_templates: list[dict] = []

    async def fake_send_tpl(**kwargs):
        sent_templates.append(kwargs)
        return {"messages": [{"id": "wamid.tpl.001"}]}

    monkeypatch.setattr("app.channels.whatsapp.router.send_whatsapp_template", fake_send_tpl)
    settings = get_settings()

    # 1. Register tenant
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Template School",
            "tenant_slug": "tpl-school",
            "full_name": "Admin",
            "email": "admin@tplschool.edu",
            "password": "Password123!",
        },
    )
    t_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = reg.json()["tenant_id"]

    # Create agent + connect WhatsApp + create & send Tenant's own Meta Template
    ag = await client.post(
        "/api/v1/agents",
        headers=t_headers,
        json={"name": "WA Bot", "slug": "wa-bot"},
    )
    wa_conn = await client.post(
        "/api/v1/channels/whatsapp/connect",
        headers=t_headers,
        json={
            "agent_id": ag.json()["id"],
            "waba_id": "waba_tpl_1",
            "phone_number_id": "777888999",
            "access_token": "EAAG_tenant_token_123",
            "app_secret": "app_secret_12345",
            "verify_token": "verify_12345",
        },
    )
    channel_id = wa_conn.json()["channel_id"]

    tpl_res = await client.post(
        "/api/v1/channels/whatsapp/templates",
        headers=t_headers,
        json={
            "channel_id": channel_id,
            "name": "fee_reminder_v1",
            "category": "UTILITY",
            "language": "en_US",
            "body_text": "Dear Parent, Class 2 fee is due.",
        },
    )
    assert tpl_res.status_code == 201
    assert tpl_res.json()["status"] == "pending"
    tpl_id = tpl_res.json()["id"]

    # Unapproved template cannot be sent until Meta approves
    blocked_send = await client.post(
        f"/api/v1/channels/whatsapp/templates/{tpl_id}/send",
        headers=t_headers,
        json={"to_wa_id": "919998887776"},
    )
    assert blocked_send.status_code == 400

    # Sync approval status from Meta -> now send succeeds
    sync_res = await client.post(
        f"/api/v1/channels/whatsapp/templates/{tpl_id}/sync",
        headers=t_headers,
        json={"provider_status": "approved"},
    )
    assert sync_res.status_code == 200
    assert sync_res.json()["status"] == "approved"

    send_res = await client.post(
        f"/api/v1/channels/whatsapp/templates/{tpl_id}/send",
        headers=t_headers,
        json={"to_wa_id": "919998887776"},
    )
    assert send_res.status_code == 200
    assert sent_templates[0]["template_name"] == "fee_reminder_v1"

    # 2. Superuser login -> Silent Login (impersonate) -> Exit Silent Login -> Block Tenant
    sa_login = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.superadmin_email, "password": settings.superadmin_password},
    )
    sa_headers = {"Authorization": f"Bearer {sa_login.json()['access_token']}"}

    imp = await client.post(f"/api/v1/admin/tenants/{tenant_id}/impersonate", headers=sa_headers)
    assert imp.status_code == 200
    imp_headers = {"Authorization": f"Bearer {imp.json()['access_token']}"}

    me_imp = await client.get("/api/v1/auth/me", headers=imp_headers)
    assert me_imp.json()["impersonated_by"] == sa_login.json()["user_id"]

    exited = await client.post("/api/v1/admin/exit-impersonation", headers=imp_headers)
    assert exited.status_code == 200
    assert exited.json()["tenant_id"] is None

    # Block tenant -> tenant login & API both blocked (403)
    blk = await client.patch(
        f"/api/v1/admin/tenants/{tenant_id}/status",
        headers=sa_headers,
        json={"status": "suspended"},
    )
    assert blk.status_code == 200

    blocked_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "admin@tplschool.edu", "password": "Password123!"},
    )
    assert blocked_login.status_code == 403
