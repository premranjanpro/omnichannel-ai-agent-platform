import asyncio
from typing import Any
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect

from app.auth.deps import AuthContext, require_tenant
from app.core.security import decode_access_token
from app.realtime.ws_manager import realtime_hub

router = APIRouter(tags=["realtime-ws"])
MAX_WS_PER_TENANT = 50
MAX_WS_MSG_BYTES = 64 * 1024
WS_IDLE_TIMEOUT_SEC = 300


@router.websocket("/ws/inbox")
async def ws_tenant_inbox(
    websocket: WebSocket,
    token: str = Query(...),
    after_seq: int | None = Query(default=None),
    conversation_id: UUID | None = Query(default=None),
) -> None:
    """Real-time WebSocket stream for tenant operators/admins with missed-event replay."""
    try:
        payload = decode_access_token(token)
        tenant_id_raw = payload.get("tenant_id")
        if not tenant_id_raw:
            await websocket.close(code=4003)
            return
        tenant_id = UUID(str(tenant_id_raw))
    except (jwt.PyJWTError, ValueError):
        await websocket.close(code=4001)
        return

    if conversation_id is not None:
        from app.database.models import Conversation
        from app.database.session import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            conv = await session.get(Conversation, conversation_id)
            if conv is None or conv.tenant_id != tenant_id:
                await websocket.close(code=4003)
                return

    if len(realtime_hub._tenant_inboxes.get(tenant_id, ())) >= MAX_WS_PER_TENANT:
        await websocket.close(code=4008)
        return

    await realtime_hub.connect_inbox(tenant_id, websocket, after_seq=after_seq)
    try:
        while True:
            msg = await asyncio.wait_for(websocket.receive_text(), timeout=WS_IDLE_TIMEOUT_SEC)
            if len(msg.encode("utf-8", errors="ignore")) > MAX_WS_MSG_BYTES:
                await websocket.close(code=1009)
                break
    except (WebSocketDisconnect, TimeoutError):
        realtime_hub.disconnect_inbox(tenant_id, websocket)


@router.get("/api/v1/realtime/events")
async def get_missed_realtime_events(
    after_seq: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(require_tenant),
) -> dict[str, Any]:
    """Reconnect & missed-event recovery endpoint for tenant Realtime Inbox."""
    assert auth.tenant is not None
    events = realtime_hub.get_missed_events(auth.tenant.id, after_seq=after_seq)
    latest_seq = events[-1]["seq"] if events else after_seq
    return {"events": events, "latest_seq": latest_seq}


@router.websocket("/ws/public/{public_slug}")
async def ws_public_chat(
    websocket: WebSocket,
    public_slug: str,
    session_id: str = Query(default="anon"),
) -> None:
    """Real-time WebSocket stream for public chat visitors (AI + Human Operator replies)."""
    await realtime_hub.connect_public(public_slug, session_id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        realtime_hub.disconnect_public(public_slug, session_id, websocket)
