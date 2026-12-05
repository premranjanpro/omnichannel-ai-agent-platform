import time
from typing import Any

import httpx
import jwt


def _livekit_admin_jwt(api_key: str, api_secret: str, room_name: str) -> str:
    now = int(time.time())
    payload = {
        "iss": api_key,
        "sub": api_key,
        "nbf": now,
        "exp": now + 300,
        "video": {"roomCreate": True, "roomAdmin": True, "room": room_name},
        "sip": {"admin": True, "call": True},
    }
    return jwt.encode(payload, api_secret, algorithm="HS256")


async def dispatch_livekit_outbound_call(
    *,
    livekit_url: str,
    api_key: str,
    api_secret: str,
    sip_trunk_uri: str,
    room_name: str,
    to_number: str,
) -> dict[str, Any]:
    """Dispatch an outbound SIP participant via LiveKit Twirp API when configured."""
    if not livekit_url or not api_key or not api_secret or livekit_url.startswith("wss://mock"):
        return {"dispatch_mode": "simulated", "room_name": room_name, "to_number": to_number}

    http_base = livekit_url.replace("wss://", "https://").replace("ws://", "http://").rstrip("/")
    token = _livekit_admin_jwt(api_key, api_secret, room_name)
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            f"{http_base}/twirp/livekit.SIP/CreateSIPParticipant",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={
                "sip_trunk_id": sip_trunk_uri,
                "sip_call_to": to_number,
                "room_name": room_name,
                "participant_identity": f"outbound-{to_number}",
            },
        )
        resp.raise_for_status()
        return {"dispatch_mode": "livekit_sip", **resp.json()}


async def transfer_livekit_sip_participant(
    *,
    livekit_url: str,
    api_key: str,
    api_secret: str,
    room_name: str,
    participant_identity: str,
    transfer_to: str,
) -> dict[str, Any]:
    """Warm-transfer an active LiveKit SIP participant to a human agent phone/SIP URI."""
    if not livekit_url or not api_key or not api_secret or livekit_url.startswith("wss://mock"):
        return {"transfer_mode": "simulated", "transferred_to": transfer_to}

    http_base = livekit_url.replace("wss://", "https://").replace("ws://", "http://").rstrip("/")
    token = _livekit_admin_jwt(api_key, api_secret, room_name)
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            f"{http_base}/twirp/livekit.SIP/TransferSIPParticipant",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={
                "room_name": room_name,
                "participant_identity": participant_identity,
                "transfer_to": transfer_to,
            },
        )
        resp.raise_for_status()
        return {"transfer_mode": "livekit_sip", **resp.json()}
