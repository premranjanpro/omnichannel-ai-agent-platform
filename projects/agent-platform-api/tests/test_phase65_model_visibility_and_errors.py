from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.seed import ensure_superadmin
from app.database.models import Agent, AIModelConfig, Tenant
from app.orchestration.runtime import CanonicalMessage, GLOBAL_LLM_FALLBACK_ERROR_MESSAGE, run_agent_turn


async def _login_superadmin(client: AsyncClient) -> dict[str, str]:
    from app.core.config import get_settings

    s = get_settings()
    res = await client.post("/api/v1/auth/login", json={"email": s.superadmin_email, "password": s.superadmin_password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def _register_tenant(client: AsyncClient) -> dict[str, str]:
    slug = f"mod-{uuid4().hex[:6]}"
    res = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"{slug}@example.com",
            "password": "StrongPassword123!",
            "full_name": "Model Tester",
            "tenant_name": "Model Biz",
            "tenant_slug": slug,
        },
    )
    assert res.status_code == 201
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.mark.asyncio
async def test_superadmin_public_vs_private_and_tenant_active_toggles(client: AsyncClient):
    sa_headers = await _login_superadmin(client)
    t_headers = await _register_tenant(client)

    pub = await client.post(
        "/api/v1/admin/models",
        headers=sa_headers,
        json={
            "display_name": "Public Gemini",
            "provider": "gemini",
            "model_id": "gemini-2.5-flash",
            "is_public": True,
        },
    )
    assert pub.status_code == 201
    assert pub.json()["is_public"] is True

    priv = await client.post(
        "/api/v1/admin/models",
        headers=sa_headers,
        json={
            "display_name": "Private Internal",
            "provider": "openai",
            "model_id": "gpt-4o",
            "is_public": False,
        },
    )
    assert priv.status_code == 201
    assert priv.json()["is_public"] is False

    # Tenant sees Public global model, NOT Private global model
    t_list = await client.get("/api/v1/models", headers=t_headers)
    assert t_list.status_code == 200
    ids = {m["id"] for m in t_list.json()}
    assert pub.json()["id"] in ids
    assert priv.json()["id"] not in ids

    # Tenant creates BYOK model (is_public forced to False even if sent True)
    byok = await client.post(
        "/api/v1/models",
        headers=t_headers,
        json={
            "display_name": "My BYOK Key",
            "provider": "groq",
            "model_id": "openai/gpt-oss-20b",
            "api_key": "gsk_fake",
            "is_public": True,
        },
    )
    assert byok.status_code == 201
    assert byok.json()["is_public"] is False

    # Tenant can deactivate their own BYOK model
    deact = await client.patch(
        f"/api/v1/models/{byok.json()['id']}",
        headers=t_headers,
        json={"is_active": False},
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False


@pytest.mark.asyncio
async def test_global_vs_tenant_byok_llm_error_messages(
    test_session_factory: async_sessionmaker[AsyncSession],
):
    async with test_session_factory() as db:
        await ensure_superadmin(db)
        tenant = Tenant(name="Err Biz", slug=f"err-{uuid4().hex[:6]}")
        db.add(tenant)
        await db.flush()
        agent = Agent(
            tenant_id=tenant.id,
            name="Err Agent",
            slug="err-ag",
            public_slug=f"pub-err-{uuid4().hex[:6]}",
        )
        db.add(agent)
        await db.commit()

        failing_provider = AsyncMock()
        failing_provider.provider_name = "openai"
        failing_provider.generate_with_tools = AsyncMock(side_effect=RuntimeError("credit_balance_exhausted"))

        # 1. Global scope -> custom platform fallback message
        with patch("app.orchestration.runtime.resolve_llm_with_failover", return_value=[(failing_provider, "gpt-4o-mini", "global")]):
            res_global = await run_agent_turn(
                db,
                CanonicalMessage(tenant_id=tenant.id, agent_id=agent.id, text="Hello", channel="playground"),
            )
        assert res_global.reply == GLOBAL_LLM_FALLBACK_ERROR_MESSAGE

        # 2. Tenant BYOK scope -> actual LLM error message
        with patch("app.orchestration.runtime.resolve_llm_with_failover", return_value=[(failing_provider, "gpt-4o-mini", "tenant_byok")]):
            res_byok = await run_agent_turn(
                db,
                CanonicalMessage(tenant_id=tenant.id, agent_id=agent.id, text="Hello", channel="playground"),
            )
        assert "credit_balance_exhausted" in res_byok.reply
