import json
from uuid import uuid4

import pytest

from app.channels.public.customer_auth import CustomerOtpStore
from app.core.cache import TenantFaqCache
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.redis_client import set_redis_clients_for_test
from app.core.storage import S3StorageBackend
from app.rag.retriever import format_pgvector_literal
from app.realtime.ws_manager import REALTIME_CHANNEL, RealtimeHub


class _FakeSyncRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    def get(self, k: str) -> str | None:
        return self.kv.get(k)

    def setex(self, k: str, ttl: int, val: str) -> None:
        self.kv[k] = val
        self.ttls[k] = ttl

    def delete(self, k: str) -> None:
        self.kv.pop(k, None)

    def ttl(self, k: str) -> int:
        return self.ttls.get(k, 300)

    def incr(self, k: str) -> int:
        cur = int(self.kv.get(k, "0")) + 1
        self.kv[k] = str(cur)
        return cur

    def expire(self, k: str, ttl: int) -> None:
        self.ttls[k] = ttl


class _FakeAsyncRedis:
    def __init__(self) -> None:
        self.published: list[tuple[str, str]] = []

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        return 1


class _FakeBody:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data


class _FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes) -> None:
        self.objects[(Bucket, Key)] = Body

    def get_object(self, *, Bucket: str, Key: str) -> dict:
        return {"Body": _FakeBody(self.objects[(Bucket, Key)])}

    def generate_presigned_url(self, op: str, *, Params: dict, ExpiresIn: int) -> str:
        return f"https://r2.example.com/{Params['Bucket']}/{Params['Key']}?exp={ExpiresIn}"


@pytest.mark.asyncio
async def test_pgvector_s3_redis_pdf_and_voice_outbound_warm_transfer(client) -> None:
    # 1. pgvector literal formatting
    lit = format_pgvector_literal([0.1, -0.25, 0.5])
    assert lit == "[0.100000,-0.250000,0.500000]"

    # 2. S3/R2 backend save/read/presign
    fake_s3 = _FakeS3Client()
    s3 = S3StorageBackend(bucket="agentos-prod", client=fake_s3)
    tid, kbid = uuid4(), uuid4()
    s3_path = s3.save_document(tenant_id=tid, kb_id=kbid, filename="policy.pdf", data=b"%PDF-1.4-mock")
    assert s3_path.startswith("s3://agentos-prod/")
    assert s3.read_document(s3_path) == b"%PDF-1.4-mock"
    presigned = s3.presign_download_url(s3_path, expires_in=120)
    assert presigned is not None and "exp=120" in presigned

    # 3. Redis-backed limiter, FAQ cache, OTP store, and Pub/Sub hub
    sync_r = _FakeSyncRedis()
    async_r = _FakeAsyncRedis()
    set_redis_clients_for_test(sync_r, async_r)
    try:
        rl = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
        assert rl.allow("visitor-1") is True
        assert rl.allow("visitor-1") is True
        assert rl.allow("visitor-1") is False

        cache = TenantFaqCache(ttl_seconds=120)
        cache.set(tid, kbid, "Clinic hours?", "9 AM - 6 PM")
        assert cache.get(tid, kbid, "clinic   hours?") == "9 AM - 6 PM"

        otp_store = CustomerOtpStore(ttl_seconds=300, max_attempts=3)
        code = otp_store.issue("user@example.com")
        assert otp_store.verify("user@example.com", "000000") is False
        assert otp_store.verify("user@example.com", code) is True

        hub = RealtimeHub()
        await hub.broadcast_to_tenant(tid, {"type": "message.created", "text": "hello"})
        assert len(async_r.published) == 1
        assert async_r.published[0][0] == REALTIME_CHANNEL
        parsed = json.loads(async_r.published[0][1])
        assert parsed["target"] == "tenant"
        await hub.handle_pubsub_message(async_r.published[0][1])
    finally:
        set_redis_clients_for_test(None, None)

    # 4. API E2E: PDF Report Generation + Outbound LiveKit Call + Warm Transfer
    reg = await client.post(
        "/api/v1/auth/register-tenant",
        json={
            "tenant_name": "Summit Care",
            "tenant_slug": "summit-care-23",
            "full_name": "Admin",
            "email": "admin23@summit.com",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    pdf_res = await client.post(
        "/api/v1/files/generate-pdf",
        headers=headers,
        json={
            "filename": "summary.pdf",
            "title": "Weekly Patient Report",
            "lines": ["Total Calls: 14", "Booked: 9"],
        },
    )
    assert pdf_res.status_code == 201
    dl = await client.get(pdf_res.json()["download_url"])
    assert dl.status_code == 200
    assert dl.content.startswith(b"%PDF-1.4")

    ag = await client.post(
        "/api/v1/agents",
        headers=headers,
        json={"name": "Voice Bot", "slug": "voice-bot-23", "industry": "hospital"},
    )
    agent_id = ag.json()["id"]

    vc = await client.post(
        "/api/v1/channels/voice/connect",
        headers=headers,
        json={
            "agent_id": agent_id,
            "provider": "livekit",
            "livekit_url": "wss://mock.livekit.cloud",
            "livekit_api_key": "lk_test",
            "livekit_api_secret": "lk_secret",
            "sip_trunk_uri": "sip:trunk.example.com",
        },
    )
    assert vc.status_code == 201
    voice_channel_id = vc.json()["voice_channel_id"]

    outbound = await client.post(
        "/api/v1/channels/voice/outbound",
        headers=headers,
        json={
            "voice_channel_id": voice_channel_id,
            "to_number": "+919876543210",
            "reminder_text": "Reminder for your dental appointment tomorrow at 10 AM.",
        },
    )
    assert outbound.status_code == 201
    call_id = outbound.json()["call_id"]
    assert outbound.json()["direction"] == "outbound"

    transfer = await client.post(
        f"/api/v1/channels/voice/calls/{call_id}/warm-transfer",
        headers=headers,
        json={
            "target_sip_or_phone": "+919800001111",
            "whisper_summary": "Patient wants to reschedule to 11 AM.",
        },
    )
    assert transfer.status_code == 200
    assert transfer.json()["status"] == "transferred"
