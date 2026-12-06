from uuid import uuid4

import pytest

from app.core.vault import encrypt_secret_dict
from app.database.models import Agent, McpConnection, PaymentGatewayConfig, SecretVaultEntry, Tenant
from app.llm.base import ToolSpec
from app.mcp.hub import invoke_mcp_with_governance
from app.tools.openapi_importer import parse_openapi_spec
from app.tools.unified_registry import RegisteredToolBinding, execute_unified_tool


def test_openapi_30_31_and_swagger_20_preserve_all_json_schema_constraints():
    # 1. OpenAPI 3.0
    oa30 = {
        "openapi": "3.0.3",
        "info": {"title": "V30", "version": "1.0"},
        "paths": {
            "/orders": {
                "post": {
                    "operationId": "create_order_30",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "qty": {"type": "integer", "minimum": 1, "exclusiveMaximum": True, "maximum": 100, "multipleOf": 5},
                                        "tags": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 5, "uniqueItems": True},
                                        "meta": {"type": "object", "minProperties": 1, "maxProperties": 4},
                                    },
                                }
                            }
                        }
                    },
                }
            }
        },
    }
    t30 = parse_openapi_spec(oa30)[0].parameters_schema["properties"]
    assert t30["qty"]["multipleOf"] == 5
    assert t30["qty"]["exclusiveMaximum"] is True
    assert t30["tags"]["minItems"] == 1 and t30["tags"]["maxItems"] == 5 and t30["tags"]["uniqueItems"] is True
    assert t30["meta"]["minProperties"] == 1 and t30["meta"]["maxProperties"] == 4

    # 2. OpenAPI 3.1 (union types + numeric exclusiveMinimum)
    oa31 = {
        "openapi": "3.1.0",
        "info": {"title": "V31", "version": "1.0"},
        "paths": {
            "/quotes": {
                "post": {
                    "operationId": "create_quote_31",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "amount": {"type": ["number", "null"], "exclusiveMinimum": 0, "default": 50},
                                    },
                                }
                            }
                        }
                    },
                }
            }
        },
    }
    t31 = parse_openapi_spec(oa31)[0].parameters_schema["properties"]
    assert t31["amount"]["type"] == ["number", "null"]
    assert t31["amount"]["exclusiveMinimum"] == 0
    assert t31["amount"]["default"] == 50

    # 3. Swagger 2.0
    sw20 = {
        "swagger": "2.0",
        "info": {"title": "V20", "version": "1.0"},
        "paths": {
            "/items": {
                "get": {
                    "operationId": "list_items_20",
                    "parameters": [
                        {"name": "limit", "in": "query", "type": "integer", "minimum": 1, "maximum": 50, "multipleOf": 5},
                    ],
                }
            }
        },
    }
    t20 = parse_openapi_spec(sw20)[0].parameters_schema["properties"]
    assert t20["limit"]["minimum"] == 1 and t20["limit"]["maximum"] == 50 and t20["limit"]["multipleOf"] == 5


@pytest.mark.asyncio
async def test_mcp_circuit_breaker_classifies_tool_vs_infra_errors(monkeypatch, test_session_factory):
    mode = {"type": "tool"}

    async def fake_call_mcp(*_a, **_k):
        if mode["type"] == "tool":
            return {"is_error": True, "error": "Invalid customer_id input"}
        return {"is_error": True, "error": "HTTP 503 connection timeout"}

    monkeypatch.setattr("app.mcp.hub.call_mcp_tool_http", fake_call_mcp)

    async with test_session_factory() as db:
        t = Tenant(name="McpErrT", slug=f"mcpe-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()
        conn = McpConnection(
            tenant_id=t.id, name="ErrMCP", transport_type="streamable_http",
            server_url="https://mcp.example.com", status="active",
        )
        db.add(conn)
        await db.commit()

        # 4 consecutive tool_errors must NOT trip circuit breaker
        for _ in range(4):
            res = await invoke_mcp_with_governance(db, conn=conn, kind="tool", target_name="t1", arguments={})
            assert res["error_category"] == "tool_error"
            assert conn.circuit_state == "closed"
            assert conn.consecutive_failures == 0

        # 3 consecutive infra_errors MUST trip circuit breaker
        mode["type"] = "infra"
        for _ in range(3):
            res = await invoke_mcp_with_governance(db, conn=conn, kind="tool", target_name="t1", arguments={})
            assert res["error_category"] == "infra_error"
        assert conn.consecutive_failures == 3
        assert conn.circuit_state == "open"


@pytest.mark.asyncio
async def test_payment_tool_explicit_validation_and_deduplication(test_session_factory):
    async with test_session_factory() as db:
        t = Tenant(name="PayValT", slug=f"payv-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()
        ag = Agent(
            tenant_id=t.id, name="PayAg", slug=f"payag-{uuid4().hex[:6]}",
            public_slug=f"pub-pay-{uuid4().hex[:6]}", industry="cab", status="active",
        )
        db.add(ag)
        vault = SecretVaultEntry(
            tenant_id=t.id, scope="payment", name="rp_creds",
            encrypted_blob=encrypt_secret_dict({"key_id": "rzp_test", "key_secret": "sec"}),
        )
        db.add(vault)
        await db.flush()
        db.add(PaymentGatewayConfig(scope="tenant", tenant_id=t.id, provider="razorpay", display_name="Razorpay", vault_entry_id=vault.id, is_active=True))
        await db.commit()

        binding = RegisteredToolBinding(
            spec=ToolSpec(name="create_dynamic_payment_link", description="Pay", parameters_schema={}),
            kind="builtin_payment",
            raw_tool_name="create_dynamic_payment_link",
        )
        conv_id = uuid4()

        # 1. Missing / zero / negative amount rejected (no silent 100 INR default!)
        for bad_args in [
            {"purpose": "booking", "entity_id": "b1"},
            {"amount_inr": 0, "purpose": "booking", "entity_id": "b1"},
            {"amount_inr": -50, "purpose": "booking", "entity_id": "b1"},
            {"amount_inr": 9999999, "purpose": "booking", "entity_id": "b1"},
            {"amount_inr": 500, "purpose": "booking", "entity_id": "b1", "currency": "XYZ"},
            {"amount_inr": 500, "purpose": "booking", "entity_type": "booking"},
        ]:
            err = await execute_unified_tool(
                db, tenant_id=t.id, agent_id=ag.id, conversation_id=conv_id,
                binding=binding, arguments=bad_args,
            )
            assert "error" in err, f"Expected error for {bad_args}"

        # 2. Valid booking payment creates link, duplicate call returns same link (deduplicated=True)
        first = await execute_unified_tool(
            db, tenant_id=t.id, agent_id=ag.id, conversation_id=conv_id,
            binding=binding,
            arguments={"amount_inr": 1200, "purpose": "booking", "entity_type": "booking", "entity_id": "bk_101"},
        )
        assert first["deduplicated"] is False
        assert first["result"]["amount_inr"] == 1200

        second = await execute_unified_tool(
            db, tenant_id=t.id, agent_id=ag.id, conversation_id=conv_id,
            binding=binding,
            arguments={"amount_inr": 1200, "purpose": "booking", "entity_type": "booking", "entity_id": "bk_101"},
        )
        assert second["deduplicated"] is True
        assert second["result"]["short_code"] == first["result"]["short_code"]
