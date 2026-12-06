from uuid import uuid4

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_capability_engine_contract_sync_onboarding_and_playground(client: AsyncClient):
    email = f"phase69_{uuid4().hex[:8]}@example.com"
    slug = f"p69-{uuid4().hex[:6]}"
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Phase69 Cab Co",
            "tenant_slug": slug,
            "full_name": "Phase69 Owner",
            "industry": "cab",
            "email": email,
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    openapi_v1 = {
        "openapi": "3.0.0",
        "info": {"title": "Cab API", "version": "1.0.0"},
        "servers": [{"url": "https://api.example.com"}],
        "paths": {
            "/cabs/search": {
                "get": {
                    "operationId": "search_cabs",
                    "summary": "Search available cabs",
                    "parameters": [{"name": "pickup", "in": "query", "required": True, "schema": {"type": "string"}}],
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/bookings": {
                "post": {
                    "operationId": "create_booking",
                    "summary": "Book a cab",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "fare": {"type": "number"},
                                        "pickup": {"type": "string"},
                                    },
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/payments/link": {
                "post": {
                    "operationId": "create_payment_link",
                    "summary": "Create payment link",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "booking_id": {"type": "string"},
                                        "amount": {"type": "number"},
                                    },
                                }
                            }
                        }
                    },
                    "responses": {"200": {"description": "OK"}},
                }
            },
        },
    }

    # 1. Intelligent Business Onboarding Pipeline (Template + Swagger + RAG + Verify + Publish)
    onboard = await client.post(
        "/api/v1/tenants/me/onboarding-pipeline",
        headers=headers,
        json={
            "template_key": "cab",
            "api_name": "Cab Core API",
            "spec_json": openapi_v1,
            "rag_title": "cab_rates.txt",
            "rag_text": "Airport sedan fare from Noida to IGI Airport is 1200 INR.",
            "test_prompt": "What is the airport sedan fare from Noida?",
            "auto_publish": True,
        },
    )
    assert onboard.status_code == 200, onboard.text
    ob_data = onboard.json()
    assert ob_data["status"] == "completed"
    assert ob_data["published"] is True
    assert set(ob_data["bound_tools"]) == {"search_cabs", "create_booking", "create_payment_link"}
    assert ob_data["capability_counts"].get("search") == 1
    assert ob_data["capability_counts"].get("booking") == 1
    assert ob_data["capability_counts"].get("payment") == 1

    agent_id = ob_data["agent_id"]

    # 2. Pre-Publish / Playground Verification Runner
    verify = await client.post(
        f"/api/v1/agents/{agent_id}/playground-verify",
        headers=headers,
        json={"prompts": ["What is the airport sedan fare from Noida?"]},
    )
    assert verify.status_code == 200, verify.text
    v_data = verify.json()
    assert v_data["total_cases"] == 1
    assert v_data["results"][0]["rag_confidence"] >= 0.35

    # 3. Capability Graph + API Contract Intelligence (apply-openapi with breaking & removed changes)
    conns = await client.get("/api/v1/tools/connections", headers=headers)
    assert conns.status_code == 200
    conn_id = conns.json()[0]["id"]

    caps = await client.get(f"/api/v1/tools/connections/{conn_id}/capabilities", headers=headers)
    assert caps.status_code == 200
    assert len(caps.json()["dependencies"]) >= 2

    openapi_v2 = {
        "openapi": "3.0.0",
        "info": {"title": "Cab API", "version": "2.0.0"},
        "servers": [{"url": "https://api.example.com"}],
        "paths": {
            "/cabs/search": {
                "get": {
                    "operationId": "search_cabs",
                    "summary": "Search available cabs",
                    "parameters": [
                        {"name": "pickup", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "city_code", "in": "query", "required": True, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/cabs/cancel": {
                "post": {
                    "operationId": "cancel_booking",
                    "summary": "Cancel cab booking",
                    "responses": {"200": {"description": "OK"}},
                }
            },
        },
    }
    applied = await client.post(
        f"/api/v1/tools/connections/{conn_id}/apply-openapi",
        headers=headers,
        json={"spec_json": openapi_v2},
    )
    assert applied.status_code == 200, applied.text
    ap = applied.json()
    assert ap["has_breaking_changes"] is True
    assert "cancel_booking" in ap["added_tools"]
    assert "search_cabs" in ap["disabled"]  # newly required param -> disabled safely
    assert "create_booking" in ap["disabled"]  # removed endpoint -> disabled safely
