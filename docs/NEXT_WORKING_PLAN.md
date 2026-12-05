# Next Working Plan — Dynamic AI Tooling, Customer Auth & Rich Public Chat

> **Role:** Project Manager + FDE + Security & AI Architect Audit
> **Rule:** Zero assumptions — based strictly on what is currently implemented vs what is required for a real multi-tenant commercial product.

---

## 1. Honest Audit: What `public-chat-web` Can Do Today vs What Is Missing

### What Works Today (`projects/public-chat-web` + `/api/v1/public/*`)
1. **Anonymous Text Q&A:** Any visitor opens `/chat/{public_slug}` (or embeds `widget.js`), gets an anonymous `localStorage` `session_id`, and chats with the tenant's agent.
2. **RAG Answers with Citations:** Answers from the tenant's uploaded PDFs/DOCX/CSV with `[filename p.X]` citations.
3. **Human Handoff Awareness:** If an operator clicks **Take Over** in `admin-ui`, `public-chat-web` pauses AI replies and shows *"A human operator has joined this chat"*.
4. **Rate Limiting & Tenant Suspension:** Redis/in-memory sliding window (`429`) and blocked-tenant protection (`403`).

### What Is Missing Today (Real Customer Services Gap)
1. **No End-User (Customer) Authentication:**
   - A patient cannot verify their phone/email to view their *own* lab report; a student's parent cannot verify OTP to download their *own* fee receipt; an e-commerce buyer cannot safely cancel/refund *their* order.
2. **Rigid Regex Instead of Dynamic AI Tool Calling:**
   - Currently `app/orchestration/runtime.py` uses `_BOOK_RE` / `_AVAIL_RE` regexes for `google-calendar` only.
   - A tenant cannot yet tell the AI: *"Reschedule Dr. Mehta's 4 PM slot to 5 PM"*, *"Search my Gmail for invoice #1042"*, or *"Check School API fees AND email the summary"* dynamically in a multi-step LLM tool loop.
3. **No Google OAuth2 Refresh Flow:**
   - `google-calendar` and `gmail` currently accept a pasted `access_token` (or `mock_`). In production, Google access tokens expire in 1 hour — we need 1-click Google OAuth2 + encrypted `refresh_token` + auto-refresh.
4. **Plain Text UI Only in `public-chat-web`:**
   - Uses non-streaming `POST` instead of SSE token streaming, and lacks interactive UI cards (Slot Picker, Quick-Reply Buttons, Payment Link card, File Download card, and LiveKit Voice Call button).

---

## 2. How Customer Auth Works in `public-chat-web` (3 Modes)

Each tenant configures **Auth Mode** per public agent:

1. **Mode A — Anonymous (Default):** For general FAQs (School prospectus, Clinic timings, Product info). No login needed.
2. **Mode B — OTP / Magic Link Verification (Recommended for Bookings, Receipts, Orders):**
   - Customer asks: *"Check my order status"* or *"Download my fee receipt"*.
   - Agent calls `request_customer_verification` -> `public-chat-web` renders an inline **Phone/Email OTP card**.
   - Customer enters 6-digit OTP -> Backend issues a **short-lived Customer JWT** (`sub=phone/email`, `tenant_id`, `verified=true`) -> Now tools like `get_my_orders` or `book_appointment` receive `verified_customer` securely from the server (never trusted from raw chat text!).
3. **Mode C — Signed SSO Token (For Existing Tenant Apps/Websites):**
   - Tenant's own website/mobile app embeds `widget.js` and passes a signed `customer_jwt` (signed with tenant's secret) so already-logged-in users don't have to log in twice.

---

## 3. Next Working Phases (Phase 14 → Phase 17)

### Phase 14: True Dynamic LLM Tool-Calling Loop + Full Calendar & Gmail Tools
**Goal:** Replace hardcoded regexes with a real **OpenAI/Gemini-compatible Function-Calling Loop** where the LLM dynamically chooses any enabled tool (Calendar, Gmail, OpenAPI, MCP, Plugins) with any arguments.
- **Work Breakdown:**
  1. **Unified Tool Registry (`app/tools/unified_registry.py`):** Merge a tenant's enabled `TenantPlugin`s + approved `ApiTool`s + `McpConnection` tools into one standard JSON-Schema `tools[]` list passed to the LLM.
  2. **Dynamic `LLMProvider.generate_with_tools(...)`:** Support native `tools` & `tool_calls` in `OpenAICompatibleProvider` (and deterministic intent-matching in `MockLLMProvider` for offline tests).
  3. **Multi-Step Agent Loop (`max_steps=5`):** LLM proposes `tool_calls` -> Server validates RBAC, risk level (`read` vs `approval_required`), & tenant scope -> Executes tool -> Feeds `role="tool"` result back to LLM -> Final grounded answer.
  4. **Expand `google-calendar` & `gmail` Plugins:**
     - **Calendar:** `list_events`, `check_freebusy`, `create_event`, `reschedule_event`, `cancel_event` (works for School PTM, Clinic slots, HR interviews, Cab schedules dynamically!).
     - **Gmail:** `search_emails`, `read_thread`, `create_gmail_draft`, `send_gmail` (tenant chooses auto-send vs approval-required per agent).
- **Done Gate:** Automated tests prove multi-step dynamic tool calls (e.g., check availability -> create event -> send Gmail confirmation; reschedule/cancel event; cross-tenant tool isolation).

---

### Phase 15: Real Google OAuth2 (1-Click Connect) + Auto Token Refresh
**Goal:** Tenants click **"Connect Google (Calendar & Gmail)"** in `admin-ui` instead of pasting tokens.
- **Work Breakdown:**
  1. `GET /api/v1/integrations/google/auth-url` (generates OAuth2 URL with `offline` access & signed `state` containing `tenant_id`).
  2. `GET /api/v1/integrations/google/callback` (exchanges `code` for `access_token` + `refresh_token`, stores encrypted in `SecretVaultEntry`, auto-enables `google-calendar` & `gmail` plugins).
  3. `get_valid_google_token(db, vault_entry)` helper that automatically refreshes expired tokens using `refresh_token` before any Calendar/Gmail API call.
- **Done Gate:** Unit/integration tests verify OAuth state validation, encrypted `refresh_token` storage, and automatic refresh on `401`/expiry.

---

### Phase 16: `public-chat-web` Customer Auth (OTP) + Streaming + Rich Interactive UI
**Goal:** Turn `public-chat-web` into a full self-service customer portal & embeddable widget.
- **Work Breakdown:**
  1. **Customer Auth APIs:** `POST /api/v1/public/auth/send-otp` & `POST /api/v1/public/auth/verify-otp` (stores hashed OTP with 5-min TTL, issues scoped Customer JWT; `AgentRuntime` passes `verified_customer` to tools).
  2. **SSE Streaming on Public Chat:** Stream tokens + `citation` + `ui_card` events in real time to `public-chat-web`.
  3. **Rich Interactive UI Cards in `public-chat-web`:**
     - Inline **OTP Verification Card**
     - **Quick-Reply Buttons** & **Appointment Slot Picker Card**
     - **Payment Link Card** (Razorpay/Stripe) & **Signed File Download Card**
     - **"Call AI (Voice)" Button** connecting directly to a LiveKit WebRTC room from the browser!
- **Done Gate:** Backend tests for OTP send/verify, invalid OTP rejection, and verified-only tool protection + `public-chat-web` Vite build passing.

---

### Phase 17: Production Hardening & Live Infra Verification
**Goal:** Make the platform battle-ready for real traffic on Docker/Cloud.
- **Work Breakdown:**
  1. **Native `pgvector` Cosine Query + HNSW Index:** Use native `<=>` operator in PostgreSQL (`rag/retriever.py`) while keeping Python fallback for SQLite unit tests.
  2. **Enqueue Ingestion to Redis/ARQ:** Wire `POST /documents` to enqueue into `ingestion_worker.py` when `REDIS_URL` is active.
  3. **S3 / Cloudflare R2 Storage Adapter:** Replace local `./var/uploads` with S3/R2 + short-lived signed download URLs.
  4. **Live Docker Smoke Test:** Boot `docker compose up -d`, run `alembic upgrade head` (`0001 -> 0010+`) on live PostgreSQL, and verify all 6 services end-to-end.
