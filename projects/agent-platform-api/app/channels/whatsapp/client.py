from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

META_GRAPH_BASE = "https://graph.facebook.com/v21.0"


def is_within_24h_window(last_inbound_at: datetime | None, now: datetime | None = None) -> bool:
    """Check whether customer is within Meta's 24-hour free-form reply window."""
    if last_inbound_at is None:
        return False
    ref_now = now or datetime.now(UTC)
    inbound_utc = (
        last_inbound_at if last_inbound_at.tzinfo is not None else last_inbound_at.replace(tzinfo=UTC)
    )
    return (ref_now - inbound_utc) <= timedelta(hours=24)


async def send_whatsapp_text(
    *,
    phone_number_id: str,
    access_token: str,
    to_wa_id: str,
    text: str,
) -> dict[str, Any]:
    """Send a free-form WhatsApp text message via Meta Cloud API."""
    url = f"{META_GRAPH_BASE}/{phone_number_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_wa_id,
        "type": "text",
        "text": {"preview_url": False, "body": text[:4096]},
    }
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        return resp.json()


async def exchange_embedded_signup_code(
    *,
    code: str,
    app_id: str,
    app_secret: str,
) -> dict[str, Any]:
    """Exchange Meta Embedded Signup OAuth code for a scoped business access token."""
    url = f"{META_GRAPH_BASE}/oauth/access_token"
    params = {"client_id": app_id, "client_secret": app_secret, "code": code}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()


async def fetch_whatsapp_media_bytes(*, media_id: str, access_token: str) -> bytes:
    """Fetch inbound WhatsApp media/voice-note bytes via Meta Graph API."""
    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        meta_resp = await client.get(f"{META_GRAPH_BASE}/{media_id}", headers=headers)
        meta_resp.raise_for_status()
        media_url = meta_resp.json()["url"]
        bin_resp = await client.get(media_url, headers=headers)
        bin_resp.raise_for_status()
        return bin_resp.content


async def send_whatsapp_template(
    *,
    phone_number_id: str,
    access_token: str,
    to_wa_id: str,
    template_name: str,
    language_code: str = "en_US",
    components: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send an approved Meta Template message (required outside 24h window)."""
    url = f"{META_GRAPH_BASE}/{phone_number_id}/messages"
    payload: dict[str, Any] = {
        "messaging_product": "whatsapp",
        "to": to_wa_id,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language_code},
        },
    }
    if components:
        payload["template"]["components"] = components
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        return resp.json()


async def exchange_embedded_signup_code(
    *,
    code: str,
    app_id: str,
    app_secret: str,
) -> dict[str, Any]:
    """Exchange Meta Embedded Signup OAuth code for a scoped business access token."""
    url = f"{META_GRAPH_BASE}/oauth/access_token"
    params = {"client_id": app_id, "client_secret": app_secret, "code": code}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()


async def fetch_whatsapp_media_bytes(*, media_id: str, access_token: str) -> bytes:
    """Fetch inbound WhatsApp media/voice-note bytes via Meta Graph API."""
    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        meta_resp = await client.get(f"{META_GRAPH_BASE}/{media_id}", headers=headers)
        meta_resp.raise_for_status()
        media_url = meta_resp.json()["url"]
        bin_resp = await client.get(media_url, headers=headers)
        bin_resp.raise_for_status()
        return bin_resp.content
