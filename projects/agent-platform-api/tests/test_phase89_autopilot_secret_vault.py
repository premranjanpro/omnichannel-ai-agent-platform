"""Acceptance tests for Autopilot secret question encryption in Secret Vault and ApiConnection auth wiring."""

import json
from uuid import UUID, uuid4

import httpx
import pytest
from app.database.models import ApiConnection, ApiTool, AuditLog, SecretVaultEntry, SetupAction, SetupQuestionRecord
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, LLMToolResponse, StreamChunk, ToolSpec
from app.tools.executor import execute_api_tool
from sqlalchemy import select


class _StaticBpLLM(LLMProvider):
    provider_name = "static_test"

    def __init__(self, payload: dict) -> None:
        self._payload = json.dumps(payload)

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2) -> LLMResponse:
        return LLMResponse(content=self._payload, provider=self.provider_name, model=model, input_tokens=30, output_tokens=60)

    async def generate_with_tools(
        self,
        messages: list[ChatMessage],
        tools: list[ToolSpec],
        *,
        model: str,
        temperature: float = 0.2,
    ) -> LLMToolResponse:
        return LLMToolResponse(content="OK", provider=self.provider_name, model=model, input_tokens=10, output_tokens=10, tool_calls=[])

    async def stream(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.2):
        yield StreamChunk(delta="", done=True)


@pytest.mark.asyncio
async def test_secret_question_encrypts_in_vault_no_plaintext_in_db_and_authenticates_imported_api(
    client, test_session_factory, monkeypatch
):
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "email": f"vault-q-{suffix}@example.com",
            "password": "Password123!",
            "full_name": "Vault Owner",
            "tenant_name": "VaultOps",
            "tenant_slug": f"vaultops-{suffix}",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    tenant_id = UUID(reg.json()["tenant_id"])
    headers = {"Authorization": f"Bearer {token}"}

    swagger = {
        "openapi": "3.0.0",
        "info": {"title": "VaultOps API", "version": "1.0.0"},
        "servers": [{"url": "https://vaultops.example.com"}],
        "paths": {
            "/orders/status": {
                "get": {
                    "operationId": "get_order_status",
                    "summary": "Check live order status",
                    "parameters": [{"name": "order_id", "in": "query", "required": True, "schema": {"type": "string"}}],
                    "responses": {"200": {"description": "OK"}},
                }
            }
        },
    }
    bp_payload = {
        "business_name": "VaultOps",
        "industry": "logistics",
        "tone": "helpful",
        "languages": ["en"],
        "channels": ["web_public"],
        "user_types": [{"role_key": "customer", "display_name": "Customer", "description": "Buyer"}],
        "offerings": [],
        "rules": [],
        "capabilities": [
            {
                "key": "get_order_status",
                "title": "Order Status",
                "description": "Check live order status",
                "mode": "live_api",
                "confidence": 0.9,
                "evidence": [{"kind": "swagger", "ref": "GET /orders/status"}],
            }
        ],
        "entities": [],
        "workflows": [],
        "unknowns": ["What are your support hours?"],
    }
    fake_llm = _StaticBpLLM(bp_payload)

    async def _fake_resolve(*_a, **_kw):
        return [(fake_llm, "static-v1", "global")]

    monkeypatch.setattr("app.llm.structured.resolve_llm_with_failover", _fake_resolve)

    # 1. Create blueprint & plan with authenticated OpenAPI (auth_type="api_key")
    bp_res = await client.post(
        "/api/v1/autopilot/blueprint",
        headers=headers,
        json={
            "text": "VaultOps tracks live orders via our authenticated API.",
            "swagger_spec": swagger,
            "api_name": "VaultOps API",
            "auth_type": "api_key",
        },
    )
    assert bp_res.status_code == 201, bp_res.text
    data = bp_res.json()
    plan_id = data["plan_id"]
    questions = data["questions"]

    secret_q = next((q for q in questions if q["kind"] == "secret"), None)
    text_q = next((q for q in questions if q["kind"] == "text"), None)
    assert secret_q is not None, f"Expected a secret question for auth_type=api_key, got: {questions}"
    assert text_q is not None

    # 2. Answer secret question with a secret API key & answer normal question with plain text
    secret_plaintext = "sk_live_ultra_secret_987654321"
    ans_secret = await client.post(
        f"/api/v1/autopilot/questions/{secret_q['id']}/answer",
        headers=headers,
        json={"answer": secret_plaintext, "auth_type": "api_key"},
    )
    assert ans_secret.status_code == 200, ans_secret.text
    ans_data = ans_secret.json()
    assert ans_data["stored_in_vault"] is True
    vault_entry_id = UUID(ans_data["vault_entry_id"])

    ans_text = await client.post(
        f"/api/v1/autopilot/questions/{text_q['id']}/answer",
        headers=headers,
        json={"answer": "9 AM to 6 PM IST"},
    )
    assert ans_text.status_code == 200

    # 3. Verify ZERO plaintext secret in SetupQuestionRecord, SetupAction, SecretVaultEntry, or AuditLog
    async with test_session_factory() as db:
        q_row = await db.get(SetupQuestionRecord, UUID(secret_q["id"]))
        assert q_row is not None
        assert secret_plaintext not in json.dumps(q_row.answer_json)
        assert q_row.answer_json["vault_entry_id"] == str(vault_entry_id)

        tq_row = await db.get(SetupQuestionRecord, UUID(text_q["id"]))
        assert tq_row is not None
        assert tq_row.answer_json == {"value": "9 AM to 6 PM IST"}

        vault_row = await db.get(SecretVaultEntry, vault_entry_id)
        assert vault_row is not None
        assert secret_plaintext not in (vault_row.encrypted_blob or "")

        plan_acts = (
            await db.execute(select(SetupAction).where(SetupAction.plan_id == UUID(plan_id)))
        ).scalars().all()
        for act in plan_acts:
            assert secret_plaintext not in json.dumps(act.payload_json or {})

        audits = (
            await db.execute(select(AuditLog).where(AuditLog.tenant_id == tenant_id))
        ).scalars().all()
        for al in audits:
            assert secret_plaintext not in json.dumps(al.details_json or {})

    # 4. Apply plan (with explicit approval) -> ApiConnection is created with vault_entry_id linked
    res_apply = await client.post(
        f"/api/v1/autopilot/plans/{plan_id}/apply",
        headers=headers,
        json={"approve_risky": True},
    )
    assert res_apply.status_code == 200, res_apply.text

    # 5. Execute the imported ApiTool -> authenticates outbound request via Secret Vault reference!
    captured_headers: dict[str, str] = {}

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update({k.lower(): v for k, v in request.headers.items()})
        return httpx.Response(200, json={"order_id": "ORD-42", "status": "shipped"})

    monkeypatch.setattr(
        "app.tools.executor.resolve_and_pin_url",
        lambda url, **_k: (url, "93.184.216.34", "vaultops.example.com"),
    )

    async with test_session_factory() as db:
        conn = (
            await db.execute(
                select(ApiConnection).where(ApiConnection.tenant_id == tenant_id, ApiConnection.name == "VaultOps API")
            )
        ).scalar_one()
        assert conn.vault_entry_id == vault_entry_id
        assert conn.auth_type == "api_key"

        tool = (
            await db.execute(
                select(ApiTool).where(ApiTool.tenant_id == tenant_id, ApiTool.name == "get_order_status")
            )
        ).scalar_one()

        run_res = await execute_api_tool(
            db,
            tenant_id=tenant_id,
            agent_id=None,
            conversation_id=None,
            tool=tool,
            connection=conn,
            arguments={"order_id": "ORD-42"},
            sandbox_mode=True,
            transport=httpx.MockTransport(_mock_handler),
        )
        assert run_res.status == "success", run_res
        assert captured_headers.get("x-api-key") == secret_plaintext
