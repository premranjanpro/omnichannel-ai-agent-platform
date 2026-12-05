import re

import pytest

from app.core.mailer import sent_outbox


@pytest.mark.asyncio
async def test_email_verification_password_reset_and_public_voice_call(client) -> None:
    sent_outbox.clear()

    # 1. Register tenant -> verification email dispatched
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Nova Health",
            "tenant_slug": "nova-health-24",
            "full_name": "Dr Nova",
            "email": "nova24@example.com",
            "password": "OldPassword123!",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me_before = await client.get("/api/v1/auth/me", headers=headers)
    assert me_before.status_code == 200
    assert me_before.json()["email_verified"] is False

    verify_mail = next(m for m in sent_outbox if m["to"] == "nova24@example.com")
    m_code = re.search(r"(\d{6})", verify_mail["text"])
    assert m_code is not None

    ver_res = await client.post(
        "/api/v1/auth/verify-email",
        json={"email": "nova24@example.com", "code": m_code.group(1)},
    )
    assert ver_res.status_code == 200
    assert ver_res.json()["email_verified"] is True

    me_after = await client.get("/api/v1/auth/me", headers=headers)
    assert me_after.json()["email_verified"] is True

    # 2. Forgot password + Reset password
    sent_outbox.clear()
    fp = await client.post("/api/v1/auth/forgot-password", json={"email": "nova24@example.com"})
    assert fp.status_code == 200

    reset_mail = next(m for m in sent_outbox if m["to"] == "nova24@example.com")
    r_code = re.search(r"(\d{6})", reset_mail["text"])
    assert r_code is not None

    rp = await client.post(
        "/api/v1/auth/reset-password",
        json={
            "email": "nova24@example.com",
            "code": r_code.group(1),
            "new_password": "NewPassword456!",
        },
    )
    assert rp.status_code == 200

    # Old password fails, new password succeeds
    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "nova24@example.com", "password": "OldPassword123!"},
    )
    assert bad_login.status_code == 401
    good_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "nova24@example.com", "password": "NewPassword456!"},
    )
    assert good_login.status_code == 200

    # 3. Public Web Voice Call (browser_voice mode without needing LiveKit keys)
    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Nova Voice Bot", "slug": "nova-voice", "is_public": True},
    )
    assert ag.status_code == 201
    public_slug = ag.json()["public_slug"]

    c_start = await client.post(
        f"/api/v1/public/agents/{public_slug}/call/start",
        json={"session_id": "web_visitor_24"},
    )
    assert c_start.status_code == 200
    assert c_start.json()["mode"] == "browser_voice"

    c_turn = await client.post(
        f"/api/v1/public/agents/{public_slug}/call/turn",
        json={"transcript": "What are your clinic timings?", "session_id": "web_visitor_24"},
    )
    assert c_turn.status_code == 200
    assert c_turn.json()["reply_text"]

    c_end = await client.post(
        f"/api/v1/public/agents/{public_slug}/call/end",
        json={"duration_seconds": 42, "transcript_summary": "Asked clinic timings."},
    )
    assert c_end.status_code == 200
    assert c_end.json()["status"] == "completed"
