import pytest

from app.channels.public.customer_auth import customer_otp_store


@pytest.mark.asyncio
async def test_public_customer_otp_auth_cross_tenant_and_ui_cards(client) -> None:
    customer_otp_store.reset()

    # Register Tenant A & Tenant B
    reg_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Clinic A",
            "tenant_slug": "clinic-a",
            "full_name": "Admin A",
            "email": "a@clinica.com",
            "password": "Password123!",
        },
    )
    h_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    reg_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Clinic B",
            "tenant_slug": "clinic-b",
            "full_name": "Admin B",
            "email": "b@clinicb.com",
            "password": "Password123!",
        },
    )
    h_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    ag_a = await client.post(
        "/api/v1/agents",
        headers=h_a,
        json={"name": "Bot A", "slug": "bot-a", "is_public": True, "allowed_tool_names": ["google-calendar:*"]},
    )
    slug_a = ag_a.json()["public_slug"]

    ag_b = await client.post(
        "/api/v1/agents",
        headers=h_b,
        json={"name": "Bot B", "slug": "bot-b", "is_public": True},
    )
    slug_b = ag_b.json()["public_slug"]

    # Install Google Calendar on Tenant A
    await client.post(
        "/api/v1/plugins/google-calendar/install",
        headers=h_a,
        json={"credentials": {"access_token": "mock_gcal_a", "calendar_id": "primary"}},
    )

    # 1. Public metadata includes quick_replies
    meta = await client.get(f"/api/v1/public/agents/{slug_a}")
    assert meta.status_code == 200
    assert len(meta.json()["quick_replies"]) >= 2

    # 2. Send OTP -> reject wrong OTP -> verify valid OTP
    otp_send = await client.post(
        f"/api/v1/public/auth/{slug_a}/send-otp",
        json={"identifier": "+919876543210"},
    )
    assert otp_send.status_code == 200
    dev_otp = otp_send.json()["dev_otp"]

    bad_ver = await client.post(
        f"/api/v1/public/auth/{slug_a}/verify-otp",
        json={"identifier": "+919876543210", "otp": "000000"},
    )
    assert bad_ver.status_code == 401

    ok_ver = await client.post(
        f"/api/v1/public/auth/{slug_a}/verify-otp",
        json={"identifier": "+919876543210", "otp": dev_otp},
    )
    assert ok_ver.status_code == 200
    cust_token = ok_ver.json()["customer_token"]
    assert ok_ver.json()["verified_identifier"] == "+919876543210"

    # 3. Cross-tenant negative test: Tenant A customer token rejected on Tenant B
    cross = await client.post(
        f"/api/v1/public/chat/{slug_b}",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={"message": "Hello"},
    )
    assert cross.status_code == 403

    # 4. Verified customer books appointment -> returns verified_customer + calendar_event ui_card
    chat_ok = await client.post(
        f"/api/v1/public/chat/{slug_a}",
        headers={"Authorization": f"Bearer {cust_token}"},
        json={"message": "Book my appointment tomorrow at 11 AM"},
    )
    assert chat_ok.status_code == 200
    data = chat_ok.json()
    assert data["verified_customer"] == "+919876543210"
    assert len(data["ui_cards"]) == 1
    assert data["ui_cards"][0]["type"] == "calendar_event"
