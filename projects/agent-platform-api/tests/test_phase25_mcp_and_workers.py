import sys
from pathlib import Path

import pytest
from app.core.mailer import sent_outbox

STARTER_ROOT = Path(__file__).resolve().parents[3]
MCP_APP_DIR = STARTER_ROOT / "projects" / "mcp-servers" / "app"
WORKERS_DIR = STARTER_ROOT / "projects" / "agent-workers"
for p in (MCP_APP_DIR, WORKERS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import server as mcp_srv  # type: ignore[import-not-found]
from tasks.campaigns import process_whatsapp_campaign  # type: ignore[import-not-found]
from tasks.emails import process_transactional_email  # type: ignore[import-not-found]
from tasks.evals import process_eval_suite_run  # type: ignore[import-not-found]
from tenant_scope import set_mcp_session_factory  # type: ignore[import-not-found]


@pytest.mark.asyncio
async def test_multitenant_mcp_server_and_agent_workers(client, test_session_factory) -> None:
    # 1. Setup Tenant A & Tenant B
    reg_a = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Acme School",
            "tenant_slug": "acme-school-25",
            "full_name": "Admin A",
            "email": "admin25a@acme.edu",
            "password": "Password123!",
        },
    )
    assert reg_a.status_code == 201
    tenant_a_id = reg_a.json()["tenant_id"]
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}

    reg_b = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Other Corp",
            "tenant_slug": "other-corp-25",
            "full_name": "Admin B",
            "email": "admin25b@other.com",
            "password": "Password123!",
        },
    )
    assert reg_b.status_code == 201
    tenant_b_id = reg_b.json()["tenant_id"]

    ag = await client.post(
        "/api/v1/agents",
        headers=headers_a,
        json={"name": "Acme Counselor", "slug": "acme-counselor", "is_public": True},
    )
    assert ag.status_code == 201

    kb = await client.post("/api/v1/knowledge-bases", headers=headers_a, json={"name": "Prospectus"})
    assert kb.status_code == 201
    kb_id = kb.json()["id"]

    up = await client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers_a,
        files={"file": ("fees.txt", b"Annual tuition fee is INR 30,000.", "text/plain")},
    )
    assert up.status_code == 201

    # 2. Test Multi-Tenant MCP Server tools directly against test DB session factory
    set_mcp_session_factory(test_session_factory)
    try:
        agents = await mcp_srv.list_tenant_agents(tenant_a_id)
        assert len(agents) == 1 and agents[0]["slug"] == "acme-counselor"

        kbs = await mcp_srv.list_tenant_knowledge_bases(tenant_a_id)
        assert len(kbs) == 1 and kbs[0]["id"] == kb_id

        hits = await mcp_srv.rag_search_knowledge_base(tenant_a_id, kb_id, "tuition fee", top_k=3)
        assert len(hits) >= 1 and "30,000" in hits[0]["content"]

        # Cross-tenant KB access via MCP must be blocked
        with pytest.raises(PermissionError):
            await mcp_srv.rag_search_knowledge_base(tenant_b_id, kb_id, "tuition fee")

        pdf = await mcp_srv.generate_tenant_pdf_report(
            tenant_a_id, "mcp_summary.pdf", "MCP Report", ["Fee: 30,000"]
        )
        assert pdf["download_url"].startswith("/api/v1/files/download/")

        quota = await mcp_srv.get_tenant_quota_status(tenant_a_id)
        assert quota["tenant_slug"] == "acme-school-25"
    finally:
        set_mcp_session_factory(None)

    # 3. Test Agent-Workers background tasks
    sent_outbox.clear()
    email_res = await process_transactional_email(
        {},
        to_email="parent@example.com",
        subject="Fee Receipt",
        text_body="Received INR 30,000.",
    )
    assert email_res["delivery_status"] in {"logged_local", "sent_smtp"}
    assert len(sent_outbox) == 1

    # Eval suite worker task
    ev = await client.post(
        "/api/v1/ops/evals",
        headers=headers_a,
        json={
            "agent_id": ag.json()["id"],
            "name": "Fee Check",
            "test_cases": [{"query": "What is tuition fee?", "expected_keywords": []}],
        },
    )
    assert ev.status_code == 201
    suite_id = ev.json()["eval_id"]
    ev_run = await process_eval_suite_run({"session_factory": test_session_factory}, tenant_a_id, suite_id)
    assert ev_run["score"] == 1.0
    assert ev_run["passed"] == 1

    # Campaign worker task (create WhatsApp channel + template + campaign record)
    conn = await client.post(
        "/api/v1/channels/whatsapp/connect",
        headers=headers_a,
        json={
            "agent_id": ag.json()["id"],
            "waba_id": "waba_25",
            "phone_number_id": "250011223344",
            "access_token": "EAAB_mock_25",
            "app_secret": "secret_25",
            "verify_token": "verify_25",
        },
    )
    channel_id = conn.json()["channel_id"]
    tpl = await client.post(
        "/api/v1/channels/whatsapp/templates",
        headers=headers_a,
        json={
            "channel_id": channel_id,
            "name": "fee_reminder_25",
            "category": "UTILITY",
            "language": "en",
            "body_text": "Fee due soon.",
        },
    )
    from uuid import UUID

    from app.database.models import BroadcastCampaign

    async with test_session_factory() as db:
        camp = BroadcastCampaign(
            tenant_id=UUID(tenant_a_id),
            name="Worker Blast",
            channel="whatsapp",
            template_id=UUID(tpl.json()["id"]),
            recipients_json=[{"phone": "+919876543210"}, {"phone": "+919800000000"}],
            status="queued",
        )
        db.add(camp)
        await db.commit()
        await db.refresh(camp)
        camp_id = str(camp.id)

    sent_phones: list[str] = []

    async def fake_wa_tpl(*, to_wa_id: str, **kwargs):
        sent_phones.append(to_wa_id)
        return {"messages": [{"id": f"wamid.{to_wa_id}"}]}

    camp_res = await process_whatsapp_campaign(
        {"session_factory": test_session_factory, "send_whatsapp_template_fn": fake_wa_tpl},
        camp_id,
    )
    assert camp_res["status"] == "completed"
    assert camp_res["sent"] == 2
    assert len(sent_phones) == 2
