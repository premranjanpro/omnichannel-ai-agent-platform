from uuid import UUID

import pytest

from app.database.models import Conversation
from app.orchestration.runtime import CanonicalMessage, run_agent_turn


@pytest.mark.asyncio
async def test_flow_graph_approval_email_idempotency_and_handoff(
    client, test_session_factory, monkeypatch
) -> None:
    sent_emails: list[dict] = []

    def fake_smtp_sender(*, to_email: str, subject: str, body: str, **_kwargs):
        sent_emails.append({"to": to_email, "subject": subject, "body": body})
        return {"transport": "mock_smtp", "to": to_email}

    # Register tenant & create agent
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Flow Test Org",
            "tenant_slug": "flow-org",
            "full_name": "Flow Owner",
            "email": "owner@floworg.com",
            "password": "Password123!",
        },
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    tenant_id = UUID(reg.json()["tenant_id"])

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Workflow Agent", "slug": "wf-agent"},
    )
    agent_id = UUID(ag.json()["id"])

    # 1. Channel-agnostic AgentRuntime test (WhatsApp channel + human handoff pause)
    async with test_session_factory() as session:
        wa_res = await run_agent_turn(
            session,
            CanonicalMessage(
                tenant_id=tenant_id,
                agent_id=agent_id,
                text="Hi on WhatsApp",
                channel="whatsapp",
                external_user_id="+919999999999",
            ),
        )
        assert wa_res.channel == "whatsapp"
        assert "Hi on WhatsApp" in wa_res.reply
        assert wa_res.paused_for_human is False

        # Simulate human operator taking over conversation
        conv = await session.get(Conversation, wa_res.conversation_id)
        assert conv is not None
        conv.status = "human_assigned"
        await session.commit()

        paused_res = await run_agent_turn(
            session,
            CanonicalMessage(
                tenant_id=tenant_id,
                agent_id=agent_id,
                text="Are you there?",
                channel="whatsapp",
                external_user_id="+919999999999",
            ),
        )
        assert paused_res.paused_for_human is True
        assert paused_res.reply == ""

    # 2. Create Visual Flow Graph (Trigger -> Condition -> AI Reply -> Approval Email)
    flow_res = await client.post(
        "/api/v1/flows",
        headers=headers,
        json={
            "agent_id": str(agent_id),
            "name": "Admission Email Flow",
            "nodes": [
                {"id": "n1", "type": "trigger", "data": {}},
                {
                    "id": "n2",
                    "type": "condition",
                    "data": {"variable": "intent", "operator": "equals", "value": "admission"},
                },
                {
                    "id": "n3",
                    "type": "ai_reply",
                    "data": {"prompt": "Welcome parent to Sunrise School admissions."},
                },
                {
                    "id": "n4",
                    "type": "approval_action",
                    "data": {
                        "to_email": "parent@example.com",
                        "subject": "Sunrise School Admission Details",
                    },
                },
            ],
            "edges": [
                {"id": "e1", "source": "n1", "target": "n2"},
                {"id": "e2", "source": "n2", "target": "n3", "label": "true"},
                {"id": "e3", "source": "n3", "target": "n4"},
            ],
        },
    )
    assert flow_res.status_code == 201
    flow_id = flow_res.json()["id"]

    # 3. Run Flow -> should pause at waiting_approval
    run_res = await client.post(
        f"/api/v1/flows/{flow_id}/run",
        headers=headers,
        json={"initial_state": {"intent": "admission"}},
    )
    assert run_res.status_code == 200
    run_data = run_res.json()
    assert run_data["status"] == "waiting_approval"
    assert len(run_data["steps_trace"]) == 4
    approval_id = run_data["state"]["approval_request_id"]

    # 4. Approve email -> sends once; duplicate approve -> idempotent replay (still 1 send)
    # Patch default sender inside app.email.service module
    import app.email.service as email_svc

    monkeypatch.setattr(email_svc, "default_smtp_sender", fake_smtp_sender)

    # Note: execute_approved_email uses default arg bound at import time, so pass via monkeypatch on smtp
    import smtplib

    class FakeSMTP:
        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def send_message(self, msg):
            sent_emails.append({"to": msg["To"], "subject": msg["Subject"]})

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)

    dec1 = await client.post(
        f"/api/v1/approvals/{approval_id}/decide",
        headers=headers,
        json={"decision": "approve"},
    )
    assert dec1.status_code == 200
    assert dec1.json()["status"] == "executed"
    assert dec1.json()["idempotent_replay"] is False
    assert len(sent_emails) == 1

    # Duplicate approval call must NOT send email a second time
    dec2 = await client.post(
        f"/api/v1/approvals/{approval_id}/decide",
        headers=headers,
        json={"decision": "approve"},
    )
    assert dec2.status_code == 200
    assert dec2.json()["idempotent_replay"] is True
    assert len(sent_emails) == 1
