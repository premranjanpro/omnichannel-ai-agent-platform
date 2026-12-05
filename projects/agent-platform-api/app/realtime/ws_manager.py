import json
from collections import defaultdict
from typing import Any
from uuid import UUID

from fastapi import WebSocket

from app.core.redis_client import get_async_redis

REALTIME_CHANNEL = "agentos:realtime"


class RealtimeHub:
    """WebSocket hub with optional Redis Pub/Sub fan-out for multi-worker scaling."""

    def __init__(self) -> None:
        self._tenant_inboxes: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._public_clients: dict[tuple[str, str], set[WebSocket]] = defaultdict(set)

    async def connect_inbox(self, tenant_id: UUID, ws: WebSocket) -> None:
        await ws.accept()
        self._tenant_inboxes[tenant_id].add(ws)

    def disconnect_inbox(self, tenant_id: UUID, ws: WebSocket) -> None:
        self._tenant_inboxes[tenant_id].discard(ws)

    async def connect_public(self, public_slug: str, session_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._public_clients[(public_slug, session_id)].add(ws)

    def disconnect_public(self, public_slug: str, session_id: str, ws: WebSocket) -> None:
        self._public_clients[(public_slug, session_id)].discard(ws)

    async def _deliver_tenant(self, tenant_id: UUID, event: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._tenant_inboxes.get(tenant_id, ())):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect_inbox(tenant_id, ws)

    async def _deliver_public(
        self, public_slug: str, session_id: str, event: dict[str, Any]
    ) -> None:
        key = (public_slug, session_id)
        dead: list[WebSocket] = []
        for ws in list(self._public_clients.get(key, ())):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect_public(public_slug, session_id, ws)

    async def handle_pubsub_message(self, raw_payload: str) -> None:
        """Dispatch an event received from Redis Pub/Sub to local WebSocket sockets."""
        msg = json.loads(raw_payload)
        target = msg.get("target")
        if target == "tenant":
            await self._deliver_tenant(UUID(msg["tenant_id"]), msg["event"])
        elif target == "public":
            await self._deliver_public(msg["public_slug"], msg["session_id"], msg["event"])

    async def broadcast_to_tenant(self, tenant_id: UUID, event: dict[str, Any]) -> None:
        await self._deliver_tenant(tenant_id, event)
        ar = get_async_redis()
        if ar is not None:
            try:
                await ar.publish(
                    REALTIME_CHANNEL,
                    json.dumps({"target": "tenant", "tenant_id": str(tenant_id), "event": event}),
                )
            except Exception:
                pass

    async def broadcast_to_public(
        self, public_slug: str, session_id: str, event: dict[str, Any]
    ) -> None:
        await self._deliver_public(public_slug, session_id, event)
        ar = get_async_redis()
        if ar is not None:
            try:
                await ar.publish(
                    REALTIME_CHANNEL,
                    json.dumps(
                        {
                            "target": "public",
                            "public_slug": public_slug,
                            "session_id": session_id,
                            "event": event,
                        }
                    ),
                )
            except Exception:
                pass


realtime_hub = RealtimeHub()
