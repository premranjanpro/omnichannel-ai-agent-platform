import hashlib
import hmac
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.channels.voice.router import _verify_voice_webhook_auth
from app.channels.whatsapp.router import _claim_wamid
from app.core.vault import encrypt_secret_dict
from app.database.models import Agent, ApiConnection, ApiTool, Base, Flow, SecretVaultEntry, Tenant, VoiceChannel
from app.realtime.ws_manager import RealtimeHub
from app.workflows.flow_engine import execute_flow_graph, resume_flow_run


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_multistep_workflow_saves_state_and_resumes_from_failure(db_session: AsyncSession):
    tenant = Tenant(name="Cab Co", slug="cab-co-wf")
    db_session.add(tenant)
    await db_session.flush()

    agent = Agent(tenant_id=tenant.id, name="Cab Agent", slug="cab-agent-wf", public_slug=f"cab-{uuid4().hex[:8]}")
    db_session.add(agent)
    await db_session.flush()

    conn = ApiConnection(
        tenant_id=tenant.id,
        name="Cab API",
        base_url="https://cab.example.com",
        allow_private_network=True,
    )
    db_session.add(conn)
    await db_session.flush()

    search_tool = ApiTool(
        tenant_id=tenant.id,
        connection_id=conn.id,
        name="search_cabs",
        description="Search cabs",
        http_method="GET",
        path="/cabs",
        parameters_schema={"type": "object", "properties": {"pickup": {"type": "string", "in": "query"}}, "required": ["pickup"]},
        status="approved",
    )
    book_tool = ApiTool(
        tenant_id=tenant.id,
        connection_id=conn.id,
        name="create_cab_booking",
        description="Book cab",
        http_method="POST",
        path="/book",
        parameters_schema={"type": "object", "properties": {"cab_id": {"type": "string"}}, "required": ["cab_id"]},
        status="approved",
    )
    db_session.add_all([search_tool, book_tool])
    await db_session.flush()

    flow = Flow(
        tenant_id=tenant.id,
        agent_id=agent.id,
        name="Cab Booking Workflow",
        nodes_json=[
            {"id": "n1", "type": "trigger", "data": {}},
            {"id": "n2", "type": "call_tool", "data": {"tool_name": "search_cabs", "arguments": {"pickup": "{{pickup}}"}, "save_as": "search_res"}},
            {"id": "n3", "type": "call_tool", "data": {"tool_name": "create_cab_booking", "arguments": {"cab_id": "{{search_res.cab_id}}"}, "save_as": "booking_res"}},
        ],
        edges_json=[
            {"source": "n1", "target": "n2"},
            {"source": "n2", "target": "n3"},
        ],
    )
    db_session.add(flow)
    await db_session.commit()

    calls = {"search": 0, "book": 0}

    def fail_booking_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/cabs":
            calls["search"] += 1
            return httpx.Response(200, json={"cab_id": "CAB-77"})
        calls["book"] += 1
        return httpx.Response(500, json={"error": "payment gateway down"})

    run = await execute_flow_graph(
        db_session,
        flow=flow,
        initial_state={"pickup": "Patna Airport"},
        transport=httpx.MockTransport(fail_booking_handler),
    )
    assert run.status == "failed"
    assert run.current_node_id == "n3"
    assert calls["search"] == 1
    assert calls["book"] == 1

    # Resume from n3: search_cabs (n2) MUST NOT re-run; only n3 runs and succeeds!
    def succeed_booking_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/cabs":
            calls["search"] += 1
            return httpx.Response(200, json={"cab_id": "CAB-77"})
        calls["book"] += 1
        assert (request.headers.get("Idempotency-Key") or "").endswith(f"flow:{run.id}:n3")
        return httpx.Response(201, json={"booking_id": "BK-999"})

    resumed = await resume_flow_run(
        db_session,
        flow=flow,
        run=run,
        transport=httpx.MockTransport(succeed_booking_handler),
    )
    assert resumed.status == "completed"
    assert calls["search"] == 1  # step n2 was NOT re-executed
    assert calls["book"] == 2
    assert resumed.state_json["booking_res"] == {"booking_id": "BK-999"}


@pytest.mark.asyncio
async def test_whatsapp_wamid_deduplication():
    tid = uuid4()
    wamid = f"wamid.{uuid4()}"
    assert await _claim_wamid(tid, wamid) is True
    assert await _claim_wamid(tid, wamid) is False
    assert await _claim_wamid(tid, f"wamid.{uuid4()}") is True


@pytest.mark.asyncio
async def test_voice_webhook_auth_verification(db_session: AsyncSession):
    tenant = Tenant(name="Voice Tenant", slug="voice-t")
    db_session.add(tenant)
    await db_session.flush()
    agent = Agent(tenant_id=tenant.id, name="Voice Agent", slug="voice-a", public_slug=f"voice-{uuid4().hex[:8]}")
    db_session.add(agent)
    await db_session.flush()
    vault = SecretVaultEntry(
        tenant_id=tenant.id,
        scope="channel",
        name="voice-sec",
        encrypted_blob=encrypt_secret_dict({"webhook_secret": "top-voice-secret"}),
    )
    db_session.add(vault)
    await db_session.flush()
    vc = VoiceChannel(
        tenant_id=tenant.id,
        agent_id=agent.id,
        provider="livekit",
        vault_entry_id=vault.id,
    )
    db_session.add(vc)
    await db_session.commit()

    body = b'{"call_id":"123"}'
    bad_req = SimpleNamespace(headers={})
    with pytest.raises(HTTPException) as exc_info:
        await _verify_voice_webhook_auth(db_session, vc, bad_req, body)
    assert exc_info.value.status_code == 401

    good_req = SimpleNamespace(headers={"X-Voice-Secret": "top-voice-secret"})
    await _verify_voice_webhook_auth(db_session, vc, good_req, body)

    sig = hmac.new(b"top-voice-secret", body, hashlib.sha256).hexdigest()
    hmac_req = SimpleNamespace(headers={"X-Voice-Signature": f"sha256={sig}"})
    await _verify_voice_webhook_auth(db_session, vc, hmac_req, body)


@pytest.mark.asyncio
async def test_realtime_inbox_ordering_and_missed_event_recovery():
    hub = RealtimeHub()
    tid = uuid4()
    e1 = await hub.broadcast_to_tenant(tid, {"type": "message.created", "id": "m1"})
    e2 = await hub.broadcast_to_tenant(tid, {"type": "message.created", "id": "m2"})
    e3 = await hub.broadcast_to_tenant(tid, {"type": "approval.requested", "id": "a1"})

    assert [e1["seq"], e2["seq"], e3["seq"]] == [1, 2, 3]
    assert e1["delivery_status"] == "buffered"

    missed = hub.get_missed_events(tid, after_seq=1)
    assert [m["seq"] for m in missed] == [2, 3]
    assert [m["id"] for m in missed] == ["m2", "a1"]
