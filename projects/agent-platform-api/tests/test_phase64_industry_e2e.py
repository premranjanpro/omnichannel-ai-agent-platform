import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

BUSINESS_API_MAIN = Path(__file__).resolve().parents[2] / "business-api" / "app" / "main.py"


def _load_business_app():
    spec = importlib.util.spec_from_file_location("business_api_main", BUSINESS_API_MAIN)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.create_app()


@pytest.mark.asyncio
async def test_three_industry_business_api_flows_and_failures():
    biz_app = _load_business_app()
    async with AsyncClient(transport=ASGITransport(app=biz_app), base_url="http://business-api") as biz:
        # 1. Cab: estimate -> book -> verify -> cancel -> verify cancelled
        est = await biz.post(
            "/api/cab/estimate",
            json={"pickup": "Airport T3", "drop": "CP", "distance_km": 18, "vehicle_type": "sedan"},
        )
        assert est.status_code == 200
        assert est.json()["estimated_fare_inr"] == 320.0

        book = await biz.post(
            "/api/cab/bookings",
            json={"passenger_name": "Aarav", "phone": "9811100001", "pickup": "Airport T3", "drop": "CP"},
        )
        assert book.status_code == 200
        bid = book.json()["booking_id"]

        lookup = await biz.get(f"/api/cab/bookings/{bid}")
        assert lookup.status_code == 200
        assert lookup.json()["status"] == "confirmed"

        cancel = await biz.post(f"/api/cab/bookings/{bid}/cancel")
        assert cancel.status_code == 200
        assert cancel.json()["status"] == "cancelled"

        # 2. Hospital: doctors -> book -> verify
        docs = await biz.get("/api/hospital/doctors")
        assert docs.status_code == 200
        doc_id = docs.json()["doctors"][0]["id"]

        apt = await biz.post(
            "/api/hospital/appointments",
            json={"patient_name": "Riya", "phone": "9811100002", "doctor_id": doc_id, "slot": "10:30 AM"},
        )
        assert apt.status_code == 200
        aid = apt.json()["appointment_id"]

        apt_lookup = await biz.get(f"/api/hospital/appointments/{aid}")
        assert apt_lookup.status_code == 200
        assert apt_lookup.json()["status"] == "confirmed"

        # 3. E-commerce: place order -> lookup -> cancel -> verify + 404 failure
        order = await biz.post(
            "/api/shop/customer/place-order",
            params={"customer_name": "Meera", "item": "Smart Watch", "qty": 1},
        )
        assert order.status_code == 200
        oid = order.json()["order_id"]

        ord_lookup = await biz.get(f"/api/shop/orders/{oid}")
        assert ord_lookup.status_code == 200
        assert ord_lookup.json()["status"] == "placed"

        ord_cancel = await biz.post(f"/api/shop/orders/{oid}/cancel")
        assert ord_cancel.status_code == 200
        assert ord_cancel.json()["status"] == "cancelled"

        missing = await biz.get("/api/shop/orders/ORD-NONEXISTENT")
        assert missing.status_code == 404


@pytest.mark.asyncio
async def test_platform_template_provisioning_for_all_three_industries(client: AsyncClient):
    for tpl_key in ("cab", "hospital", "ecommerce", "salon"):
        reg = await client.post(
            "/api/v1/auth/register-tenant",
            json={
                "email": f"{tpl_key}_{uuid4().hex[:6]}@example.com",
                "password": "StrongPassword123!",
                "full_name": f"{tpl_key.title()} Owner",
                "tenant_name": f"{tpl_key.title()} Demo",
                "tenant_slug": f"{tpl_key}-{uuid4().hex[:6]}",
            },
        )
        assert reg.status_code == 201
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        applied = await client.post(
            "/api/v1/tenants/me/apply-template",
            headers=headers,
            json={"template_key": tpl_key},
        )
        assert applied.status_code == 200
        agent_id = applied.json()["agent_id"]

        pg = await client.post(
            f"/api/v1/agents/{agent_id}/playground",
            headers=headers,
            json={"message": "What is your cancellation policy?", "audience_role": "customer"},
        )
        assert pg.status_code == 200
        assert len(pg.json()["reply"]) > 0
