"""Tests for per-tenant Business Email channels, RAG/API notification ownership, and Admin Copilot lead/digest routing."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from app.database.models import (
    Agent,
    AgentScheduleConfig,
    ApiConnection,
    ApiTool,
    Conversation,
    CustomerProfile,
    EmailDeliveryLog,
    LeadRecord,
    Tenant,
    TenantEmailConfig,
)
from app.email.dispatcher import mock_sent_emails
from app.tools.event_hooks import dispatch_api_event_hooks
from app.tools.lifecycle_tools import execute_lifecycle_tool
from app.tools.unified_registry import collect_agent_tools
from httpx import AsyncClient
from sqlalchemy import select


async def _register_owner(client: AsyncClient, email: str, tenant_name: str, industry: str = "cab"):
    slug = f"{tenant_name.lower().replace(' ', '-')}-{uuid4().hex[:6]}"
    res = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": tenant_name,
            "tenant_slug": slug,
            "full_name": "Test Owner",
            "email": email,
            "password": "Password123!",
            "industry": industry,
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["tenant_id"]


@pytest.mark.asyncio
async def test_multi_sender_default_active_invariant_and_test_send(client: AsyncClient):
    headers, _ = await _register_owner(client, "email_rules@demo.in", "Email Rules Co")
    mock_sent_emails.clear()

    # Initially no active default -> setup_required=True
    r0 = await client.get("/api/v1/tenants/me/email-configs", headers=headers)
    assert r0.status_code == 200
    assert r0.json()["has_active_default"] is False
    assert r0.json()["setup_required"] is True

    # Add 1st active config -> auto-promoted to default
    r1 = await client.post(
        "/api/v1/tenants/me/email-configs",
        headers=headers,
        json={
            "label": "Primary Mock",
            "provider": "mock",
            "from_name": "Email Rules Co",
            "from_email": "bookings@rules.in",
            "admin_alert_emails": ["alerts@rules.in"],
            "secret": "secret-1",
            "is_active": True,
        },
    )
    assert r1.status_code == 201, r1.text
    c1 = r1.json()
    assert c1["is_default"] is True
    assert c1["is_active"] is True
    assert c1["has_secret"] is True

    # Cannot deactivate the current default without promoting another
    bad_deact = await client.patch(
        f"/api/v1/tenants/me/email-configs/{c1['id']}",
        headers=headers,
        json={"is_active": False},
    )
    assert bad_deact.status_code == 400
    assert "Default email sender must stay active" in bad_deact.json()["detail"]

    # Add 2nd sender (non-default)
    r2 = await client.post(
        "/api/v1/tenants/me/email-configs",
        headers=headers,
        json={
            "label": "Secondary Mock",
            "provider": "mock",
            "from_name": "Support Desk",
            "from_email": "support@rules.in",
            "is_active": True,
            "is_default": False,
        },
    )
    assert r2.status_code == 201
    c2 = r2.json()
    assert c2["is_default"] is False

    # Promote 2nd sender to default -> 1st demoted and can now be deactivated
    prom = await client.post(
        f"/api/v1/tenants/me/email-configs/{c2['id']}/set-default",
        headers=headers,
    )
    assert prom.status_code == 200
    assert prom.json()["is_default"] is True

    ok_deact = await client.patch(
        f"/api/v1/tenants/me/email-configs/{c1['id']}",
        headers=headers,
        json={"is_active": False},
    )
    assert ok_deact.status_code == 200
    assert ok_deact.json()["is_active"] is False

    # Test send works cleanly against 2nd config
    tst = await client.post(
        f"/api/v1/tenants/me/email-configs/{c2['id']}/test",
        headers=headers,
        json={"to_email": "verify@rules.in"},
    )
    assert tst.status_code == 200
    assert tst.json()["test_result"]["sent"] is True
    assert tst.json()["config"]["verification_status"] == "verified"


@pytest.mark.asyncio
async def test_rag_booking_lifecycle_email_and_allowlist_fix(test_session_factory):
    mock_sent_emails.clear()
    async with test_session_factory() as db:
        tenant = Tenant(name="RAG Clinic", slug=f"ragc-{uuid4().hex[:6]}", industry="clinic")
        db.add(tenant)
        await db.flush()
        agent = Agent(
            tenant_id=tenant.id,
            name="RAG Clinic Desk",
            slug="desk",
            public_slug=f"pub-{uuid4().hex[:6]}",
            industry="clinic",
            system_prompt="Help patients.",
        )
        db.add(agent)
        await db.flush()
        # Even when allowlist restricts plugins, lifecycle tools + RAG fallback must stay available!
        db.add(
            AgentScheduleConfig(
                agent_id=agent.id,
                tenant_id=tenant.id,
                allowed_tool_names_json=["some_non_booking_tool"],
            )
        )
        convo = Conversation(tenant_id=tenant.id, agent_id=agent.id, channel="web_public", external_user_id="+919900001111")
        db.add(convo)
        db.add(
            CustomerProfile(
                tenant_id=tenant.id,
                external_user_id="+919900001111",
                phone="+919900001111",
                email="patient@ragclinic.in",
                display_name="Riya Sen",
                audience_role="patient",
            )
        )
        await db.commit()

        bindings = await collect_agent_tools(db, tenant_id=tenant.id, agent_id=agent.id, audience_role="patient")
        assert "capture_and_analyze_lead" in bindings
        assert "book_appointment_or_service" in bindings

        # 1. Without active default Business Email -> explicitly reports setup_required
        res1 = await execute_lifecycle_tool(
            db,
            tenant_id=tenant.id,
            agent_id=agent.id,
            conversation_id=convo.id,
            tool_name="book_appointment_or_service",
            arguments={"service_or_product": "Dental Checkup", "preferred_slot": "Tomorrow 11 AM"},
        )
        assert res1["result"]["email_setup_required"] is True
        assert res1["result"]["email_sent"] is False

        # 2. Configure active default Business Email -> sends customer ack + admin alert
        db.add(
            TenantEmailConfig(
                tenant_id=tenant.id,
                label="Clinic Mail",
                provider="mock",
                from_name="RAG Clinic",
                from_email="care@ragclinic.in",
                admin_alert_emails_json=["frontdesk@ragclinic.in"],
                is_active=True,
                is_default=True,
            )
        )
        await db.commit()

        res2 = await execute_lifecycle_tool(
            db,
            tenant_id=tenant.id,
            agent_id=agent.id,
            conversation_id=convo.id,
            tool_name="book_appointment_or_service",
            arguments={"service_or_product": "Dental Checkup", "preferred_slot": "Tomorrow 11 AM"},
        )
        assert res2["result"]["email_sent"] is True
        assert res2["result"]["email_setup_required"] is False
        recipients = {m["to"] for m in mock_sent_emails}
        assert "patient@ragclinic.in" in recipients
        assert "frontdesk@ragclinic.in" in recipients


@pytest.mark.asyncio
async def test_api_native_suppresses_duplicate_email_and_fallback_when_unsent(test_session_factory):
    mock_sent_emails.clear()
    async with test_session_factory() as db:
        tenant = Tenant(name="API Hotel", slug=f"apih-{uuid4().hex[:6]}", industry="hotel")
        db.add(tenant)
        await db.flush()
        db.add(
            TenantEmailConfig(
                tenant_id=tenant.id,
                label="Hotel Mock",
                provider="mock",
                from_email="reservations@apihotel.in",
                is_active=True,
                is_default=True,
            )
        )
        conn = ApiConnection(tenant_id=tenant.id, name="Hotel API", base_url="http://business-api:8001")
        db.add(conn)
        await db.flush()
        tool = ApiTool(
            tenant_id=tenant.id,
            connection_id=conn.id,
            name="book_room",
            http_method="POST",
            path="/api/hotel/book",
            status="approved",
            event_hooks_json={
                "emits_event": "booking.created",
                "notification_owner": "api_native",
                "on_success": {"email": {"enabled": True, "subject": "Booking Confirmed", "template": "Hi {{customer_name}}, booking {{booking_id}} confirmed."}},
            },
        )
        db.add(tool)
        await db.commit()

        # 1. API handles email natively -> 0 platform emails sent
        out1 = await dispatch_api_event_hooks(
            db,
            tenant_id=tenant.id,
            tool=tool,
            outcome_key="on_success",
            context={"customer_email": "guest@demo.in", "customer_name": "Karan", "result": {"booking_id": "HTL-101"}},
        )
        assert out1["dispatched"][0]["status"] == "skipped_api_native"
        assert len(mock_sent_emails) == 0

        # 2. API explicitly indicates email_sent=False -> platform fallback sends email!
        out2 = await dispatch_api_event_hooks(
            db,
            tenant_id=tenant.id,
            tool=tool,
            outcome_key="on_success",
            context={"customer_email": "guest@demo.in", "customer_name": "Karan", "result": {"booking_id": "HTL-102", "email_sent": False}},
        )
        assert out2["dispatched"][0]["sent"] is True
        assert len(mock_sent_emails) == 1
        assert mock_sent_emails[0]["to"] == "guest@demo.in"


@pytest.mark.asyncio
async def test_admin_copilot_mujhe_mail_krdo_and_crm_api_lookup(client: AsyncClient, test_session_factory):
    mock_sent_emails.clear()
    headers, tid_str = await _register_owner(client, "ceo@crmtenant.in", "CRM Tenant")

    from uuid import UUID

    tenant_id = UUID(tid_str)

    async with test_session_factory() as db:
        db.add(
            TenantEmailConfig(
                tenant_id=tenant_id,
                label="CEO Mail",
                provider="mock",
                from_name="CRM Tenant",
                from_email="noreply@crmtenant.in",
                is_active=True,
                is_default=True,
            )
        )
        conn = ApiConnection(tenant_id=tenant_id, name="Custom CRM", base_url="http://crm.internal", allow_private_network=True)
        db.add(conn)
        await db.flush()
        crm_tool = ApiTool(
            tenant_id=tenant_id,
            connection_id=conn.id,
            name="list_crm_leads",
            http_method="GET",
            path="/api/crm/leads",
            status="approved",
            audience_role="admin",
            capability_group="crm_leads",
            parameters_schema={"type": "object", "properties": {"score": {"type": "string"}}},
        )
        db.add(crm_tool)
        db.add(
            LeadRecord(
                tenant_id=tenant_id,
                customer_name="Chat Hot Lead",
                contact_info="chatlead@customer.in",
                ai_score="hot",
                ai_analysis_summary="Wants 10 cabs daily",
                status="new",
                created_at=datetime.now(UTC),
            )
        )
        await db.commit()

    fake_crm_exec = SimpleNamespace(
        status="success",
        data={
            "leads": [
                {
                    "id": "CRM-9",
                    "name": "API Hot Enterprise",
                    "email": "enterprise@buyer.in",
                    "score": "hot",
                    "status": "qualified",
                    "summary": "Annual fleet contract",
                }
            ]
        },
    )

    with patch("app.autopilot.copilot.execute_api_tool", new=AsyncMock(return_value=fake_crm_exec)):
        res = await client.post(
            "/api/v1/tenants/me/admin-ai/chat",
            headers=headers,
            json={"message": "aaj ka sara hot lead dikhao aur mujhe mail krdo"},
        )

    assert res.status_code == 200, res.text
    body = res.json()
    assert "ceo@crmtenant.in" in body["reply"]
    # Admin digest emailed ONLY to signed-in admin, NEVER to the leads themselves!
    assert len(mock_sent_emails) == 1
    assert mock_sent_emails[0]["to"] == "ceo@crmtenant.in"
    assert "API Hot Enterprise" in mock_sent_emails[0]["text_body"]
    assert "Chat Hot Lead" in mock_sent_emails[0]["text_body"]

    # Confirm LeadRecord was NOT falsely marked contacted
    async with test_session_factory() as db:
        lead_row = (
            await db.execute(select(LeadRecord).where(LeadRecord.tenant_id == tenant_id))
        ).scalar_one()
        assert lead_row.status == "new"
        dl = (
            await db.execute(select(EmailDeliveryLog).where(EmailDeliveryLog.tenant_id == tenant_id))
        ).scalar_one()
        assert dl.event_type == "admin.lead_digest"
        assert dl.recipient_email == "ceo@crmtenant.in"
