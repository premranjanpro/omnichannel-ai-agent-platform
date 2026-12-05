# Omnichannel Enterprise AI Agent Platform

A multi-tenant **Enterprise AI Agent Execution Platform** where businesses connect their own **Swagger / OpenAPI APIs**, **MCP Servers**, **RAG Knowledge Bases**, and **Omnichannel Channels** (WhatsApp, Voice/LiveKit, Web Chat) so AI agents can **plan, delegate, execute, verify, and recover** real business workflows across any industry (Cab, Hospital, Travel, School, Real Estate, E-commerce) without changing backend code.

![Admin Dashboard & Incident Center](docs/screenshots/admin-dashboard.png)

---

## Core Architecture

```
                     ┌──────────────────────────────────────┐
                     │     WhatsApp · Voice · Web Chat      │
                     └──────────────────┬───────────────────┘
                                        │ CanonicalMessage
                                        ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                    AGENT ORCHESTRATION ENGINE (Option C)                    │
│  Intent & Context ──► Dynamic Planner (DAG) ──► Tool-Enabled Specialists    │
│  Parallel / Conditional Steps ──► Durable PostgreSQL Checkpoints            │
│  Post-Action Verifier ──► Compensation / Recovery ──► Agent Run Replay      │
└───────────────────┬─────────────────────────────────────┬───────────────────┘
                    │                                     │
                    ▼                                     ▼
┌───────────────────────────────────────┐ ┌───────────────────────────────────┐
│   DYNAMIC SWAGGER-TO-TOOL ENGINE      │ │       ENTERPRISE MCP HUB          │
│ • OpenAPI 3.0/3.1 & Swagger 2.0       │ │ • Streamable HTTP, SSE, STDIO     │
│ • JSON/YAML URL + File Upload         │ │ • Distinct Tools / Resources /    │
│ • Encrypted Vault Credentials         │ │   Prompts Primitives              │
│ • JSON Schema Input Validation        │ │ • Multi-Server Tool Federation    │
│ • Idempotency-Key + Retries + SSRF    │ │ • Circuit Breaker & Health Check  │
│ • 100+ Tool Discovery (Top-K Routing) │ │ • Schema Diff & Redacted Logs     │
└───────────────────────────────────────┘ └───────────────────────────────────┘
```

---

## Platform Tour & Screenshots

### 1. Multi-Tenant Auth, RBAC & Superadmin Console
- Tenant workspaces are strictly isolated by `tenant_id` across every database table, encrypted vault entry, tool, and conversation.
- **Superadmin Console**: Inspect Postgres, Redis, and SMTP/Mailpit health, apply token/RPM quotas, and perform audited silent logins into any tenant.
- **Team & RBAC**: Granular role and per-menu permissions (`owner`, `admin`, `manager`, `operator`, `viewer`).

| Workspace Sign In & Create Tenant | Superadmin Health & Quotas | Team & RBAC Permissions |
| :---: | :---: | :---: |
| ![Workspace Sign In](docs/screenshots/01-auth-workspace.jpg) | ![Superadmin Console](docs/screenshots/02-superadmin-console.jpg) | ![Team RBAC](docs/screenshots/team-rbac.png) |

---

### 2. Dynamic Swagger-to-Tool Engine & Enterprise MCP Hub
- **6-Step Business API Setup (`BusinessApisPage.tsx`)**:
  1. **Connect API**: Paste a Swagger/OpenAPI URL or upload a `.json` / `.yaml` / `.yml` spec (OpenAPI 3.0/3.1 & Swagger 2.0 supported with `$ref` / `allOf` resolution).
  2. **Import & Parse**: Auto-detects endpoints, parameters, request/response schemas, security schemes, and risk level (`read`, `write_confirm`, `sensitive`, `restricted`).
  3. **Configure Credentials**: Stores `Bearer`, `API Key` (header/query), `Basic`, or `OAuth2` secrets encrypted via Fernet in `SecretVaultEntry`.
  4. **Review, Edit & Test**: Edit AI descriptions, set `requires_confirmation`, and run sandbox **Test API** calls with pre-execution `jsonschema` validation.
  5. **Version Diff**: Run **Check API Updates** (`diff-openapi`) to catch added, removed, or breaking parameter changes before updating production tools.
  6. **Top-K Tool Discovery**: When 100–500+ tools exist, `discover_relevant_tools` selects only the most relevant tools for each user query (plus `search_available_tools`).
- **Enterprise MCP Hub (`McpHubCard.tsx`)**:
  - Supports **Streamable HTTP**, legacy **SSE**, and **STDIO** transports.
  - Maintains **Tools**, **Resources**, and **Prompts** as separate MCP protocol primitives.
  - Federates tools across multiple MCP servers (e.g. Booking MCP + Payment MCP + Driver MCP), enforces per-tool policies, opens a **3-failure circuit breaker** with deduplicated Incident Center alerts, and logs redacted call summaries.

![Plugins & Role-Scoped Business APIs](docs/screenshots/05-plugins-business-apis.jpg)

---

### 3. Option C Agent Orchestration, Visual Flows & Run Replay
- **Dynamic Planner (`app/orchestration/planner.py`)**: Breaks complex requests into dependency DAGs (`ExecutionPlan`) with `parallel_group`s (executed concurrently via `asyncio.gather`), confirmation gates, post-mutation verification tools, and compensation policies (e.g. `booking_kept_pending_payment` instead of blindly deleting bookings).
- **Tool-Enabled Specialist Delegation (`app/delegation/broker.py`)**: Specialist agents execute delegated sub-tasks using their own role-scoped tools and action budgets.
- **Durable Checkpoints & Agent Run Replay (`RunReplayPanel.tsx`)**: Every step is persisted in PostgreSQL (`PENDING → RUNNING → WAITING_APPROVAL → COMPLETED / FAILED / COMPENSATED`) with a chronological Run Replay timeline (sensitive keys redacted) and **Approve & Resume** / **Resume from Checkpoint** controls.
- **Visual Flow Builder (`FlowBuilder.tsx`)**: `@xyflow/react` canvas with `{{variable}}` / `{{last_tool_result.field}}` interpolation, per-step `Idempotency-Key`, and `POST /api/v1/workflows/runs/{run_id}/resume`.
- **Heartbeats & Routines**: Paperclip-style heartbeat timers (`5m`–`60m`), recurring `AgentRoutine`s, strict wakeup rules (`@mention` alone never wakes), and HMAC-signed OpenClaw external runners.

| Visual Flow Builder | API Traffic & Run Replay | Admin AI Copilot |
| :---: | :---: | :---: |
| ![Visual Flow Builder](docs/screenshots/04-flow-builder.jpg) | ![Reports & Traffic](docs/screenshots/06-reports-traffic.jpg) | ![Admin Copilot](docs/screenshots/admin-copilot.png) |

---

### 4. Role-Scoped RAG Knowledge Base & Omnichannel Inbox
- **Role-Scoped RAG (`RagPanel.tsx`)**: Ingest PDF, DOCX, TXT, MD, CSV, JSON, and SSRF-validated website URLs (`POST /api/v1/knowledge-bases/{id}/ingest-url`). Access is scoped by `audience_role` (`all`, `customer`, `associate`, `driver`, etc.), with conversational query rewriting, confidence gating, and inline citations.
- **WhatsApp Cloud API**: `X-Hub-Signature-256` verification, Redis `wamid` deduplication (prevents duplicate bookings from duplicate Meta webhooks), voice-note STT, and template messaging.
- **Voice / LiveKit**: `X-Voice-Secret` / `X-Voice-Signature` HMAC webhook auth and dynamic per-tenant `stt_provider`, `tts_provider`, and `voice_id`.
- **Realtime Inbox**: WebSocket stream with monotonic `seq`, `delivery_status`, and `after_seq` missed-event recovery (`WS /ws/inbox?after_seq=N` + `GET /api/v1/realtime/events`).

| Role-Scoped RAG Knowledge | Public Web Chat | Rich UI Chat Blocks |
| :---: | :---: | :---: |
| ![RAG Knowledge](docs/screenshots/03-rag-knowledge.jpg) | ![Public Web Chat](docs/screenshots/public-chat-puruva.png) | ![Rich UI Blocks](docs/screenshots/public-chat-rich-ui.png) |

---

## Security & Operations Highlights
- **PostgreSQL Strict RLS & Non-Superuser Role**: Default-deny Row-Level Security policies (`0022_strict_postgres_rls.py` + `0024_rls_complete_and_auth_hardening.py`) across all tenant-owned tables, paired with non-superuser `agentos_app` (`NOSUPERUSER NOBYPASSRLS` in `docker/postgres/init.sql`) and transaction-local `set_tenant_rls_context`.
- **Production Config, Bootstrap, TOTP MFA & Vault Key Rotation**: Startup validation (`validate_production_settings`) rejects missing/placeholder secrets or `dev_otp_bypass=True` in production; one-time `/api/v1/auth/bootstrap-superadmin`, forced password rotation (`/rotate-password`), and TOTP MFA (`/mfa/setup`, `/mfa/verify`); `SecretVaultEntry` uses configurable key versioning (`v1:`, `v2:`, ...) with `previous_encryption_key` + `reencrypt_secret_dict` rotation fallback.
- **Fail-Closed Omnichannel Auth & Event Persistence**: Production Voice webhooks enforce raw-body `X-Voice-Signature` HMAC, `X-Voice-Timestamp` (±300s), `X-Voice-Event-Id` replay protection, terminal-state turn rejection, and `VoiceCallEvent` per-turn transcript persistence. WhatsApp enforces `X-Hub-Signature-256`, `wamid` deduplication, Meta `statuses` delivery callbacks, `ChannelOutbox` retry/DLQ fallback, and `GET /api/v1/channels/whatsapp/logs`.
- **Durable Tool Idempotency & Distributed Coordination**: PostgreSQL `ToolIdempotencyRecord` prevents duplicate mutations across restarts; Redis backs realtime event history (`agentos:rt:hist:{tenant_id}`) and scheduler leader election (`agentos:scheduler:leader`); scheduler loop drains `process_outbox_batch`, runs `prune_old_execution_logs`, and logs structured redacted errors.
- **Containerized MCP STDIO Sandbox, Pinning & Health Probe**: STDIO disabled in production unless `mcp_stdio_sandbox_enabled=true` (isolated `--read-only --network=none --user=65534:65534 --cap-drop=ALL`), with `APPROVED_STDIO_PACKAGES`, exact version pinning (`mcp_stdio_require_pinned`), `acquire_stdio_slot`/`release_stdio_slot` quotas, `probe_mcp_servers_health` exponential-backoff recovery, and `cost_inr` tracking.
- **OpenAPI, Orchestration & RAG Hardening**: Full JSON Schema constraint preservation (`additionalProperties`, `pattern`, `minLength`, `maxLength`, `minimum`, `maximum`), runtime `evaluate_tool_policy` + payload-hash approval gate, untrusted tool output framing, `Document` version/checksum/soft-delete (`deleted_at`) metadata, and RAG `original_query`/`rewritten_query` audit metadata.
- **SSRF IP Pinning & Redacted Audit Logs**: Blocks private/loopback/link-local IPs, `localhost`, `.internal`, and `169.254.169.254` with `resolve_and_pin_url` HTTP IP pinning (TOCTOU/DNS rebinding defense), `follow_redirects=False`, and redacted security audit logs.
- **RBAC, Correlation IDs, Cost Ledger & GDPR**: Resource/action RBAC (`require_action`), `X-Correlation-ID` propagation into `AuditLog` and `CostLedgerEntry` (with `provider`, `channel`, `correlation_id`, and DB `idempotency_key`), audited superadmin cross-tenant reads, and audited GDPR export/delete (`GET /api/v1/tenants/me/export`, `DELETE /api/v1/tenants/me/data?confirm=DELETE`).
- **Admin UI Operations & Production Compose**: `SettingsPanel.tsx` includes TOTP MFA setup/verify and an **Operations & Health** tab (`/health/ready`, WhatsApp delivery logs, onboarding checklist); `docker-compose.prod.yml` provides Caddy TLS, internal-only DB/Redis network, Redis AOF persistence, and CPU/memory limits.

> **Production Readiness Status**: P0 security gates and core P1 hardening (config/bootstrap/MFA, vault rotation, strict RLS + `agentos_app`, fail-closed voice/WhatsApp webhooks, durable tool idempotency, STDIO pinning/sandbox, SSRF IP pinning, OpenAPI policy gate, RAG soft-delete, production compose & runbooks) are implemented and tested. Remaining items (CI/CD pipeline gates, live cloud load/chaos tests, and external observability collectors) are tracked in [omnichannel-production-correction-tracker.md](correction/omnichannel-production-correction-tracker.md).

---

## Quick Start (Docker Compose)

```bash
git clone https://github.com/premranjanpro/omnichannel-ai-agent-platform.git
cd omnichannel-ai-agent-platform
docker compose up -d --build
```

### Service Endpoints

| Service | URL | Purpose |
| :--- | :--- | :--- |
| **Admin UI** | http://localhost:5173 | Workspace Dashboard, Swagger/MCP Hub, Flow Builder, Run Replay, Superadmin |
| **Public Chat Web** | http://localhost:5174 | Customer-facing multi-tenant web chat widget |
| **Backend API & Swagger** | http://localhost:8000/docs | FastAPI OpenAPI documentation & REST/WebSocket endpoints |
| **Sample Business API** | http://localhost:8001/docs | Reference business backend for testing Swagger imports |
| **Mailpit (Local Email)** | http://localhost:8025 | Captures transactional & approval-gated emails locally |
| **PostgreSQL / Redis** | `localhost:5432` / `localhost:6379` | Durable state, checkpoints, ARQ queues, Pub/Sub |

---

## Running Tests

```bash
cd projects/agent-platform-api
..\..\.venv\Scripts\python.exe -m pytest -q
```

Latest verified test suite result: **`107 passed, 1 skipped`** (unit/API integration suite across Swagger/OpenAPI validation/versioning/rollback, MCP Hub & Quarantine, Orchestration Planner & Replay/Cancellation, Workflows, WhatsApp Outbox/DLQ/Media Scan, Voice Cost/Transfer Recovery, WebSocket Auth/Replay, RAG DLQ/Reranking/Isolation, Incidents, Heartbeats, P0/P1 security gates, RBAC, Quotas, Billing Plans/Reconciliation, Operation Policy Engine, SSRF IP Pinning, Auth Revocation/MFA, and readiness probe), plus **`admin-ui` (`tsc -b && vite build`) passing with 0 errors**. Live PostgreSQL RLS isolation (`tests/test_phase48_postgres_rls_live.py`) runs when `POSTGRES_TEST_URL` is provided.

---

## Documentation

- **[Production Correction Tracker](correction/omnichannel-production-correction-tracker.md)** — Full P0/P1 production-readiness audit checklist and verified completion status.
- **[Production Runbooks & Env Matrix](docs/PRODUCTION_RUNBOOKS.md)** — Dev/staging/prod environment variables, deployment/rollback, encryption key-rotation, and backup/DR runbooks.
- **[Architecture Decision Records (ADRs)](docs/ARCHITECTURE_DECISIONS.md)** — Current-state Mermaid architecture diagram and ADRs (001–004).

- **[Master HTML Portal](index.html)** — Interactive searchable portal with features, screenshots, known issues, and developer links.
- **[Complete Platform Index & Visual Walkthrough](docs/INDEX.md)** — Detailed module-by-module guide with architecture, endpoints, security controls, and live screenshots.
- **[Future Features & Known Issues](docs/FUTURE_FEATURES.md)** — Honest audit of current gaps and the upcoming enterprise roadmap.

### Developer & Design Guides (`docs/dev/`)
1. [01. Architecture & System Design](docs/dev/01_ARCHITECTURE_AND_SYSTEM_DESIGN.md)
2. [02. Database Schema & Models](docs/dev/02_DATABASE_SCHEMA_AND_MODELS.md)
3. [03. API Reference & Endpoints](docs/dev/03_API_REFERENCE_AND_ENDPOINTS.md)
4. [04. Security & Tenant Isolation](docs/dev/04_SECURITY_AND_TENANT_ISOLATION.md)
5. [05. MCP & Dynamic Swagger Integration](docs/dev/05_MCP_AND_SWAGGER_INTEGRATION_GUIDE.md)
6. [06. Orchestration & Workflow Guide (Option C)](docs/dev/06_ORCHESTRATION_AND_WORKFLOW_GUIDE.md)
7. [07. Frontend Design System & UI Guide](docs/dev/07_FRONTEND_DESIGN_SYSTEM_AND_UI_GUIDE.md)
8. [08. Omnichannel Webhooks & Realtime](docs/dev/08_OMNICHANNEL_WEBHOOKS_AND_REALTIME.md)
9. [09. Local Dev, Docker & Testing](docs/dev/09_LOCAL_DEV_DOCKER_AND_TESTING.md)
10. [10. Contributing & Code Standards](docs/dev/10_CONTRIBUTING_AND_CODE_STANDARDS.md)
