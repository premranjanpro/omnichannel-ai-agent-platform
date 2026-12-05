from uuid import UUID

import pytest

from app.database.models import AgentTool, ApiConnection, ApiTool
from app.tools.unified_registry import collect_agent_tools


@pytest.mark.asyncio
async def test_multi_industry_roles_scoped_rag_tools_and_4_wa_templates(
    client, test_session_factory
) -> None:
    # 1. Register Cab Tenant
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Metro Cabs 29",
            "tenant_slug": "metro-cabs-29",
            "full_name": "Cab Owner",
            "email": "owner29@metrocabs.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    tenant_id = UUID(reg.json()["tenant_id"])
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 2. Seed Cab industry roles (customer, driver, vendor, corporate) + custom role
    seed_r = await client.post(
        "/api/v1/roles/seed-industry", headers=headers, json={"industry": "cab"}
    )
    assert seed_r.status_code == 201
    role_keys = {r["role_key"] for r in seed_r.json()}
    assert {"customer", "driver", "vendor", "corporate"}.issubset(role_keys)

    cust_role = await client.post(
        "/api/v1/roles",
        headers=headers,
        json={"role_key": "fleet_manager", "display_name": "Fleet Manager"},
    )
    assert cust_role.status_code == 201

    # 3. Create Agent + Role-Scoped RAG Groups (driver vs customer)
    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Metro Bot", "slug": "metro-bot", "is_public": True},
    )
    agent_id = ag.json()["id"]
    public_slug = ag.json()["public_slug"]

    kb_driver = await client.post(
        "/api/v1/knowledge-bases",
        headers=headers,
        json={"name": "Driver Docs", "audience_role": "driver"},
    )
    assert kb_driver.status_code == 201
    kb_driver_id = kb_driver.json()["id"]

    kb_customer = await client.post(
        "/api/v1/knowledge-bases",
        headers=headers,
        json={"name": "Customer Docs", "audience_role": "customer"},
    )
    assert kb_customer.status_code == 201
    kb_customer_id = kb_customer.json()["id"]

    await client.post(
        f"/api/v1/knowledge-bases/{kb_driver_id}/documents",
        headers=headers,
        files={"file": ("driver_rules.txt", b"Driver weekly payout happens every Tuesday.", "text/plain")},
    )
    await client.post(
        f"/api/v1/knowledge-bases/{kb_customer_id}/documents",
        headers=headers,
        files={"file": ("customer_faq.txt", b"Customer ride cancellation fee is INR 50.", "text/plain")},
    )
    await client.post(f"/api/v1/agents/{agent_id}/knowledge-bases/{kb_driver_id}", headers=headers)
    await client.post(f"/api/v1/agents/{agent_id}/knowledge-bases/{kb_customer_id}", headers=headers)

    # Create a driver user & a customer user
    await client.post(
        "/api/v1/customers",
        headers=headers,
        json={"display_name": "Raju Driver", "phone": "drv_29", "audience_role": "driver"},
    )
    await client.post(
        "/api/v1/customers",
        headers=headers,
        json={"display_name": "Neha Rider", "phone": "cust_29", "audience_role": "customer"},
    )

    # Driver sees driver doc, NEVER customer doc
    d_chat = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"session_id": "drv_29", "message": "When does driver payout happen?"},
    )
    assert d_chat.status_code == 200
    d_files = {c["filename"] for c in d_chat.json()["citations"]}
    assert "driver_rules.txt" in d_files
    assert "customer_faq.txt" not in d_files

    # Customer sees customer doc, NEVER driver doc
    c_chat = await client.post(
        f"/api/v1/public/chat/{public_slug}",
        json={"session_id": "cust_29", "message": "What is the ride cancellation fee?"},
    )
    assert c_chat.status_code == 200
    c_files = {c["filename"] for c in c_chat.json()["citations"]}
    assert "customer_faq.txt" in c_files
    assert "driver_rules.txt" not in c_files

    # 4. Role-Scoped API Tools
    async with test_session_factory() as db:
        conn = ApiConnection(tenant_id=tenant_id, name="Cab API", base_url="https://api.example.com")
        db.add(conn)
        await db.flush()
        t_drv = ApiTool(
            tenant_id=tenant_id,
            connection_id=conn.id,
            name="driver_payout_status",
            http_method="GET",
            path="/driver/payouts",
            status="approved",
            audience_role="driver",
        )
        t_cust = ApiTool(
            tenant_id=tenant_id,
            connection_id=conn.id,
            name="book_cab_ride",
            http_method="POST",
            path="/rides/book",
            status="approved",
            audience_role="customer",
        )
        db.add_all([t_drv, t_cust])
        await db.flush()
        db.add_all([
            AgentTool(tenant_id=tenant_id, agent_id=UUID(agent_id), tool_id=t_drv.id),
            AgentTool(tenant_id=tenant_id, agent_id=UUID(agent_id), tool_id=t_cust.id),
        ])
        await db.commit()

        drv_tools = await collect_agent_tools(
            db, tenant_id=tenant_id, agent_id=UUID(agent_id), audience_role="driver"
        )
        cust_tools = await collect_agent_tools(
            db, tenant_id=tenant_id, agent_id=UUID(agent_id), audience_role="customer"
        )
        assert "driver_payout_status" in drv_tools and "book_cab_ride" not in drv_tools
        assert "book_cab_ride" in cust_tools and "driver_payout_status" not in cust_tools

    # 5. Connect WhatsApp & 1-Click Seed 4 Default Templates
    wa = await client.post(
        "/api/v1/channels/whatsapp/connect",
        headers=headers,
        json={
            "agent_id": agent_id,
            "waba_id": "waba_29",
            "phone_number_id": "2900112233",
            "access_token": "EAAB_mock_29",
            "app_secret": "secret_29_long",
            "verify_token": "ver_29",
        },
    )
    assert wa.status_code == 201

    seed_tpl = await client.post("/api/v1/channels/whatsapp/templates/seed-defaults", headers=headers)
    assert seed_tpl.status_code == 201
    assert len(seed_tpl.json()) == 4
    names = {t["name"] for t in seed_tpl.json()}
    assert names == {"welcome_greeting", "booking_confirmation", "payment_reminder", "otp_verification"}
