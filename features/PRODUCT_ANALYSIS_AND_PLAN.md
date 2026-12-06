# Project Flow Analysis & Complete Action Plan

> **Analyzed against actual codebase** (`projects/agent-platform-api`, `projects/admin-ui`, `projects/public-chat-web`, `projects/business-api`, `docs/FUTURE_FEATURES.md`, and `features/project-flow`).

---

## 1. Abhi Project Mein Kya-Kya Ho Raha Hai? (Current Reality)

`features/project-flow` mein **0/36** items checked hain, jisse aisa lagta hai ki product abhi shuru hi nahi hua — **jabki reality yeh hai ki backend aur UI ke ~40–50% building blocks already code mein maujood hain**, bas wo **aapas mein properly wired nahi hain** aur pichle 10+ commits sirf **production security hardening** (RLS, SSRF, Vault rotation, MFA, STDIO sandbox, GDPR) par focus rahe hain.

### Already Built in Codebase
| Module | Kya Already Bana Hua Hai | Kahan Hai |
| :--- | :--- | :--- |
| **Auth, Tenants & RBAC** | Multi-tenant auth, roles (`owner`, `admin`, `manager`, `operator`, `viewer`), menu permissions, team invite | `app/auth/`, `app/tenants/router.py`, `TeamPanel.tsx` |
| **Swagger / OpenAPI Engine** | URL/file import, `$ref`/`allOf` parse, encrypted `SecretVaultEntry` creds (Bearer/API Key/Basic/OAuth2), sandbox **Test API**, version diff (`diff-openapi`), execution logs | `app/tools/openapi_importer.py`, `app/tools/executor.py`, `BusinessApisPage.tsx` |
| **MCP Hub** | Streamable HTTP, SSE, STDIO transports, Tools/Resources/Prompts primitives, circuit breaker | `app/mcp/client.py`, `app/mcp/hub.py`, `McpHubCard.tsx` |
| **RAG Knowledge Base** | PDF/DOCX/TXT/MD/CSV/JSON + Website URL ingestion, `audience_role` scoping, `AgentKnowledgeBase` DB table | `app/rag/`, `RagPanel.tsx` |
| **Agent Studio & Runtime** | Agent CRUD, persona/tone/guardrails, fast/deep model routing, `run_agent_turn` tool loop | `app/agents/router.py`, `app/orchestration/runtime.py`, `AgentsPage.tsx` |
| **DAG Planner & Replay** | `create_dynamic_plan_from_tools`, `parallel_group`, `verify_tool_name`, `compensation_policy`, PostgreSQL checkpoints, Run Replay | `app/orchestration/planner.py`, `RunReplayPanel.tsx` |
| **Omnichannel & Inbox** | Public Web Chat widget, WhatsApp webhook + outbox, Voice/LiveKit webhook, WebSocket Live Inbox | `app/channels/`, `LiveInbox.tsx`, `projects/public-chat-web/` |
| **Sample Business API** | Mock endpoints for **School** (`list_school_courses`, `get_school_fee`), **Cab** (`estimate_cab_fare`, `create_cab_booking`), **Hospital** (`DOCTORS`, `AppointmentRequest`) | `projects/business-api/app/main.py` |
| **Setup Coach** | 7-check workspace readiness bar | `app/ai_coach/diagnostics.py`, `SetupCoachBar.tsx` |

---

## 2. Kya Galat Ban Gya Hai? (Gaps, Bugs & Disconnections)

Code inspection mein **8 major architectural/UX disconnects** mile hain jo product ke end-to-end flow ko tod rahe hain:

### 1. `allowed_tool_names` Backend mein Ignore Ho Raha Hai
- `app/agents/router.py` mein `CreateAgentRequest` / `UpdateAgentRequest` mein `allowed_tool_names: list[str]` field hai.
- Lekin `app/tools/unified_registry.py` (`collect_agent_tools`) `allowed_tool_names` se filter **nahi** karta. Result: Har agent ko poore tenant ke saare tools mil jaate hain — capability isolation kaam nahi kar raha.

### 2. `AgentsPage.tsx` Mein Tools, Knowledge Base aur Playground Missing Hai
- Business owner jab Agent banata/edit karta hai (`AgentsPage.tsx`), to modal mein sirf 3 tabs hain: `persona`, `models`, `schedule`.
- Wahan **na API/MCP capabilities select karne ka UI hai**, **na Knowledge Base attach karne ka UI hai** (`RagPanel.tsx` sirf naya KB banate waqt `selectedAgentId` se auto-link karta hai), aur **na hi save karne se pehle Agent Test Playground hai**.

### 3. Live Chat (`run_agent_turn`) aur DAG Planner (`planner.py`) Disconnected Hain
- `app/orchestration/runtime.py` ka `run_agent_turn` (jo Web Chat, WhatsApp, Voice sab chalata hai) abhi bhi simple single-turn loop (`for _step in range(max_tool_steps)`) use karta hai.
- `app/orchestration/planner.py` (`create_dynamic_plan_from_tools` with `verify_tool_name`, `compensation_policy`, `parallel_group`) sirf alag endpoint `POST /api/v1/orchestration/plan-and-run` par baitha hai — live customer chats mein use hi nahi ho raha!

### 4. Tool Discovery Sirf Keyword Matching Par Dependent Hai
- `app/tools/discovery.py` mein `discover_relevant_tools` (>12 tools hone par) pure token/keyword overlap (`_tokenize` + `score_tool_binding`) use karta hai. Agar customer natural Hinglish/English mein bole *"mujhe ride cancel karni hai"* aur tool ka naam `delete_trip_v2` hai, to keyword match fail ho sakta hai.

### 5. Admin UI Overloaded & Non-Linear Hai (20+ Tabs)
- `App.tsx` mein 5 dropdown groups (`AI Studio`, `Channels`, `Operations`, `Customers & Billing`, `Admin & Security`) aur 20+ tabs hain.
- Naya business owner aakar confuse ho jata hai kyunki guided linear flow (*Business Profile → Connect APIs → Knowledge Base → Create & Test Agent → Connect Channel → Live Inbox*) nahi hai.

### 6. Business Onboarding Profile & Dynamic Templates Missing Hain
- `app/tenants/router.py` mein business profile fields (`industry`, `timezone`, `language`, `business_description`) update karne ka onboarding wizard nahi hai.
- `app/core/industry_seed.py` sirf hardcoded demo emails (`prem.cab@gindiahr.com`, etc.) ke liye seed karta hai — koi naya user signup karke 1-click **"Cab / Hospital / E-commerce Template"** apply nahi kar sakta.

### 7. API Capability Grouping & Endpoint-to-Action Mapping Missing Hai
- `BusinessApisPage.tsx` mein imported endpoints flat list ki tarah dikhte hain; business owner unhe business actions (*Search Fare*, *Create Booking*, *Cancel Booking*) mein group nahi kar sakta.

### 8. Sample `business-api` & E2E Validation Incomplete Hai
- `projects/business-api/app/main.py` mein Cab booking **lookup/cancel** aur **E-commerce** (Order lookup, cancellation, status verification) endpoints missing hain, isliye `project-flow` ke 3 industry demos end-to-end test nahi ho sakte.

---

## 3. Kya Sahi Karna Hai (Fixes) & Kya Add Karna Hai (New Additions)

### A. Kya Sahi Karna Hai (Fix Existing Code)
1. **Enforce `allowed_tool_names` in `collect_agent_tools`** (`app/tools/unified_registry.py`): Agar agent ke `allowed_tool_names` non-empty hain (ya explicit capability mode set hai), to sirf wahi tools/MCP actions agent ko pass hon.
2. **Wire `planner.py` + Clarification State into `run_agent_turn`** (`app/orchestration/runtime.py`): Multi-step requests par DAG planner aur post-action verification (`verify_tool_name`) chale; missing required parameters par agent structured clarification pooche aur next user message par resume kare.
3. **Upgrade `discover_relevant_tools`** (`app/tools/discovery.py`): Pure keyword matching ki jagah capability-group tags + semantic/embedding or LLM router fallback use kare.
4. **Simplify `Admin UI` Navigation & Setup Flow** (`App.tsx` + `SetupCoachBar.tsx`): Core 5-step Business Journey ko front-and-center laao; advanced/ops tabs (`Evals`, `Payments`, `Campaigns`, `Audit`) ko secondary/advanced section mein rakho.

### B. Kya Add Karna Hai (New Features Needed)
1. **Business Onboarding Wizard**:
   - Backend: `PATCH /api/v1/tenants/me/profile` (`business_name`, `industry`, `timezone`, `language`, `description`) + `POST /api/v1/tenants/me/apply-template` (`cab` | `hospital` | `ecommerce`).
   - Frontend: First-login guided onboarding modal/page.
2. **Agent Studio Complete Tabs (`AgentsPage.tsx`)**:
   - **Capabilities Tab**: OpenAPI tools, MCP tools, aur built-in tools checkboxes (grouped by business action).
   - **Knowledge Base Tab**: `AgentKnowledgeBase` attach/detach toggles directly inside Agent Edit modal.
   - **Test Playground Drawer/Tab**: Save/Publish karne se pehle live chat, RAG citations, aur tool-call trace dekhna.
   - **Draft vs Published Versioning**: Live channel par sirf published version chale; draft mein testing ho sake.
3. **API Capability Grouping (`BusinessApisPage.tsx`)**:
   - Endpoints ko business capability groups (*Booking*, *Cancellation*, *Status Lookup*) mein tag/group karne ka UI + backend field.
4. **Unified Channel Mapping View**:
   - Ek page/section jahan dikhe: *Agent X → Web Chat (Live) | WhatsApp (Connected/Not Connected) | Voice (Connected/Not Connected)*.
5. **Inbox + Execution Timeline Merge (`LiveInbox.tsx`)**:
   - Customer conversation kholte hi side panel mein us conversation ke `AgentExecutionRun` steps (intent → tool → input → output → verification status) aur **Human Handoff / Takeover** button saaf dikhe.
6. **E-commerce + Full Cab/Hospital Endpoints in `projects/business-api`**:
   - Cab: `GET /api/cab/bookings/{id}`, `POST /api/cab/bookings/{id}/cancel`.
   - Hospital: `GET /api/hospital/doctors`, `GET /api/hospital/appointments/{id}`.
   - E-commerce: `GET /api/ecommerce/orders/{id}`, `POST /api/ecommerce/orders/{id}/cancel`.

---

## 4. Pura Step-by-Step Execution Plan

| Phase | Goal | Exact Files / Modules to Touch | Done Criteria |
| :--- | :--- | :--- | :--- |
| **Phase 1: Wiring Fixes** | Jo already bana hai usko aapas mein jodo | `app/tools/unified_registry.py`, `app/agents/router.py`, `AgentsPage.tsx` | Agent sirf apne assigned `allowed_tool_names` aur `AgentKnowledgeBase` use kare; UI se assign/unassign ho sake |
| **Phase 2: Agent Playground & Versioning** | Business owner agent ko live test & publish kar sake | `AgentsPage.tsx`, `app/agents/router.py`, `app/database/models.py` | Agent modal mein **Playground** tab: live chat + tool calls + RAG citations dikhe; Draft/Publish toggle kaam kare |
| **Phase 3: Business Onboarding & Templates** | Naya business 2 minute mein setup ho sake | `app/tenants/router.py`, `app/core/industry_seed.py`, `admin-ui` Onboarding Wizard | Signup ke baad profile (industry, timezone, language) + 1-click template (Cab/Hospital/E-commerce) apply ho |
| **Phase 4: API Wizard & Capability Grouping** | Swagger/MCP endpoints ko business actions mein badalna | `BusinessApisPage.tsx`, `McpHubCard.tsx`, `app/tools/router.py` | Guided 4-step wizard + capability grouping + integration health status |
| **Phase 5: Smart Runtime (Planner + Clarification + Verification)** | Customer chat mein multi-step & missing-input handling | `app/orchestration/runtime.py`, `app/orchestration/planner.py`, `app/tools/discovery.py` | Keyword-only dependency khatam; missing input par clarification; booking ke baad lookup API se auto-verify |
| **Phase 6: Omnichannel & Unified Inbox** | Channels connect karna aur execution timeline dekhna | `LiveInbox.tsx`, `RunReplayPanel.tsx`, `WhatsAppPanel.tsx`, `VoicePanel.tsx` | Ek view mein Agent ↔ Channel mapping; Inbox mein har message ke saath tool timeline + human handoff |
| **Phase 7: 3-Industry E2E Validation** | Poore product ko real scenarios se verify karna | `projects/business-api/app/main.py`, `projects/e2e/tests/`, `projects/agent-platform-api/tests/` | Cab, Hospital, aur E-commerce ke happy-path, missing-input, aur API-failure automated tests pass hon |

---

## 5. Immediate Next Step (Aaj Kahan Se Shuru Karein?)

Sabse pehle **Phase 1 (Wiring Fixes)** se start karna chahiye kyunki bina naya architecture banaye **1–2 din** mein platform ka core loop unlock ho jayega:
1. `unified_registry.py` mein `agent.allowed_tool_names` filtering fix karna.
2. `AgentsPage.tsx` mein **Tools/Capabilities** + **Knowledge Base** assignment + **Test Playground** add karna.
3. Uske baad **Phase 2 & 3** (Draft/Publish + Onboarding Wizard).
