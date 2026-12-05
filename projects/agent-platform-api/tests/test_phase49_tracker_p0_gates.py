import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.channels.voice.router import _verify_voice_webhook_auth
from app.core.config import Settings, validate_production_settings
from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import Agent, ApiConnection, ApiTool, Base, SecretVaultEntry, Tenant, VoiceChannel
from app.tools.executor import execute_api_tool


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


def test_tracker_2_1_prod_config_gate_and_key_rotation():
    bad_otp = Settings(app_env="production", dev_otp_bypass=True)
    with pytest.raises(RuntimeError, match="dev_otp_bypass"):
        validate_production_settings(bad_otp)

    bad_secret = Settings(app_env="production", dev_otp_bypass=False)
    with pytest.raises(RuntimeError, match="placeholder"):
        validate_production_settings(bad_secret)

    good = Settings(
        app_env="production",
        dev_otp_bypass=False,
        jwt_secret_key="prod-jwt-secret-key-at-least-32-chars-long!",
        encryption_key="prod-enc-key-at-least-32-chars-long!",
        superadmin_password="StrongProdAdminPassword!99",
    )
    validate_production_settings(good)

    # Key rotation: encrypt with old key, decrypt with new key + previous_encryption_key
    with patch("app.core.vault.get_settings", return_value=Settings(encryption_key="old-key-32-bytes-minimum-length!")):
        old_blob = encrypt_secret_dict({"api_key": "secret-123"})
    assert old_blob.startswith("v1:")

    rotated = Settings(
        encryption_key="new-key-32-bytes-minimum-length!",
        previous_encryption_key="old-key-32-bytes-minimum-length!",
    )
    with patch("app.core.vault.get_settings", return_value=rotated):
        assert decrypt_secret_dict(old_blob) == {"api_key": "secret-123"}


@pytest.mark.asyncio
async def test_tracker_2_3_voice_fail_closed_timestamp_and_replay(db_session: AsyncSession):
    tenant = Tenant(name="VoiceSec", slug="voicesec-49")
    db_session.add(tenant)
    await db_session.flush()
    agent = Agent(tenant_id=tenant.id, name="V", slug="v49", public_slug=f"v49-{uuid4().hex[:6]}")
    db_session.add(agent)
    await db_session.flush()

    # Missing vault -> fail closed 401
    vc_no_vault = VoiceChannel(tenant_id=tenant.id, agent_id=agent.id, provider="livekit")
    with pytest.raises(HTTPException) as exc1:
        await _verify_voice_webhook_auth(db_session, vc_no_vault, SimpleNamespace(headers={}), b"{}")
    assert exc1.value.status_code == 401

    vault = SecretVaultEntry(
        tenant_id=tenant.id,
        scope="channel",
        name="v49-sec",
        encrypted_blob=encrypt_secret_dict({"webhook_secret": "dedicated-voice-secret"}),
    )
    db_session.add(vault)
    await db_session.flush()
    vc = VoiceChannel(tenant_id=tenant.id, agent_id=agent.id, provider="livekit", vault_entry_id=vault.id)
    db_session.add(vc)
    await db_session.commit()

    # Stale timestamp -> 401
    stale_req = SimpleNamespace(
        headers={
            "X-Voice-Secret": "dedicated-voice-secret",
            "X-Voice-Timestamp": str(int(time.time()) - 900),
        }
    )
    with pytest.raises(HTTPException) as exc2:
        await _verify_voice_webhook_auth(db_session, vc, stale_req, b"{}")
    assert exc2.value.status_code == 401

    # Fresh timestamp + unique event_id -> allowed once, duplicate -> 409
    evt_id = f"evt-{uuid4().hex}"
    good_req = SimpleNamespace(
        headers={
            "X-Voice-Secret": "dedicated-voice-secret",
            "X-Voice-Timestamp": str(int(time.time())),
            "X-Voice-Event-Id": evt_id,
        }
    )
    await _verify_voice_webhook_auth(db_session, vc, good_req, b"{}")
    with pytest.raises(HTTPException) as exc3:
        await _verify_voice_webhook_auth(db_session, vc, good_req, b"{}")
    assert exc3.value.status_code == 409


@pytest.mark.asyncio
async def test_tracker_2_5_durable_postgres_style_idempotency_and_conflict(db_session: AsyncSession):
    tenant = Tenant(name="Idem Co", slug="idem-49")
    db_session.add(tenant)
    await db_session.flush()
    conn = ApiConnection(
        tenant_id=tenant.id,
        name="Idem API",
        base_url="https://api.example.com",
        allow_private_network=True,
    )
    db_session.add(conn)
    await db_session.flush()
    tool = ApiTool(
        tenant_id=tenant.id,
        connection_id=conn.id,
        name="book_ride",
        description="Book ride",
        http_method="POST",
        path="/rides",
        parameters_schema={"type": "object", "properties": {"pickup": {"type": "string"}}},
        risk_level="write",
        requires_confirmation=False,
        status="approved",
    )
    db_session.add(tool)
    await db_session.commit()

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(201, json={"ride_id": "R-100"})

    transport = httpx.MockTransport(handler)
    r1 = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=tool,
        connection=conn,
        arguments={"pickup": "Airport"},
        idempotency_key="req-xyz",
        transport=transport,
    )
    assert r1.status == "success"
    assert calls["n"] == 1

    # Same key + same arguments -> returns stored durable result without hitting HTTP
    r2 = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=tool,
        connection=conn,
        arguments={"pickup": "Airport"},
        idempotency_key="req-xyz",
        transport=transport,
    )
    assert r2.status == "success"
    assert r2.data == {"ride_id": "R-100"}
    assert calls["n"] == 1

    # Same key + DIFFERENT arguments -> 409 idempotency_conflict
    r3 = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=tool,
        connection=conn,
        arguments={"pickup": "Station"},
        idempotency_key="req-xyz",
        transport=transport,
    )
    assert r3.status == "idempotency_conflict"
    assert r3.http_status == 409
    assert calls["n"] == 1

    # Stale RUNNING record (>120s) transitions to UNKNOWN and returns 409 without blind re-execution
    from datetime import datetime, timedelta, UTC
    import hashlib
    import json
    from app.database.models import ToolIdempotencyRecord

    stale_args = {"pickup": "Mall"}
    stale_hash = hashlib.sha256(json.dumps(stale_args, sort_keys=True, default=str).encode()).hexdigest()
    stale_key = f"{tenant.id}:{tool.id}:req-stale"
    stale_rec = ToolIdempotencyRecord(
        tenant_id=tenant.id,
        tool_id=tool.id,
        idempotency_key=stale_key,
        request_hash=stale_hash,
        status="RUNNING",
        created_at=datetime.now(UTC) - timedelta(seconds=300),
        updated_at=datetime.now(UTC) - timedelta(seconds=300),
    )
    db_session.add(stale_rec)
    await db_session.commit()

    r4 = await execute_api_tool(
        db_session,
        tenant_id=tenant.id,
        tool=tool,
        connection=conn,
        arguments=stale_args,
        idempotency_key="req-stale",
        transport=transport,
    )
    assert r4.status == "unknown_timeout"
    assert r4.http_status == 409
    assert calls["n"] == 1


@pytest.mark.asyncio
async def test_health_ready_endpoint(client) -> None:
    res = await client.get("/health/ready")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
