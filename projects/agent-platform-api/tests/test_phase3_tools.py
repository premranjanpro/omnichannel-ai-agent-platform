import sys
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from app.database.models import ApiConnection, ApiTool, ToolExecution
from app.tools.executor import execute_api_tool

BUSINESS_API_ROOT = Path(__file__).resolve().parents[3] / "projects" / "business-api"
if str(BUSINESS_API_ROOT) not in sys.path:
    sys.path.insert(0, str(BUSINESS_API_ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app as platform_app  # noqa: E402

# Load independent business-api OpenAPI spec
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "business_api_main", BUSINESS_API_ROOT / "app" / "main.py"
)
assert _spec and _spec.loader
_biz_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_biz_mod)
business_app = _biz_mod.app


@pytest.mark.asyncio
async def test_ssrf_block_openapi_import_approval_gate_and_live_execution(
    client, test_session_factory
) -> None:
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Cab & School Tenant",
            "tenant_slug": "cab-school",
            "full_name": "Admin User",
            "email": "admin@cabschool.com",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    # 1. SSRF protection blocks metadata & localhost when allow_private_network=False
    ssrf_meta = await client.post(
        "/api/v1/tools/import-openapi",
        headers=headers,
        json={
            "connection_name": "Evil Metadata",
            "base_url": "http://169.254.169.254",
            "spec_json": {"paths": {"/latest/meta-data": {"get": {"summary": "steal"}}}},
            "allow_private_network": False,
        },
    )
    assert ssrf_meta.status_code == 400
    assert "Blocked" in ssrf_meta.json()["detail"]

    # 2. Import real OpenAPI spec from independent business-api
    biz_openapi = TestClient(business_app).get("/openapi.json").json()
    imp_res = await client.post(
        "/api/v1/tools/import-openapi",
        headers=headers,
        json={
            "connection_name": "Sample Business API",
            "base_url": "http://business-api.local.test",
            "spec_json": biz_openapi,
            "allow_private_network": True,
        },
    )
    assert imp_res.status_code == 201
    imp_data = imp_res.json()
    assert imp_data["tools_imported"] >= 6

    fee_tool = next(t for t in imp_data["tools"] if t["name"] == "get_school_fee")
    cab_tool = next(t for t in imp_data["tools"] if t["name"] == "estimate_cab_fare")
    assert fee_tool["status"] == "pending_review"
    assert fee_tool["risk_level"] == "read"
    assert cab_tool["risk_level"] == "write_confirm"

    # 3. Create agent and verify unapproved tool CANNOT be attached
    agent_res = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Ops Agent", "slug": "ops-agent"},
    )
    agent_id = agent_res.json()["id"]

    unapproved_attach = await client.post(
        f"/api/v1/agents/{agent_id}/tools/{fee_tool['id']}",
        headers=headers,
    )
    assert unapproved_attach.status_code == 400

    # 4. Approve tools via admin gate and attach
    app_fee = await client.post(f"/api/v1/tools/{fee_tool['id']}/approve", headers=headers)
    assert app_fee.status_code == 200
    assert app_fee.json()["status"] == "approved"

    app_cab = await client.post(f"/api/v1/tools/{cab_tool['id']}/approve", headers=headers)
    assert app_cab.status_code == 200

    attach_res = await client.post(
        f"/api/v1/agents/{agent_id}/tools/{fee_tool['id']}",
        headers=headers,
    )
    assert attach_res.status_code == 201

    # 5. Execute approved tools directly against live business_app ASGI transport
    transport = httpx.ASGITransport(app=business_app)
    async with test_session_factory() as session:
        t_fee = await session.get(ApiTool, UUID(fee_tool["id"]))
        c_fee = await session.get(ApiConnection, UUID(fee_tool["connection_id"]))
        assert t_fee is not None and c_fee is not None

        fee_run = await execute_api_tool(
            session,
            tenant_id=tenant_id,
            tool=t_fee,
            connection=c_fee,
            arguments={"class_name": "class-2"},
            agent_id=UUID(agent_id),
            confirmed=True,
            transport=transport,
        )
        assert fee_run.status == "success"
        assert fee_run.http_status == 200
        assert fee_run.data["admission_fee"] == 15500

        t_cab = await session.get(ApiTool, UUID(cab_tool["id"]))
        assert t_cab is not None
        cab_run = await execute_api_tool(
            session,
            tenant_id=tenant_id,
            tool=t_cab,
            connection=c_fee,
            arguments={
                "pickup": "Airport",
                "drop": "Station",
                "distance_km": 12,
                "vehicle_type": "sedan",
            },
            agent_id=UUID(agent_id),
            confirmed=True,
            transport=transport,
        )
        assert cab_run.status == "success"
        assert cab_run.data["estimated_fare_inr"] == 230.0

        exec_rows = (
            await session.execute(
                select(ToolExecution).where(ToolExecution.tenant_id == tenant_id)
            )
        ).scalars().all()
        assert len(exec_rows) == 2
