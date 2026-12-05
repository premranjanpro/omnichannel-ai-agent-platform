# Omnichannel Multi-Tenant AI Agent Platform (`Puruva AI` / `AgentOS`)

An enterprise-grade, **multi-tenant, multi-industry AI Agent SaaS platform** built with **FastAPI, PostgreSQL (`pgvector` + Row-Level Security), Redis + ARQ workers, React/TypeScript, LiveKit Voice, and WhatsApp Cloud API**.

Designed so a single control plane powers completely isolated AI assistants across **12 Industries** (**Travel Packages, Cab/Mobility, Hospitality, Healthcare, Education, E-Commerce, Real Estate, Finance & Loans, Salon & Wellness, Auto & EV Care, Legal & CA, and Food & Cloud Kitchen**) — with **role-scoped RAG knowledge, stateful multi-node flows, dynamic OpenAPI/MCP tool execution, generative UI chat blocks (charts, tables, forms), customer wallets, and granular `read/add/edit` RBAC**.

---

## Live Platform Screenshots

### 1. Admin AI Copilot (`Ask Puruva AI`) & Live Dashboard
Admins can query live workspace data in natural language (*"How many leads came in today?"*, *"Send follow-up email to hot leads"*, *"Skip all cold leads"*) and receive live **KPI cards, SVG bar charts, data tables, and one-click action chips**.
![Admin AI Copilot](docs/screenshots/admin-copilot.png)

### 2. Rich Generative UI & Infinite Scroll Chat (`Puruva AI`)
End-users authenticate via Mobile OTP, load paginated chat history as they scroll up, and receive **structured booking tables, interactive inline forms, source citations, and quick-action chips** — not just plain text.
![Public Chat Rich UI](docs/screenshots/public-chat-rich-ui.png)

### 3. Visual Flow Builder (Stateful Multi-Node Flows)
Drag-and-drop conversation graphs tracked per conversation (`FlowRun.current_node_id`) for deterministic branching + natural LLM execution.
![Visual Flow Builder](docs/screenshots/flow-builder.png)

### 4. Team & Granular `Read / Add / Edit` RBAC + IP Policies
Per-staff, per-menu `Read / Add / Edit` permissions enforced at both React UI and FastAPI route level (`require_permission`), plus Tenant/Superadmin IP Allowlists & Blocklists.
![Team & Menu RBAC](docs/screenshots/team-rbac.png)

---

## System Architecture

```mermaid
flowchart LR
    subgraph Channels["Omnichannel Entrypoints"]
        Web["Public Chat Widget (Infinite History + Rich UI)"]
        WA["WhatsApp Cloud API + Templates"]
        Voice["LiveKit Voice Agent"]
        Copilot["Admin AI Copilot"]
    end

    subgraph API["FastAPI Control Plane & AI Orchestrator"]
        Auth["JWT, IP Policy, Read-Only/Timed Block & RBAC"]
        Orch["Orchestration Runtime"]
        Flow["Stateful Flow Engine (FlowRun)"]
        RAG["RAG Pipeline (Query Rewriter + Confidence Gate)"]
        Tools["Unified Registry (OpenAPI + MCP + Lifecycle + Event Hooks)"]
    end

    subgraph Data["Data, Vault & Async Workers"]
        PG[("PostgreSQL + pgvector + RLS")]
        Vault["Fernet Encrypted Secret Vault"]
        Redis[("Redis Cache & Rate Limiter")]
        Biz["Business API (:8001) / Client APIs"]
    end

    Web & WA & Voice & Copilot --> Auth --> Orch
    Orch --> Flow & RAG & Tools
    Tools --> Biz
    Orch --> PG & Redis
    Tools --> Vault
```

---

## How a Tenant Connects Their Business APIs (No-Code Setup)

1. **Import OpenAPI or Bind Endpoint (`AI Studio -> Plugins & APIs`):**
   - Click **`+ Import OpenAPI / Bind API`**, enter your Base URL (e.g., `http://business-api:8001` or your own CRM/ERP URL), and paste your OpenAPI JSON spec.
   - All endpoints are discovered automatically and stored in `api_tools` with SSRF protection.
2. **Assign User Role (`audience_role`):**
   - Each tool is scoped to a business role (`customer`, `driver`, `vendor`, `corporate`, `patient`, `doctor`, `broker`, etc.).
   - Example: A **Driver** asking *"What are my earnings today?"* can invoke `get_driver_earnings`, while a **Customer** never sees or accesses driver/vendor APIs.
3. **Configure Event Hooks (`Events & AI Reaction` Modal):**
   - Pick a **1-Click Preset** (`Lead Capture`, `Appointment`, `Product Order`, `Payment Collection`) or customize:
     - **On API Success / Failure -> Email, SMS, WhatsApp:** Toggle notifications with `{{customer_name}}`, `{{booking_id}}` templates.
     - **How AI Should React:** Plain-English instruction (e.g., *"Confirm booking `CAB-2026-9001` warmly and offer a payment link"*).

---

## How AI Agent, Orchestrator, Stateful Flow & MCP Work Together (Multi-Industry)

Every tenant has its own **Agent Persona**, **Role-Scoped RAG Documents**, **Stateful Flow Graph**, and **Bound Business APIs / MCP Tools** — zero hardcoded per-industry logic:

1. **Auth, Role & Governance:** Resolves Customer JWT / Staff JWT, `audience_role` (e.g., `customer`, `travel_agent`, `driver`, `patient`, `doctor`, `broker`), IP Allowlist/Blocklist, and tenant status.
2. **Stateful Flow Engine (`FlowRun`):** Advances the active role-scoped `Flow` graph (`trigger -> condition -> ai_reply -> end`), persisting `current_node_id` and state per conversation.
3. **RAG Pipeline (`run_rag_pipeline`):** Rewrites multi-turn follow-up queries, searches only `KnowledgeBase` groups matching `audience_role`, gates low-confidence answers to prevent hallucination, and attaches citations.
4. **Dynamic Tool / MCP Execution + Event Hooks:** Scores all role-scoped **OpenAPI tools**, **MCP servers**, **Payment Links**, and **Lifecycle Tools** dynamically from their schemas, executes the call, triggers configured **Email / SMS / WhatsApp** hooks, and renders **Rich UI Blocks** (`table`, `form`, `chart`, `action_chips`).

### Real Multi-Industry Execution Examples

| Industry Tenant | User Prompt & Role | RAG + Flow + Dynamic API / MCP Action | Live AI Reply & Generative UI |
| --- | --- | --- | --- |
| **Travel Packages** (`wanderlust-travels`) | *"Suggest a Kashmir package and book for 2"* (`customer`) | Retrieves `kashmir_package.txt` (5N/6D itinerary) -> executes `POST /api/travel/customer/book-package` -> triggers Email/SMS/WA hooks | Full day-by-day Kashmir itinerary + Booking Table (`TRV-2026-5081`, Quotation `₹37,000`, Payment Link `/pay/trv-5081`) + Follow-Up chip |
| **Cab & Mobility** (`metro-cabs`) | *"What are my earnings today?"* (`driver`) | Scopes to `driver` KB & tools only -> executes `GET /api/cab/driver/earnings` | Driver earnings table (`8 trips`, `₹2,450 today`, `₹14,800 weekly`) — customer docs/APIs never mixed |
| **Healthcare** (`apex-hospital`) | *"Book an appointment with Dr. Mehta"* (`patient`) | Retrieves `doctors` list -> executes `POST /api/hospital/appointments` -> triggers confirmation hooks | Confirmed OPD slot (`APT-2026-4012`) + Inline Booking Form / Calendar card |
| **Real Estate** (`skyline-realty`) | *"Show 3BHK pricing and book a site visit"* (`customer`) | Retrieves `realty_projects.txt` -> executes `POST /api/realestate/customer/book-site-visit` -> logs hot lead | Project pricing (`₹92L`) + Site Visit Confirmation (`VIS-3301`) + Payment Link chip |
| **E-Commerce** (`bharatmart-shop`) | *"Check my seller payout status"* (`vendor`) | Scopes to `vendor` KB -> executes `GET /api/shop/vendor/payout-status` | Settlement table (`₹42,500 pending`, `8% fee`, `next payout 2026-12-08`) |

---

## What an Admin Can Ask the Admin AI Copilot (`Ask Puruva AI`)

Every tenant can spin up connected specialist agents (**+ 3 Specialist Agents Pack**: `Sales & Lead Qualifier`, `Follow-Up & Outreach`, `Support & Booking`) and manage operations conversationally in **Admin Studio**:

| Admin Prompt | What the AI Executes | Output Returned in Chat |
| --- | --- | --- |
| *"How many leads came in today?"* | Queries live `lead_records` for today + total | **KPI Row + Lead Score Bar Chart + Recent Leads Table** |
| *"Which leads are pending follow-up?"* | Filters pending `follow_up_at` / qualified leads | **Pending Follow-Ups Table + Quick Action Chips** |
| *"Send follow-up email to hot leads"* | Dispatches real emails via `mailer`, logs `AuditLog`, marks `contacted` | **Confirmation KPI + Emailed Leads Table** |
| *"Skip all cold leads"* | Updates cold leads to `status = 'skipped'` + logs `AuditLog` | **Skipped Leads Table + Next Action Chips** |
| *"Show tasks for every agent"* | Lists all connected specialist agents & their task scopes | **Connected Agents Table** |

---

## Pre-Seeded 12 Industry Tenants (Password: `12345678`)

Each sector is seeded with 5 RBAC staff users (`owner`, `admin`, `manager`, `operator`, `viewer`), specialist AI agents, role-scoped RAG documents, stateful flows, role-scoped `business-api` tools, and sample customer wallets:

| Industry | Tenant Slug | Owner Login |
| --- | --- | --- |
| **Travel Packages** | `wanderlust-travels` | `prem.travelpackages@gindiahr.com` |
| **Cab & Mobility** | `metro-cabs` | `prem.cab@gindiahr.com` |
| **Hospitality** | `royal-hotel` | `prem.hotel@gindiahr.com` |
| **Healthcare** | `apex-hospital` | `prem.hospital@gindiahr.com` |
| **Education** | `sunrise-school` | `prem.school@gindiahr.com` |
| **E-Commerce** | `bharatmart-shop` | `prem.shop@gindiahr.com` |
| **Real Estate** | `skyline-realty` | `prem.realestate@gindiahr.com` |
| **Finance & Loans** | `finserve-advisors` | `prem.finance@gindiahr.com` |
| **Salon & Wellness** | `glow-wellness` | `prem.salon@gindiahr.com` |
| **Auto & EV Care** | `evcare-motors` | `prem.auto@gindiahr.com` |
| **Legal & CA** | `lexcorp-advisory` | `prem.legal@gindiahr.com` |
| **Food & Kitchen** | `spicecraft-kitchen` | `prem.food@gindiahr.com` |

---

## Enterprise Governance, Security & Unified Reports

- **Granular `read / add / edit` RBAC:** Per-menu permissions enforced on every API route (`require_permission`) and UI button (`canDo`).
- **Superadmin Tenant Governance:** Set any tenant to `Active`, `Read-Only`, `Blocked`, or **Timed Block (`blocked_until`)**.
- **IP Allowlist & Blocklist:** Exact IP & CIDR filtering configurable by both Tenant Admins and Superadmin.
- **Unified Reports Hub (`Reports & Logs`):** Single clean page with **API Request/Response Logs** (secrets masked), **Login & IP Logs**, **Audit Trail**, SVG status charts, **Search, Filters, Clear Filter, Reset & Refresh**.

---

## Quick Start (Docker Compose)

```bash
cp .env.example .env
docker compose up -d --build
```

- **Admin Studio UI:** http://localhost:5173
- **Public Chat Portal:** http://localhost:5174
- **Platform FastAPI Docs:** http://localhost:8000/docs
- **Multi-Industry Business API:** http://localhost:8001/docs
- **Mailpit (Local Email Testing):** http://localhost:8025

---

## Running Automated Tests

```bash
# Backend Suite (37 tests)
cd projects/agent-platform-api
pytest -q

# Playwright Browser E2E Suite (4 tests)
cd projects/e2e
npm install
npx playwright test
```
