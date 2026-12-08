import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.auth.deps import AuthContext, require_tenant
from app.channels.voice.livekit_client import (
    dispatch_livekit_outbound_call,
    transfer_livekit_sip_participant,
)
from app.core.config import get_settings
from app.core.redis_client import get_async_redis
from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import (
    Agent,
    AuditLog,
    SecretVaultEntry,
    Tenant,
    VoiceCall,
    VoiceChannel,
)
from app.database.session import get_db, set_tenant_rls_context
from app.orchestration.contracts import CanonicalMessage
from app.orchestration.interfaces import dispatch_agent_turn
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(tags=["voice-and-livekit"])
_SEEN_VOICE_EVENTS: dict[str, float] = {}


class ConnectVoiceRequest(BaseModel):
    agent_id: UUID
    provider: str = Field(default="livekit", pattern=r"^(livekit|twilio_sip|exotel_sip|telnyx_sip)$")
    livekit_url: str = Field(default="", max_length=500)
    livekit_api_key: str = Field(default="", max_length=255)
    livekit_api_secret: str = Field(default="", max_length=512)
    webhook_secret: str = Field(default="", max_length=512)
    sip_trunk_uri: str = Field(default="", max_length=500)
    phone_did: str | None = Field(default=None, max_length=64)
    stt_provider: str = Field(default="deepgram", max_length=64)
    tts_provider: str = Field(default="elevenlabs", max_length=64)
    voice_id: str = Field(default="default", max_length=120)


class CallStartRequest(BaseModel):
    phone_did: str | None = None
    room_name: str = Field(min_length=2, max_length=255)
    caller_number: str = Field(default="", max_length=64)
    direction: str = Field(default="inbound", pattern=r"^(inbound|outbound)$")


class VoiceTurnRequest(BaseModel):
    call_id: UUID
    transcript: str = Field(min_length=1, max_length=8000)


class CallEndRequest(BaseModel):
    call_id: UUID
    duration_seconds: int = Field(default=0, ge=0)
    recording_url: str | None = Field(default=None, max_length=500)
    transcript_summary: str = Field(default="", max_length=16000)
    consent_granted: bool = True
    status: str = Field(default="completed", pattern=r"^(completed|transferred|failed)$")


@router.post("/api/v1/channels/voice/connect", status_code=status.HTTP_201_CREATED)
async def connect_voice_channel(
    body: ConnectVoiceRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Attach tenant's LiveKit server and/or SIP Calling trunk to an agent."""
    assert auth.tenant is not None
    a_res = await db.execute(
        select(Agent).where(Agent.id == body.agent_id, Agent.tenant_id == auth.tenant.id)
    )
    if a_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    if body.phone_did:
        dup = await db.execute(
            select(VoiceChannel).where(VoiceChannel.phone_did == body.phone_did)
        )
        if dup.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="phone_did is already assigned to a voice channel",
            )

    dedicated_webhook_secret = body.webhook_secret.strip() or secrets.token_urlsafe(32)
    vault = SecretVaultEntry(
        tenant_id=auth.tenant.id,
        scope="channel",
        name=f"voice-{body.agent_id}-{body.provider}",
        encrypted_blob=encrypt_secret_dict(
            {
                "livekit_api_key": body.livekit_api_key,
                "livekit_api_secret": body.livekit_api_secret,
                "webhook_secret": dedicated_webhook_secret,
            }
        ),
    )
    db.add(vault)
    await db.flush()

    vc = VoiceChannel(
        tenant_id=auth.tenant.id,
        agent_id=body.agent_id,
        provider=body.provider,
        livekit_url=body.livekit_url,
        sip_trunk_uri=body.sip_trunk_uri,
        phone_did=body.phone_did,
        stt_provider=body.stt_provider,
        tts_provider=body.tts_provider,
        voice_id=body.voice_id,
        vault_entry_id=vault.id,
        status="active",
    )
    db.add(vc)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="channel.voice_connected",
            target_type="voice_channel",
            target_id=str(vc.id),
            details_json={"provider": body.provider, "phone_did": body.phone_did},
        )
    )
    await db.commit()
    await db.refresh(vc)
    return {
        "voice_channel_id": str(vc.id),
        "provider": vc.provider,
        "phone_did": vc.phone_did,
        "webhook_base": f"/webhooks/voice/{auth.tenant.slug}",
        "webhook_secret": dedicated_webhook_secret,
        "status": vc.status,
    }


@router.get("/api/v1/channels/voice/health")
async def voice_provider_health(
    auth: AuthContext = Depends(require_tenant),
) -> dict[str, Any]:
    """Check LiveKit/telephony voice provider adapter health."""
    from app.channels.voice.provider import LiveKitVoiceAdapter

    assert auth.tenant is not None
    settings = get_settings()
    adapter = LiveKitVoiceAdapter(
        livekit_url=getattr(settings, "livekit_url", ""),
        api_key=getattr(settings, "livekit_api_key", ""),
        api_secret=getattr(settings, "livekit_api_secret", ""),
    )
    return await adapter.health_check()


@router.get("/api/v1/channels/voice")
async def list_voice_channels(
    limit: int = 50,
    offset: int = 0,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    assert auth.tenant is not None
    res = await db.execute(
        select(VoiceChannel)
        .where(VoiceChannel.tenant_id == auth.tenant.id)
        .limit(min(max(limit, 1), 200))
        .offset(max(offset, 0))
    )
    return [
        {
            "id": str(c.id),
            "agent_id": str(c.agent_id),
            "provider": c.provider,
            "phone_did": c.phone_did,
            "stt_provider": c.stt_provider,
            "tts_provider": c.tts_provider,
            "status": c.status,
        }
        for c in res.scalars().all()
    ]


async def _claim_voice_event_id(tenant_id: UUID, event_id: str) -> bool:
    key = f"voice:evt:{tenant_id}:{event_id}"
    ar = get_async_redis()
    if ar is not None:
        try:
            return bool(await ar.set(key, "1", ex=86400, nx=True))
        except Exception:
            pass
    now = time.monotonic()
    if len(_SEEN_VOICE_EVENTS) > 5000:
        cutoff = now - 3600
        for k in [k for k, ts in _SEEN_VOICE_EVENTS.items() if ts < cutoff]:
            _SEEN_VOICE_EVENTS.pop(k, None)
    if key in _SEEN_VOICE_EVENTS:
        return False
    _SEEN_VOICE_EVENTS[key] = now
    return True


MAX_VOICE_WEBHOOK_BYTES = 256 * 1024


async def _verify_voice_webhook_auth(
    db: AsyncSession,
    vc: VoiceChannel | None,
    request: Request,
    raw_body: bytes,
) -> None:
    """Fail-closed authentication + size limit + timestamp freshness + replay protection for voice webhooks."""
    if len(raw_body) > MAX_VOICE_WEBHOOK_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Voice webhook payload exceeds {MAX_VOICE_WEBHOOK_BYTES} bytes",
        )
    settings = get_settings()
    is_prod = (settings.app_env or "development").strip().lower() == "production"

    if vc is None or not vc.vault_entry_id:
        if vc is not None:
            db.add(
                AuditLog(
                    tenant_id=vc.tenant_id,
                    action="voice.webhook_auth_failed",
                    target_type="voice_channel",
                    target_id=str(vc.id),
                    details_json={"reason": "missing_vault_config"},
                )
            )
            await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Voice channel webhook credentials not configured",
        )
    vault = await db.get(SecretVaultEntry, vc.vault_entry_id)
    if vault is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Voice channel vault secret missing",
        )
    sec_dict = decrypt_secret_dict(vault.encrypted_blob)
    webhook_secret = (sec_dict.get("webhook_secret") or "").strip()
    if not webhook_secret:
        # Only allow non-prod legacy fallback if caller explicitly sends livekit_api_secret, never fail-open
        fallback = (sec_dict.get("livekit_api_secret") or "").strip()
        if is_prod or not fallback:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Dedicated voice webhook_secret not configured",
            )
        webhook_secret = fallback

    # Timestamp freshness check (+-300s)
    ts_hdr = request.headers.get("X-Voice-Timestamp", "").strip()
    if ts_hdr:
        try:
            ts_val = int(ts_hdr)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail="Invalid X-Voice-Timestamp") from exc
        if abs(int(time.time()) - ts_val) > 300:
            raise HTTPException(status_code=401, detail="Stale voice webhook timestamp")

    # Replay protection via X-Voice-Event-Id
    evt_id = request.headers.get("X-Voice-Event-Id", "").strip()
    if evt_id and vc.tenant_id is not None:
        if not await _claim_voice_event_id(vc.tenant_id, evt_id):
            raise HTTPException(status_code=409, detail="Duplicate voice webhook event_id")

    sig = request.headers.get("X-Voice-Signature", "").strip()
    if sig.startswith("sha256="):
        digest = hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig[7:], digest):
            return

    if not is_prod:
        provided_secret = request.headers.get("X-Voice-Secret", "").strip()
        auth_header = request.headers.get("Authorization", "").strip()
        if auth_header.lower().startswith("bearer "):
            provided_secret = auth_header[7:].strip()
        if provided_secret and hmac.compare_digest(provided_secret, webhook_secret):
            return

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing voice webhook secret/signature",
    )


@router.post("/webhooks/voice/{tenant_slug}/call-start", status_code=status.HTTP_201_CREATED)
async def voice_call_start(
    tenant_slug: str,
    body: CallStartRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Start a LiveKit/SIP voice call session and bind it to the tenant's voice agent."""
    raw_body = await request.body()
    t_res = await db.execute(select(Tenant).where(Tenant.slug == tenant_slug))
    tenant = t_res.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    await set_tenant_rls_context(db, tenant_id=tenant.id)

    stmt = select(VoiceChannel).where(
        VoiceChannel.tenant_id == tenant.id, VoiceChannel.status == "active"
    )
    if body.phone_did:
        stmt = stmt.where(VoiceChannel.phone_did == body.phone_did)
    vc = (await db.execute(stmt.limit(1))).scalar_one_or_none()
    if vc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice channel not found")
    if body.direction not in {"inbound", "outbound"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid call direction")
    if not (vc.provider or "").strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Voice channel provider is unconfigured")
    await _verify_voice_webhook_auth(db, vc, request, raw_body)

    call = VoiceCall(
        tenant_id=tenant.id,
        voice_channel_id=vc.id,
        agent_id=vc.agent_id,
        room_name=body.room_name,
        caller_number=body.caller_number,
        direction=body.direction,
        status="active",
    )
    db.add(call)
    await db.flush()
    from app.database.models import VoiceCallEvent

    db.add(
        VoiceCallEvent(
            tenant_id=tenant.id,
            call_id=call.id,
            event_type="call_started",
            speaker="system",
            metadata_json={"direction": body.direction, "room_name": body.room_name},
        )
    )
    await db.commit()
    await db.refresh(call)
    return {
        "call_id": str(call.id),
        "room_name": call.room_name,
        "agent_id": str(vc.agent_id),
        "stt_provider": vc.stt_provider,
        "tts_provider": vc.tts_provider,
        "voice_id": vc.voice_id,
    }


@router.post("/webhooks/voice/{tenant_slug}/turn")
async def voice_call_turn(
    tenant_slug: str,
    body: VoiceTurnRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Process one spoken caller turn via AgentRuntime and return TTS-ready text."""
    raw_body = await request.body()
    t_res = await db.execute(select(Tenant).where(Tenant.slug == tenant_slug))
    tenant = t_res.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    await set_tenant_rls_context(db, tenant_id=tenant.id)

    c_res = await db.execute(
        select(VoiceCall).where(
            VoiceCall.id == body.call_id,
            VoiceCall.tenant_id == tenant.id,
        )
    )
    call = c_res.scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice call not found")

    vc = await db.get(VoiceChannel, call.voice_channel_id)
    await _verify_voice_webhook_auth(db, vc, request, raw_body)

    if call.status in {"completed", "failed", "transferred"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot process turn for call in terminal/transferred state '{call.status}'",
        )

    ai_res = await dispatch_agent_turn(
        db,
        CanonicalMessage(
            tenant_id=tenant.id,
            agent_id=call.agent_id,
            text=body.transcript,
            channel="voice",
            external_user_id=call.caller_number or call.room_name,
            conversation_id=call.conversation_id,
            metadata={"call_id": str(call.id), "room_name": call.room_name},
        ),
    )
    from app.database.models import VoiceCallEvent

    db.add(
        VoiceCallEvent(
            tenant_id=tenant.id,
            call_id=call.id,
            event_type="turn_caller",
            speaker="caller",
            transcript=body.transcript,
        )
    )
    db.add(
        VoiceCallEvent(
            tenant_id=tenant.id,
            call_id=call.id,
            event_type="turn_agent",
            speaker="agent",
            transcript=ai_res.reply or "",
        )
    )
    await db.commit()
    if call.conversation_id is None:
        call.conversation_id = ai_res.conversation_id
        await db.commit()

    return {
        "call_id": str(call.id),
        "conversation_id": str(ai_res.conversation_id),
        "reply_text": ai_res.reply,
        "paused_for_human": ai_res.paused_for_human,
        "citations": ai_res.citations,
        "stt_provider": vc.stt_provider if vc else "deepgram",
        "tts_provider": vc.tts_provider if vc else "elevenlabs",
        "voice_id": vc.voice_id if vc else "default",
    }


@router.post("/webhooks/voice/{tenant_slug}/call-end")
async def voice_call_end(
    tenant_slug: str,
    body: CallEndRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Finalize voice call with duration, recording URL, and transcript summary."""
    raw_body = await request.body()
    t_res = await db.execute(select(Tenant).where(Tenant.slug == tenant_slug))
    tenant = t_res.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")
    await set_tenant_rls_context(db, tenant_id=tenant.id)

    c_res = await db.execute(
        select(VoiceCall).where(VoiceCall.id == body.call_id, VoiceCall.tenant_id == tenant.id)
    )
    call = c_res.scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice call not found")
    vc = await db.get(VoiceChannel, call.voice_channel_id)
    await _verify_voice_webhook_auth(db, vc, request, raw_body)

    _ALLOWED_TERMINAL_STATES = {"completed", "failed"}
    if call.status in _ALLOWED_TERMINAL_STATES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Voice call is already in terminal state '{call.status}'",
        )
    call.status = body.status
    call.duration_seconds = body.duration_seconds
    # Enforce voice recording consent policy: never persist recording_url when caller declined
    call.recording_url = body.recording_url if body.consent_granted else None
    call.transcript_summary = body.transcript_summary
    call.ended_at = datetime.now(UTC)
    if call.tenant_id is not None and body.duration_seconds > 0:
        from app.billing_cost.ledger import record_cost_entry

        est_tokens = max(1, (body.duration_seconds + 59) // 60) * 500
        await record_cost_entry(
            db,
            tenant_id=call.tenant_id,
            agent_id=call.agent_id,
            model_tier="voice",
            model_id="livekit-voice",
            input_tokens=est_tokens,
            output_tokens=0,
            idempotency_key=f"voice:{call.id}",
        )
    await db.commit()
    return {"call_id": str(call.id), "status": call.status, "duration_seconds": call.duration_seconds}


class OutboundCallRequest(BaseModel):
    voice_channel_id: UUID
    to_number: str = Field(min_length=5, max_length=64)
    reminder_text: str = Field(default="Hello, this is an automated reminder call.", max_length=2000)


class WarmTransferRequest(BaseModel):
    target_sip_or_phone: str = Field(min_length=4, max_length=255)
    whisper_summary: str = Field(default="", max_length=2000)


@router.get("/api/v1/voice/calls")
async def list_voice_calls(
    limit: int = 50,
    offset: int = 0,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List all voice call logs for the active tenant."""
    assert auth.tenant is not None
    res = await db.execute(
        select(VoiceCall)
        .where(VoiceCall.tenant_id == auth.tenant.id)
        .order_by(desc(VoiceCall.started_at))
        .limit(min(max(limit, 1), 200))
        .offset(max(offset, 0))
    )
    return [
        {
            "id": str(c.id),
            "room_name": c.room_name,
            "caller_number": c.caller_number,
            "direction": c.direction,
            "status": c.status,
            "duration_seconds": c.duration_seconds,
            "recording_url": c.recording_url,
            "transcript_summary": c.transcript_summary,
            "started_at": c.started_at.isoformat(),
        }
        for c in res.scalars().all()
    ]


@router.post("/api/v1/channels/voice/outbound", status_code=status.HTTP_201_CREATED)
async def start_outbound_voice_call(
    body: OutboundCallRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Initiate an outbound LiveKit / SIP reminder call for the tenant."""
    assert auth.tenant is not None
    vc_res = await db.execute(
        select(VoiceChannel).where(
            VoiceChannel.id == body.voice_channel_id,
            VoiceChannel.tenant_id == auth.tenant.id,
        )
    )
    vc = vc_res.scalar_one_or_none()
    if vc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice channel not found")

    vault = await db.get(SecretVaultEntry, vc.vault_entry_id)
    secrets = decrypt_secret_dict(vault.encrypted_blob) if vault else {}
    room_name = f"outbound-{auth.tenant.slug}-{uuid4().hex[:8]}"

    dispatch_res = await dispatch_livekit_outbound_call(
        livekit_url=vc.livekit_url,
        api_key=secrets.get("livekit_api_key", ""),
        api_secret=secrets.get("livekit_api_secret", ""),
        sip_trunk_uri=vc.sip_trunk_uri,
        room_name=room_name,
        to_number=body.to_number,
    )

    call = VoiceCall(
        tenant_id=auth.tenant.id,
        voice_channel_id=vc.id,
        agent_id=vc.agent_id,
        room_name=room_name,
        caller_number=body.to_number,
        direction="outbound",
        status="ringing",
        transcript_summary=body.reminder_text,
    )
    db.add(call)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="voice.outbound_call_started",
            target_type="voice_call",
            target_id=room_name,
            details_json={"to_number": body.to_number, **dispatch_res},
        )
    )
    await db.commit()
    await db.refresh(call)
    return {
        "call_id": str(call.id),
        "room_name": call.room_name,
        "status": call.status,
        "direction": call.direction,
        **dispatch_res,
    }


@router.post("/api/v1/channels/voice/calls/{call_id}/warm-transfer")
async def warm_transfer_voice_call(
    call_id: UUID,
    body: WarmTransferRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Warm-transfer an active voice call to a human operator's SIP URI or phone number."""
    assert auth.tenant is not None
    c_res = await db.execute(
        select(VoiceCall).where(VoiceCall.id == call_id, VoiceCall.tenant_id == auth.tenant.id)
    )
    call = c_res.scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice call not found")

    vc = await db.get(VoiceChannel, call.voice_channel_id)
    vault = await db.get(SecretVaultEntry, vc.vault_entry_id) if vc else None
    secrets = decrypt_secret_dict(vault.encrypted_blob) if vault else {}

    transfer_res = await transfer_livekit_sip_participant(
        livekit_url=vc.livekit_url if vc else "",
        api_key=secrets.get("livekit_api_key", ""),
        api_secret=secrets.get("livekit_api_secret", ""),
        room_name=call.room_name,
        participant_identity=call.caller_number or call.room_name,
        transfer_to=body.target_sip_or_phone,
    )

    if call.status in {"completed", "failed"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transfer voice call in terminal state '{call.status}'",
        )
    call.status = "transferred"
    if body.whisper_summary:
        call.transcript_summary = (
            f"{call.transcript_summary}\n[Warm Transfer Summary]: {body.whisper_summary}".strip()
        )
    call.ended_at = datetime.now(UTC)
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="voice.warm_transfer",
            target_type="voice_call",
            target_id=str(call.id),
            details_json={"target": body.target_sip_or_phone, **transfer_res},
        )
    )
    await db.commit()
    return {
        "call_id": str(call.id),
        "status": call.status,
        "transferred_to": body.target_sip_or_phone,
        **transfer_res,
    }


async def handle_voice_transfer_failure(
    db: AsyncSession,
    call: VoiceCall,
    *,
    reason: str = "Human transfer unavailable",
) -> VoiceCall:
    """Return a transferred voice call back to active AI handling when human transfer fails."""
    if call.status in {"completed", "failed"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot recover transfer on terminal voice call '{call.status}'",
        )
    call.status = "active"
    call.ended_at = None
    call.transcript_summary = f"{call.transcript_summary}\n[Transfer Failed - Returned to AI]: {reason}".strip()
    await db.commit()
    return call
