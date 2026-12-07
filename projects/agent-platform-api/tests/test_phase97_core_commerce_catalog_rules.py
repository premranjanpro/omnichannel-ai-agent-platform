from uuid import uuid4

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_phase1_catalog_rules_math_domains_versions_and_api_keys(client: AsyncClient) -> None:
    suffix = uuid4().hex[:6]

    # 1. Register tenant
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"OmniStore {suffix}",
            "tenant_slug": f"omnistore-{suffix}",
            "full_name": "Commerce Owner",
            "email": f"owner-{suffix}@omnistore.in",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201, reg.text
    owner_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 2. Seed starter packs for BOTH commerce (Shoes) & cab & app_sell on the SAME CatalogItem/BusinessRule tables
    for dom in ("commerce", "app_sell", "cab"):
        sr = await client.post(
            "/api/v1/commerce/catalog/seed-starter",
            headers=owner_headers,
            json={"domain": dom},
        )
        assert sr.status_code == 201, sr.text
        assert sr.json()["items_created"] >= 1

    cat_list = await client.get("/api/v1/commerce/catalog", headers=owner_headers)
    assert cat_list.status_code == 200
    skus = {c["sku_code"] for c in cat_list.json()}
    assert {"SHOE-AIR-PRO", "APP-PRO-ANNUAL", "CAB-SEDAN-KM"}.issubset(skus)

    # Bulk upsert + search
    bulk = await client.post(
        "/api/v1/commerce/catalog/bulk",
        headers=owner_headers,
        json={
            "items": [
                {
                    "item_type": "product",
                    "sku_code": "SHOE-RUNNER-X",
                    "name": "Runner X Marathon Shoe",
                    "base_price_minor": 300000,
                    "tax_rate_bps": 1200,
                    "stock_qty": 40,
                }
            ]
        },
    )
    assert bulk.status_code == 201
    assert bulk.json()["created"] == 1

    search_res = await client.get("/api/v1/commerce/catalog?q=Marathon", headers=owner_headers)
    assert search_res.status_code == 200
    assert len(search_res.json()) == 1

    # 3. Deterministic Rule Evaluation: Cab zone block (Mumbai) vs allow (Delhi) + ₹500 advance
    cab_blocked = await client.post(
        "/api/v1/commerce/evaluate",
        headers=owner_headers,
        json={
            "domain_adapter": "cab",
            "item_type": "rate_card",
            "context": {"pickup": "Mumbai", "drop": "Pune", "trip_date": "2026-12-10", "vehicle_type": "sedan"},
            "line_items": [{"title": "Sedan 300km", "qty": 300, "unit_price_minor": 1400, "tax_rate_bps": 500}],
        },
    )
    assert cab_blocked.status_code == 200
    assert cab_blocked.json()["rules_evaluation"]["allowed"] is False
    assert cab_blocked.json()["domain_validation"]["valid"] is True

    cab_ok = await client.post(
        "/api/v1/commerce/evaluate",
        headers=owner_headers,
        json={
            "domain_adapter": "cab",
            "item_type": "rate_card",
            "context": {"pickup": "New Delhi", "drop": "Agra", "trip_date": "2026-12-10", "vehicle_type": "sedan"},
            "line_items": [{"title": "Sedan 300km", "qty": 300, "unit_price_minor": 1400, "tax_rate_bps": 500}],
            "buyer_state": "Delhi",
            "seller_state": "Delhi",
        },
    )
    assert cab_ok.status_code == 200
    cab_data = cab_ok.json()
    assert cab_data["rules_evaluation"]["allowed"] is True
    assert cab_data["pricing"]["subtotal_minor"] == 420000
    assert cab_data["pricing"]["tax_minor"] == 21000  # 5% GST
    assert cab_data["pricing"]["tax_breakup"]["cgst_minor"] == 10500
    assert cab_data["pricing"]["tax_breakup"]["sgst_minor"] == 10500
    assert cab_data["pricing"]["advance_due_minor"] == 50000  # ₹500 mandatory advance

    # 4. Shoes bulk order (10 pairs -> 12% bulk discount) + negotiation > 5% triggers human approval + inter-state IGST
    shoes_eval = await client.post(
        "/api/v1/commerce/evaluate",
        headers=owner_headers,
        json={
            "domain_adapter": "commerce",
            "item_type": "product",
            "context": {"sku_code": "SHOE-AIR-PRO", "qty": 10, "contact": "+919811111111", "requested_discount_pct": 8},
            "line_items": [{"title": "AeroRun Pro", "qty": 10, "unit_price_minor": 200000, "tax_rate_bps": 1200}],
            "buyer_state": "Maharashtra",
            "seller_state": "Delhi",
        },
    )
    assert shoes_eval.status_code == 200
    sd = shoes_eval.json()
    assert sd["domain_validation"]["valid"] is False
    assert "shipping_address" in sd["domain_validation"]["missing_fields"]
    assert sd["rules_evaluation"]["bulk_discount_pct"] == 12.0
    assert sd["rules_evaluation"]["requires_human_approval"] is True
    assert sd["pricing"]["tax_breakup"]["igst_minor"] > 0
    assert sd["pricing"]["tax_breakup"]["cgst_minor"] == 0

    # 5. Pure deterministic calculators (EMI + Driver Commission Split)
    emi_res = await client.post(
        "/api/v1/commerce/calculate",
        headers=owner_headers,
        json={"mode": "emi", "params": {"principal_inr": 500000, "annual_rate_pct": 10, "tenure_months": 60}},
    )
    assert emi_res.status_code == 200
    assert 10600 <= emi_res.json()["monthly_emi_inr"] <= 10650

    split_res = await client.post(
        "/api/v1/commerce/calculate",
        headers=owner_headers,
        json={"mode": "commission_split", "params": {"gross_minor": 100000, "fixed_fee_minor": 10000}},
    )
    assert split_res.status_code == 200
    assert split_res.json()["platform_fee_minor"] == 10000
    assert split_res.json()["partner_net_minor"] == 90000

    # 6. Immutable AgentVersion snapshots & activation
    ag = await client.post(
        "/api/v1/agents",
        headers=owner_headers,
        json={"name": "Omni Sales AI", "slug": f"omni-{suffix}", "is_public": True},
    )
    agent_id = ag.json()["id"]
    v1 = await client.post(
        f"/api/v1/commerce/agents/{agent_id}/versions",
        headers=owner_headers,
        json={"domain_adapter": "commerce", "activate_immediately": True},
    )
    assert v1.status_code == 201 and v1.json()["version"] == 1 and v1.json()["status"] == "active"

    v2 = await client.post(
        f"/api/v1/commerce/agents/{agent_id}/versions",
        headers=owner_headers,
        json={"domain_adapter": "commerce", "notes": "v2 draft"},
    )
    assert v2.status_code == 201 and v2.json()["version"] == 2 and v2.json()["status"] == "draft"
    act_v2 = await client.post(
        f"/api/v1/commerce/agents/{agent_id}/versions/{v2.json()['id']}/activate",
        headers=owner_headers,
    )
    assert act_v2.status_code == 200 and act_v2.json()["status"] == "active"

    vers = (await client.get(f"/api/v1/commerce/agents/{agent_id}/versions", headers=owner_headers)).json()
    by_v = {v["version"]: v["status"] for v in vers}
    assert by_v == {1: "archived", 2: "active"}

    # 7. Scoped TenantApiKey create + list + revoke + RBAC check on viewer
    k_res = await client.post(
        "/api/v1/commerce/api-keys",
        headers=owner_headers,
        json={"name": "Claude Desktop Key", "role_scope": "operator", "scopes": ["mcp:read", "commerce:write"]},
    )
    assert k_res.status_code == 201
    assert k_res.json()["api_key"].startswith("ag_mcp_live_")
    key_id = k_res.json()["id"]

    rev = await client.delete(f"/api/v1/commerce/api-keys/{key_id}", headers=owner_headers)
    assert rev.status_code == 200 and rev.json()["revoked"] is True

    # Viewer staff member cannot create catalog items
    await client.post(
        "/api/v1/tenants/me/members",
        headers=owner_headers,
        json={"email": f"viewer-{suffix}@omnistore.in", "full_name": "Read Viewer", "password": "Password123!", "role": "viewer"},
    )
    v_login = await client.post(
        "/api/v1/auth/login",
        json={"email": f"viewer-{suffix}@omnistore.in", "password": "Password123!"},
    )
    v_headers = {"Authorization": f"Bearer {v_login.json()['access_token']}"}
    denied = await client.post(
        "/api/v1/commerce/catalog",
        headers=v_headers,
        json={"sku_code": "NOPE-1", "name": "Blocked Item", "base_price_minor": 1000},
    )
    assert denied.status_code == 403
