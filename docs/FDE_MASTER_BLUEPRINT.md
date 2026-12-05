# Forward-Deployed Engineer (FDE) Master Blueprint — 10x Platform Architecture

> **Core Principle:** Every capability is an **independent, contract-driven module**. A tenant joins, plugs in their **APIs**, **RAG knowledge**, **Plugins**, **Meta WhatsApp account**, and **LiveKit Voice/Calling**, and the **exact same Agent Brain** executes across every channel with zero custom code forks.

---

## 1. The "Single Brain, Omnichannel" Architecture

```text
+-----------------------------------------------------------------------------+
|                        INDEPENDENT CHANNEL ADAPTERS                         |
|  [Web Widget / SSE]  [REST API]  [Meta WhatsApp]  [LiveKit Voice/SIP] [Mail]|
|          \               |              |                |            /     |
|           +--------------+--------------+----------------+-----------+      |
|                                         |                                   |
|                          CanonicalMessage / CanonicalEvent                  |
|                                         v                                   |
+-----------------------------------------------------------------------------+
|                        OMNICHANNEL GATEWAY & POLICY                         |
|  Auth / Signature Verify -> Tenant & Agent Resolver -> Rate Limit / Quota   |
|  -> Human Handoff Check (Pause AI if Operator Active) -> Guardrails (Input) |
+-----------------------------------------------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------+
|                      CHANNEL-AGNOSTIC AGENT RUNTIME                         |
|  Semantic Cache & Model Router -> Context Builder (Memory + Session)        |
|  -> Agent Loop / LangGraph Orchestrator -> Output Guardrails                |
|        /                  |                    \                   \        |
|       v                   v                     v                   v       |
|  [RAG Engine]      [Tool/API Gateway]     [Plugin/MCP Hub]    [Approval]    |
|  Lexical+pgvector  OpenAPI + SSRF Proxy   Manifest SDK+Vault  Human-in-Loop |
+-----------------------------------------------------------------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------+
|                 ASYNC WORKERS, OBSERVABILITY & EVAL PLANE                   |
|  Redis/ARQ Jobs (Ingestion, Outbound Campaigns, Webhooks) | Trace + Cost DB |
|  Shadow Replay Engine | Automated Golden Eval Gate (Draft -> Published)     |
+-----------------------------------------------------------------------------+
```

---

## 2. Independent Plug-and-Play Modules (How Tenants Self-Serve)

### 2.1 Tenant API Engine (Zero-Code OpenAPI Onboarding)
- Tenant uploads an OpenAPI/Swagger URL or JSON/YAML.
- **Untrusted Schema Parser** extracts operations, auth schemes (Bearer, API Key, OAuth2, HMAC), and parameter schemas.
- **SSRF-Hardened Egress Proxy** blocks private IPs (`127.0.0.0/8`, `10.0.0.0/8`, `169.254.169.254`, etc.), enforces DNS-rebinding protection, timeouts, circuit breakers, and response size caps.
- Admin tests each endpoint in a sandbox, marks read-only vs side-effecting (approval required), and promotes to `active`.

### 2.2 Independent RAG Engine (Hybrid + Multi-Model Safe)
- **Async Ingestion Pipeline:** Upload PDF/DOCX/CSV/URL -> Redis/ARQ worker extracts text + page metadata -> deterministic chunking -> lexical index (BM25/tsvector) + embedding vector (`pgvector`).
- **Model-Versioned Indexes:** Each `knowledge_base` locks its `embedding_model` and `dimensions` so incompatible vectors are never compared.
- **Hybrid Retrieval + Citations:** Reciprocal Rank Fusion (BM25 + pgvector cosine) with strict `tenant_id` + `knowledge_base_id` + PostgreSQL RLS filtering.
- **Safe No-Answer Policy:** Confidence threshold; if retrieval score is below threshold, agent refuses to hallucinate and offers escalation.

### 2.3 Plugin & Connector SDK (Manifest-Driven)
Every plugin (Stripe, Razorpay, Google Calendar, Shopify, Zoho, Slack, Email SMTP, Custom MCP Server) implements a standard **Plugin Manifest**:
- `id`, `version`, `auth_type` (`oauth2`, `api_key`, `mcp_stdio_or_http`, `webhook`)
- `credential_schema` (encrypted per-tenant via envelope encryption in **Credential Vault**)
- `tools[]` (JSON Schema + risk level: `read` | `write_confirm` | `high_risk_approval`)
- `triggers[]` (inbound webhooks that can wake the agent up proactively)
- Tenant clicks **Install -> Authorize -> Attach to Agent**. Zero platform redeploys.

### 2.4 Meta WhatsApp Cloud API Adapter (Independent Channel)
- Tenant connects their **Meta WABA ID, Phone Number ID, and Permanent Access Token** (stored encrypted in Credential Vault) + Webhook Verify Token.
- **Inbound Flow:**
  - Verify `X-Hub-Signature-256`.
  - Normalize text, interactive button replies, images, PDFs, and **voice notes** (auto-transcribed via STT) into `CanonicalMessage`.
  - Route to the exact same `AgentRuntime` with `channel="whatsapp"` formatting hints (concise, WhatsApp-markdown, interactive quick-reply buttons/lists).
- **Outbound & Compliance:**
  - Track 24-hour customer-service window; auto-switch to approved **Meta Template Messages** outside the window.
  - Delivery/read status webhooks (`sent`, `delivered`, `read`, `failed`) logged to `messages`.

### 2.5 LiveKit Voice & Calling Adapter (Independent Channel)
- Tenant attaches **LiveKit URL/API Key/Secret** (or SIP Trunk via Twilio/Telnyx/Exotel -> LiveKit SIP).
- **Real-Time Voice Pipeline:**
  - **LiveKit Room Worker** joins call -> **VAD (Voice Activity Detection)** + **Barge-in** (if caller interrupts, agent stops speaking immediately).
  - Streaming **STT** (Deepgram/Whisper) -> **Streaming LLM** (sentence-chunked) -> Streaming **TTS** (ElevenLabs/Cartesia/OpenAI).
  - **Voice-Optimized Agent Mode:** Shorter sentences, no markdown/URLs spoken aloud, filler-latency masking ("Let me check that for you..."), DTMF/keypad fallback for OTPs or booking IDs.
  - **Warm Transfer / Escalation:** Tool call `transfer_to_human(department)` bridges the SIP call to a live human agent with a whisper summary.
  - **Post-Call Pipeline:** Full audio recording link, diarized transcript, sentiment, and structured summary saved into `conversations` + `audit_logs`.

---

## 3. "10 Levels Up" — Forward-Deployed Engineer Capabilities

1. **Human Handoff & Live Inbox Takeover:**
   - Automatic escalation triggers (user asks for human, negative sentiment spike, repeated tool failure, or low RAG confidence).
   - Conversation state switches `ai_active -> human_assigned`; AI stops replying until operator clicks "Hand back to AI".
2. **Shadow Mode & Production Replay (Zero-Risk Rollouts):**
   - Run a new `agent_version` (new prompt, model, or RAG config) in **shadow mode** against live traffic or replay 500 historical conversations to compare latency, cost, and answer quality before switching 100% traffic.
3. **Automated Eval & Regression Gate (`draft -> published`):**
   - Every agent has a golden test suite (faithfulness, tool-call accuracy, prompt-injection resistance). Publishing a new version fails automatically if eval score drops below threshold.
4. **Semantic Cache + Dynamic Model Router:**
   - Exact/semantic Redis cache for frequent FAQs (e.g., "School timings?", "Clinic address?") -> `<50ms` response at `$0` LLM cost.
   - Router sends simple queries to fast/cheap models (`flash`/`mini`) and complex multi-tool reasoning to frontier models.
5. **Proactive & Event-Driven Agent Triggers:**
   - External webhooks (e.g., `order.delayed`, `appointment.reminder_24h`, `fee.overdue`) trigger the agent to initiate a WhatsApp template message or an outbound LiveKit reminder call.
6. **Zero-Trust Guardrails & Indirect Prompt Injection Defense:**
   - Separate system instructions from untrusted RAG/API/user content; input/output PII masking; strict JSON-schema tool validation; idempotency keys on every side-effecting action.
7. **One-Click Industry Blueprints:**
   - Pre-built starter packs (`School`, `Hospital/Clinic`, `Cab/Fleet`, `E-Commerce`, `HR`, `Real Estate`) that provision prompts, sample KB schemas, tool templates, and eval suites in one click.
8. **Full FinOps & Unit Economics Per Tenant:**
   - Track exact LLM tokens, STT/TTS minutes, WhatsApp conversation fees, and tool latency per `tenant_id` and `agent_id`, with hard/soft quota circuit breakers.

---

## 4. Service & Repository Topology

```text
universal-ai-agent-platform-starter/
├── docker-compose.yml               # Postgres+pgvector, Redis, Mailpit (+ optional app services)
├── docker/postgres/init.sql         # Enables pgvector & uuid/crypto extensions
├── pyproject.toml                   # Workspace Python tooling & shared deps
├── .env.example                     # Safe placeholders for all services
├── docs/
│   ├── FDE_MASTER_BLUEPRINT.md      # This 10x architecture blueprint
│   ├── IMPLEMENTATION_STATUS.md     # Living phase-by-phase tracker
│   └── ...
├── projects/
│   ├── agent-platform-api/          # Core SaaS Control Plane, Agent Runtime, RAG, Channels
│   ├── business-api/                # Independent Mock Business API (School/Cab/Hospital)
│   ├── mcp-servers/                 # Independent MCP tool servers
│   └── frontend/                    # React + TypeScript Admin Studio, Live Inbox, Public Widget
└── experiments/                     # Isolated RAG/Vector/Eval learning labs
```
