# Omnichannel Multi-Tenant AI Agent Platform (`Puruva AI` / `AgentOS`)

An enterprise-grade, **multi-tenant, multi-industry AI Agent SaaS platform** built with **FastAPI, PostgreSQL (`pgvector` + Row-Level Security), Redis + ARQ workers, React/TypeScript, LiveKit Voice, and WhatsApp Cloud API**.

Designed so a single control plane can power completely isolated AI assistants across **Cab/Mobility, Hospitality, Healthcare, Education, and E-Commerce** — with **role-scoped RAG knowledge, visual multi-node conversation flows, dynamic OpenAPI/MCP tool execution, customer wallets, and granular staff RBAC**.

---

## Live Platform Screenshots

### 1. Tenant Analytics & Usage Dashboard
Real-time conversation resolution, AI vs. human handoff rate, token/voice quota consumption, and customer wallet ledger.
![Tenant Analytics Dashboard](docs/screenshots/admin-dashboard.png)

### 2. Visual Flow Builder (Role-Scoped Multi-Node Flows)
Drag-and-drop conversation graphs injected directly into the AI runtime for structured industry workflows (e.g., Cab Booking, Hospital Triage, Hotel Check-in).
![Visual Flow Builder](docs/screenshots/flow-builder.png)

### 3. Team & Granular Menu RBAC
Per-staff role & menu permissions (`owner`, `admin`, `manager`, `operator`, `viewer`) enforced at both the React navigation bar and FastAPI route dependencies (`require_menu`).
![Team & Menu RBAC](docs/screenshots/team-rbac.png)

### 4. White-Label Public Chat Portal (`Puruva AI`)
Animated AI assistant widget with mobile OTP authentication, customer memory, and role-scoped RAG + tool responses.
![Public Chat Portal](docs/screenshots/public-chat-puruva.png)

---

## System Architecture

```mermaid
flowchart LR
    subgraph Channels["Omnichannel Entrypoints"]
        Web["Public Chat Widget (React)"]
        WA["WhatsApp Cloud API + Templates"]
        Voice["LiveKit Voice Agent"]
    end

    subgraph API["FastAPI Control Plane & AI Runtime"]
        Auth["Auth, JWT & Route RBAC (require_menu)"]
        Orch["Orchestration Runtime"]
        Flow["Role-Scoped Flow Injection"]
        RAG["Hybrid Search (pgvector + Lexical)"]
        Tools["Unified Tool / OpenAPI / MCP Executor"]
    end

    subgraph Data["Data, Vault & Async Workers"]
        PG[("PostgreSQL + pgvector + RLS")]
        Vault["Fernet Encrypted Secret Vault"]
        Redis[("Redis Cache & Rate Limiter")]
        ARQ["ARQ Background Workers"]
    end

    Web & WA & Voice --> Auth --> Orch
    Orch --> Flow & RAG & Tools
    Orch --> PG & Redis
    Tools --> Vault
    ARQ --> PG & Redis
```

---

## Key Engineering Highlights

- **Multi-Tenant Isolation & Security:**
  - PostgreSQL **Row-Level Security (RLS)** + strict `tenant_id` scoping on every query.
  - Superuser console with audited **tenant impersonation** (`Exit Silent Login`) and searchable **`AuditLog` trail**.
  - **Fernet-encrypted Secret Vault** for tenant BYOK LLM keys, WhatsApp tokens, LiveKit credentials, and payment gateway secrets.
- **Role-Scoped AI Agent Runtime (No Static Forms):**
  - End-users authenticate via Mobile OTP (`DEV_OTP_BYPASS` gated for non-production) and resolve to an `audience_role` (e.g., `customer`, `driver`, `corporate`, `patient`, `student`).
  - At inference time, the runtime filters **RAG Knowledge Groups**, **Active Flows**, and **API/MCP Tools** strictly by `audience_role` — ensuring internal driver/staff docs never leak to customers.
- **Multi-Provider LLM Registry (BYOK + Local):**
  - One-click presets for **Groq**, **OpenAI**, **Google Gemini**, **Anthropic**, **OpenRouter**, **Ollama**, and **vLLM**.
- **Granular Staff RBAC (`allowed_menus`):**
  - Backend `require_menu("<key>")` FastAPI dependency + dynamic parent/sub-menu UI filtering so restricted staff only see and call authorized modules.
- **Monetization, Wallets & Channels:**
  - Dual-scope **Payment Gateways** (Platform + Tenant), **Customer Wallets** with immutable `WalletLedger`, **WhatsApp Cloud API** templates & contacts, **LiveKit** voice calls, and **Human-in-the-Loop** Live Inbox + Tool Approvals.

---

## Pre-Seeded Multi-Industry Demo Tenants

On startup, `ensure_5_industry_tenants` seeds 5 complete industry workspaces (password: `12345678`), each with 5 staff accounts (`owner`, `admin`, `manager`, `operator`, `viewer`), industry roles, role-scoped RAG documents, flows, and sample customer wallets:

| Industry | Tenant Slug | Owner Login |
| --- | --- | --- |
| **Cab & Mobility** | `metro-cabs` | `prem.cab@gindiahr.com` |
| **Hospitality** | `royal-hotel` | `prem.hotel@gindiahr.com` |
| **Healthcare** | `apex-hospital` | `prem.hospital@gindiahr.com` |
| **Education** | `sunrise-school` | `prem.school@gindiahr.com` |
| **E-Commerce** | `bharatmart-shop` | `prem.shop@gindiahr.com` |

---

## Tech Stack

- **Backend:** Python 3.12, FastAPI, SQLAlchemy (Async), Alembic, Pydantic v2, ARQ
- **Database & Cache:** PostgreSQL 16 (`pgvector`), Redis 7
- **Frontend:** React 18, TypeScript, Vite (`projects/admin-ui` & `projects/public-chat-web`)
- **Voice & Channels:** LiveKit, Meta WhatsApp Cloud API, Mailpit (local SMTP)
- **Testing:** `pytest` + `pytest-asyncio` (32 backend test suites), **Playwright** E2E browser suite

---

## Quick Start (Docker Compose)

```bash
# 1. Copy environment template
cp .env.example .env

# 2. Start all services (Postgres, Redis, API, Workers, Admin UI, Public Chat, Mailpit)
docker compose up -d --build
```

- **Admin Studio UI:** http://localhost:5173
- **Public Chat Portal:** http://localhost:5174
- **FastAPI Docs (Swagger):** http://localhost:8000/docs
- **Mailpit (Local Email OTPs):** http://localhost:8025

---

## Running Automated Tests

### Backend Test Suite (`pytest`)
```bash
cd projects/agent-platform-api
pytest -q
# 32 passed
```

### Playwright E2E Browser Suite
```bash
cd projects/e2e
npm install
npx playwright test
# 4 passed (Superadmin impersonation, Staff RBAC, Dashboard/Audit/Flow Builder, Public Chat OTP)
```

---

## Repository Structure

```text
├── projects/
│   ├── agent-platform-api/   # FastAPI backend, Alembic migrations, AI runtime, 32 pytest suites
│   ├── admin-ui/             # React + TS multi-tenant Admin Studio & Flow Builder
│   ├── public-chat-web/      # White-label Public Chat & Voice portal (Puruva AI)
│   ├── agent-workers/        # ARQ background workers (RAG ingestion, campaigns, voice)
│   ├── mcp-servers/          # Tenant-scoped MCP tool server
│   ├── business-api/         # Sample external OpenAPI business service
│   └── e2e/                  # Playwright end-to-end browser test suite
├── docs/
│   └── screenshots/          # Live UI screenshots for documentation
├── sample-data/              # Industry RAG docs & OpenAPI specs
└── docker-compose.yml        # Full-stack local orchestration
```
