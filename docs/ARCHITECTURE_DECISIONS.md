# Architecture Decision Records (ADRs) & Current Architecture

## Current System Architecture

```mermaid
flowchart TD
  Channels["Web Chat | WhatsApp | Voice | Admin UI"] --> Auth["JWT / TOTP MFA + Tenant Resolver + Rate Limiter"]
  Auth --> Gateway["FastAPI Routers + Correlation ID + RLS Context (SET LOCAL)"]
  Gateway --> Runtime["AgentRuntime / Orchestration Planner"]
  Runtime --> RAG["Hybrid RAG (BM25 + pgvector + RRF + Prompt-Injection Guard)"]
  Runtime --> Registry["Unified Tool Registry"]
  Registry --> OpenAPI["OpenAPI Executor (Policy Gate + Idempotency + SSRF IP Pinning)"]
  Registry --> MCP["MCP Hub (Streamable HTTP / SSE / Sandboxed STDIO + Circuit Breaker)"]
  Gateway --> Outbox["ChannelOutbox + Scheduler Loop + Retention Pruner"]
  Gateway --> DB["PostgreSQL 16 (FORCE RLS + agentos_app NOBYPASSRLS)"]
  Gateway --> Redis["Redis 7 (Wamid/Event Dedup + Realtime Replay + Leader Lock)"]
```

---

## ADR-001: Database-Backed Durable Execution & Outbox
- **Decision:** Store orchestration runs/steps (`agent_execution_runs`, `agent_execution_steps`), tool idempotency (`tool_idempotency_records`), and channel delivery (`channel_outbox`) in PostgreSQL with Alembic migrations (`0001`–`0025`).
- **Rationale:** Guarantees durability across API restarts without requiring a separate Temporal cluster for pilot/commercial launch, while keeping a clean migration path to Temporal later.

## ADR-002: PostgreSQL Strict Row-Level Security (`FORCE ROW LEVEL SECURITY`)
- **Decision:** Enforce default-deny RLS policies across all tenant-owned tables (`0022` + `0024`) paired with non-superuser `agentos_app` (`NOSUPERUSER NOBYPASSRLS`) and transaction-local `set_config('app.current_tenant_id', ..., true)`.
- **Rationale:** Prevents cross-tenant leakage even if an ORM query omits a `WHERE tenant_id = ...` filter.

## ADR-003: MCP Transport & STDIO Isolation
- **Decision:** Prefer `streamable_http` in production; allow `stdio` only inside `--read-only --network=none --user=65534:65534 --cap-drop=ALL` containers with `APPROVED_STDIO_PACKAGES` and exact version pinning (`mcp_stdio_require_pinned=true`).
- **Rationale:** Prevents arbitrary package execution (`npx`/`uvx`) from accessing host filesystem, network, or backend secrets.

## ADR-004: Envelope Encryption & Key Rotation
- **Decision:** Encrypt tenant secrets and TOTP seeds with versioned Fernet (`v1:`, `v2:`) in `app/core/vault.py`, supporting dual-key decryption (`PREVIOUS_ENCRYPTION_KEY`) and `reencrypt_secret_dict`.
- **Rationale:** Enables zero-downtime encryption key rotation.
