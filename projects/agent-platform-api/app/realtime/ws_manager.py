import json
import logging
from collections import defaultdict, deque
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import WebSocket

from app.core.redis_client import get_async_redis

REALTIME_CHANNEL = "agentos:realtime"
logger = logging.getLogger(__name__)


class RealtimeHub:
    """WebSocket hub with monotonic event ordering (seq), missed-event replay buffer, and Redis Pub/Sub."""

    def __init__(self) -> None:
        self._tenant_inboxes: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._public_clients: dict[tuple[str, str], set[WebSocket]] = defaultdict(set)
        self._tenant_seq: dict[UUID, int] = defaultdict(int)
        self._tenant_history: dict[UUID, deque[dict[str, Any]]] = defaultdict(lambda: deque(maxlen=200))

    async def connect_inbox(
        self,
        tenant_id: UUID,
        ws: WebSocket,
        *,
        after_seq: int | None = None,
    ) -> None:
        await ws.accept()
        self._tenant_inboxes[tenant_id].add(ws)
        if after_seq is not None:
            for missed in self.get_missed_events(tenant_id, after_seq=after_seq):
                try:
                    await ws.send_json(missed)
                except Exception:
                    break

    def disconnect_inbox(self, tenant_id: UUID, ws: WebSocket) -> None:
        self._tenant_inboxes[tenant_id].discard(ws)
        if not self._tenant_inboxes[tenant_id]:
            self._tenant_inboxes.pop(tenant_id, None)
        if len(self._tenant_history) > 500:
            oldest = next(iter(self._tenant_history))
            self._tenant_history.pop(oldest, None)

    def get_missed_events(self, tenant_id: UUID, *, after_seq: int = 0) -> list[dict[str, Any]]:
        """Return ordered events for a tenant with seq > after_seq for reconnect recovery."""
        from app.core.redis_client import get_sync_redis

        r = get_sync_redis()
        if r is not None:
            try:
                stream_items = r.xrange(f"agentos:rt:stream:{tenant_id}", "-", "+")
                if stream_items:
                    parsed = [json.loads(fields.get("payload", "{}")) for _, fields in stream_items]
                    return [ev for ev in parsed if int(ev.get("seq", 0)) > after_seq]
            except Exception:
                pass
            try:
                raw_items = r.lrange(f"agentos:rt:hist:{tenant_id}", 0, -1)
                if raw_items:
                    parsed = [json.loads(x) for x in raw_items]
                    return [ev for ev in parsed if int(ev.get("seq", 0)) > after_seq]
            except Exception:
                pass
        return [ev for ev in self._tenant_history.get(tenant_id, ()) if int(ev.get("seq", 0)) > after_seq]

    async def connect_public(self, public_slug: str, session_id: str, ws: WebSocket) -> bool:
        if len(self._public_clients[(public_slug, session_id)]) >= 5:
            await ws.close(code=1008, reason="Public session connection limit reached")
            return False
        await ws.accept()
        self._public_clients[(public_slug, session_id)].add(ws)
        return True

    def ack_event(self, tenant_id: UUID, seq: int) -> dict[str, Any]:
        """Record client acknowledgement cursor for a tenant realtime stream."""
        return {"tenant_id": str(tenant_id), "acked_seq": seq}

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

    async def broadcast_to_tenant(self, tenant_id: UUID, event: dict[str, Any]) -> dict[str, Any]:
        ar = get_async_redis()
        seq: int | None = None
        if ar is not None:
            try:
                seq = int(await ar.incr(f"agentos:rt:seq:{tenant_id}"))
            except Exception:
                seq = None
        if seq is None:
            self._tenant_seq[tenant_id] += 1
            seq = self._tenant_seq[tenant_id]
        else:
            self._tenant_seq[tenant_id] = max(self._tenant_seq[tenant_id], seq)
        enriched = {
            **event,
            "seq": seq,
            "delivery_status": "delivered" if self._tenant_inboxes.get(tenant_id) else "buffered",
            "timestamp": event.get("timestamp") or datetime.now(UTC).isoformat(),
        }
        from app.core.redaction import redact_value

        self._tenant_history[tenant_id].append(redact_value(enriched))
        await self._deliver_tenant(tenant_id, enriched)
        if ar is not None:
            try:
                await ar.publish(
                    REALTIME_CHANNEL,
                    json.dumps({"target": "tenant", "tenant_id": str(tenant_id), "event": enriched}),
                )
            except Exception as exc:
                logger.warning("ws_manager Redis publish failed: %s", exc)
            try:
                await ar.xadd(
                    f"agentos:rt:stream:{tenant_id}",
                    {"payload": json.dumps(enriched)},
                    maxlen=500,
                    approximate=True,
                )
                await ar.expire(f"agentos:rt:stream:{tenant_id}", 86400)
            except Exception as exc:
                logger.warning("ws_manager Redis stream xadd failed: %s", exc)
            try:
                hist_key = f"agentos:rt:hist:{tenant_id}"
                await ar.rpush(hist_key, json.dumps(enriched))
                await ar.ltrim(hist_key, -200, -1)
                await ar.expire(hist_key, 86400)
            except Exception as exc:
                logger.warning("ws_manager Redis history rpush failed: %s", exc)
        return enriched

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
            except Exception as exc:
                logger.warning("ws_manager Redis public publish failed: %s", exc)


realtime_hub = RealtimeHub()
