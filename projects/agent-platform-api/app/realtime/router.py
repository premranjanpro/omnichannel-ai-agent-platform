from uuid import UUID

import jwt
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.core.security import decode_access_token
from app.realtime.ws_manager import realtime_hub

router = APIRouter(tags=["realtime-ws"])


@router.websocket("/ws/inbox")
async def ws_tenant_inbox(
    websocket: WebSocket,
    token: str = Query(...),
) -> None:
    """Real-time WebSocket stream for tenant operators/admins."""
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

    await realtime_hub.connect_inbox(tenant_id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        realtime_hub.disconnect_inbox(tenant_id, websocket)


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
