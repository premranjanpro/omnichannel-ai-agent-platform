import pytest


@pytest.mark.asyncio
async def test_dynamic_calendar_and_gmail_multi_action_loop(client) -> None:
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Dynamic Org",
            "tenant_slug": "dynamic-org",
            "full_name": "Manager",
            "email": "mgr@dynamicorg.com",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Dynamic Assistant", "slug": "dyn-bot", "is_public": True, "allowed_tool_names": ["google-calendar:*", "gmail:*"]},
    )
    pub_slug = ag.json()["public_slug"]

    # Install Google Calendar + Gmail for this tenant
    assert (
        await client.post(
            "/api/v1/plugins/google-calendar/install",
            headers=headers,
            json={"credentials": {"access_token": "mock_dyn_gcal", "calendar_id": "school_cal"}},
        )
    ).status_code == 201

    assert (
        await client.post(
            "/api/v1/plugins/gmail/install",
            headers=headers,
            json={"credentials": {"access_token": "mock_dyn_gmail", "sender_email": "mgr@dynamicorg.com"}},
        )
    ).status_code == 201

    # 1. Calendar: List events
    r_list = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Show my upcoming calendar events", "session_id": "s1"},
    )
    assert r_list.status_code == 200
    assert r_list.json()["actions_performed"][0]["tool_name"] == "list_events"

    # 2. Calendar: Reschedule event
    r_resched = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Reschedule gcal_evt_101 to tomorrow 3 PM", "session_id": "s1"},
    )
    assert r_resched.status_code == 200
    assert r_resched.json()["actions_performed"][0]["tool_name"] == "reschedule_event"
    assert r_resched.json()["actions_performed"][0]["result"]["status"] == "rescheduled"

    # 3. Calendar: Cancel event
    r_cancel = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Cancel event gcal_evt_101", "session_id": "s1"},
    )
    assert r_cancel.status_code == 200
    assert r_cancel.json()["actions_performed"][0]["tool_name"] == "cancel_event"
    assert r_cancel.json()["actions_performed"][0]["result"]["status"] == "cancelled"

    # 4. Gmail: Search emails
    r_search = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Search my Gmail inbox for fee receipt", "session_id": "s1"},
    )
    assert r_search.status_code == 200
    assert r_search.json()["actions_performed"][0]["tool_name"] == "search_emails"

    # 5. Gmail: Create draft
    r_draft = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Draft an email to parent@example.com about PTM", "session_id": "s1"},
    )
    assert r_draft.status_code == 200
    assert r_draft.json()["actions_performed"][0]["tool_name"] == "create_gmail_draft"
    assert r_draft.json()["actions_performed"][0]["result"]["status"] == "draft_created"

    # 6. Gmail: Send email
    r_send = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Send an email to parent@example.com confirming admission", "session_id": "s1"},
    )
    assert r_send.status_code == 200
    assert r_send.json()["actions_performed"][0]["tool_name"] == "send_gmail"
    assert r_send.json()["actions_performed"][0]["result"]["status"] == "sent"
