# Known Issues & Future Roadmap

This document tracks **real known gaps in the current codebase** alongside **future enterprise features** we can build next.

---

## Current Known Issues / Gaps to Fix Before Production Launch

1. **Production Secrets Override Required**:
   - `app/core/config.py` ships with development fallback strings for `jwt_secret_key` and `encryption_key`. Production deployments must inject strong secrets via environment variables / `.env`.
2. **Orchestration Planner Not Yet Default in Live Chat Turns**:
   - `create_and_run_orchestration` (durable checkpoints, parallel steps, Run Replay) runs via `POST /api/v1/orchestration/plan-and-run`. Live chat turns (`run_agent_turn`) still execute the single-turn tool loop + `delegate_task_to_specialist` + `advance_conversation_flow` and are not yet routed through the multi-step planner automatically.
3. **Admin UI Missing Controls for 3 Backend Endpoints**:
   - `RagPanel.tsx` does not yet expose a form for `POST /api/v1/knowledge-bases/{id}/ingest-url`.
   - `SettingsPanel.tsx` does not yet expose buttons for `GET /api/v1/tenants/me/export` and `DELETE /api/v1/tenants/me/data?confirm=DELETE`.
   - `LiveInbox.tsx` does not yet pass `?after_seq=` on WebSocket reconnect to call `GET /api/v1/realtime/events`.
4. **Single-Worker In-Memory Caches**:
   - `_IDEMPOTENCY_CACHE` (`app/tools/executor.py`) and `RealtimeHub._tenant_history` (`app/realtime/ws_manager.py`) are in-process Python structures. Moving both to Redis will make tool idempotency and missed-event replay survive container restarts and work across multiple Uvicorn workers.
5. **Startup `ALTER TABLE` vs Formal Alembic Revisions**:
   - Recent schema additions are applied via `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` in `app/main.py` lifespan. Consolidating these into versioned Alembic migrations is recommended for zero-downtime production upgrades.
6. **Dedicated LiveKit Media-Room Daemon**:
   - Voice webhooks, SIP dispatch, and dynamic per-tenant STT/TTS configuration are implemented in `app/channels/voice/`, while a standalone always-on LiveKit media-room streaming worker container is not yet included in `docker-compose.yml`.

---

## Future Features Roadmap

### Near-Term (UI & Reliability)
- Wire **Website URL Ingestion** into `RagPanel.tsx`, **GDPR Export/Delete** into `SettingsPanel.tsx`, and **`after_seq` Reconnect Replay** into `LiveInbox.tsx`.
- Move tool idempotency cache and Realtime Inbox replay buffer into **Redis** for multi-replica horizontal scaling.
- Auto-invoke `create_and_run_orchestration` from `run_agent_turn` when user intent requires 3+ sequential/parallel business API steps.

### Mid-Term (Intelligence & Evaluation)
- **Automated RAG & Tool-Selection Eval Suite**: Scheduled evaluation benchmarks across Hindi, English, and Hinglish queries checking citation accuracy, no-answer behavior, and correct tool selection across 100+ tools.
- **Agent Performance Dashboard**: Per-agent success rate, escalation rate, average resolution time, and cost per resolved conversation.
- **Live Embedding Upgrade**: Automatic switch from mock/local embeddings to OpenAI/Cohere/sentence-transformer embeddings when provider keys are active.

### Long-Term (Enterprise Scale)
- **Temporal / Durable Worker Adapter**: Offload multi-hour/multi-day waiting workflows (e.g., travel itinerary approvals, scheduled follow-ups) to Temporal or dedicated durable queues.
- **OpenTelemetry Distributed Tracing**: End-to-end trace IDs spanning WhatsApp/Voice webhook → Planner → Specialist Agent → MCP Server / OpenAPI Tool.
- **Multi-Agent Visual Workflow Designer**: Drag-and-drop canvas combining multiple specialist agents, MCP servers, parallel branches, and human approval gates.
- **Subscription Billing & Usage Enforcement**: Stripe/Razorpay metered billing for tokens, WhatsApp conversations, and voice minutes.
