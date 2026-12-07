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

## End-to-End Business & Customer Journey (Setup → Multi-Agent → Lead → Payment)

How a new business joins, sets up multiple specialized agents, captures & attracts new leads, and converts them into paying customers:

### Step 1: New Tenant Signup & 1-Click Business Onboarding
1. Business owner creates an isolated workspace (`POST /api/v1/auth/register-tenant`) and lands on the **Setup Business Wizard** (`BusinessOnboardingBanner.tsx`).
2. Sets business profile (`industry`, `timezone`, `language`, `description`) or clicks a **1-Click Industry Template** (**Cab**, **Hospital**, **E-commerce**) to auto-provision a starter Public Agent, Policy Knowledge Base, and Customer Roles.

| Workspace Sign In & Create Tenant | 1-Click Business Onboarding Wizard |
| :---: | :---: |
| ![Workspace Sign In](docs/screenshots/01-auth-workspace.jpg) | ![Business Onboarding Wizard](docs/screenshots/07-business-onboarding.png) |

### Step 2: Connect Business APIs, MCP Servers & Knowledge Base
1. **1. Integrations & Data → Business APIs**: Paste any Swagger/OpenAPI URL or upload JSON/YAML, configure encrypted auth (`Bearer`, `API Key`, `Basic`, `OAuth2`), group endpoints by business action (`search`, `booking`, `lookup`, `cancellation`, `payment`), and verify in **Integration Health**.
2. **RAG Knowledge**: Upload PDF/DOCX/TXT/Website URLs scoped by `audience_role` (`customer`, `driver`, `associate`).

### Step 3: Create Multiple Agents & Assign Different Tasks
1. **2. Agents & Flows → Agents & Playground**: Create a **Public Customer Agent** (handles Web Chat, WhatsApp, Voice) plus **Internal Specialist Agents** (e.g., *Sales & Lead Qualifier*, *Follow-Up & Outreach*, *Support & Booking*).
2. For each agent, configure:
   - **Persona & Guardrails** (tone, KPIs, what NOT to do)
   - **2. Capabilities** (`allowed_tool_names` — restrict each agent to only its assigned APIs/MCP tools/Plugins)
   - **3. Knowledge** (`AgentKnowledgeBase` — attach specific policy/pricing KBs)
   - **4. Models** (Fast/Deep cost-saving routing with Groq, OpenRouter, OpenAI, Gemini, or Ollama)
   - **Test Chat Playground** + **Publish / Rollback** versioning.

### Step 4: How Agents Find, Attract & Convert Leads to Paying Customers
1. **Lead Discovery & Qualification**: When a visitor asks a question on Web Chat (`http://localhost:5174`), WhatsApp, or Voice, the Public Agent answers immediately using **RAG Knowledge** (with inline citations) and calls `capture_and_analyze_lead` to record name, phone/email, intent, budget, and AI score (`hot` / `warm` / `cold`).
2. **Attraction & Follow-Up**: Using `persona_goal` + **Rich UI Chat Blocks** (quick-reply buttons, service cards, slot pickers) and `delegate_to_specialist_agent`, the agent guides the customer, asks clarifying questions if any required booking input is missing, and schedules automated follow-ups (`schedule_followup`) via Email/SMS/WhatsApp for warm/hot leads.
3. **Booking & Payment Collection**: Once the customer confirms, the agent executes the business's live API (e.g. `create_cab_booking` / `book_appointment` / `place_shop_order`), verifies the booking state, and calls `create_dynamic_payment_link` to send an instant checkout card (`/pay/{short_code}`) directly in chat.
4. **Live Inbox & Execution Timeline**: Business owners monitor every conversation in **3. Channels & Inbox → Live Inbox** with **Why This Reply?** (RAG sources + tool execution timeline) and 1-click **Human Takeover**.

| Public Web Chat & Lead Capture | Rich UI Cards & Payment Checkout | Live Dashboard & AI Copilot |
| :---: | :---: | :---: |
| ![Public Web Chat](docs/screenshots/public-chat-puruva.png) | ![Rich UI & Payment Link](docs/screenshots/public-chat-rich-ui.png) | ![Admin AI Copilot](docs/screenshots/admin-copilot.png) |

---

## Smart Post-Chat Rating, Contextual Feedback & Returning Customer Sessions

Every public chat (`http://localhost:5174/?agent=<public_slug>`) includes a **non-irritating, AI-timed rating & contextual feedback engine** (`app/feedback/service.py`) plus full returning-customer session continuity:

### 1. Anti-Fatigue Rules (Never Irritate the Customer)
- **Only triggers on genuine resolution**: fires after ≥ 2 user turns + closing gratitude (`thanks`, `shukriya`, `dhanyawad`, `got it`, `bye`), or right after a completed major action (booking, order, quote, payment, lead capture), or once after 75s of idle post-resolution.
- **Never interrupts mid-flow**: suppressed whenever a workflow is `WAITING_INPUT` / `WAITING_APPROVAL`, the assistant just asked a clarifying question, or a human operator took over.
- **Strict cooldown**: maximum **1 prompt per session** and a **24-hour per-customer cooldown** across repeat visits (unless a brand-new booking/order completes). Clicking **Not now** or sending another message collapses the card silently.

### 2. Dynamic Contextual Feedback Examples (Business + Customer + Question + Language)
Prompts and 1-tap quick-chips adapt automatically to what the customer actually asked — with zero hardcoded industry locks:

| Conversation Context | Auto-Generated Contextual Question | 1-Tap Quick-Feedback Chips |
| :--- | :--- | :--- |
| **Sales & Pricing Inquiry** (`sales-executive`) | *"Was the pricing & options info from AgentOS Live Studio clear for your needs?"* | `Clear pricing` · `Helpful advisor` · `Need custom quote` · `Want a callback` |
| **Support / Problem Resolution (Hinglish)** (`support-resolver`) | *"Kya Meera — Support & Problem Resolver ne aapki problem solve kar di?"* | `Problem solve ho gayi` · `Fast response` · `Abhi bhi issue hai` · `Human agent chahiye` |
| **Booking / Service Request** | *"How smooth was your booking/request experience with {Business Name}?"* | `Quick & easy` · `Clear details` · `Confusing steps` · `Missing info` |

### 3. Returning Customer Session History & Admin Logs
- **Public Chat (`:5174`)**: Returning customers see **`History (N)`** and **`+ New Chat`** in the header so they can start a fresh session (`Session #2`, `Session #3`) while browsing past transcripts and ratings anytime.
- **Admin UI Live Inbox (`:5173`)**: 3-pane layout with filters (**All Chats**, **★ Rated**, **⚠ Low 1–2★**, **🔁 Returning**), a **Customer Feedback Card** above each transcript (stars, contextual question, selected chips, comment), and a right-hand **Customer History (N)** timeline listing every visit by that customer (click any past session to inspect its full log).
- **Dashboard CSAT Card (`FeedbackAnalyticsCard`)**: Tracks Average Rating, Sentiment split (Positive/Neutral/Negative), Top Feedback Themes, Per-Agent Ratings, and Low-Rating alerts.

---

## AI Sales Executive & Unified Business Operations (Sales · Support · Problems)

The platform ships with two ready-to-use global templates (`tpl-sales-executive`, `tpl-support-resolver`) and live demo agents on `AgentOS Live Studio`:
- **AI Sales Executive** (`http://localhost:5174/?agent=sales-executive`): Follows a **5-stage consultative sales playbook** — (1) Discover goal/volume/timeline in 1–2 short questions → (2) Pitch verified plans & ROI strictly from RAG KB → (3) Handle price/timing objections with factual proof → (4) Capture & score leads (`HOT` / `WARM` / `COLD`) and offer a demo/quote/payment link → (5) Hand off custom enterprise deals to a human closer with a deal brief.
- **Business Support & Problem Resolver** (`http://localhost:5174/?agent=support-resolver`): Diagnoses issues empathetically, checks policies/orders via RAG & approved tools, enforces confirmation before refunds/cancellations, escalates unresolved issues into **Live Inbox** + **Self-Healing Incident Center**, and collects contextual resolution feedback.

---

## What Your Agents Can Do & How to Configure Each Task

| Agent Capability | What the Agent Does | How to Configure (Exact Steps) |
| :--- | :--- | :--- |
| **1. RAG-Only Q&A (No External API Needed)** | Answers customer FAQs, pricing, timings, and policies directly from your docs with inline citations | **1. Integrations & Data → RAG Knowledge** → Upload PDF/DOCX/TXT/Website URL (or clone a Global KB Template) → **Agents → Edit → 3. Knowledge** → attach KB |
| **2. Live Business Operations (Book, Search, Cancel)** | Estimates fares, checks doctor/salon slots, creates bookings, verifies status, and cancels orders via your APIs | **1. Integrations & Data → Business APIs** → Import Swagger/OpenAPI URL or JSON → Configure Auth → **Agents → Edit → 2. Capabilities** → select tools |
| **3. Lead Discovery, Scoring & Qualification** | Captures visitor name, phone/email, budget, and intent (`hot` / `warm` / `cold`) automatically in conversation | Built-in `capture_and_analyze_lead` tool (auto-enabled on every agent; clone a *Sales & Lead Qualifier* template for best conversion) |
| **4. Automated Follow-Ups** | Schedules Email/SMS/WhatsApp follow-ups for warm/hot leads at a chosen time | Built-in `schedule_followup` tool + **Agents → Edit → 5. Schedule** (enable background worker & daily budget) |
| **5. Instant Payment Collection** | Generates a dynamic `/pay/{short_code}` checkout link & card directly inside customer chat | **4. Business & Team → Payments & Gateways** → enable payment gateway → agent automatically uses `create_dynamic_payment_link` |
| **6. Guided Multi-Step Flows** | Enforces deterministic step-by-step intake (ask input → call API → approval → reply) | **2. Agents & Flows → Flow Builder** → Clone a Ready-Made Flow Template or drag-and-drop nodes & save |
| **7. Omnichannel (Web, WhatsApp, Voice)** | Runs the exact same agent brain across Website Widget, WhatsApp Cloud API, and LiveKit Voice | Toggle **Public Customer-Facing Agent** (`:5174`), or connect credentials in **3. Channels & Inbox → WhatsApp / Voice** |
| **8. Human Handoff & Live Monitoring** | Escalates complex/sensitive cases to a human operator with full tool & RAG history | **3. Channels & Inbox → Live Inbox** → inspect **Why This Reply?** timeline → click **Takeover** to reply as a human |

---

## How the Agent Works Internally (Message → Brain → Tools/RAG → Reply)

Every message from **Web Chat (`:5174`)**, **WhatsApp**, **Voice**, or **Agent Playground** goes through the unified runtime in `app/orchestration/runtime.py` (`run_agent_turn`):

```
Customer Message (Web / WhatsApp / Voice / Playground)
   │
   ▼
1. Quota, Human-Handoff & Prompt-Injection Guard
   │  (If status == "human_assigned", AI pauses for human operator)
   ▼
2. Customer Memory + Role Resolution (`customer`, `driver`, `associate`, etc.)
   │
   ▼
3. Visual Flow (`advance_conversation_flow`) + Role-Scoped RAG (`run_rag_pipeline`)
   │  (Rewrites follow-up queries, searches AgentKnowledgeBase with citations)
   ▼
4. Capability Filtering (`allowed_tool_names`) + Intent-Aware Tool Discovery
   │  (Matches English/Hinglish intent + `capability_group`: search/booking/lookup/cancel/payment)
   ▼
5. Fast vs Deep Model Routing (Groq / Gemini / OpenRouter / OpenAI / Ollama)
   │
   ▼
6. Multi-Step Tool Loop (up to 5 steps):
   ├── Missing required input? ──► Ask customer clarification (`clarification_needed`)
   ├── Sensitive action?        ──► Ask customer confirmation (`awaiting_confirmation`)
   ├── Execute API / MCP / Lead / Payment tool (`execute_unified_tool`)
   └── Booking/Cancel succeeded? ──► `verification_hint` prompts Lookup verification
   │
   ▼
7. Save Message (with `citations` & `actions_performed`), Cost Ledger & WebSocket Live Inbox
```

- **Global vs Tenant BYOK Error Handling:** If a Superadmin Global LLM fails, the customer sees `GLOBAL_LLM_FALLBACK_ERROR_MESSAGE`; if a Tenant's own BYOK key fails, the actual LLM provider error is surfaced so the tenant can fix their key/quota.
- **No-API RAG-Only Mode:** If a tenant connects zero Business APIs and only attaches Knowledge Bases, the agent still answers FAQs/policies with citations, uses `faq_cache` for repeated queries, and captures leads via `capture_and_analyze_lead`.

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

> **Production Readiness Status**: Phases A–F + P0/P1 hardening are implemented and verified — `mcp 1.30+` & `2.x` FastMCP/MCPServer compatibility + HTTP Bearer Auth middleware, real `FlowRun` execution in `workflow_action` tools, MCP per-agent/role/tenant governance + `tool_error` vs `infra_error` circuit breaker classification, complete OpenAPI 3.0/3.1 & Swagger 2.0 schema constraint preservation, explicit payment amount/currency/entity validation & deduplication, 80-case multi-industry EN/HI/Hinglish RAG eval (`Recall@1=0.9500`, `MRR=0.9583`, `Refusal F1=0.9500` at `min_confidence=0.45`), `dry_run` playground mode, `WAITING_INPUT` + TTL, Meta WhatsApp submit/webhook/24h fallback, `agent-workers` RLS + voice HMAC auth, and PostgreSQL `pgvector` CI gate. See [features/FULL_CODE_ANALYSIS_AND_MASTER_PLAN.md](features/FULL_CODE_ANALYSIS_AND_MASTER_PLAN.md) and [docs/FUTURE_FEATURES.md](docs/FUTURE_FEATURES.md).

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
python -m pytest -q
```

Latest locally verified suite results (2026-12-07):
- **Backend unit & API integration (`pytest -q`)**: **`202 passed, 3 skipped`** (3 skipped tests are the live PostgreSQL tests below; covers Smart Post-Chat Rating & Contextual Feedback, Returning Customer Sessions, Sales & Support templates, Autopilot RBAC + Secret Vault integration, KB attachment & RAG, capability approval status & MCP parity, simulation honesty publish gates, atomic plan lock concurrency, Full Cab Business E2E Vertical Slice, Business Automation Engine Phases 0–7, Gate G1 vertical slices, 80-case multi-industry EN/HI/Hinglish RAG eval, `FlowRun` workflow tool execution, MCP agent/role/tenant governance + circuit breaker + Bearer Auth, `dry_run` & `WAITING_INPUT` confirmation guard & LLM fallback DAG workflows, real HTTP mid-DAG compensation, OpenAPI 3.0/3.1 & Swagger 2.0 constraint preservation, payment validation & deduplication, Self-Healing Incident Fixes, Learning Loop & Cost Intelligence, Pre-Publish Playground & `EvalSuite` publish gate, RBAC, Quotas, Billing, SSRF IP Pinning, and Auth Revocation/MFA).
- **Live PostgreSQL (`pgvector/pgvector:pg16`)**: Fresh DB `alembic upgrade head` (`0001 -> 0037_reconcile_schema_drift`) + `alembic check` (**0 diffs**, blocking CI gate) + `tests/test_pg_integration.py` + `tests/test_phase48_postgres_rls_live.py` (**`3 passed`**).
- **Lint & Dependency Audit**: `ruff check` (**0 errors**, blocking CI gate) and `pip-audit -r projects/agent-platform-api/requirements.txt` (**0 known vulnerabilities**).
- **Frontends**: `admin-ui` (`npm test` **2/2** + `tsc -b && vite build`) and `public-chat-web` (`tsc -b && vite build`) passing.
- **Not verified without live external credentials**: Real end-to-end calls against Meta WhatsApp WABA, LiveKit SIP trunks, Razorpay live accounts, and paid external LLM APIs require production/sandbox provider keys.

---

## Documentation

- **[Future Features & Known Issues](docs/FUTURE_FEATURES.md)** — Honest audit of current gaps and the upcoming enterprise roadmap.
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
