from uuid import UUID

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.database.models import SecretVaultEntry


@pytest.mark.asyncio
async def test_global_and_tenant_multi_model_registry_and_reason_logs(
    client, test_session_factory
) -> None:
    settings = get_settings()

    # 1. Superuser (premranjan.pro@gmail.com) adds a Global model + Local Ollama model
    sa_login = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.superadmin_email, "password": settings.superadmin_password},
    )
    sa_headers = {"Authorization": f"Bearer {sa_login.json()['access_token']}"}

    g1 = await client.post(
        "/api/v1/admin/models",
        headers=sa_headers,
        json={
            "display_name": "Global Mock Flash",
            "provider": "mock",
            "model_id": "global-gemini-flash",
            "is_default": True,
            "is_public": True,
        },
    )
    assert g1.status_code == 201
    assert g1.json()["scope"] == "global"

    g_local = await client.post(
        "/api/v1/admin/models",
        headers=sa_headers,
        json={
            "display_name": "Local Ollama Qwen2.5",
            "provider": "ollama",
            "model_id": "qwen2.5:14b",
            "base_url": "http://localhost:11434/v1",
            "is_public": True,
        },
    )
    assert g_local.status_code == 201
    assert g_local.json()["scope"] == "local_hosted"

    # 2. Register Tenant A and Tenant B
    reg_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "MultiModel Co",
            "tenant_slug": "multimodel-co",
            "full_name": "CTO",
            "email": "cto@multimodel.com",
            "password": "Password123!",
        },
    )
    h_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}
    tenant_a_id = UUID(reg_a.json()["tenant_id"])

    reg_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Other Co",
            "tenant_slug": "other-co",
            "full_name": "User B",
            "email": "b@otherco.com",
            "password": "Password123!",
        },
    )
    h_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}

    # 3. Tenant A adds 2 of their own models (secrets encrypted in Vault)
    t_secret = "gsk_tenant_secret_groq_999"
    tm1 = await client.post(
        "/api/v1/models",
        headers=h_a,
        json={
            "display_name": "Tenant Fast Model",
            "provider": "mock",
            "model_id": "tenant-groq-llama-3.3-70b",
            "api_key": t_secret,
        },
    )
    assert tm1.status_code == 201
    tm1_id = tm1.json()["id"]
    assert tm1.json()["scope"] == "tenant_byok"
    assert tm1.json()["has_api_key"] is True

    # Verify API key is encrypted in Vault
    async with test_session_factory() as session:
        v_row = (
            await session.execute(
                select(SecretVaultEntry).where(
                    SecretVaultEntry.tenant_id == tenant_a_id,
                    SecretVaultEntry.scope == "model",
                )
            )
        ).scalar_one()
        assert t_secret not in v_row.encrypted_blob

    # Tenant A sees Global models + Tenant A's model; Tenant B sees ONLY Global models
    list_a = await client.get("/api/v1/models", headers=h_a)
    list_b = await client.get("/api/v1/models", headers=h_b)
    assert len(list_a.json()) == 3
    assert len(list_b.json()) == 2

    # Cross-tenant negative test: Tenant B cannot attach Tenant A's private model
    bad_ag = await client.post(
        "/api/v1/agents",
        headers=h_b,
        json={"name": "Thief Bot", "slug": "thief", "model_config_id": tm1_id},
    )
    assert bad_ag.status_code == 404

    # 4. Tenant A creates Agent bound to tm1_id -> chats -> full reason_summary logged
    ag = await client.post(
        "/api/v1/agents",
        headers=h_a,
        json={
            "name": "Groq Support",
            "slug": "groq-support",
            "model_config_id": tm1_id,
            "is_public": True,
        },
    )
    assert ag.status_code == 201
    pub_slug = ag.json()["public_slug"]

    chat = await client.post(
        f"/api/v1/public/chat/{pub_slug}",
        json={"message": "Explain your pricing", "session_id": "v1"},
    )
    assert chat.status_code == 200
    conv_id = chat.json()["conversation_id"]

    msgs = await client.get(f"/api/v1/conversations/{conv_id}/messages", headers=h_a)
    assert msgs.status_code == 200
    assistant_msg = next(m for m in msgs.json() if m["role"] == "assistant")
    assert assistant_msg["model"] == "tenant-groq-llama-3.3-70b"
    assert assistant_msg["metadata_json"]["model_scope"] == "tenant_byok"
    assert "tenant-groq-llama-3.3-70b" in assistant_msg["metadata_json"]["reason_summary"]
