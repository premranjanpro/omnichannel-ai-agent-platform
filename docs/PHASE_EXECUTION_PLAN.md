# Master Phase-by-Phase Execution Plan (Option 1: Python/FastAPI + LiveKit + MCP)

> **Mandate:** Every phase must deliver **100% working, end-to-end tested features** (zero half-baked stubs).
> **Platform Superuser:** `premranjan.pro@gmail.com` (global `platform_super_admin` who manages, monitors, impersonates, and governs all tenants).
> **Reference Codebase:** `C:\AWorkSpace\WorkSpaceWhatsAppCRM\wacrm-app` (battle-tested Meta WhatsApp, SSRF, Encryption, Billing, and Superadmin Impersonation patterns ported cleanly to Python/FastAPI).

---

## 1. What We Reuse from `wacrm-app` (Exact Mapping)

`wacrm-app` is Next.js/TypeScript + Supabase, while our platform is **Python/FastAPI + PostgreSQL/pgvector + LiveKit + React**. Rather than mixing runtimes, we port `wacrm-app`'s proven production logic into Python:

| Feature in `wacrm-app` | Source Path in `wacrm-app` | How We Use It in Our Platform |
| :--- | :--- | :--- |
| **Meta Webhook Signature (`X-Hub-Signature-256`)** | `src/lib/whatsapp/webhook-signature.ts` | Port exact HMAC-SHA256 verification to FastAPI WhatsApp webhook router (Phase 6). |
| **Meta Cloud API Client & Interactive Messages** | `src/lib/whatsapp/meta-api.ts`, `send-message.ts`, `interactive.ts` | Port message sending, typing indicators, quick-reply buttons/lists & error diagnostics (`meta-error-explain.ts`) (Phase 6). |
| **Embedded Signup & WABA Pairing** | `src/lib/whatsapp/oauth-onboarding.ts`, `waba-pairing.ts` | Port self-serve Meta OAuth/Embedded Signup flow so tenants connect WhatsApp in 2 clicks (Phase 6). |
| **Inbound Media & Voice Note Mirroring** | `src/lib/whatsapp/mirror-inbound-media.ts` | Port media download + storage mirroring + route voice notes to STT (Phase 6). |
| **Template Lifecycle & 24h Window** | `src/lib/whatsapp/template-*.ts` | Port template sync, validation, and 24-hour customer-service window fallback (Phase 6). |
| **SSRF Protection** | `src/lib/webhooks/ssrf.ts` | Port CIDR/private-IP/DNS-rebinding blocklist for OpenAPI & Webhook tools (Phase 3). |
| **Credential Encryption** | `src/lib/whatsapp/encryption.ts` | Port AES/Fernet envelope encryption for Credential Vault (Phase 5). |
| **Superadmin Tenant Impersonation** | `src/app/api/admin/tenants/impersonate/` | Port Superuser (`premranjan.pro@gmail.com`) tenant impersonation + audit trail (Phase 1 & 9). |
| **Visual Flow Builder (`@xyflow/react`)** | `src/app/(dashboard)/flows/` | Reuse `@xyflow/react` node-edge graph pattern, simplified into 6 easy drag-and-drop blocks (Phase 4 & 9). |
| **Billing & Invoicing Engine** | `supabase/migrations/046_tenant_billing_and_invoicing_engine.sql` | Port schema & metering logic for tenant plans, credits & invoices (Phase 10). |

---

## 2. Superuser & Multi-Tenant Governance (`premranjan.pro@gmail.com`)

- **Auto-Seeded Superuser:** Alembic/CLI seed creates `premranjan.pro@gmail.com` with role `platform_super_admin` (password set securely via CLI/env on first boot, never hardcoded in git).
- **Superuser Capabilities:**
  1. View **all tenants**, active agents, channels (WhatsApp/LiveKit/Web), and real-time status.
  2. Approve, suspend, or set custom token/voice/WhatsApp quotas per tenant.
  3. **Impersonate any tenant** (with mandatory `audit_logs` entry) to debug their agent/RAG/tools directly.
  4. View **global centralized logs** ("kis tenant ke kis user ne kya poocha, kya reply mila, kitna cost aaya").
  5. Manage **Platform Marketplace Plugins** & **Industry Blueprints**.

---

## 3. Complete Phase-by-Phase Execution Plan

### Phase 0: Repository & Infra Foundation — **[DONE]**
- Docker Compose (`pgvector/pgvector:pg16`, `redis:7-alpine`, `mailpit:v1.21`), `init.sql`, `.env.example`, `.gitignore`, `pyproject.toml`.
- Independent `agent-platform-api` and `business-api` skeletons with passing pytest health checks.

---

### Phase 1: Core DB, Superuser (`premranjan.pro@gmail.com`), Auth, Tenant Registration & LLM Chat
**Goal:** Tenant registration, Superuser management, JWT auth, and real streaming LLM chat with DB conversation logs working 100% end-to-end.
- **Deliverables:**
  1. **PostgreSQL + Alembic Migrations:** `users`, `tenants`, `tenant_memberships`, `roles`, `agents`, `agent_versions`, `conversations`, `messages`, `audit_logs`.
  2. **Superuser Seed & Admin APIs:** Seed `premranjan.pro@gmail.com`; `/api/v1/admin/tenants` (list, create, suspend, impersonate).
  3. **Auth & Tenant Registration:** `/api/v1/auth/register-tenant`, `/login` (Argon2id + JWT access/refresh), `/api/v1/tenants/me/members` (invite + RBAC).
  4. **LLM Provider Layer:** Provider-neutral `LLMProvider` interface + `MockAdapter`, `OpenAIAdapter`, `GeminiAdapter`, `OpenAICompatibleAdapter` (Groq/OpenRouter/Ollama).
  5. **Chat & Streaming Endpoint:** `POST /api/v1/agents/{id}/chat` (REST + SSE streaming) saving every user message, AI reply, model, latency & token count to Postgres.
- **100% Working Gate:** Automated pytest covers tenant registration, `premranjan.pro@gmail.com` superuser login & impersonation, agent creation, SSE streaming chat, and DB log persistence.

---

### Phase 2: Async Ingestion Worker + Hybrid RAG Engine (`BM25` + `pgvector`)
**Goal:** Tenants upload PDFs/DOCX/TXT/CSV; background worker indexes them; agent answers with exact page citations and strict tenant isolation.
- **Deliverables:**
  1. **Redis + ARQ Worker (`projects/agent-workers`):** `ingestion_jobs` queue for async file parsing (PyMuPDF/python-docx/CSV) & deterministic chunking.
  2. **Dual Indexing:** PostgreSQL `tsvector` (lexical/BM25) + `pgvector` embeddings (locked `embedding_model` + `dimensions` per `knowledge_base`).
  3. **Hybrid Retrieval (RRF) + Citations:** Reciprocal Rank Fusion returning `doc_name`, `page_number`, `chunk_text`, `score`, plus safe "I don't have that info" threshold.
  4. **PostgreSQL RLS:** Row-Level Security policies enforced via transaction-local `SET LOCAL app.current_tenant_id`.
- **100% Working Gate:** Upload `school_prospectus.pdf` for Tenant A -> worker completes -> exact + paraphrased queries return cited answers; cross-tenant negative test proves Tenant B gets 0 chunks from Tenant A.

---

### Phase 3: Independent `business-api` + SSRF-Hardened OpenAPI Importer & Tool Calling
**Goal:** Tenants import any OpenAPI/Swagger API, test endpoints safely, approve them, and the agent calls them live.
- **Deliverables:**
  1. **Sample `projects/business-api`:** Full working endpoints for **School** (fees, courses, admissions), **Cab** (fare estimate, vehicles, booking), and **Hospital** (departments, doctor slots, appointment booking) with OpenAPI spec.
  2. **SSRF Egress Proxy:** Ported from `wacrm-app/src/lib/webhooks/ssrf.ts` — blocks private/loopback/metadata IPs, DNS rebinding, and redirects.
  3. **OpenAPI Importer & Sandbox:** Parse Swagger URL/JSON -> generate tool schemas -> admin sandbox test -> explicit approval (`draft -> active`).
  4. **Tool Executor:** JSON schema validation, RBAC permission check, timeouts, circuit breaker, redacted `tool_executions` audit log.
- **100% Working Gate:** Import `business-api` OpenAPI, test in sandbox, approve, ask agent *"Class 2 admission fee aur available cab fare batao"* -> agent calls live APIs and responds accurately.

---

### Phase 4: Channel-Agnostic `AgentRuntime` + LangGraph Durable Workflows + Human Approval
**Goal:** Multi-step workflows with durable state, idempotency, and mandatory human approval for side-effects (Email, Bookings, Refunds).
- **Deliverables:**
  1. **Unified `AgentRuntime`:** `CanonicalMessage -> AgentRuntime -> CanonicalResponse` (completely independent of Web/WhatsApp/Voice).
  2. **LangGraph Orchestrator & Flow Graph Compiler:** Stateful multi-step graphs with checkpoints, retries, `approval_requests` pause/resume, and a **JSON Flow Graph Compiler** (`flows` + `flow_runs` tables) so visual drag-and-drop flows compile directly into runnable LangGraph workflows across Web, WhatsApp, and Voice.
  3. **Email & File Generation:** Draft -> Show exact recipient/subject/body -> Human Approve -> Send via SMTP (Mailpit/Gmail/Resend) with idempotency key; CSV/PDF report generation with signed download URLs.
- **100% Working Gate:** Trigger multi-step workflow (and JSON flow graph) -> pauses at approval -> admin approves exact payload -> email sends once (duplicate click blocked by idempotency).

---

### Phase 5: Two-Tier Plugin SDK + Credential Vault + MCP Client & Servers
**Goal:** "Kal ko koi naya plugin aaya toh 1 folder add karo, ya tenant apna plugin/MCP khud jode."
- **Deliverables:**
  1. **Encrypted Credential Vault:** Envelope encryption (ported from `wacrm-app/src/lib/whatsapp/encryption.ts`).
  2. **Tier 1 Plugin Registry (`plugins/`):** `manifest.json` + `BasePlugin` auto-discovery. First built-in plugins: **SMTP/Email**, **Webhook Action**, **Google Calendar**, **Razorpay/Stripe**, **Read-Only SQL**.
  3. **Tier 2 Tenant BYO Plugins:** No-Code HTTP Action Builder + Signed Inbound Webhook Triggers + **Official Python MCP Client**.
  4. **Independent `projects/mcp-servers`:** Working MCP server exposing sample tools/resources over Streamable-HTTP/stdio.
- **100% Working Gate:** Install built-in plugin + connect `mcp-servers` URL -> agent discovers and executes both seamlessly with encrypted credentials.

---

### Phase 6: Meta WhatsApp Cloud API Channel (Porting `wacrm-app` Logic)
**Goal:** Any tenant connects their Meta WhatsApp account and the exact same agent replies to text, buttons, images, and voice notes.
- **Deliverables:**
  1. **Channel Onboarding:** Tenant saves `WABA ID`, `Phone Number ID`, `Access Token`, `App Secret` (or uses Meta Embedded Signup flow from `wacrm-app`).
  2. **Webhook Router (`/webhooks/whatsapp/{tenant_slug}`):** `GET` challenge verify + `POST` `X-Hub-Signature-256` validation.
  3. **Rich Media & Voice Notes:** Inbound voice note downloaded & transcribed via STT -> `AgentRuntime` -> reply sent via Meta Graph API (text, PDFs, interactive buttons/lists).
  4. **24h Window & Templates:** Track 24h customer window; auto-use approved Meta Templates outside window; log delivery/read receipts.
- **100% Working Gate:** Send simulated/live Meta webhook payload (text + voice note) -> resolves tenant -> runs RAG + Tools -> sends WhatsApp reply and logs full conversation.

---

### Phase 7: LiveKit Voice & Any Calling App (SIP Trunking + Real-Time Worker)
**Goal:** Any tenant attaches LiveKit or any SIP calling provider (Twilio, Exotel, Telnyx, Plivo, Asterisk) and callers get real-time AI voice replies.
- **Deliverables:**
  1. **LiveKit Voice Worker (`projects/agent-workers`):** Built on `livekit/agents` + Silero VAD + streaming STT (Deepgram/Whisper/Sarvam) + streaming `AgentRuntime` + chunked TTS (ElevenLabs/Cartesia/Sarvam).
  2. **Per-Tenant Voice & SIP Config:** Store tenant's `LIVEKIT_URL/KEY/SECRET` and SIP Trunk DID mapping in Credential Vault.
  3. **Voice UX & Escalation:** Barge-in (interruption handling), DTMF keypad support, **warm transfer to human operator**, and post-call audio recording + diarized transcript + summary saved to `conversations`.
- **100% Working Gate:** LiveKit room session connects, caller asks RAG + API questions, interrupts mid-sentence, triggers warm-transfer tool, and full transcript/cost is saved in DB.

---

### Phase 8: Public Agent Chat URL (`projects/public-chat-web`) + Embeddable Widget
**Goal:** Standalone public link (`/chat/{public_agent_slug}`) & `<script>` widget where end-users interact with any tenant's agent.
- **Deliverables:**
  1. **React/Vite Public App:** Clean, fast chat + voice-call button UI on `/chat/{slug}` + custom domain routing support.
  2. **Adaptive UI Components:** Streaming markdown, clickable RAG source citations, interactive quick-reply buttons, booking/form cards, and file downloads.
  3. **Abuse & Security:** Redis token-bucket rate limits, allowed-origin CORS checks, anonymous session tokens, public tool allowlist (never exposes admin tools).
- **100% Working Gate:** Open `/chat/{slug}`, ask questions across School/Cab/Hospital agents, verify citations, streaming, and rate-limit enforcement.

---

### Phase 9: Admin & Tenant Studio UI (`projects/admin-ui`) + Superuser Console
**Goal:** Complete React + TypeScript control panel for both `premranjan.pro@gmail.com` (Superuser) and all Tenant Admins/Operators.
- **Deliverables:**
  1. **Superuser Console (`premranjan.pro@gmail.com`):** Manage all tenants, approve/suspend, **1-click Impersonate**, global revenue vs LLM/voice cost, system health.
  2. **Tenant Studio:** 5-min Onboarding Wizard, Agent Builder, **Easy No-Code Visual Flow Builder (`@xyflow/react`)** with 6 simple blocks (*Trigger, AI/RAG Reply, Ask Input, Branch/Condition, Call API/Plugin, Human Handoff/Action*), 1-click industry flow templates, and live step-by-step test run highlighting; Knowledge Base uploader, OpenAPI/Plugin Marketplace, Meta WhatsApp & LiveKit Connect screens.
  3. **Centralized Logs & Live Human Inbox:** Search every conversation across Web/WhatsApp/Voice ("kya poocha, kya reply mila, kaunsa tool chala"), plus 1-click **Take Over / Hand Back to AI**.
- **100% Working Gate:** Full E2E browser flow from Superuser impersonation -> building a visual flow -> uploading PDF -> taking over a live chat.

---

### Phase 10: FDE Ops, Billing/Metering, Shadow Mode, Guardrails & Golden Eval Gates
**Goal:** Production SaaS readiness, unit economics, zero-risk rollouts, and one-click industry packs.
- **Deliverables:**
  1. **Billing & Metering:** Ported from `wacrm-app` (`046_tenant_billing_and_invoicing_engine.sql`) + Stripe/Razorpay webhooks + token/voice-min/WhatsApp spend caps.
  2. **Semantic Cache & Model Router:** Redis FAQ cache (`<50ms`) + complexity-based model routing.
  3. **Guardrails, Shadow Mode & Eval Gates:** Input/output PII masking, prompt-injection defense, replay past traffic on new `agent_version`, and automated Golden Eval Gate blocking bad publishes.
  4. **One-Click Industry Blueprints:** School, Clinic/Hospital, Cab/Fleet, E-Commerce, HR starter packs.
- **100% Working Gate:** Eval gate blocks degraded prompt; semantic cache hits on repeat FAQ; over-quota tenant is gracefully throttled.
