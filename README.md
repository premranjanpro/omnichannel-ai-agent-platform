# Omnichannel Enterprise AI Agent Platform

A multi-tenant **Enterprise AI Agent Execution Platform** where businesses connect their own **Swagger / OpenAPI APIs**, **MCP Servers**, **RAG Knowledge Bases**, and **Omnichannel Channels** (WhatsApp, Voice/LiveKit, Web Chat) so AI agents can **plan, delegate, execute, verify, and recover** real business workflows.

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

## Implemented Platform Capabilities

| Layer | What Is Implemented Today |
| :--- | :--- |
| **Dynamic Swagger-to-Tool Engine** | OpenAPI 3.0/3.1 & Swagger 2.0 (JSON/YAML URL & file upload), `$ref`/`allOf` resolution, encrypted per-tenant credentials (`Bearer`, `API Key`, `Basic`, `OAuth2`), JSON Schema pre-validation, `Idempotency-Key` + retries, AI response field filtering, SSRF egress blocking, version diffing, and Top-K tool discovery (`100+` tools). |
| **Enterprise MCP Hub** | Multi-transport client (`streamable_http`, `sse`, `stdio`), separate **Tools**, **Resources**, and **Prompts** discovery/invocation, federated multi-server catalog, 3-failure circuit breaker + incident reporting, per-tool permissions & confirmation gate, schema diffing, and redacted execution logs. |
| **Agent Orchestration (Option C)** | Dynamic planner (`ExecutionPlan`), tool-enabled specialist delegation (`delegate_task_to_specialist`), parallel (`asyncio.gather`) & conditional steps, durable PostgreSQL checkpoints (`PENDING → RUNNING → WAITING_APPROVAL → COMPLETED / FAILED / COMPENSATED`), post-mutation verifier, compensation policy, and **Agent Run Replay**. |
| **Heartbeat Timers & Routines** | Paperclip-style optional heartbeat intervals (`5m`/`15m`/`30m`/`60m`), recurring `AgentRoutine`s, strict wakeup rules (`@mention` alone never wakes), and HMAC-signed external webhook runners (OpenClaw). |
| **Omnichannel & Realtime** | WhatsApp Cloud API (`X-Hub-Signature-256` + `wamid` deduplication + voice-note STT), Voice/LiveKit (`X-Voice-Secret` / `X-Voice-Signature` + dynamic STT/TTS per tenant), Public Web Chat, and Realtime WebSocket Inbox with monotonic `seq` + missed-event recovery. |
| **RAG & Evaluation** | PDF, DOCX, TXT, MD, CSV, JSON, and SSRF-validated website URL ingestion (`POST /api/v1/knowledge-bases/{id}/ingest-url`), role-scoped hybrid retrieval, conversational query rewriting, confidence gate, and inline citations. |
| **Operations & Security** | Unified Deduplicated Incident Center on Dashboard, RBAC & menu permissions, Superadmin tenant quota/silent-login console, Cost Ledger (Fast vs Deep model routing), GDPR tenant data export/deletion, and Mailpit local email testing. |

---

## Quick Start (Docker Compose)

```bash
git clone https://github.com/premranjanpro/omnichannel-ai-agent-platform.git
cd omnichannel-ai-agent-platform/universal-ai-agent-platform-starter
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
| **PostgreSQL / Redis** | `localhost:5432` / `localhost:6379` | Durable state, pgvector/JSON, ARQ queues, Pub/Sub |

---

## Running Tests

```bash
cd projects/agent-platform-api
..\..\.venv\Scripts\python.exe -m pytest -q
```

Latest verified test suite result: **`54 passed`** across Swagger/OpenAPI, MCP Hub, Orchestration Planner & Replay, Workflows, WhatsApp/Voice/Realtime, RAG, Incidents, and Heartbeats.

---

## Documentation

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
