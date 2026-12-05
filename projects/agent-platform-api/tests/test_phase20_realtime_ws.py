import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.asyncio
async def test_realtime_websocket_broadcast_and_message_quoting(
    client, test_session_factory
) -> None:
    # 1. Register Tenant A and create public agent
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Realtime Co",
            "tenant_slug": "realtime-co",
            "full_name": "Operator",
            "email": "op@realtimeco.com",
            "password": "Password123!",
        },
    )
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Live Bot", "slug": "live-bot", "is_public": True},
    )
    pub_slug = ag.json()["public_slug"]

    # 2. Override get_db on sync TestClient for WebSocket connection test
    from app.database.session import get_db

    async def override_get_db():
        async with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as sync_client:
            with sync_client.websocket_connect(f"/ws/inbox?token={token}") as ws_inbox:
                with sync_client.websocket_connect(
                    f"/ws/public/{pub_slug}?session_id=live_sess_1"
                ) as ws_pub:
                    # Visitor sends first message -> both ws_inbox and ws_pub receive real-time events
                    r1 = sync_client.post(
                        f"/api/v1/public/chat/{pub_slug}",
                        json={"message": "What is the admission fee?", "session_id": "live_sess_1"},
                    )
                    assert r1.status_code == 200
                    conv_id = r1.json()["conversation_id"]
                    ai_msg_id = r1.json()["message_id"]

                    inbox_ev1 = ws_inbox.receive_json()
                    inbox_ev2 = ws_inbox.receive_json()
                    assert inbox_ev1["event"] == "new_message"
                    assert inbox_ev1["message"]["role"] == "user"
                    assert inbox_ev2["message"]["role"] == "assistant"

                    pub_ev = ws_pub.receive_json()
                    assert pub_ev["event"] == "new_message"
                    assert pub_ev["message"]["id"] == ai_msg_id

                    # Visitor quotes AI message via reply_to_message_id
                    r2 = sync_client.post(
                        f"/api/v1/public/chat/{pub_slug}",
                        json={
                            "message": "Can I pay this online?",
                            "session_id": "live_sess_1",
                            "conversation_id": conv_id,
                            "reply_to_message_id": ai_msg_id,
                        },
                    )
                    assert r2.status_code == 200
                    _ = ws_inbox.receive_json()
                    _ = ws_inbox.receive_json()
                    _ = ws_pub.receive_json()

                    # Operator sends manual reply quoting ai_msg_id -> pushed to ws_pub in real time!
                    op_res = sync_client.post(
                        f"/api/v1/conversations/{conv_id}/operator-reply",
                        headers=headers,
                        json={
                            "message": "Yes, you can pay via Razorpay link!",
                            "reply_to_message_id": ai_msg_id,
                        },
                    )
                    assert op_res.status_code == 200
                    pub_op_ev = ws_pub.receive_json()
                    assert pub_op_ev["message"]["provider"] == "human_operator"
                    assert pub_op_ev["message"]["reply_to_message_id"] == ai_msg_id
                    assert "Razorpay link" in pub_op_ev["message"]["content"]
    finally:
        app.dependency_overrides.clear()
