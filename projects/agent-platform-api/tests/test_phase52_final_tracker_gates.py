from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.billing_cost.ledger import evaluate_subscription_state
from app.channels.voice.router import handle_voice_transfer_failure
from app.channels.whatsapp.router import should_apply_wa_status_transition
from app.core.security import is_access_token_revoked, revoke_access_token
from app.database.models import Agent, Tenant, VoiceCall, VoiceChannel
from app.mcp.client import acquire_stdio_slot, release_stdio_slot
from app.tools.openapi_importer import preview_openapi_import
from app.tools.policy import compute_approval_payload_hash, verify_approval_gate


def test_stdio_per_tenant_concurrency_quota() -> None:
    tid = f"tenant-{uuid4().hex[:6]}"
    acquire_stdio_slot(tid)
    acquire_stdio_slot(tid)
    with pytest.raises(ValueError, match="quota exceeded"):
        acquire_stdio_slot(tid)
    release_stdio_slot(tid)
    acquire_stdio_slot(tid)
    release_stdio_slot(tid)
    release_stdio_slot(tid)


def test_openapi_import_preview_and_approval_hash_expiry() -> None:
    spec = {
        "openapi": "3.0.3",
        "info": {"title": "Cab API", "version": "1.0.0"},
        "components": {"securitySchemes": {"BearerAuth": {"type": "http", "scheme": "bearer"}}},
        "paths": {
            "/rides": {
                "post": {
                    "operationId": "bookRide",
                    "summary": "Book a cab ride",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"pickup": {"type": "string"}},
                                    "required": ["pickup"],
                                }
                            }
                        },
                    },
                    "responses": {"201": {"description": "Created"}},
                }
            }
        },
    }
    preview = preview_openapi_import(spec)
    assert preview["total_operations"] == 1
    assert preview["security_schemes"] == ["BearerAuth"]
    assert preview["operations"][0]["method"] == "POST"

    args = {"pickup": "Airport"}
    h = compute_approval_payload_hash("bookRide", args)
    ok, _ = verify_approval_gate(
        tool_name="bookRide",
        arguments=args,
        approved_payload_hash=h,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    assert ok is True

    bad_args, msg_args = verify_approval_gate(
        tool_name="bookRide",
        arguments={"pickup": "Downtown"},
        approved_payload_hash=h,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    assert bad_args is False and "mismatch" in msg_args.lower()

    expired, msg_exp = verify_approval_gate(
        tool_name="bookRide",
        arguments=args,
        approved_payload_hash=h,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    assert expired is False and "expired" in msg_exp.lower()


def test_whatsapp_monotonic_status_and_subscription_lifecycle_and_token_revocation() -> None:
    assert should_apply_wa_status_transition("sent", "delivered") is True
    assert should_apply_wa_status_transition("read", "delivered") is False
    assert should_apply_wa_status_transition("read", "sent") is False

    now = datetime.now(UTC)
    assert evaluate_subscription_state(status="trial", trial_ends_at=now + timedelta(days=5), now=now) == "trial"
    assert evaluate_subscription_state(status="trial", trial_ends_at=now - timedelta(days=1), now=now) == "grace"
    assert evaluate_subscription_state(status="grace", grace_ends_at=now - timedelta(days=1), now=now) == "suspended"
    assert evaluate_subscription_state(status="cancelled", now=now) == "cancelled"

    tok = f"jwt.fake.{uuid4().hex}"
    assert is_access_token_revoked(tok) is False
    revoke_access_token(tok)
    assert is_access_token_revoked(tok) is True


@pytest.mark.asyncio
async def test_voice_transfer_failure_recovery(test_session_factory) -> None:
    from app.core.vault import encrypt_secret_dict
    from app.database.models import SecretVaultEntry

    async with test_session_factory() as db_session:
        tenant = Tenant(name="Voice Rec", slug=f"vrec-{uuid4().hex[:6]}")
        db_session.add(tenant)
        await db_session.flush()
        agent = Agent(
            tenant_id=tenant.id,
            name="Voice Agent",
            slug="voice-agent",
            public_slug=f"voice-{uuid4().hex[:6]}",
        )
        db_session.add(agent)
        await db_session.flush()
        vault = SecretVaultEntry(
            tenant_id=tenant.id,
            scope="voice",
            name="vrec-secret",
            encrypted_blob=encrypt_secret_dict({"webhook_secret": "vsec-rec"}),
        )
        db_session.add(vault)
        await db_session.flush()
        vc = VoiceChannel(
            tenant_id=tenant.id,
            agent_id=agent.id,
            livekit_url="wss://livekit.example.com",
            vault_entry_id=vault.id,
            status="active",
        )
        db_session.add(vc)
        await db_session.flush()
        call = VoiceCall(
            tenant_id=tenant.id,
            voice_channel_id=vc.id,
            agent_id=agent.id,
            room_name="room-xfer-1",
            status="transferred",
        )
        db_session.add(call)
        await db_session.commit()

        recovered = await handle_voice_transfer_failure(db_session, call, reason="No agent answered")
        assert recovered.status == "active"
        assert "Returned to AI" in recovered.transcript_summary
