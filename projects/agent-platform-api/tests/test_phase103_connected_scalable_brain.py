"""Phase 103: Pluggable Brain Registry, Working Memory, Flow<->Commerce Registry, MCP v2 Ops Tools, & Autonomous Jobs."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from app.database.models import BroadcastOffer, ChannelOutbox, Conversation, LeadRecord
from app.growth.service import reset_in_memory_claim_locks
from app.orchestration.autonomous_jobs import (
    process_due_followups_and_feedback,
    reopen_expired_broadcast_offers,
)
from app.orchestration.interfaces import (
    list_brain_engines,
    register_brain_engine,
    resolve_brain_engine,
)
from app.orchestration.working_memory import (
    format_working_memory_prompt,
    merge_working_memory,
)
from httpx import AsyncClient
from sqlalchemy import select


@pytest.mark.asyncio
async def test_phase103_pluggable_brain_flow_commerce_mcp_ops_and_autonomous_jobs(
    client: AsyncClient,
    test_session_factory,
) -> None:
    reset_in_memory_claim_locks()
    suffix = uuid.uuid4().hex[:6]

    # 1. Pluggable Brain Engine Registry works cleanly
    assert "default" in list_brain_engines()

    async def _custom_brain(db, msg):
        return {"engine": "custom_v2"}

    register_brain_engine("custom_v2", _custom_brain)
    assert resolve_brain_engine("custom_v2") is _custom_brain

    # 2. Structured Working Memory merges slots & active deal state cleanly
    wm = merge_working_memory(
        None,
        slots={"city": "Delhi", "qty": 3},
        active_quote_number="QT-202612-0001",
        active_lead_id="lead-123",
        campaign_code="go123",
    )
    wm_text = format_working_memory_prompt(wm)
    assert "city=Delhi" in wm_text
    assert "QT-202612-0001" in wm_text
    assert "go123" in wm_text

    # Setup tenant, agent, and operator MCP v2 key
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": f"ConnectedBrain {suffix}",
            "tenant_slug": f"connbrain-{suffix}",
            "full_name": "Architect Owner",
            "email": f"arch-{suffix}@example.com",
            "password": "Password123!",
            "industry": "ecommerce",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ag_res = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={
            "name": "Connected Sales Agent",
            "slug": f"conn-agent-{suffix}",
            "industry": "ecommerce",
            "system_prompt": "Help customers end to end.",
            "is_public": True,
        },
    )
    assert ag_res.status_code == 201, ag_res.text
    agent_id = ag_res.json()["id"]

    op_key_res = await client.post(
        "/api/v1/commerce/api-keys",
        headers=headers,
        json={"name": "MCP Full Ops", "role_scope": "operator", "scopes": ["read", "write"]},
    )
    assert op_key_res.status_code == 201, op_key_res.text
    mcp_headers = {"Authorization": f"Bearer {op_key_res.json()['api_key']}"}

    # 3. Create a visual Flow that calls `commerce:calculate_math` via Pluggable Flow Action Registry
    flow_res = await client.post(
        "/api/v1/flows",
        headers=headers,
        json={
            "agent_id": agent_id,
            "name": "Auto GST Quote Calculator",
            "description": "on_payment_settled test flow",
            "nodes": [
                {"id": "n1", "type": "trigger", "data": {}},
                {
                    "id": "n2",
                    "type": "call_tool",
                    "data": {
                        "tool_name": "commerce:calculate_math",
                        "output_var": "math_out",
                        "arguments": {
                            "mode": "quote_totals",
                            "params": {
                                "line_items": [
                                    {
                                        "title": "Test Item",
                                        "qty": 1,
                                        "unit_price_minor": 100000,
                                        "tax_rate_bps": 1800,
                                    }
                                ]
                            },
                        },
                    },
                },
                {"id": "n3", "type": "end", "data": {}},
            ],
            "edges": [
                {"source": "n1", "target": "n2"},
                {"source": "n2", "target": "n3"},
            ],
        },
    )
    assert flow_res.status_code == 201, flow_res.text
    flow_id = flow_res.json()["id"]

    # 4. Trigger that visual Flow directly from MCP v2 (`trigger_workflow`)!
    wf_call = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "trigger_workflow",
                "arguments": {"flow_id": flow_id, "input_state": {"requested_by": "claude"}},
            },
        },
    )
    assert wf_call.status_code == 200, wf_call.text
    wf_out = wf_call.json()["result"]["structuredContent"]
    assert wf_out["status"].lower() == "completed", wf_out
    assert wf_out["state"]["math_out"]["total_minor"] == 118000

    # 5. Create a Lead via MCP v2 `upsert_record`, then dispatch Broadcast Offer via MCP v2 `dispatch_broadcast_offer`!
    lead_call = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "upsert_record",
                "arguments": {
                    "customer_name": "Priya Verma",
                    "contact_info": "+919822223333",
                    "domain_adapter": "commerce",
                    "metadata": {
                        "post_delivery_feedback_due_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
                    },
                },
            },
        },
    )
    assert lead_call.status_code == 200, lead_call.text
    lead_id = lead_call.json()["result"]["structuredContent"]["id"]

    bc_call = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "dispatch_broadcast_offer",
                "arguments": {
                    "lead_record_id": lead_id,
                    "title": "Urgent Delivery Job",
                    "summary_masked": "South Delhi -> Gurgaon",
                    "customer_payout_minor": 80000,
                    "claim_fee_minor": 8000,
                    "targets": [
                        {"target_name": "Partner 1", "target_identifier": "+919900001111"},
                        {"target_name": "Partner 2", "target_identifier": "+919900002222"},
                    ],
                },
            },
        },
    )
    assert bc_call.status_code == 200, bc_call.text
    bc_out = bc_call.json()["result"]["structuredContent"]
    assert bc_out["offers_count"] == 2
    offer_1_id = bc_out["offers"][0]["id"]
    offer_2_id = bc_out["offers"][1]["id"]

    # Partner 1 claims, then we simulate lock expiry in DB and run `reopen_expired_broadcast_offers`!
    claim_1 = await client.post(f"/api/v1/growth/broadcast-offers/{offer_1_id}/claim", headers=headers)
    assert claim_1.status_code == 200, claim_1.text

    async with test_session_factory() as db:
        o1 = await db.get(BroadcastOffer, uuid.UUID(offer_1_id))
        assert o1 is not None
        o1.lock_expires_at = datetime.now(UTC) - timedelta(minutes=5)
        await db.commit()

        reopened = await reopen_expired_broadcast_offers(db)
        assert reopened >= 1

        # 6. Run Autonomous Due Feedback Nudge Worker (idempotent!)
        queued_first = await process_due_followups_and_feedback(db)
        assert queued_first >= 1
        queued_second = await process_due_followups_and_feedback(db)
        assert queued_second == 0

        outbox_rows = (
            await db.execute(select(ChannelOutbox).where(ChannelOutbox.recipient == "+919822223333"))
        ).scalars().all()
        assert len(outbox_rows) == 1
        assert outbox_rows[0].payload_json["nudge_type"] == "post_delivery_feedback"

        # 6b. Default Outbox Dispatcher delivers PENDING outbox rows without needing custom sender_fn!
        from app.channels.outbox import process_outbox_batch

        ob_res = await process_outbox_batch(db, limit=10)
        assert ob_res["sent"] >= 1
        await db.refresh(outbox_rows[0])
        assert outbox_rows[0].status == "SENT"

    # Now Partner 2 can cleanly claim the reopened offer!
    claim_2 = await client.post(f"/api/v1/growth/broadcast-offers/{offer_2_id}/claim", headers=headers)
    assert claim_2.status_code == 200, claim_2.text
    assert claim_2.json()["status"] == "locked_pending_fee"

    # 7. Test MCP v2 `resolve_handoff` + verify hidden __working_memory__ never leaks to conversation messages API
    async with test_session_factory() as db:
        from app.orchestration.working_memory import save_conversation_working_memory

        lead_row = await db.get(LeadRecord, uuid.UUID(lead_id))
        assert lead_row is not None
        conv = Conversation(
            tenant_id=lead_row.tenant_id,
            agent_id=uuid.UUID(agent_id),
            channel="web_public",
            status="human_assigned",
            title="Escalated Checkout",
        )
        db.add(conv)
        await db.flush()
        await save_conversation_working_memory(
            db, tenant_id=lead_row.tenant_id, conversation_id=conv.id, memory=wm
        )
        await db.commit()
        conv_id = str(conv.id)

    msgs_res = await client.get(f"/api/v1/conversations/{conv_id}/messages", headers=headers)
    assert msgs_res.status_code == 200, msgs_res.text
    assert all(m["content"] != "__working_memory__" for m in msgs_res.json())

    res_call = await client.post(
        "/mcp/v2",
        headers=mcp_headers,
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "resolve_handoff",
                "arguments": {
                    "conversation_id": conv_id,
                    "resolution_summary": "Approved custom bulk shipping via MCP v2.",
                    "resume_ai": True,
                },
            },
        },
    )
    assert res_call.status_code == 200, res_call.text
    res_out = res_call.json()["result"]["structuredContent"]
    assert res_out["status"] == "ai_active"
