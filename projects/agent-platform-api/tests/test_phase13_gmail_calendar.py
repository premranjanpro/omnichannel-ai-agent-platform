import pytest


@pytest.mark.asyncio
async def test_google_calendar_booking_via_chat_and_gmail_plugin(client) -> None:
    # 1. Marketplace lists google-calendar and gmail
    mkt = await client.get("/api/v1/plugins/marketplace")
    assert mkt.status_code == 200
    pids = {p["plugin_id"] for p in mkt.json()}
    assert "google-calendar" in pids
    assert "gmail" in pids

    # 2. Register Tenant A (connects Calendar + Gmail) and Tenant B (no plugins)
    reg_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Care Clinic",
            "tenant_slug": "care-clinic",
            "full_name": "Dr. Verma",
            "email": "verma@careclinic.com",
            "password": "Password123!",
        },
    )
    h_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    reg_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Empty Org",
            "tenant_slug": "empty-org",
            "full_name": "User B",
            "email": "b@emptyorg.com",
            "password": "Password123!",
        },
    )
    h_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    ag_a = await client.post(
        "/api/v1/agents",
        headers=h_a,
        json={"name": "Care Assistant", "slug": "care-bot", "is_public": True, "allowed_tool_names": ["google-calendar:*", "gmail:*"]},
    )
    pub_slug_a = ag_a.json()["public_slug"]

    ag_b = await client.post(
        "/api/v1/agents",
        headers=h_b,
        json={"name": "Empty Bot", "slug": "empty-bot", "is_public": True},
    )
    pub_slug_b = ag_b.json()["public_slug"]

    # 3. Tenant A installs google-calendar and gmail
    inst_cal = await client.post(
        "/api/v1/plugins/google-calendar/install",
        headers=h_a,
        json={"credentials": {"access_token": "mock_gcal_token_a", "calendar_id": "clinic_primary"}},
    )
    assert inst_cal.status_code == 201

    inst_gmail = await client.post(
        "/api/v1/plugins/gmail/install",
        headers=h_a,
        json={"credentials": {"access_token": "mock_gmail_token_a", "sender_email": "verma@careclinic.com"}},
    )
    assert inst_gmail.status_code == 201

    # 4. End-user chats: "Book my appointment tomorrow at 11 AM" -> books on Tenant A's calendar!
    chat_a = await client.post(
        f"/api/v1/public/chat/{pub_slug_a}",
        json={"message": "Please book my appointment tomorrow at 11 AM", "session_id": "patient-1"},
    )
    assert chat_a.status_code == 200
    actions = chat_a.json()["actions_performed"]
    assert len(actions) == 1
    assert actions[0]["plugin_id"] == "google-calendar"
    assert actions[0]["tool_name"] == "book_appointment"
    assert actions[0]["result"]["status"] == "confirmed"
    assert actions[0]["result"]["calendar_id"] == "clinic_primary"

    # 5. Tenant B (no calendar installed) does NOT trigger calendar booking
    chat_b = await client.post(
        f"/api/v1/public/chat/{pub_slug_b}",
        json={"message": "Please book my appointment tomorrow", "session_id": "user-b"},
    )
    assert chat_b.status_code == 200
    assert chat_b.json()["actions_performed"] == []

    # 6. Tenant A executes Gmail send_gmail
    gmail_res = await client.post(
        "/api/v1/plugins/gmail/execute",
        headers=h_a,
        json={
            "tool_name": "send_gmail",
            "arguments": {
                "to_email": "patient@example.com",
                "subject": "Appointment Confirmed",
                "body": "Your slot at 11 AM is confirmed.",
            },
        },
    )
    assert gmail_res.status_code == 200
    assert gmail_res.json()["result"]["status"] == "sent"
    assert gmail_res.json()["result"]["from"] == "verma@careclinic.com"
