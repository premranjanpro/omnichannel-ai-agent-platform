import re
from uuid import UUID

import pytest
from app.billing_cost.ledger import record_cost_entry
from app.core.security import create_access_token, hash_password
from app.database.models import Agent, Tenant, TenantMembership, User
from app.orchestration.runtime import CanonicalMessage, run_agent_turn


@pytest.mark.asyncio
async def test_otel_traceparent_propagation_and_metered_invoices(client, test_session_factory) -> None:
    async with test_session_factory() as db:
        t = Tenant(name="Metered Ops Co", slug="metered-ops", status="active", plan="starter")
        db.add(t)
        await db.flush()
        u = User(
            email="cfo@meteredops.com",
            password_hash=hash_password("Pass123!"),
            full_name="Ops CFO",
            is_active=True,
            is_superadmin=False,
        )
        db.add(u)
        await db.flush()
        db.add(TenantMembership(tenant_id=t.id, user_id=u.id, role="owner", allowed_menus_json=["*"]))
        ag = Agent(
            tenant_id=t.id,
            name="Billing Bot",
            slug="billing-bot",
            public_slug="metered-billing-bot",
            industry="cab",
            status="active",
        )
        db.add(ag)
        await db.flush()

        # Record verified token usage exceeding starter 250,000 included tokens (300,000 total -> 50,000 overage)
        await record_cost_entry(
            db,
            tenant_id=t.id,
            agent_id=ag.id,
            model_tier="fast",
            model_id="mock-gpt-4o",
            input_tokens=200_000,
            output_tokens=100_000,
            idempotency_key="meter-test-1",
            category="llm",
        )
        await db.commit()
        tid, uid, aid = t.id, u.id, ag.id

    token = create_access_token(user_id=uid, email="cfo@meteredops.com", tenant_id=tid, is_superadmin=False)
    incoming_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    headers = {
        "Authorization": f"Bearer {token}",
        "traceparent": f"00-{incoming_trace_id}-00f067aa0ba902b7-01",
    }

    # 1. Verify W3C traceparent propagates and child agent.turn spans link to the same trace_id
    r_chat = await client.post(
        f"/api/v1/agents/{aid}/chat",
        headers=headers,
        json={"message": "Hello telemetry check"},
    )
    assert r_chat.status_code == 200
    assert "traceparent" in r_chat.headers
    assert re.match(rf"^00-{incoming_trace_id}-[0-9a-f]{{16}}-01$", r_chat.headers["traceparent"])
    assert r_chat.headers.get("X-Trace-ID") == incoming_trace_id

    async with test_session_factory() as db:
        await run_agent_turn(
            db,
            CanonicalMessage(
                tenant_id=tid,
                agent_id=aid,
                text="Trigger direct span",
                channel="api",
            ),
        )

    r_traces = await client.get(
        f"/api/v1/ops/traces?trace_id={incoming_trace_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r_traces.status_code == 200
    spans = r_traces.json()
    assert len(spans) >= 1
    assert any(s["name"] == "http.request" and s["trace_id"] == incoming_trace_id for s in spans)

    # 2. Issue metered invoice from verified CostLedgerEntry usage and mark paid
    r_issue = await client.post(
        "/api/v1/cost-ledger/invoices",
        headers={"Authorization": f"Bearer {token}"},
        json={"days": 30, "tax_rate_pct": 18.0},
    )
    assert r_issue.status_code == 201
    inv = r_issue.json()
    assert inv["invoice_number"].startswith("INV-")
    assert inv["total_tokens"] >= 300_000
    assert inv["overage_tokens"] >= 50_000
    # Starter base = 999.0 + overage (50k/1k * 0.25 = 12.50) -> subtotal 1011.50 + 18% GST = 1193.57
    assert inv["base_amount_inr"] == 999.0
    assert inv["overage_amount_inr"] >= 12.5
    assert inv["tax_amount_inr"] > 0
    assert inv["total_amount_inr"] > inv["base_amount_inr"]
    assert inv["status"] == "issued"
    inv_id = UUID(inv["id"])

    r_list = await client.get("/api/v1/cost-ledger/invoices", headers={"Authorization": f"Bearer {token}"})
    assert r_list.status_code == 200
    assert any(x["id"] == str(inv_id) for x in r_list.json())

    r_paid = await client.post(
        f"/api/v1/cost-ledger/invoices/{inv_id}/mark-paid",
        headers={"Authorization": f"Bearer {token}"},
        json={"payment_ref": "RAZORPAY-TEST-991"},
    )
    assert r_paid.status_code == 200
    paid = r_paid.json()
    assert paid["status"] == "paid"
    assert paid["payment_ref"] == "RAZORPAY-TEST-991"
    assert paid["paid_at"] is not None

