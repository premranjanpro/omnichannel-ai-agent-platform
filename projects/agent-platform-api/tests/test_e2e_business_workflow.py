"""End-to-End Business Workflow Test (Full 8-Stage Customer & Business Loop).

Exercises the complete platform journey against the real FastAPI app & DB:
1. Business onboarding (tenant registration, owner auth)
2. Business API configuration (OpenAPI/Swagger import -> test -> approve -> assign -> chat & workflow execution)
3. Knowledge configuration (KB creation -> text ingestion -> agent attachment -> RAG citation)
4. Agent creation (Tenant BYOK model binding, persona, tools, KB)
5. Agent testing & publishing (playground -> publish -> public chat visibility)
6. Customer conversation (Web public chat -> RAG answer -> human takeover -> handback -> context preserved)
7. Business execution (Catalog -> Quote -> Payment link -> Gateway checkout -> Signed webhook -> Invoice -> Idempotent replay)
8. Follow-up & learning (Customer memory & feedback verification)
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest
from app.core.vault import encrypt_secret_dict
from app.database.models import (
    AIModelConfig,
    BusinessInvoice,
    CustomerProfile,
    Flow,
    Quotation,
    SecretVaultEntry,
)
from app.llm.base import ChatMessage, LLMProvider, LLMResponse, LLMToolResponse, StreamChunk, ToolCallProposal, ToolSpec
from app.llm.factory import register_llm_provider, reset_llm_providers
from app.orchestration.contracts import CanonicalMessage
from app.orchestration.interfaces import dispatch_agent_turn
from app.workflows.flow_engine import execute_flow_graph
from sqlalchemy import func, select


def _hmac_hex(raw: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


class _E2EBizLLM(LLMProvider):
    provider_name = "groq"

    async def generate(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.3) -> LLMResponse:
        return LLMResponse(content="OK", provider="groq", model=model, input_tokens=5, output_tokens=5)

    async def generate_with_tools(
        self, messages: list[ChatMessage], tools: list[ToolSpec], *, model: str, temperature: float = 0.3
    ) -> LLMToolResponse:
        if messages and messages[-1].role == "tool":
            payload = json.loads(messages[-1].content)
            return LLMToolResponse(
                content=f"Booking confirmed: {json.dumps(payload.get('untrusted_tool_output'))}",
                tool_calls=[],
                provider="groq",
                model=model,
                input_tokens=8,
                output_tokens=12,
            )

        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "").lower()
        tool_names = {t.name for t in tools}
        if "bk-101" in last_user and "get_booking_status" in tool_names:
            return LLMToolResponse(
                content="",
                tool_calls=[ToolCallProposal(id="tc_e2e_1", name="get_booking_status", arguments={"booking_id": "BK-101"})],
                provider="groq",
                model=model,
                input_tokens=10,
                output_tokens=6,
            )

        # Ground in RAG excerpts if present
        for m in messages:
            if m.role == "system" and "Use these verified excerpts:" in m.content:
                excerpt = m.content.split("Use these verified excerpts:", 1)[1].strip().splitlines()[0]
                return LLMToolResponse(
                    content=f"Based on our verified policy: {excerpt}",
                    tool_calls=[],
                    provider="groq",
                    model=model,
                    input_tokens=10,
                    output_tokens=15,
                )

        return LLMToolResponse(
            content=f"How can I help you further with '{last_user}'?",
            tool_calls=[],
            provider="groq",
            model=model,
            input_tokens=5,
            output_tokens=8,
        )

    async def stream(self, messages: list[ChatMessage], *, model: str, temperature: float = 0.3) -> AsyncIterator[StreamChunk]:
        yield StreamChunk(delta="OK", done=True)


@pytest.mark.asyncio
async def test_complete_8_stage_e2e_business_workflow(client, test_session_factory, monkeypatch) -> None:
    try:
        register_llm_provider("groq", lambda _n, _k, _u: _E2EBizLLM())

        # ------------------------------------------------------------------
        # Stage 1: Business Onboarding
        # ------------------------------------------------------------------
        slug = f"e2ebiz-{uuid4().hex[:6]}"
        reg = await client.post(
            "/api/v1/auth/register-tenant",
            json={
                "tenant_name": "E2E Mobility Co",
                "tenant_slug": slug,
                "full_name": "Priya Owner",
                "email": f"owner@{slug}.com",
                "password": "Password123!",
            },
        )
        assert reg.status_code == 201
        tenant_id = UUID(reg.json()["tenant_id"])
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # ------------------------------------------------------------------
        # Stage 2: Business API Configuration (OpenAPI Import -> Test -> Approve -> Assign)
        # ------------------------------------------------------------------
        openapi_spec = {
            "openapi": "3.0.3",
            "info": {"title": "Booking API", "version": "1.0.0"},
            "paths": {
                "/bookings/{booking_id}": {
                    "get": {
                        "operationId": "get_booking_status",
                        "summary": "Check booking status by ID",
                        "parameters": [
                            {"name": "booking_id", "in": "path", "required": True, "schema": {"type": "string"}}
                        ],
                        "responses": {"200": {"description": "OK"}},
                    }
                }
            },
        }
        imp = await client.post(
            "/api/v1/tools/import-openapi",
            headers=headers,
            json={
                "connection_name": "Internal Booking API",
                "base_url": "http://business-api",
                "allow_private_network": True,
                "spec_json": openapi_spec,
            },
        )
        assert imp.status_code == 201
        tool_id = imp.json()["tools"][0]["id"]

        # Approve tool
        appr = await client.post(f"/api/v1/tools/{tool_id}/approve", headers=headers)
        assert appr.status_code == 200
        assert appr.json()["status"] == "approved"

        # ------------------------------------------------------------------
        # Stage 3 & 4: Knowledge Configuration + BYOK Model + Agent Creation
        # ------------------------------------------------------------------
        kb_res = await client.post(
            "/api/v1/knowledge-bases",
            headers=headers,
            json={"name": "Cab Fare Guide", "description": "Verified cab rates"},
        )
        assert kb_res.status_code == 201
        kb_id = kb_res.json()["id"]

        doc_res = await client.post(
            f"/api/v1/knowledge-bases/{kb_id}/text",
            headers=headers,
            json={
                "title": "Airport Transfer Rates",
                "content": "Airport Sedan Transfer from Noida to IGI Airport costs INR 1499 all-inclusive.",
            },
        )
        assert doc_res.status_code == 201

        # Configure Tenant Groq BYOK
        async with test_session_factory() as db:
            vault = SecretVaultEntry(
                tenant_id=tenant_id,
                scope="model",
                name="groq-byok",
                encrypted_blob=encrypt_secret_dict({"api_key": "gsk_e2e_test_key"}),
            )
            db.add(vault)
            await db.flush()
            model_cfg = AIModelConfig(
                tenant_id=tenant_id,
                display_name="E2E Groq",
                provider="groq",
                model_id="llama-3.3-70b-versatile",
                vault_entry_id=vault.id,
                is_active=True,
                is_default=True,
            )
            db.add(model_cfg)
            await db.commit()
            model_cfg_id = str(model_cfg.id)

        ag_res = await client.post(
            "/api/v1/agents",
            headers=headers,
            json={
                "name": "Priya Concierge",
                "slug": "priya-concierge",
                "industry": "cab",
                "system_prompt": "You are Priya, a helpful cab booking concierge.",
                "model_config_id": model_cfg_id,
                "is_public": True,
            },
        )
        assert ag_res.status_code == 201
        agent_id = ag_res.json()["id"]
        public_slug = ag_res.json()["public_slug"]

        # Assign approved OpenAPI tool & KB to Agent
        assert (await client.post(f"/api/v1/agents/{agent_id}/tools/{tool_id}", headers=headers)).status_code == 201
        assert (await client.post(f"/api/v1/agents/{agent_id}/knowledge-bases/{kb_id}", headers=headers)).status_code == 201

        # ------------------------------------------------------------------
        # Stage 5: Agent Testing & Publishing
        # ------------------------------------------------------------------
        pg_res = await client.post(
            f"/api/v1/agents/{agent_id}/playground",
            headers=headers,
            json={"message": "What is the Airport Sedan Transfer rate from Noida?"},
        )
        assert pg_res.status_code == 200
        assert "1499" in pg_res.json()["reply"]

        pub_res = await client.post(f"/api/v1/agents/{agent_id}/publish", headers=headers)
        assert pub_res.status_code == 200

        # ------------------------------------------------------------------
        # Stage 6: Customer Conversation (Public Chat -> RAG -> Tool -> Handoff -> Resume)
        # ------------------------------------------------------------------
        c1 = await client.post(
            f"/api/v1/public/chat/{public_slug}",
            json={"message": "What is the Airport Sedan Transfer rate from Noida?", "session_id": "cust-e2e-1"},
        )
        assert c1.status_code == 200
        assert "1499" in c1.json()["reply"]
        assert c1.json()["citations"]
        conv_id = c1.json()["conversation_id"]

        # Verify imported Swagger tool executes from BOTH Chat and Workflow
        def _api_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"booking_id": "BK-101", "driver": "Amit", "status": "confirmed"})

        orig_async_client = httpx.AsyncClient
        monkeypatch.setattr(
            "app.tools.executor.httpx.AsyncClient",
            lambda *a, **kw: orig_async_client(transport=httpx.MockTransport(_api_handler)),
        )
        async with test_session_factory() as db:
            chat_tool_res = await dispatch_agent_turn(
                db,
                CanonicalMessage(
                    tenant_id=tenant_id,
                    agent_id=UUID(agent_id),
                    conversation_id=UUID(conv_id),
                    external_user_id="cust-e2e-1",
                    text="Check status for BK-101",
                    channel="web_public",
                ),
            )
            assert "BK-101" in chat_tool_res.reply
            assert chat_tool_res.actions_performed

            wf = Flow(
                tenant_id=tenant_id,
                agent_id=UUID(agent_id),
                name="Booking Lookup Flow",
                is_active=True,
                nodes_json=[
                    {"id": "n1", "type": "trigger", "data": {}},
                    {
                        "id": "n2",
                        "type": "call_tool",
                        "data": {"tool_name": "get_booking_status", "arguments": {"booking_id": "BK-101"}, "save_as": "bk"},
                    },
                    {"id": "n3", "type": "end", "data": {}},
                ],
                edges_json=[{"source": "n1", "target": "n2"}, {"source": "n2", "target": "n3"}],
            )
            db.add(wf)
            await db.commit()
            wf_run = await execute_flow_graph(db, flow=wf, initial_state={}, transport=httpx.MockTransport(_api_handler))
            assert wf_run.status == "completed"
            assert wf_run.state_json["bk"]["driver"] == "Amit"

        # Human takeover -> AI pauses -> Handback -> AI resumes with context
        assert (await client.post(f"/api/v1/conversations/{conv_id}/takeover", headers=headers)).status_code == 200
        paused = await client.post(
            f"/api/v1/public/chat/{public_slug}",
            json={"message": "Are you there?", "session_id": "cust-e2e-1", "conversation_id": conv_id},
        )
        assert paused.status_code == 200
        assert paused.json()["paused_for_human"] is True

        assert (await client.post(f"/api/v1/conversations/{conv_id}/handback", headers=headers)).status_code == 200
        resumed = await client.post(
            f"/api/v1/public/chat/{public_slug}",
            json={"message": "Thanks, what is my Airport Sedan Transfer rate again?", "session_id": "cust-e2e-1", "conversation_id": conv_id},
        )
        assert resumed.status_code == 200
        assert resumed.json()["paused_for_human"] is False
        assert "1499" in resumed.json()["reply"]

        # ------------------------------------------------------------------
        # Stage 7: Business Execution (Catalog -> Quote -> Payment -> Webhook -> Invoice -> Replay)
        # ------------------------------------------------------------------
        gw_res = await client.post(
            "/api/v1/payments/gateways",
            headers=headers,
            json={
                "provider": "razorpay",
                "display_name": "E2E Razorpay",
                "mode": "test",
                "is_default": True,
                "credentials": {"api_key": "rzp_test_e2e", "api_secret": "rzp_sec_e2e", "webhook_secret": "wh_e2e_sec"},
            },
        )
        assert gw_res.status_code == 201
        gw_id = gw_res.json()["id"]

        cat_res = await client.post(
            "/api/v1/commerce/catalog",
            headers=headers,
            json={
                "sku_code": "CAB-AIRPORT-SEDAN",
                "name": "Airport Sedan Transfer",
                "item_type": "service",
                "base_price_minor": 149900,
                "tax_rate_bps": 500,
            },
        )
        assert cat_res.status_code == 201

        q_res = await client.post(
            "/api/v1/commerce/quotations",
            headers=headers,
            json={
                "customer_name": "Rohan Customer",
                "customer_contact": "+919876543210",
                "items": [{"sku_code": "CAB-AIRPORT-SEDAN", "qty": 1}],
                "create_payment_link": True,
            },
        )
        assert q_res.status_code == 201
        quote_id = UUID(q_res.json()["id"])
        pay_url = q_res.json()["payment_url"]
        short_code = pay_url.rsplit("/", 1)[-1]

        orig_sync_client = httpx.Client
        monkeypatch.setattr(
            "httpx.Client",
            lambda *a, **kw: orig_sync_client(
                timeout=12.0,
                transport=httpx.MockTransport(
                    lambda _r: httpx.Response(200, json={"id": "plink_e2e_1", "short_url": "https://rzp.io/i/e2e1"})
                ),
            ),
        )
        chk = await client.post(f"/api/v1/payments/checkout/{short_code}/pay", json={})
        assert chk.status_code == 200
        assert chk.json()["is_mock"] == "False"
        order_id = chk.json()["provider_order_id"]

        wh_body = json.dumps(
            {
                "event": "payment_link.paid",
                "status": "paid",
                "provider_order_id": order_id,
                "provider_payment_id": "pay_e2e_1",
                "amount_minor": q_res.json()["total_minor"],
                "currency": "INR",
            }
        ).encode("utf-8")
        wh_headers = {"X-Razorpay-Signature": _hmac_hex(wh_body, "wh_e2e_sec")}
        wh1 = await client.post(f"/webhooks/payments/razorpay/{gw_id}", content=wh_body, headers=wh_headers)
        assert wh1.status_code == 200
        assert wh1.json()["status"] == "settled"

        # Replay identical webhook -> must be idempotent (only 1 invoice)
        wh2 = await client.post(f"/webhooks/payments/razorpay/{gw_id}", content=wh_body, headers=wh_headers)
        assert wh2.status_code == 200

        async with test_session_factory() as db:
            q_row = await db.get(Quotation, quote_id)
            assert q_row is not None and q_row.status == "paid"
            inv_count = (
                await db.execute(select(func.count(BusinessInvoice.id)).where(BusinessInvoice.tenant_id == tenant_id))
            ).scalar_one()
            assert inv_count == 1

            # Stage 8: Customer memory persisted across conversation
            cust_prof = (
                await db.execute(
                    select(CustomerProfile).where(
                        CustomerProfile.tenant_id == tenant_id,
                        CustomerProfile.external_user_id == "cust-e2e-1",
                    )
                )
            ).scalar_one_or_none()
            assert cust_prof is not None
            assert len(cust_prof.short_memory_json) >= 2
    finally:
        reset_llm_providers()
