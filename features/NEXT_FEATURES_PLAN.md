# Next Features & Enhancements Plan

This plan covers 5 cohesive upgrades to make the platform zero-friction for new tenants, smarter in live multi-step execution, easier for Superadmins to manage, and genuinely self-serve via a practical Help Center.

---

## 1. Auto-Bind Superadmin Default Public Model on Signup, Template Apply & Agent Creation
**Problem:** Currently, new tenants who create an agent or apply/clone a template get `llm_provider="mock"` until they manually click **Set Active Default** in AI Models.

**Implementation:**
- **Helper (`app/models_registry/router.py` or `app/llm/factory.py`):**
  - `get_default_public_global_model(db)` → queries `AIModelConfig` where `tenant_id IS NULL`, `is_active == True`, `is_public == True`, ordered by `is_default DESC, created_at DESC`.
  - Also ensure `PATCH /api/v1/admin/models/{id}` when setting `is_default=True` clears `is_default=False` on other global models so there is always one clear Superadmin default.
- **Wire into all Agent Creation Paths:**
  1. `POST /api/v1/auth/register-tenant`: if tenant has no agents yet or when starter agent is created.
  2. `POST /api/v1/agents` (`app/agents/router.py`): if `body.model_config_id is None` and `body.llm_provider == "mock"`, auto-bind Superadmin's default Public+Active model (`model_config_id`, `fast_model_id`, `deep_model_id`, `llm_provider`, `llm_model`).
  3. `POST /api/v1/agents/global-templates/{id}/clone` (`app/agents/router.py`): auto-bind Superadmin's default Public+Active model.
  4. `POST /api/v1/tenants/me/apply-template` (`app/tenants/router.py`): auto-bind Superadmin's default Public+Active model.
- **Verification:** New tenant registers → clones or creates agent → immediately gets real Gemini/Groq replies in Playground with 0 manual model clicks.

---

## 2. Real Embeddings Auto-Selection for RAG Knowledge Bases
**Problem:** Default `KnowledgeBase` uses `embedding_provider="mock"` (128-dim), which reduces semantic accuracy on Hindi/Hinglish and synonym queries.

**Implementation:**
- **Helper (`app/embeddings/factory.py`):**
  - `resolve_default_embedding_config(db, tenant_id)` → checks if a live embedding-capable key (OpenAI or Gemini) exists in Tenant BYOK or Public Global `AIModelConfig` / env settings; returns `(provider, model, dimensions)` (e.g. `("gemini", "text-embedding-004", 768)` or `("openai", "text-embedding-3-small", 1536)`), falling back safely to `("mock", "text-embedding-3-small", 128)` if none or if live call fails.
- **Wire into:**
  - `POST /api/v1/knowledge-bases` (`app/rag/router.py`) when `embedding_provider == "auto"` or default.
  - `POST /api/v1/tenants/me/apply-template` & `POST /api/v1/knowledge-bases/global-templates/{id}/clone`.
- **Verification:** Live semantic test + unit test with fallback safety when offline.

---

## 3. Multi-Step DAG Planner (`planner.py`) Auto-Routing in Live Chat (`runtime.py`)
**Problem:** `run_agent_turn` uses a sequential tool loop; `create_dynamic_plan_from_tools` (DAG, `parallel_group`, durable PostgreSQL checkpoints, compensation) is only on `/api/v1/orchestration/plan-and-run`.

**Implementation:**
- **Compound Intent Detector (`app/orchestration/runtime.py`):**
  - Add `_is_compound_multi_step_request(text, tool_bindings)` (detects multi-action queries like *"estimate fare, book cab, and send payment link"* or *"check doctor slots and book appointment"* when >= 2 matching tools exist).
  - When compound & `msg.channel != "eval"`:
    1. Call `create_and_run_orchestration(...)` from `app/orchestration/planner.py` (which creates `AgentExecutionRun` + `AgentExecutionStep` checkpoints, executes parallel/dependent steps, verifies mutations, and applies compensation if a downstream step fails).
    2. Summarize the `ExecutionRun` results via the agent's LLM into a natural customer reply, persist `actions_performed` + `execution_run_id` in `Message.metadata_json` (visible in **Live Inbox → Why This Reply?** and **Run Replay**).
    3. Keep fast single-turn tool loop for simple 1-step queries and RAG-only questions.
- **Verification:** Test compound request creating a durable `AgentExecutionRun` and returning verified multi-step reply.

---

## 4. Superadmin Global Templates Manager UI
**Problem:** Superadmin has backend endpoints for 10-industry Agent, Flow, and RAG templates, but no dedicated Admin UI panel to toggle **Public/Private**, **Active/Paused**, or edit template text.

**Implementation:**
- **Backend (`app/workflows/router.py` & `app/rag/router.py`):**
  - Add `GET /api/v1/flows/admin/global-templates` and `GET /api/v1/knowledge-bases/admin/global-templates` (matching `GET /api/v1/agents/admin/global-templates`), plus `PATCH` editing for name/description/prompt.
- **Frontend (`SuperadminTemplatesPanel.tsx` inside Superadmin Console in `App.tsx`):**
  - 3 sub-tabs: **Agent Templates (16)** | **Flow Templates** | **RAG KB Templates**.
  - Filter by Industry (`cab`, `hospital`, `ecommerce`, `salon`, `hotel`, `school`, `realestate`, `finance`, `travel`, `auto`).
  - Per-row **Public / Private** toggle, **Active / Paused** toggle, and **Edit** modal.

---

## 5. Practical Tenant Help Center (`HelpCenterPage.tsx` + `docs/TENANT_HELP_GUIDE.md`)
**Goal:** Not a formality — a real, searchable, step-by-step operational manual in **clear English** with screenshots, exact UI button names, every plugin's configuration details, and troubleshooting.

**Sections to Include (Both in-app `HelpCenterPage.tsx` accessible from Top Header `? Help` button AND `docs/TENANT_HELP_GUIDE.md`):**
1. **5-Minute Quick Start (Zero to Live Agent):**
   - Step 1: Sign up → Setup Business Wizard → 1-Click Industry Template (or Switch Industry anytime).
   - Step 2: Check **AI Models** (already pre-wired to Superadmin's default model, or add your own Groq/Gemini/OpenAI/Ollama key).
   - Step 3: Clone/Customize Agents → Test in **Test Chat Playground** → Click **Publish**.
   - Step 4: Share **Public Chat URL** (`/chat/{public_slug}`) or connect WhatsApp/Voice.
2. **Complete Marketplace Plugins Guide (Every Built-In Plugin Explained):**
   - **Google Calendar** (`google_calendar.py`): What it does (books/checks slots), why add it, exact OAuth/credentials & scopes needed, how to test.
   - **Gmail** (`gmail.py`): What it does (sends/reads follow-up emails), exact OAuth/app credentials needed.
   - **Razorpay / Payment Gateway** (`razorpay_mock.py` + `PaymentsPanel`): What it does (generates `/pay/{short_code}` checkout links in chat), exact Key ID / Secret / Webhook setup.
   - **Webhook Action** (`webhook_action.py`): What it does (fires outbound JSON events to CRM/Zapier/n8n), exact URL & secret header config.
   - **Enterprise Plugins** (`enterprise_plugins.py`): Exact breakdown of every enterprise plugin in that module (CRM, Slack/Notify, etc.), required fields, and how agents call them.
3. **Connecting Business APIs (Swagger / OpenAPI) & MCP Servers:**
   - Exact 6-step guide: URL/File import → Auth (`Bearer`, `API Key`, `Basic`, `OAuth2`) → Capability Groups (`search`, `booking`, `lookup`, `cancellation`, `payment`) → Sandbox **Test API** → **Integration Health** → Assigning to Agents (`2. Capabilities`).
4. **RAG Knowledge Base Guide (No-API Mode Included):**
   - How to run purely on RAG without any APIs; uploading PDF/DOCX/TXT/Website URLs; `audience_role` scoping (`customer`, `driver`, `associate`); **Upgrade to Live Embeddings**; attaching KBs in `Agents → 3. Knowledge`.
5. **Multi-Agent Architecture, Visual Flows & Lead-to-Payment:**
   - Public Agent vs Specialist Agents (*Sales Qualifier*, *Follow-Up*, *Support & Booking*); `capture_and_analyze_lead` (`hot/warm/cold`), `schedule_followup`, `create_dynamic_payment_link`; Flow Builder nodes (`trigger`, `ask_input`, `condition`, `call_tool`, `approval_action`).
6. **Omnichannel (Web Chat, WhatsApp, Voice) & Live Inbox:**
   - Exact Meta WhatsApp webhook URL & verify token setup; LiveKit/SIP Voice setup; **Live Inbox** `Why This Reply?` execution timeline & **Takeover / Handback**.
7. **Troubleshooting & FAQ:**
   - Model key errors (`Global` vs `BYOK`), `404`/SSRF blocked private URLs (`allow_private_network`), RAG returning no hits (`status=completed` + embeddings), and Quota limits.

---

## Recommended Execution Order
1. **Batch 1:** Auto-Bind Default Public Model + Live RAG Embeddings Auto-Selection (Backend + Tests).
2. **Batch 2:** Multi-Step DAG Planner (`planner.py`) Auto-Routing in `run_agent_turn` (Backend + Tests).
3. **Batch 3:** Superadmin Global Templates Manager UI (`SuperadminTemplatesPanel.tsx`).
4. **Batch 4:** Practical Tenant Help Center (`HelpCenterPage.tsx` + `docs/TENANT_HELP_GUIDE.md`) + `admin-ui` build + full `pytest` + Docker rebuild & GitHub push.
