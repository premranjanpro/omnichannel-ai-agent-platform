from uuid import uuid4

import pytest
from httpx import AsyncClient


async def _register(client: AsyncClient) -> dict[str, str]:
    email = f"api_{uuid4().hex[:8]}@example.com"
    slug = f"api-{uuid4().hex[:8]}"
    res = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": "API Owner",
            "tenant_name": "API Biz",
            "tenant_slug": slug,
        },
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.mark.asyncio
async def test_capability_group_inference_update_and_connection_health(client: AsyncClient):
    headers = await _register(client)

    imp = await client.post(
        "/api/v1/tools/import-selected",
        headers=headers,
        json={
            "connection_name": "Cab Backend",
            "base_url": "http://localhost:8001",
            "allow_private_network": True,
            "audience_role": "customer",
            "endpoints": [
                {
                    "name": "estimate_cab_fare",
                    "description": "Estimate fare",
                    "http_method": "POST",
                    "path": "/api/cab/estimate",
                    "parameters_schema": {"type": "object", "properties": {}},
                },
                {
                    "name": "create_cab_booking",
                    "description": "Create cab booking",
                    "http_method": "POST",
                    "path": "/api/cab/bookings",
                    "parameters_schema": {"type": "object", "properties": {}},
                },
                {
                    "name": "cancel_cab_booking",
                    "description": "Cancel booking",
                    "http_method": "POST",
                    "path": "/api/cab/bookings/cancel",
                    "parameters_schema": {"type": "object", "properties": {}},
                },
            ],
        },
    )
    assert imp.status_code == 201, imp.text
    tools = {t["name"]: t for t in imp.json()["tools"]}
    assert tools["estimate_cab_fare"]["capability_group"] == "search"
    assert tools["create_cab_booking"]["capability_group"] == "booking"
    assert tools["cancel_cab_booking"]["capability_group"] == "cancellation"
    assert tools["estimate_cab_fare"]["last_test_status"] == "untested"

    # Update capability_group manually
    upd = await client.patch(
        f"/api/v1/tools/{tools['estimate_cab_fare']['id']}",
        headers=headers,
        json={"capability_group": "lookup"},
    )
    assert upd.status_code == 200
    assert upd.json()["capability_group"] == "lookup"

    # Connection health summary
    conns = await client.get("/api/v1/tools/connections", headers=headers)
    assert conns.status_code == 200
    assert len(conns.json()) == 1
    c = conns.json()[0]
    assert c["tools_count"] == 3
    assert c["approved_count"] == 3
    assert c["tested_passed_count"] == 0
