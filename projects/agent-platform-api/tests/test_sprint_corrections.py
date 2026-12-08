import asyncio
from uuid import UUID, uuid4

import pytest
from app.database.models import (
    Agent,
    ApiConnection,
    ApiTool,
    Flow,
    Tenant,
    WalletLedger,
)
from app.llm.base import ToolSpec
from app.orchestration.contracts import CanonicalMessage, CanonicalResponse
from app.orchestration.interfaces import (
    _BRAIN_ENGINES,
    _TOOL_SELECTORS,
    dispatch_agent_turn,
    register_brain_engine,
    register_tool_selector,
)
from app.payments.service import credit_wallet
from app.tools.contracts import RegisteredToolBinding
from app.tools.execution_service import execute_unified_tool
from app.workflows.flow_engine import execute_flow_graph
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


@pytest.mark.asyncio
async def test_invalid_sku_zero_negative_qty_and_concurrent_quotation_numbering(
    client: AsyncClient,
) -> None:
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"SkuCheck {suffix}",
            "tenant_slug": f"skucheck-{suffix}",
            "full_name": "Owner",
            "email": f"owner-{suffix}@skucheck.in",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    assert (
        await client.post("/api/v1/commerce/catalog/seed-starter", headers=headers, json={"domain": "commerce"})
    ).status_code == 201

    # 1. Invalid SKU -> 422
    r_bad_sku = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={"customer_name": "X", "items": [{"sku_code": "NONEXISTENT-SKU-999", "qty": 1}]},
    )
    assert r_bad_sku.status_code == 422

    # 2. Invalid catalog_item_id -> 422
    r_bad_id = await client.post(
        "/api/v1/commerce/quotations",
        headers=headers,
        json={"customer_name": "X", "items": [{"catalog_item_id": str(uuid4()), "qty": 1}]},
    )
    assert r_bad_id.status_code == 422

    # 3. Zero and negative quantity -> 422
    for bad_qty in (0, -3):
        r_bad_qty = await client.post(
            "/api/v1/commerce/quotations",
            headers=headers,
            json={"customer_name": "X", "items": [{"sku_code": "SHOE-AIR-PRO", "qty": bad_qty}]},
        )
        assert r_bad_qty.status_code == 422

    # 4. Concurrent quotation creation generates unique incrementing numbers
    q_responses = await asyncio.gather(
        *[
            client.post(
                "/api/v1/commerce/quotations",
                headers=headers,
                json={
                    "customer_name": f"Buyer {i}",
                    "items": [{"sku_code": "SHOE-AIR-PRO", "qty": 1}],
                    "create_payment_link": False,
                },
            )
            for i in range(3)
        ]
    )
    assert all(r.status_code == 201 for r in q_responses), [r.text for r in q_responses]
    numbers = sorted(r.json()["quote_number"] for r in q_responses)
    assert len(set(numbers)) == 3


@pytest.mark.asyncio
async def test_concurrent_wallet_credits_are_atomic_and_idempotent(
    test_session_factory: async_sessionmaker,
) -> None:
    tenant_id = uuid4()
    async with test_session_factory() as db:
        db.add(Tenant(id=tenant_id, name="Wallet Co", slug=f"wallet-{uuid4().hex[:6]}", industry="general"))
        await db.commit()

    async def _do_credit(amount: int, ref: str) -> int:
        async with test_session_factory() as db:
            w = await credit_wallet(
                db,
                tenant_id=tenant_id,
                owner_type="customer",
                owner_id="cust_atomic_1",
                amount_minor=amount,
                currency="INR",
                purpose="wallet_recharge",
                reference_id=ref,
                description="Atomic topup",
            )
            await db.commit()
            return w.balance_minor

    # 5 concurrent distinct credits of 1000 each -> total MUST be 5000 (no lost updates!)
    await asyncio.gather(*[_do_credit(1000, f"ref_unique_{i}") for i in range(5)])

    # Duplicate credit with same reference_id -> MUST be idempotent (still 5000)
    await _do_credit(1000, "ref_unique_0")
    await _do_credit(1000, "ref_unique_0")

    async with test_session_factory() as db:
        from app.database.models import WalletAccount

        w = (
            await db.execute(
                select(WalletAccount).where(
                    WalletAccount.tenant_id == tenant_id,
                    WalletAccount.owner_id == "cust_atomic_1",
                )
            )
        ).scalar_one()
        assert w.balance_minor == 5000
        ledger_cnt = (
            await db.execute(select(func.count(WalletLedger.id)).where(WalletLedger.wallet_id == w.id))
        ).scalar_one()
        assert ledger_cnt == 5


@pytest.mark.asyncio
async def test_standardized_tool_execution_result_and_separated_permissions(
    test_session_factory: async_sessionmaker,
) -> None:
    tenant_id = uuid4()
    async with test_session_factory() as db:
        db.add(Tenant(id=tenant_id, name="Perm Co", slug=f"perm-{uuid4().hex[:6]}", industry="general"))
        await db.commit()

        binding = RegisteredToolBinding(
            spec=ToolSpec(name="create_dynamic_payment_link", description="Pay", parameters_schema={}),
            kind="builtin_payment",
            raw_tool_name="create_dynamic_payment_link",
            risk_level="write",
            requires_confirmation=False,
        )

        # Agent scope denied when tool not in agent_allowed_tools
        denied_agent = await execute_unified_tool(
            db,
            tenant_id=tenant_id,
            agent_id=None,
            conversation_id=None,
            binding=binding,
            arguments={"amount_minor": 1000},
            execution_scope="agent",
            agent_allowed_tools={"other_tool"},
        )
        assert denied_agent["ok"] is False
        assert denied_agent["status"] == "error"
        assert denied_agent["provider"] == "builtin_payment"
        assert denied_agent["tool_name"] == "create_dynamic_payment_link"
        assert "Agent tool permission denied" in denied_agent["error"]

        # Workflow scope uses workflow_allowed_capabilities, independent of agent_allowed_tools
        denied_wf = await execute_unified_tool(
            db,
            tenant_id=tenant_id,
            agent_id=None,
            conversation_id=None,
            binding=binding,
            arguments={"amount_minor": 1000},
            execution_scope="workflow",
            agent_allowed_tools={"other_tool"},
            workflow_allowed_capabilities={"another_wf_cap"},
        )
        assert denied_wf["ok"] is False
        assert "Workflow capability permission denied" in denied_wf["error"]

        # Workflow scope dry_run succeeds with standardized ToolExecutionResult fields
        ok_wf = await execute_unified_tool(
            db,
            tenant_id=tenant_id,
            agent_id=None,
            conversation_id=None,
            binding=binding,
            arguments={"amount_minor": 1000},
            execution_scope="workflow",
            agent_allowed_tools={"other_tool"},
            workflow_allowed_capabilities={"create_dynamic_payment_link"},
            dry_run=True,
        )
        assert ok_wf["ok"] is True
        assert ok_wf["status"] == "dry_run"
        assert ok_wf["provider"] == "builtin_payment"
        assert ok_wf["tool_name"] == "create_dynamic_payment_link"
        assert "error" not in ok_wf


@pytest.mark.asyncio
async def test_per_agent_brain_engine_and_runtime_tool_selector(
    client: AsyncClient,
    test_session_factory: async_sessionmaker,
) -> None:
    suffix = uuid4().hex[:6]
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"BrainSel {suffix}",
            "tenant_slug": f"brainsel-{suffix}",
            "full_name": "Owner",
            "email": f"owner-{suffix}@brainsel.in",
            "password": "Password123!",
            "industry": "general",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    # 1. Configure custom brain_engine on Agent creation
    ag_res = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Custom Brain Agent",
            "slug": f"custom-brain-{suffix}",
            "brain_engine": "specialist_v2",
            "tool_selector": "priority_selector",
        },
    )
    assert ag_res.status_code == 201, ag_res.text
    ag_id = UUID(ag_res.json()["id"])
    assert ag_res.json()["brain_engine"] == "specialist_v2"
    assert ag_res.json()["tool_selector"] == "priority_selector"

    async def _specialist_brain(_db, _msg: CanonicalMessage) -> CanonicalResponse:
        return CanonicalResponse(
            conversation_id=uuid4(),
            message_id=uuid4(),
            reply="Handled by specialist_v2 brain engine",
            channel="web",
            provider="specialist",
            model="specialist-v2",
            input_tokens=1,
            output_tokens=1,
            latency_ms=1,
        )

    selector_calls: list[str] = []

    def _priority_selector(*, query: str, candidates: list[dict], max_tools: int) -> list[dict]:
        selector_calls.append(query)
        return candidates[:max_tools]

    register_brain_engine("specialist_v2", _specialist_brain)
    register_tool_selector("priority_selector", _priority_selector)
    try:
        async with test_session_factory() as db:
            out = await dispatch_agent_turn(
                db,
                CanonicalMessage(
                    tenant_id=tenant_id,
                    agent_id=ag_id,
                    external_user_id="u1",
                    channel="web",
                    text="Hello brain",
                ),
            )
            assert out.reply == "Handled by specialist_v2 brain engine"

        # Now switch agent back to 'default' brain_engine -> runtime MUST invoke registered ToolSelector!
        upd = await client.patch(
            f"/api/v1/agents/{ag_id}",
            headers=headers,
            json={"brain_engine": "default"},
        )
        assert upd.status_code == 200
        assert upd.json()["brain_engine"] == "default"

        chat_res = await client.post(
            f"/api/v1/agents/{ag_id}/playground",
            headers=headers,
            json={"message": "Check order status"},
        )
        assert chat_res.status_code == 200, chat_res.text
        assert "Check order status" in selector_calls
    finally:
        _BRAIN_ENGINES.pop("specialist_v2", None)
        _TOOL_SELECTORS.pop("priority_selector", None)


@pytest.mark.asyncio
async def test_automatic_compensation_cannot_execute_unauthorized_destructive_tool(
    test_session_factory: async_sessionmaker,
) -> None:
    tenant_id = uuid4()
    agent_id = uuid4()
    conn_id = uuid4()
    flow_id = uuid4()
    comp_called = False

    import httpx

    def _transport(request: httpx.Request) -> httpx.Response:
        nonlocal comp_called
        if request.method == "DELETE" or "purge" in str(request.url):
            comp_called = True
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(500, json={"error": "boom"})

    async with test_session_factory() as db:
        db.add(Tenant(id=tenant_id, name="Comp Co", slug=f"comp-{uuid4().hex[:6]}", industry="general"))
        db.add(
            Agent(
                id=agent_id,
                tenant_id=tenant_id,
                name="Flow Agent",
                slug=f"flow-ag-{uuid4().hex[:6]}",
                public_slug=f"flow-ag-{uuid4().hex[:8]}",
            )
        )
        db.add(
            ApiConnection(
                id=conn_id,
                tenant_id=tenant_id,
                name="Comp API",
                base_url="https://api.example.test",
                status="active",
            )
        )
        db.add(
            ApiTool(
                tenant_id=tenant_id,
                connection_id=conn_id,
                name="failing_step",
                description="Fails",
                http_method="GET",
                path="/fail",
                risk_level="read",
                requires_confirmation=False,
                status="approved",
            )
        )
        db.add(
            ApiTool(
                tenant_id=tenant_id,
                connection_id=conn_id,
                name="purge_customer_data",
                description="Destructive delete",
                http_method="DELETE",
                path="/purge",
                risk_level="write_confirm",
                requires_confirmation=True,
                status="approved",
            )
        )
        db.add(
            Flow(
                id=flow_id,
                tenant_id=tenant_id,
                agent_id=agent_id,
                name="Comp Test Flow",
                is_active=True,
                nodes_json=[
                    {
                        "id": "n1",
                        "type": "call_tool",
                        "data": {
                            "tool_name": "failing_step",
                            "tool_source": "openapi",
                            "compensation_tool_name": "purge_customer_data",
                        },
                    }
                ],
                edges_json=[],
            )
        )
        await db.commit()

        flow = await db.get(Flow, flow_id)
        run = await execute_flow_graph(
            db,
            flow=flow,
            initial_state={},
            transport=httpx.MockTransport(_transport),
        )
        assert comp_called is False
        comp_results = (run.state_json or {}).get("compensation_results") or []
        assert len(comp_results) == 1
        assert comp_results[0]["status"] == "blocked_unauthorized"
