# 08. Omnichannel Webhooks & Realtime Architecture

## 1. WhatsApp Cloud API (`app/channels/whatsapp/router.py`)
- **Verification**: `GET /webhooks/whatsapp/{tenant_slug}` handles Meta `hub.challenge` handshake.
- **Signature & Dedup**: `POST /webhooks/whatsapp/{tenant_slug}` verifies `X-Hub-Signature-256` against the tenant's decrypted `app_secret`, then claims `wamid` via `_claim_wamid` (Redis `SET NX EX 86400` + in-memory fallback) so duplicate webhooks never trigger duplicate bookings.
- **Voice Notes**: Automatically downloads Meta audio media and runs STT (`transcribe_whatsapp_audio`).

## 2. Voice & LiveKit (`app/channels/voice/router.py`)
- **Webhook Auth**: `_verify_voice_webhook_auth` validates `X-Voice-Secret`, `Authorization: Bearer ...`, or `X-Voice-Signature: sha256=...` HMAC on `call-start`, `turn`, and `call-end`.
- **Dynamic STT/TTS**: Each `VoiceChannel` stores tenant-configured `stt_provider`, `tts_provider`, and `voice_id` (returned in `/turn` responses so voice workers never hardcode providers).

## 3. Realtime Inbox (`app/realtime/ws_manager.py` & `router.py`)
- **Event Ordering**: `RealtimeHub.broadcast_to_tenant` attaches a monotonic `seq`, `delivery_status` (`delivered` / `buffered`), and `timestamp`, and stores the last 200 events per tenant.
- **Missed-Event Recovery**:
  - WebSocket: `WS /ws/inbox?token=...&after_seq=N` replays all events with `seq > N` upon reconnect.
  - REST Fallback: `GET /api/v1/realtime/events?after_seq=0`.
- **Multi-Worker Fan-Out**: Publishes events to Redis Pub/Sub channel `agentos:realtime`.
