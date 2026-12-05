from uuid import uuid4

import pytest

from app.realtime.router import MAX_WS_MSG_BYTES, MAX_WS_PER_TENANT, WS_IDLE_TIMEOUT_SEC
from app.realtime.ws_manager import realtime_hub
from app.tools.policy import evaluate_tool_policy
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url


def test_operation_policy_engine() -> None:
    d_read = evaluate_tool_policy(http_method="GET", tool_name="list_cabs", risk_level="read", requires_confirmation=False)
    assert d_read.allowed is True and d_read.requires_confirmation is False

    d_pay = evaluate_tool_policy(http_method="POST", tool_name="charge_card", risk_level="write_confirm", requires_confirmation=False, approved=False)
    assert d_pay.allowed is False and d_pay.requires_confirmation is True and d_pay.category == "payment"

    d_pay_ok = evaluate_tool_policy(http_method="POST", tool_name="charge_card", risk_level="write_confirm", requires_confirmation=False, approved=True)
    assert d_pay_ok.allowed is True

    d_viewer = evaluate_tool_policy(http_method="POST", tool_name="create_item", risk_level="read", requires_confirmation=False, user_role="viewer")
    assert d_viewer.allowed is False and d_viewer.category == "rbac_denied"

    d_restricted = evaluate_tool_policy(http_method="GET", tool_name="admin_dump", risk_level="restricted", requires_confirmation=False)
    assert d_restricted.allowed is False and d_restricted.category == "restricted"


def test_ssrf_ipv6_numeric_and_scheme_bypass_blocked() -> None:
    for bad_url in (
        "http://[::1]:8000/secret",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "file:///etc/passwd",
        "ftp://example.com/file",
    ):
        with pytest.raises(SSRFBlockedError):
            validate_outbound_url(bad_url)


@pytest.mark.asyncio
async def test_voice_oversized_webhook_rejected_413() -> None:
    from fastapi import HTTPException
    from app.channels.voice.router import _verify_voice_webhook_auth

    huge_payload = b"a" * (260 * 1024)
    with pytest.raises(HTTPException) as exc_info:
        await _verify_voice_webhook_auth(None, None, None, huge_payload)  # type: ignore[arg-type]
    assert exc_info.value.status_code == 413


@pytest.mark.asyncio
async def test_realtime_ws_limits_and_missed_event_replay() -> None:
    assert MAX_WS_PER_TENANT >= 10
    assert MAX_WS_MSG_BYTES >= 16384
    assert WS_IDLE_TIMEOUT_SEC >= 60

    tid = uuid4()
    ev1 = await realtime_hub.broadcast_to_tenant(tid, {"type": "message.created", "text": "one"})
    ev2 = await realtime_hub.broadcast_to_tenant(tid, {"type": "message.created", "text": "two"})
    missed = realtime_hub.get_missed_events(tid, after_seq=ev1["seq"])
    assert len(missed) == 1
    assert missed[0]["seq"] == ev2["seq"]
    assert missed[0]["text"] == "two"
