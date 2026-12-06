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

---

# Strategic Future Roadmap (Zero-to-Working AI Agent Platform)

The sections above (1–5) cover the foundational self-serve and orchestration upgrades. The roadmap below captures the **7 core strategic pillars** plus **4 high-impact platform accelerators** to take businesses from zero to a production-grade autonomous AI agent.

---

## 6. Intelligent Workflow Generator *(High Priority)*
**Goal:** A business connects its Swagger/OpenAPI spec (or MCP server), describes a goal, and the AI automatically generates a complete, executable multi-step workflow (e.g., `Search Cab → Calculate Fare → Create Booking → Payment Link → Verify Booking`).

**Where Changes Go:**
- `app/tools/openapi_importer.py` (`parse_openapi_bundle`, `parse_openapi_spec`): Extract endpoint semantics, HTTP methods, mutating vs read-only classification, and parameter/response schemas.
- `app/tools/capability_engine.py` (`classify_capability_group`, `build_capability_graph`): Upgrade dependency inference to output workflow-ready input/output field mappings.
- `app/orchestration/planner.py` (`create_dynamic_plan_from_tools`, `build_structured_llm_plan`): Reuse planning heuristics to emit persistent `Flow` graphs instead of only ephemeral runtime plans.
- `app/workflows/flow_engine.py` (`execute_flow_graph`): Execute auto-wired `{{steps.<key>.output.<field>}}` expressions, approval pauses, and compensation edges.
- `projects/admin-ui/src/BusinessApisPage.tsx` & `FlowBuilder.tsx`: Trigger workflow generation right after Swagger/MCP import and open the generated draft in the visual canvas.

**What Gets Added:**
- **Workflow Compiler (`app/workflows/ai_generator.py`):** Combines `build_capability_graph()` + LLM to generate `Flow` `nodes_json` and `edges_json` with automatic variable mapping between steps.
- **Guardrail Auto-Insertion:** Automatically inserts `approval` nodes before payment/booking/destructive mutations and adds `verify` / `compensation` fallback branches.
- **API Endpoint:** `POST /api/v1/tools/connections/{id}/generate-workflow` (accepts use-case prompt + target tool group, persists draft `Flow`).
- **UI:** **"Generate AI Workflow"** button & wizard modal in `BusinessApisPage.tsx` linking directly into `FlowBuilder.tsx`.

---

## 7. Intelligent Capability Registry
**Goal:** When a tenant has 500+ tools across OpenAPI and MCP servers, dynamically select only the relevant tools for the turn and maintain a persisted dependency, I/O contract, and permission graph.

**Where Changes Go:**
- `app/tools/discovery.py` (`discover_relevant_tools`): Upgrade keyword/tag filtering to hybrid semantic + keyword retrieval.
- `app/tools/capability_engine.py`: Read/write persisted capability edges instead of recomputing on every request.
- `app/tools/unified_registry.py` (`collect_agent_tools`, `authorize_and_execute_capability`): Include top-K semantically matched tools plus their required prerequisite tools while enforcing per-agent allowlists.
- `app/database/models.py` (`ApiTool`, `AgentTool`, `AgentScheduleConfig.allowed_tool_names_json`): Store tool embeddings and dependency metadata.

**What Gets Added:**
- **Semantic Tool Index:** Vector embeddings for tool names, descriptions, and parameter schemas so 500+ tools narrow down to the best 5–12 candidates per turn.
- **Persisted Dependency Graph (`ToolCapabilityEdge`):** Stores `source_tool → target_tool`, `required_fields`, `output_fields`, and `allowed_roles`.
- **UI:** Interactive Capability Graph & Per-Agent Tool Permission Matrix editor.

---

## 8. Advanced Agent Orchestrator
**Goal:** Production-grade multi-agent execution pipeline: `Supervisor Agent → Specialist Agent → Tool Execution → Verifier Agent → Final Response`, with automatic retry, recovery, and compensation on failures.

**Where Changes Go:**
- `app/orchestration/runtime.py` (`run_agent_turn`, `_handle_dag_turn`): Insert a Verifier stage before returning final customer replies.
- `app/orchestration/planner.py` (`create_and_run_orchestration`, `resume_orchestration_run`): Add configurable per-step retry/backoff and compensation execution.
- `app/delegation/broker.py`: Pass scoped context, tenant identity, and least-privilege tool allowlists from Supervisor to Specialist agents.

**What Gets Added:**
- **Verifier Agent Stage:** Post-execution check comparing tool outputs, IDs, amounts, and policy rules against the user's request before sending a response.
- **Retry & Compensation Policies:** Per-step `max_retries`, `backoff_ms`, and `compensation_tool_name` (e.g., automatically cancelling a temporary hold if payment link generation fails).

---

## 9. Business Memory & Knowledge Graph
**Goal:** Go beyond unstructured RAG documents by maintaining structured, relational business memory across customers, bookings, products, policies, and preferences.

**Where Changes Go:**
- `app/customers/service.py` (`get_or_create_customer_profile`, `build_customer_memory_prompt`, `update_customer_memories`): Query structured entity relationships alongside text memories.
- `app/database/models.py` (`CustomerProfile`, `LeadRecord`, `Conversation`): Link customer/conversation records to structured entity graph nodes.
- `app/rag/retriever.py`: Merge structured graph context with vector/BM25 RAG hits in the prompt context.

**What Gets Added:**
- **Knowledge Graph Tables:** `BusinessEntity` (`tenant_id`, `entity_type`, `external_id`, `attributes_json`) and `EntityRelation` (`from_entity_id`, `relation_type`, `to_entity_id`, `metadata_json`).
- **Async Entity Extractor (`agent-workers`):** Background task extracting entities (`booking`, `vehicle`, `doctor`, `order`, `preference`) after chat turns and tool calls.
- **UI:** Customer Memory Graph view inside `LiveInbox` / Customer Profile showing linked past bookings and preferences.

---

## 10. Agent Execution Intelligence
**Goal:** Full X-Ray observability for every turn: which tool the AI chose, why it chose it, raw vs validated arguments, tool response, latency, and exact failure classification.

**Where Changes Go:**
- `app/database/models.py` (`AgentExecutionRun`, `AgentExecutionStep`, `ToolExecution`, `McpExecutionLog`): Persist selection rationale, raw/validated argument diffs, and failure categories.
- `app/orchestration/planner.py` (`build_run_replay`): Enrich replay output with LLM reasoning, token usage, and step-level latency.
- `app/ops/router.py` (`GET /api/v1/ops/orchestration-metrics`): Expose tool-level error breakdown and selection accuracy analytics.

**What Gets Added:**
- **Trace Telemetry Columns:** `tool_selection_reason`, `raw_llm_args_json`, `validated_args_json`, `failure_classification` (`schema_error`, `auth_error`, `upstream_timeout`, `policy_blocked`), and `latency_ms`.
- **Execution Intelligence UI:** Timeline waterfall + argument diff viewer in `ReportsPanel.tsx` and `LiveInbox`.

---

## 11. Agent Simulation & Regression Lab
**Goal:** Before publishing an agent, simulate 100–500 realistic customer conversations to catch wrong API calls, missing parameters, hallucinated answers, and broken workflows.

**Where Changes Go:**
- `app/database/models.py` (`EvalSuite`): Support multi-turn persona scenarios and publish gate thresholds.
- `app/agents/router.py` (`POST /{id}/playground-verify`, `POST /{id}/publish?enforce_eval_gate=true`): Gate publishing on simulation pass rates.
- `projects/agent-workers/tasks/evals.py` (`process_eval_suite_run`): Run large-scale async multi-turn simulations in `dry_run=True` mode.
- `projects/agent-platform-api/tests/rag_eval/run_eval.py`: Reuse citation and grounding metrics inside the simulation scorer.

**What Gets Added:**
- **Persona Simulator & Dry-Run Tool Sandbox:** Generates Hindi/Hinglish/English edge-case user turns without mutating live payments or bookings.
- **4-Axis Simulation Scorecard:** `tool_selection_accuracy`, `parameter_completeness`, `rag_grounding_score`, and `workflow_completion_rate`.
- **UI:** Pre-publish Simulation Lab report showing failing conversations and exact miscalled tools.

---

## 12. Industry Capability Marketplace
**Goal:** 1-click installable industry packs for Cab, Hospital, Travel, School, E-commerce, etc., bundling agents, workflows, RAG knowledge bases, sample Swagger/MCP specs, and API mappings.

**Where Changes Go:**
- `app/core/industry_seed.py`: Expand seed templates into full multi-asset capability bundles.
- `app/agents/router.py`, `app/workflows/router.py`, `app/rag/router.py` (`global-templates`): Align template metadata with bundle manifests.
- `app/plugins/registry.py`: Associate recommended MCP servers and built-in plugins per industry pack.

**What Gets Added:**
- **Marketplace Bundle Manifest (`MarketplaceBundle`):** Unifies `agent_templates`, `flow_templates`, `kb_templates`, `openapi_spec_template`, and `recommended_mcp_servers`.
- **1-Click Bundle Provisioner:** Extend `POST /api/v1/tenants/me/onboarding-pipeline` to install the complete pack in one transaction.
- **UI:** Marketplace catalog view with industry filters, bundle contents preview, and **"Install Industry Pack"** action.

---

# Additional Recommended Platform Features

## 13. Real-Time Hinglish & Regional Voice Streaming
**Goal:** Ultra-low-latency voice conversations with natural Hindi/Hinglish/regional code-switching, barge-in handling, and domain vocabulary boosting (cab/hospital/school terms).

- **Implementation:** Extend LiveKit/SIP voice worker (`app/channels/` + `agent-workers`) with streaming STT/TTS partial-utterance detection, filler-word suppression, and per-industry phonetic glossaries.

## 14. Proactive Revenue & Follow-Up Autopilot
**Goal:** Autonomous outbound nudges for unpaid payment links, abandoned booking flows, and scheduled callbacks over WhatsApp/Email with strict quiet-hours, rate-limits, and opt-out compliance.

- **Implementation:** Extend `app/scheduler/` and `agent-workers` periodic tasks to evaluate `LeadRecord` + unpaid `PaymentLink` states and trigger personalized, policy-checked follow-ups.

## 15. Tenant Self-Serve Usage, Quota & Billing Portal
**Goal:** Transparent per-tenant metering for LLM tokens, tool/MCP calls, RAG storage, and WhatsApp/Voice minutes, with tiered plans and automated soft/hard quota alerts.

- **Implementation:** Aggregate `AgentExecutionRun`, `ToolExecution`, and channel logs into daily tenant usage rollups (`app/ops/` + `app/tenants/`), plus a **Billing & Usage** panel in `admin-ui`.

## 16. Live API & Webhook Contract Drift Monitor
**Goal:** Automatically detect when a business updates its backend Swagger/OpenAPI or MCP server schema so broken parameter mappings are flagged before live customer chats fail.

- **Implementation:** Scheduled background job (`agent-workers`) re-fetches source OpenAPI/MCP schemas, diffs against `ApiTool.parameters_schema_json` / active `Flow` mappings, and surfaces alerts in **Integration Health**.
