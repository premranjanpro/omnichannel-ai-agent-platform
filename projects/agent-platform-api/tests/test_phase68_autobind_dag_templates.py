import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from app.core.config import get_settings
from app.database.models import (
    Agent,
    AgentExecutionRun,
    AgentExecutionStep,
    AgentTool,
    ApiConnection,
    ApiTool,
)
from app.embeddings.factory import resolve_default_embedding_config
from app.orchestration.runtime import CanonicalMessage, _is_compound_multi_step_request, run_agent_turn


async def _login_superadmin(client) -> str:
    settings = get_settings()
    res = await client.post(
        "/api/v1/auth/login",
        json={
            "email": settings.superadmin_email,
            "password": settings.superadmin_password,
        },
    )
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


async def _register_tenant(client, email: str, tenant_name: str, industry: str = "salon") -> tuple[str, str]:
    slug = tenant_name.lower().replace(" ", "-")
    res = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": "Tenant Owner",
            "tenant_name": tenant_name,
            "tenant_slug": slug,
            "industry": industry,
        },
    )
    assert res.status_code in (200, 201), res.text
    data = res.json()
    return data["access_token"], data["tenant_id"]


@pytest.mark.asyncio
async def test_autobind_default_public_model_on_create_clone_and_apply(client, test_session_factory):
    sa_token = await _login_superadmin(client)

    # Create first global default public model
    m1 = await client.post(
        "/api/v1/admin/models",
        headers={"Authorization": f"Bearer {sa_token}"},
        json={
            "display_name": "Global Groq",
            "provider": "groq",
            "model_id": "llama-3.3-70b-versatile",
            "api_key": "gsk_test_1",
            "is_default": True,
            "is_active": True,
            "is_public": True,
        },
    )
    assert m1.status_code in (200, 201), m1.text

    # Create second global default public model -> should clear previous default
    m2 = await client.post(
        "/api/v1/admin/models",
        headers={"Authorization": f"Bearer {sa_token}"},
        json={
            "display_name": "Global Gemini Flash",
            "provider": "gemini",
            "model_id": "gemini-2.5-flash",
            "api_key": "AIza_test_2",
            "is_default": True,
            "is_active": True,
            "is_public": True,
        },
    )
    assert m2.status_code in (200, 201), m2.text

    # Register a new tenant
    t_token, _ = await _register_tenant(client, "owner_autobind@example.com", "Glow Salon", "salon")
    t_headers = {"Authorization": f"Bearer {t_token}"}

    # 1) Create agent without specifying llm_model -> auto-binds gemini-2.5-flash
    created = await client.post(
        "/api/v1/agents",
        headers=t_headers,
        json={"name": "Frontdesk Bot", "slug": "frontdesk-bot"},
    )
    assert created.status_code in (200, 201), created.text
    assert created.json()["llm_model"] == "gemini-2.5-flash"

    # 2) Clone a global template -> auto-binds gemini-2.5-flash
    async with test_session_factory() as db:
        tpl = Agent(
            tenant_id=None,
            is_public=True,
            template_public=True,
            status="active",
            industry="salon",
            name="{{business_name}} Booking Agent",
            slug="tpl-salon-booking",
            public_slug="tpl-salon-booking",
            system_prompt="Book appointments for {{business_name}}.",
            llm_provider="mock",
            llm_model="mock",
        )
        db.add(tpl)
        await db.commit()
        await db.refresh(tpl)
        tpl_id = tpl.id

    cloned = await client.post(f"/api/v1/agents/global-templates/{tpl_id}/clone", headers=t_headers)
    assert cloned.status_code in (200, 201), cloned.text
    assert cloned.json()["llm_model"] == "gemini-2.5-flash"
    assert "Glow Salon" in cloned.json()["name"]

    # 3) Apply industry template -> auto-binds gemini-2.5-flash on created agents
    applied = await client.post(
        "/api/v1/tenants/me/apply-template",
        headers=t_headers,
        json={"template_key": "salon"},
    )
    assert applied.status_code == 200, applied.text

    agents_res = await client.get("/api/v1/agents", headers=t_headers)
    assert agents_res.status_code == 200
    names_to_models = {a["name"]: a["llm_model"] for a in agents_res.json()}
    assert any(m == "gemini-2.5-flash" for m in names_to_models.values())


@pytest.mark.asyncio
async def test_rag_auto_embedding_selection(client, test_session_factory):
    t_token, tenant_id = await _register_tenant(client, "owner_rag@example.com", "RAG Biz", "ecommerce")
    t_headers = {"Authorization": f"Bearer {t_token}"}

    # Without any active gemini/openai key -> resolves to mock
    async with test_session_factory() as db:
        prov, model_name, dims = await resolve_default_embedding_config(db, tenant_id)
        assert prov == "mock"
        assert dims == 128

    kb_mock = await client.post(
        "/api/v1/knowledge-bases",
        headers=t_headers,
        json={"name": "Auto Mock KB", "embedding_provider": "auto"},
    )
    assert kb_mock.status_code in (200, 201), kb_mock.text
    assert kb_mock.json()["embedding_provider"] == "mock"

    # Add an active Gemini model via API (creates vault_entry_id) -> resolves to gemini
    m_res = await client.post(
        "/api/v1/models",
        headers=t_headers,
        json={
            "display_name": "Tenant Gemini",
            "provider": "gemini",
            "model_id": "gemini-2.5-flash",
            "api_key": "AIza_live_key_test",
            "is_active": True,
            "is_default": True,
        },
    )
    assert m_res.status_code in (200, 201), m_res.text

    async with test_session_factory() as db:
        prov, model_name, dims = await resolve_default_embedding_config(db, tenant_id)
        assert prov == "gemini"
        assert model_name == "gemini-embedding-001"
        assert dims == 1536

    kb_gemini = await client.post(
        "/api/v1/knowledge-bases",
        headers=t_headers,
        json={"name": "Auto Gemini KB", "embedding_provider": "auto"},
    )
    assert kb_gemini.status_code in (200, 201), kb_gemini.text
    assert kb_gemini.json()["embedding_provider"] == "gemini"


@pytest.mark.asyncio
async def test_compound_dag_planner_routing_in_live_chat(client, test_session_factory):
    fake_bindings = {
        "book_cab": SimpleNamespace(kind="business_api"),
        "create_payment_link": SimpleNamespace(kind="business_api"),
    }
    assert _is_compound_multi_step_request(
        "Book a cab to airport and send payment link via WhatsApp",
        fake_bindings,
    ) is True
    assert _is_compound_multi_step_request("What are your opening hours?", fake_bindings) is False

    _, tenant_id = await _register_tenant(client, "owner_dag@example.com", "Cab Express", "cab")
    t_uuid = uuid.UUID(tenant_id)
    async with test_session_factory() as db:
        agent = Agent(
            tenant_id=t_uuid,
            name="Cab Concierge",
            slug="cab-concierge",
            public_slug="cab-concierge",
            industry="cab",
            system_prompt="Help book cabs and take payments.",
            llm_provider="mock",
            llm_model="mock",
            status="active",
        )
        db.add(agent)
        conn = ApiConnection(
            tenant_id=t_uuid,
            name="Cab & Pay API",
            base_url="https://api.example.com",
            auth_type="none",
            status="active",
        )
        db.add(conn)
        await db.flush()
        t1 = ApiTool(
            tenant_id=t_uuid,
            connection_id=conn.id,
            name="book_cab",
            description="Book a cab ride",
            http_method="POST",
            path="/book",
            status="approved",
        )
        t2 = ApiTool(
            tenant_id=t_uuid,
            connection_id=conn.id,
            name="create_payment_link",
            description="Generate Razorpay payment link",
            http_method="POST",
            path="/pay",
            status="approved",
        )
        db.add_all([t1, t2])
        await db.flush()
        db.add_all(
            [
                AgentTool(tenant_id=t_uuid, agent_id=agent.id, tool_id=t1.id),
                AgentTool(tenant_id=t_uuid, agent_id=agent.id, tool_id=t2.id),
            ]
        )
        run_obj = AgentExecutionRun(
            tenant_id=t_uuid,
            agent_id=agent.id,
            channel="web",
            intent="compound_multi_step",
            user_request="Book a cab from Noida to IGI Airport and send payment link",
            status="COMPLETED",
            final_response="Cab booked and payment link generated.",
        )
        db.add(run_obj)
        await db.flush()
        db.add(
            AgentExecutionStep(
                run_id=run_obj.id,
                tenant_id=t_uuid,
                step_order=1,
                step_key="book_cab",
                title="Book Cab",
                tool_name="book_cab",
                status="COMPLETED",
            )
        )
        await db.commit()
        await db.refresh(agent)
        await db.refresh(run_obj)

    async with test_session_factory() as db:
        with patch(
            "app.orchestration.planner.create_and_run_orchestration",
            new=AsyncMock(return_value=run_obj),
        ) as mock_dag:
            result = await run_agent_turn(
                db=db,
                msg=CanonicalMessage(
                    tenant_id=t_uuid,
                    agent_id=agent.id,
                    channel="web",
                    text="Book a cab from Noida to IGI Airport and send payment link",
                ),
            )
            assert mock_dag.await_count == 1
            assert "Cab booked and payment link generated." in result.reply


@pytest.mark.asyncio
async def test_superadmin_global_templates_endpoints(client):
    sa_token = await _login_superadmin(client)
    t_token, _ = await _register_tenant(client, "owner_tpl@example.com", "Normal Tenant", "clinic")

    flows_res = await client.get(
        "/api/v1/flows/admin/global-templates",
        headers={"Authorization": f"Bearer {sa_token}"},
    )
    assert flows_res.status_code == 200, flows_res.text

    rag_res = await client.get(
        "/api/v1/knowledge-bases/admin/global-templates",
        headers={"Authorization": f"Bearer {sa_token}"},
    )
    assert rag_res.status_code == 200, rag_res.text

    # Non-superadmin should be denied
    forbidden = await client.get(
        "/api/v1/flows/admin/global-templates",
        headers={"Authorization": f"Bearer {t_token}"},
    )
    assert forbidden.status_code == 403
