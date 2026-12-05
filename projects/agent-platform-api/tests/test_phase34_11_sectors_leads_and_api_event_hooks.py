from uuid import UUID

import pytest
from httpx import AsyncClient

from app.core.industry_seed import ensure_5_industry_tenants
from app.database.models import ApiConnection, ApiTool
from app.tools.event_hooks import dispatch_api_event_hooks
from app.tools.lifecycle_tools import execute_lifecycle_tool


@pytest.mark.asyncio
async def test_11_industry_sectors_leads_and_api_event_hooks(
    client: AsyncClient, test_session_factory
):
    async with test_session_factory() as session:
        await ensure_5_industry_tenants(session)

    # Verify all 6 new sectors (plus 5 existing = 11 total) login, have RAG, roles, and flows
    new_owners = [
        ("prem.realestate@gindiahr.com", "skyline-realty"),
        ("prem.finance@gindiahr.com", "finserve-advisors"),
        ("prem.salon@gindiahr.com", "glow-wellness"),
        ("prem.auto@gindiahr.com", "evcare-motors"),
        ("prem.legal@gindiahr.com", "lexcorp-advisory"),
        ("prem.food@gindiahr.com", "spicecraft-kitchen"),
    ]
    realty_headers = {}
    realty_tenant_id = ""
    realty_agent_id = ""

    for email, slug in new_owners:
        lg = await client.post("/api/v1/auth/login", json={"email": email, "password": "12345678"})
        assert lg.status_code == 200, f"Login failed for {email}: {lg.text}"
        data = lg.json()
        assert data["tenant_slug"] == slug
        hdrs = {"Authorization": f"Bearer {data['access_token']}"}
        agents = (await client.get("/api/v1/agents", headers=hdrs)).json()
        assert len(agents) >= 1
        kbs = (await client.get("/api/v1/knowledge-bases", headers=hdrs)).json()
        assert len(kbs) >= 2
        flows = (await client.get("/api/v1/flows", headers=hdrs)).json()
        assert len(flows) >= 2

        if slug == "skyline-realty":
            realty_headers = hdrs
            realty_tenant_id = data["tenant_id"]
            realty_agent_id = agents[0]["id"]

    # Execute universal AI lifecycle tools -> LeadRecord appears in /api/v1/customers/leads
    async with test_session_factory() as session:
        tid = UUID(realty_tenant_id)
        aid = UUID(realty_agent_id)
        cid = UUID("00000000-0000-0000-0000-000000000111")
        cap = await execute_lifecycle_tool(
            session,
            tenant_id=tid,
            agent_id=aid,
            conversation_id=cid,
            tool_name="capture_and_analyze_lead",
            arguments={
                "customer_name": "Rohan Buyer",
                "contact_info": "+919866600001",
                "intent_type": "appointment",
                "ai_score": "hot",
                "ai_analysis_summary": "Wants 3BHK site visit this weekend, budget 95L.",
                "budget_or_value": "95L",
            },
        )
        assert cap["result"]["ai_score"] == "hot"
        await execute_lifecycle_tool(
            session,
            tenant_id=tid,
            agent_id=aid,
            conversation_id=cid,
            tool_name="schedule_followup",
            arguments={"follow_up_channel": "whatsapp", "hours_from_now": 12, "note": "Send brochure"},
        )
        await session.commit()

    leads_res = await client.get("/api/v1/customers/leads", headers=realty_headers)
    assert leads_res.status_code == 200
    leads = leads_res.json()
    assert len(leads) >= 1
    assert leads[0]["ai_score"] == "hot"
    assert leads[0]["follow_up_channel"] == "whatsapp"

    # API Event Hooks: configure Email + SMS + WhatsApp + AI Reaction and dispatch
    async with test_session_factory() as session:
        conn = ApiConnection(
            tenant_id=UUID(realty_tenant_id),
            name="CRM Webhook",
            base_url="https://api.example.com",
        )
        session.add(conn)
        await session.flush()
        tool = ApiTool(
            tenant_id=UUID(realty_tenant_id),
            connection_id=conn.id,
            name="custom_visit_webhook",
            description="Custom site visit webhook",
            http_method="POST",
            path="/visits",
            status="approved",
        )
        session.add(tool)
        await session.commit()
        tool_id = str(tool.id)

    hook_res = await client.patch(
        f"/api/v1/tools/{tool_id}/events",
        headers=realty_headers,
        json={
            "event_hooks": {
                "on_success": {
                    "email": {"enabled": True, "subject": "Visit Confirmed", "template": "Hi {{customer_name}}, visit {{booking_id}} confirmed."},
                    "sms": {"enabled": True, "template": "Visit {{booking_id}} confirmed."},
                    "whatsapp": {"enabled": True, "template_name": "visit_ok", "message": "See you!"},
                    "ai_reaction": "Confirm booking {{booking_id}} and offer token payment link.",
                }
            }
        },
    )
    assert hook_res.status_code == 200

    async with test_session_factory() as session:
        t_obj = await session.get(ApiTool, UUID(tool_id))
        ev = await dispatch_api_event_hooks(
            session,
            tenant_id=UUID(realty_tenant_id),
            tool=t_obj,
            outcome_key="on_success",
            context={"customer_name": "Rohan", "customer_email": "rohan@example.com", "customer_phone": "+919866600001", "booking_id": "VIS-101"},
        )
        await session.commit()
        channels = {d["channel"] for d in ev["dispatched"]}
        assert channels == {"email", "sms", "whatsapp"}
        assert "VIS-101" in ev["ai_reaction"]
