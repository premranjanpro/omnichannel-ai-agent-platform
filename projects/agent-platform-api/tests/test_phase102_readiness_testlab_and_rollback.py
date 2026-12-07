"""Phase 102 (Master Plan Phase 6): Readiness Gate, 15-Scenario Automated Test Lab, Operations Timeline, & 1-Click Rollback."""

import uuid

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_phase6_readiness_gate_15_scenario_testlab_timeline_and_rollback(
    client: AsyncClient,
) -> None:
    suffix = uuid.uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"PilotReady {suffix}",
            "tenant_slug": f"pilotready-{suffix}",
            "full_name": "Pilot Owner",
            "email": f"pilot-{suffix}@example.com",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Pilot Commerce Agent",
            "slug": f"pilot-agent-{suffix}",
            "industry": "ecommerce",
            "system_prompt": "v1 original safe prompt",
            "is_public": True,
        },
    )
    assert ag.status_code == 201, ag.text
    agent_id = ag.json()["id"]

    # 1. Before catalog/payment/test-lab, Readiness Gate MUST block live activation (409)
    r_before = await client.get(f"/api/v1/readiness/agents/{agent_id}", headers=headers)
    assert r_before.status_code == 200, r_before.text
    assert r_before.json()["can_activate"] is False
    assert len(r_before.json()["blocking_issues"]) >= 2

    blocked = await client.post(f"/api/v1/readiness/agents/{agent_id}/activate-gated", headers=headers, json={})
    assert blocked.status_code == 409, blocked.text

    # 2. Seed catalog + rules & configure payment gateway
    seed = await client.post("/api/v1/commerce/catalog/seed-starter", headers=headers, json={"domain": "commerce"})
    assert seed.status_code == 201, seed.text

    gw = await client.post(
        "/api/v1/payments/gateways",
        headers=headers,
        json={
            "provider": "razorpay",
            "display_name": "Razorpay Pilot",
            "mode": "test",
            "is_default": True,
            "credentials": {"key_id": "rzp_test_p6", "key_secret": "rzp_sec_p6", "webhook_secret": "whsec_p6"},
        },
    )
    assert gw.status_code in (200, 201), gw.text

    # 3. Run 15-Scenario Test Lab -> 15/15 PASS
    lab = await client.post(f"/api/v1/readiness/agents/{agent_id}/test-lab/run", headers=headers, json={})
    assert lab.status_code == 200, lab.text
    lab_data = lab.json()
    assert lab_data["total"] == 15
    assert lab_data["passed"] == 15
    assert lab_data["passed_all"] is True
    v1_id = lab_data["version_id"]

    # 4. Readiness Gate now passes -> activate v1 cleanly!
    r_after = await client.get(f"/api/v1/readiness/agents/{agent_id}", headers=headers)
    assert r_after.status_code == 200
    assert r_after.json()["can_activate"] is True
    assert r_after.json()["overall_status"] == "Ready & Tested"

    act = await client.post(
        f"/api/v1/readiness/agents/{agent_id}/activate-gated",
        headers=headers,
        json={"version_id": v1_id},
    )
    assert act.status_code == 200, act.text
    assert act.json()["activated"] is True
    assert act.json()["version"] == 1

    # 5. Publish v2 active, then 1-click Rollback back to v1!
    v2_res = await client.post(
        f"/api/v1/commerce/agents/{agent_id}/versions",
        headers=headers,
        json={"spec_json": {"system_prompt": "v2 experimental prompt"}, "activate": True},
    )
    assert v2_res.status_code == 201, v2_res.text
    assert v2_res.json()["version"] == 2
    v2_id = v2_res.json()["id"]
    act_v2 = await client.post(
        f"/api/v1/commerce/agents/{agent_id}/versions/{v2_id}/activate",
        headers=headers,
    )
    assert act_v2.status_code == 200, act_v2.text

    rb = await client.post(f"/api/v1/readiness/agents/{agent_id}/versions/{v1_id}/rollback", headers=headers)
    assert rb.status_code == 200, rb.text
    assert rb.json()["rolled_back"] is True
    assert rb.json()["restored_version"] == 1
    assert rb.json()["previous_version"] == 2

    # 6. Create a quotation and verify Unified Operations Timeline surfaces it
    q_res = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={
            "domain_adapter": "commerce",
            "customer_name": "Timeline Buyer",
            "customer_email": "timeline@example.com",
            "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 1}],
            "create_payment_link": True,
            "send_email": False,
        },
    )
    assert q_res.status_code == 201, q_res.text

    tl = await client.get("/api/v1/readiness/operations/timeline?limit=30", headers=headers)
    assert tl.status_code == 200, tl.text
    kinds = [ev["kind"] for ev in tl.json()["events"]]
    assert "quotation" in kinds
