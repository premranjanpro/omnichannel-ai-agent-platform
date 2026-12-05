# Universal AI Agent Platform — Master Index & 100x FDE Mega Plan

> **Purpose:** Complete master index covering **System Requirements, AI Agent Stack, Every Required API Key (Platform vs Tenant), Complete Agent Task Catalogue, Tools & 50+ Plugins, Meta WhatsApp + LiveKit/Calling Integration, Full Conversation/Call Logging, Gaps/Pros/Cons, and Real-Product Essentials** — before writing further code.

---

## Quick Navigation (Index)

1. [System Requirements (Dev, Staging & Production)](#1-system-requirements-dev-staging--production)
2. [Total Deployable Projects Breakdown (6 Projects)](#2-total-deployable-projects-breakdown-6-projects)
3. [AI Agent Stack & Exact API Keys Required](#3-ai-agent-stack--exact-api-keys-required)
3. [What Work the Agent Can Do (Complete Task Catalogue)](#3-what-work-the-agent-can-do-complete-task-catalogue)
4. [Tools & Complete Plugin Ecosystem (50+ Plugins)](#4-tools--complete-plugin-ecosystem-50-plugins)
5. [Zero-Friction Plugin Extensibility ("Add Any Plugin Tomorrow")](#5-zero-friction-plugin-extensibility-add-any-plugin-tomorrow)
6. [Tenant Channel Connect: Meta WhatsApp + LiveKit + Any Calling App](#6-tenant-channel-connect-meta-whatsapp--livekit--any-calling-app)
7. [Centralized Logging & Observability ("Kya Poocha, Kya Reply Mila")](#7-centralized-logging--observability-kya-poocha-kya-reply-mila)
8. [All Tenant Use-Cases (12+ Industries & Internal Ops)](#8-all-tenant-use-cases-12-industries--internal-ops)
9. [What Else Is Needed to Make It a Real SaaS Product](#9-what-else-is-needed-to-make-it-a-real-saas-product)
10. [Deep-Dive: All Gaps, Risks & Failure Modes](#10-deep-dive-all-gaps-risks--failure-modes)
11. [Architecture Trade-Offs: Pros, Cons & Best Choice](#11-architecture-trade-offs-pros-cons--best-choice)

---

## 1. System Requirements (Dev, Staging & Production)

### 1.1 Software & Runtime Stack
- **Backend API & Agent Runtime:** Python `3.11+` (currently `3.12`), FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.0 (async) + Alembic.
- **Database & Vector Store:** PostgreSQL `16+` with `pgvector` and `pgcrypto` extensions.
- **Queue, Cache & Rate Limiter:** Redis `7+` (ARQ/Celery workers for PDF ingestion, embeddings, outbound calls/WhatsApp).
- **Orchestration:** Custom Python Agent Loop (fast chat/voice) + **LangGraph** (durable multi-step workflows, retries, human-in-the-loop approvals).
- **Voice Runtime:** **LiveKit Agents SDK** (Python worker) + LiveKit Server (Cloud or Self-Hosted) + SIP Bridge.
- **Frontend:** Node.js `20+`, React `18+`, TypeScript, Vite/Tailwind.
- **Containerization:** Docker + Docker Compose (local/staging); Kubernetes / ECS / Fly.io (production scale).

### 1.2 Hardware / Server Sizing
| Environment | Compute (CPU / RAM) | Storage | Purpose |
| :--- | :--- | :--- | :--- |
| **Local Dev** | 4 vCPU, 8–16 GB RAM | 20 GB SSD | Docker (Postgres+pgvector, Redis, Mailpit) + FastAPI + React |
| **Small Prod (10–50 Tenants)** | 4–8 vCPU, 16 GB RAM (App+Worker) + Managed Postgres (4 vCPU, 8 GB) + Redis (2 GB) | 100 GB SSD + S3/R2 Object Storage | Web/API, WhatsApp, RAG, 10–20 concurrent voice calls |
| **Scale Prod (500+ Tenants)** | Auto-scaling API pods + Dedicated GPU/CPU Voice Worker nodes + Read-Replica Postgres | 500 GB+ SSD + S3/R2 | High-concurrency LiveKit voice + millions of `pgvector` chunks |

### 1.3 Network & Ports
- `8000`: `agent-platform-api` (REST + SSE + Webhooks)
- `8001`: `business-api` (Independent sample/tenant external API)
- `5432`: PostgreSQL + `pgvector`
- `6379`: Redis
- `8025` / `1025`: Mailpit (local SMTP testing)
- `7880` / `7881` / `5060` (UDP/TCP): LiveKit WebRTC & SIP Trunk (for voice calling)

---

## 2. Total Deployable Projects Breakdown (6 Projects)

As Project Manager, I analyzed the entire system — to keep every part **independent, scalable, and easy to deploy on its own IP/domain**, we will build **6 independent deployable projects** (plus 1 `experiments/` lab folder):

| # | Project Folder | Port (Dev) | Role & Responsibility |
| :--- | :--- | :--- | :--- |
| **1** | `projects/agent-platform-api` | `8000` | **Core SaaS & Tenant Registration API:** Tenant signup, Auth/JWT/RBAC, Agent Builder, Knowledge Base API, OpenAPI/Plugin Registry, Meta WhatsApp Webhooks, Centralized Audit Logs, Billing/Quotas. |
| **2** | `projects/agent-workers` | Background | **Async + LiveKit Voice Workers:** (a) Redis/ARQ worker for PDF parsing, chunking, embeddings & outbound campaigns; (b) LiveKit Agents worker for real-time SIP/WebRTC voice calls (STT → LLM → TTS). |
| **3** | `projects/admin-ui` | `5173` | **Admin & Tenant Studio UI (React + TS):** Tenant dashboard, Agent config, RAG uploader, Plugin Marketplace, WhatsApp/LiveKit connect, Live Human Inbox, Full Logs & Analytics. |
| **4** | `projects/public-chat-web` | `5174` | **Public Agent Link URL (`/chat/{slug}`) & Embed Widget:** Standalone end-user chat/voice interface jahan har type ka user (student, patient, rider, customer) sawaal-jawaab karega aur agent apni tenant config ke hisaab se react karega. Custom domain ready (`chat.client.com`). |
| **5** | `projects/business-api` | `8001` | **Independent Business API (Sample/Mock):** School, Cab, Hospital ke OpenAPI endpoints — agent tool calling aur OpenAPI import test karne ke liye. |
| **6** | `projects/mcp-servers` | `8002+` | **Independent MCP Tool Servers:** Official Python MCP SDK servers (e.g., Files, CRM, School tools) jo platform se MCP protocol ke through connect honge. |

*(Plus `experiments/` folder for isolated RAG, BM25, vector math, and eval benchmarks — not deployed in prod.)*

---

## 3. AI Agent Stack & Exact API Keys Required

### 2.1 Kaunsa AI Agent Use Hoga? (3-Layer Agent Engine)
1. **Fast Conversational Agent Loop (Python):** Low-latency loop for Web Chat, REST API, and Meta WhatsApp (supports tool calling, RAG citations, streaming SSE).
2. **Durable Workflow Agent (LangGraph):** Stateful graph for multi-step jobs (e.g., *Fetch API -> Analyze -> Generate PDF -> Pause for Human Approval -> Send Email/WhatsApp*).
3. **Real-Time Voice Agent (LiveKit Agents Worker):** Specialized low-latency streaming loop (**VAD -> STT -> Streaming LLM -> Chunked TTS**) with barge-in/interruption and SIP warm-transfer.

### 2.2 Kiska-Kiska API Key Chahiye? (Platform Keys vs Tenant BYO Keys)

> **Best Practice:** Platform provides default keys (billed via tenant credits/plan), **OR** enterprise tenants can plug in their own **BYOK (Bring Your Own Key)** encrypted in the **Credential Vault**.

| Component | Providers Supported | API Key / Credentials Required | Who Provides It? |
| :--- | :--- | :--- | :--- |
| **Chat / Reasoning LLM** | OpenAI (`gpt-4o`, `gpt-4o-mini`), Google Gemini, Anthropic Claude, Groq, OpenRouter, Ollama (local) | `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL` | Platform Default **or** Tenant BYOK |
| **Embeddings (RAG)** | OpenAI (`text-embedding-3-small/large`), Gemini Embeddings, Cohere, Local `bge-m3` | `EMBEDDING_API_KEY`, `EMBEDDING_MODEL` | Platform Default (locked per KB) |
| **Voice STT (Speech-to-Text)** | Deepgram (`nova-2/3`), OpenAI Whisper, Sarvam AI (Indian languages) | `DEEPGRAM_API_KEY` / `STT_API_KEY` | Platform Default **or** Tenant BYOK |
| **Voice TTS (Text-to-Speech)** | ElevenLabs, Cartesia, OpenAI TTS, Sarvam AI | `ELEVENLABS_API_KEY` / `TTS_API_KEY` | Platform Default **or** Tenant BYOK |
| **LiveKit Voice Server** | LiveKit Cloud or Self-Hosted LiveKit | `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | Platform **or** Tenant's own LiveKit |
| **SIP / Calling Trunk** | Twilio, Telnyx, Exotel, Plivo, Custom Asterisk/SIP | `SIP_TRUNK_URI`, `SIP_USERNAME`, `SIP_PASSWORD`, Phone DID | Tenant's Calling Provider |
| **Meta WhatsApp Cloud API** | Meta Business / WhatsApp Cloud API | `WABA_ID`, `PHONE_NUMBER_ID`, `PERMANENT_ACCESS_TOKEN`, `APP_SECRET`, `VERIFY_TOKEN` | **Tenant's own Meta Account** |
| **Email Sending** | SMTP, Gmail OAuth, Outlook OAuth, Resend, SendGrid | `SMTP_HOST/USER/PASS` or OAuth Client ID/Secret | Tenant's own Email Account |
| **External APIs / Plugins** | Any REST API, Razorpay, Stripe, HubSpot, Shopify, Google Calendar, MCP | Bearer Token / API Key / OAuth2 Token (stored encrypted) | Tenant's own Service Accounts |
| **Object Storage (Prod)** | AWS S3, Cloudflare R2, MinIO | `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET` | Platform Infrastructure |

---

## 3. What Work the Agent Can Do (Complete Task Catalogue)

Ek tenant ka agent yeh saare kaam **autonomously ya human-approval ke saath** kar sakta hai:

1. **Knowledge & Document Q&A (RAG with Citations):**
   - Uploaded PDFs, DOCX, CSVs, policies, brochures, aur website pages se exact + paraphrased sawalon ke jawab dena (file name aur page number citation ke saath).
   - Multi-document comparison aur document summarization.
2. **Live Business Data Lookup (Read Tools):**
   - Order status, fee structure, course details, doctor/slot availability, cab fare estimate, property listings, ya CRM customer profile live fetch karna.
3. **Bookings, Appointments & Reservations (Write Tools + Confirmation):**
   - User se required details collect karna -> price/slot confirm karwana -> booking/appointment create karna -> confirmation ID dena.
4. **Payments & Invoicing:**
   - Payment link generate karna (Razorpay/Stripe), payment status verify karna, invoice PDF create karna, aur approval-gated refund initiate karna.
5. **Email & Document Workflows:**
   - Email draft banana -> Admin approval lena -> SMTP/Gmail se bhejna.
   - Data API se report fetch karke downloadable CSV/PDF generate karna.
6. **CRM Lead Capture & Ticket Creation:**
   - Chat/Call se lead details (name, phone, budget, intent) extract karke HubSpot/Zoho/Salesforce me push karna ya Jira/Zendesk ticket banana.
7. **Voice Call Handling (Inbound & Outbound):**
   - Inbound customer calls receive karna, natural conversation karna, DTMF keypad inputs lena, aur zaroorat padne par **live human agent ko call warm-transfer** karna.
   - Outbound reminder/follow-up calls (appointment reminder, fee due, order confirmation).
8. **WhatsApp Rich Interactions:**
   - Text, images, PDFs (e.g., fee receipt/brochure) bhejna, voice notes sun kar reply karna, aur interactive quick-reply buttons/lists dikhana.
9. **Proactive Event-Driven Actions:**
   - External webhook aane par (e.g. *new lead*, *payment failed*, *appointment tomorrow*) khud se WhatsApp ya Voice call initiate karna.
10. **Smart Escalation & Human Handoff:**
    - Jab confidence low ho, user angry ho, ya sensitive request aaye -> conversation ko **Live Human Inbox** me transfer karna aur operator ko AI summary dena.
11. **Visual No-Code Flow Builder (Easy Drag-and-Drop):**
    - Tenant bina code likhe 6 simple blocks (*Trigger -> AI/RAG Reply -> Ask Input -> Condition -> Call API/Plugin -> Action/Handoff*) se flowchart bana sake (like `wacrm-app`, par aur bhi easy!), aur wahi flow Web, WhatsApp, aur LiveKit Voice teeno par chal sake.

---

## 4. Tools & Complete Plugin Ecosystem (50+ Plugins)

### 4.1 Built-in Core Platform Tools (Har Agent ke Paas Available)
- `rag_search` (hybrid lexical + `pgvector` search with citations)
- `http_api_tool` (SSRF-safe executor for tenant's approved OpenAPI endpoints)
- `mcp_tool_proxy` (discovers & runs tools on connected MCP servers)
- `email_draft` / `email_send` (approval-gated)
- `file_generate` (PDF/CSV/DOCX report with signed URL)
- `request_human_handoff` (pauses AI, notifies operator in Live Inbox, or triggers SIP transfer)
- `schedule_followup` (schedules delayed WhatsApp/Email/Call reminder via Redis worker)

### 4.2 Marketplace Plugins (Tenant 1-Click Install Kar Sakta Hai)
- **Channels & Calling:** Meta WhatsApp Cloud API, LiveKit WebRTC/SIP, Twilio, Exotel, Telnyx, Instagram DM, Facebook Messenger, Telegram, Slack, MS Teams, Gmail/Outlook/Resend.
- **CRM & Support:** HubSpot, Salesforce, Zoho CRM, Bigin, Pipedrive, Zendesk, Freshdesk, Intercom, Chatwoot.
- **Payments & Accounting:** Razorpay, Stripe, Cashfree, PayU, PayPal, Zoho Books, QuickBooks.
- **Calendar & Productivity:** Google Calendar, Calendly, Cal.com, Google Drive/Docs/Sheets, Notion, Airtable.
- **E-Commerce & Logistics:** Shopify, WooCommerce, Shiprocket, Delhivery.
- **Dev & Data:** Jira, Linear, GitHub, Read-only SQL Connector (Postgres/MySQL/MSSQL), Generic Webhook Action, Generic MCP Client.
- **AI & Media:** OCR/Vision Document Parser, Sarvam/Deepgram STT, ElevenLabs/Cartesia TTS.

---

## 5. Zero-Friction Plugin Extensibility ("Add Any Plugin Tomorrow")

- **Tier 1 — Platform-Built Plugins (Aap Add Karein):**
  - `plugins/<plugin_name>/manifest.json` + `adapter.py` (`BasePlugin` contract).
  - Auto-discovery registry startup par scan karta hai -> sabhi tenants ke Marketplace UI me 1-click install ready.
- **Tier 2 — Tenant-Built / BYO Plugins (User Khud Add Kare):**
  1. **OpenAPI / Swagger Import** (URL/JSON -> sandbox test -> approve).
  2. **MCP Server URL** (auto-discover external tools).
  3. **No-Code HTTP Action Builder** (UI me endpoint + schema define karo).
  4. **Signed Webhook Trigger** (external events se agent wake-up).

---

## 6. Tenant Channel Connect: Meta WhatsApp + LiveKit + Any Calling App

### 6.1 Tenant Meta WhatsApp Kaise Connect Karega?
1. Tenant Dashboard -> **Channels -> Connect WhatsApp** par jata hai.
2. Apna `WABA ID`, `Phone Number ID`, `Permanent Access Token`, aur `App Secret` dalta hai (Credential Vault me AES/Fernet encrypted save hota hai).
3. Platform tenant ko ek unique Webhook URL (`/webhooks/whatsapp/{tenant_slug}`) + Verify Token deta hai -> Tenant Meta Developer Portal me paste karta hai.
4. **Result:** Koi bhi customer tenant ke WhatsApp number par message/voice-note bhejta hai -> `ChannelAdapter` normalize karta hai -> wahi `AgentRuntime` (RAG + Tools + Plugins) reply generate karta hai -> WhatsApp par reply chala jata hai!

### 6.2 Tenant LiveKit ya Koi Bhi Calling App Kaise Connect Karega?
1. Tenant Dashboard -> **Channels -> Connect Voice / Calling** par jata hai.
2. **Option A (LiveKit WebRTC / App):** Tenant apna `LIVEKIT_URL`, `API_KEY`, `API_SECRET` attach karta hai (ya platform ka managed LiveKit room use karta hai).
3. **Option B (Any Phone / SIP Calling App — Twilio, Exotel, Telnyx, Plivo, Asterisk):** Tenant apna SIP Trunk URI / Phone DID attach karta hai -> SIP call LiveKit Room me bridge hoti hai.
4. **Result:** Caller phone/app par bolta hai -> Deepgram/Whisper STT -> `AgentRuntime` (same RAG + APIs + Plugins) -> ElevenLabs/Cartesia/Sarvam TTS -> caller ko real-time natural voice reply milta hai!

---

## 7. Centralized Logging & Observability ("Kya Poocha, Kya Reply Mila")

Platform Owner (aap) aur Tenant Admin dono ke paas **100% end-to-end audit & conversation visibility** hogi:

- **Unified `conversations` & `messages` Log (Across Web, WhatsApp, Voice, API):**
  - **User ne kya poocha:** Exact text, WhatsApp media/voice-note transcript, ya LiveKit call audio recording URL + diarized transcript.
  - **AI ne kaise socha:** Retrieved RAG chunks (doc name, page, similarity score), kaunsa tool/plugin call hua, redacted input/output payload, execution time (ms).
  - **AI ne kya reply diya:** Final text/voice response, token count, LLM/STT/TTS cost, latency, aur user feedback/sentiment.
  - **Approval & Handoff Trail:** Kis human ne kab approve/reject kiya, ya kab live operator ne chat/call take over ki.
- **Privacy & Security:** API keys, passwords, OTPs, aur sensitive PII logs me store hone se pehle automatically **redact/mask** hote hain.

---

## 8. All Tenant Use-Cases (12+ Industries & Internal Ops)

- **Schools / EdTech:** Admission RAG, fee/seat API lookup, campus visit booking, fee reminder calls/WhatsApp.
- **Clinics / Hospitals:** Doctor timings, live appointment booking, lab report status, 24h reminder calls (no medical diagnosis guardrail).
- **Cab / Fleet:** Fare estimate, vehicle availability, ride booking, trip status, voice booking.
- **E-Commerce:** Product Q&A, order tracking, approval-gated refunds, cart recovery on WhatsApp.
- **Real Estate:** Property search, floor-plan Q&A, site-visit scheduling, CRM lead sync.
- **HR / Recruiting:** Job search, screening, interview scheduling, internal policy Slack bot.
- **Hotels / Hospitality:** Room availability, booking changes, concierge, multilingual voice desk.
- **FinTech / Insurance:** Eligibility Q&A, application status (OTP-verified), EMI reminders.
- **B2B SaaS Support, Legal/CA, Restaurants/Salons, Internal Founder/Ops Copilot.**

---

## 9. What Else Is Needed to Make It a Real SaaS Product

Prototype se **Real Commercial SaaS Product** banane ke liye yeh modules bhi zaroori hain:

1. **Tenant Billing, Plans & Usage Metering:**
   - Free / Pro / Enterprise plans; Stripe & Razorpay subscription webhooks; per-tenant metering (LLM tokens, voice minutes, WhatsApp messages, storage MB) + hard/soft spend caps.
2. **Self-Serve Onboarding Wizard:**
   - 5-minute guided setup: *Pick Industry -> Upload 1st PDF -> Test in Playground -> Connect WhatsApp/Widget -> Go Live*.
3. **White-Labeling & Custom Domains:**
   - Custom logo/colors on `/chat/{slug}` widget + custom domain CNAME + automated SSL (Caddy/Cloudflare).
4. **Live Operator Inbox & Notification Center:**
   - Real-time WebSocket dashboard jahan human staff active WhatsApp/Web chats aur voice escalations dekh aur take over kar sakein.
5. **Shadow Mode, Replay & Golden Eval Gates:**
   - Naya prompt/model publish karne se pehle automated accuracy/safety test pass karna mandatory ho.
6. **Data Compliance, Backups & Disaster Recovery:**
   - Automated daily Postgres + S3 backups, GDPR/DPDP tenant data export & right-to-delete APIs, immutable audit logs.
7. **Admin Super-Panel (Platform Owner Dashboard):**
   - Global Superuser (`premranjan.pro@gmail.com`) ke liye global view: total active tenants, tenant impersonation, per-tenant revenue vs LLM/voice cost, failed jobs/webhooks, abuse alerts, aur system health. Full phase plan: [PHASE_EXECUTION_PLAN.md](file:///C:/AWorkSpace/WorkSpaceAIAgent/universal-ai-agent-platform-starter/docs/PHASE_EXECUTION_PLAN.md).

---

## 10. Deep-Dive: All Gaps, Risks & Failure Modes

- **Cross-Tenant Data Leak:** Solved by mandatory `tenant_id` scoping + PostgreSQL RLS + tenant-prefixed Redis keys + automated negative tests.
- **SSRF via OpenAPI/Webhook:** Solved by SSRF-hardened egress proxy blocking private/metadata IPs (`169.254.169.254`, `10.0.0.0/8`, `127.0.0.1`).
- **Indirect Prompt Injection:** Solved by separating system prompt from untrusted RAG/API content + output guardrails + approval gates on write tools.
- **Voice Latency (>1.5s):** Solved by streaming STT -> streaming LLM -> sentence-chunked TTS + VAD barge-in + filler masking.
- **WhatsApp 24h Window Rejections:** Solved by tracking last customer message timestamp and auto-switching to approved Meta Templates.
- **Duplicate Side-Effects:** Solved by mandatory idempotency keys on all write/payment/email tools.
- **Embedding Model Drift:** Solved by locking `embedding_model` + `dimensions` per Knowledge Base.

---

## 11. Architecture Trade-Offs: Pros, Cons & Best Choice

| Area | Best Choice | Why (Pros vs Cons) |
| :--- | :--- | :--- |
| **Backend Topology** | **Modular Monolith + Redis/ARQ Workers + LiveKit Worker + Separate `business-api`** | Fast dev & shared types without K8s microservice tax; heavy RAG/Voice jobs still scale independently. |
| **Multi-Tenancy DB** | **Shared PostgreSQL + `tenant_id` + RLS** | Scales to 10,000+ tenants with 1 Alembic migration path; enterprise BYOC/dedicated DB can be added later. |
| **Vector Search** | **`pgvector` + `tsvector` Hybrid Search** | ACID consistency + RLS works natively; zero extra vector DB ops until >10M+ vectors. |
| **Orchestration** | **Python Loop (Chat/Voice) + LangGraph (Workflows)** | Sub-second streaming for voice/chat, durable checkpoints/approvals for complex workflows. |
| **Tools & Plugins** | **Manifest Plugin SDK + OpenAPI Proxy + MCP Client** | Native speed for built-in plugins + infinite extensibility for tenant APIs & MCP servers. |
| **Voice Stack** | **LiveKit Agents + SIP Trunking** | Production-grade VAD, barge-in, WebRTC, and any-provider SIP support out of the box. |
