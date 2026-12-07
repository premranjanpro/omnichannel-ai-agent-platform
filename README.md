# Universal AI Agent, Commerce, Growth & MCP Platform

A production-grade, **Multi-Tenant, Multi-Industry AI Commerce, Operations, Growth & MCP v2 Platform** where any business (E-Commerce, Mobile App Sell, Cab/Mobility, Clinic/Hospital, B2B Services, Finance, Real Estate, Support) deploys autonomous AI agents across **Web Chat, WhatsApp, Voice, Social Media, and External AI Clients (Claude / Codex / Antigravity via MCP v2)** — without per-industry SQL tables or custom backend code.

- **Full Product Blueprint & Future Roadmap**: [PRODUCT_BLUEPRINT_AND_ROADMAP.md](PRODUCT_BLUEPRINT_AND_ROADMAP.md)
- **PostgreSQL Schema Overview & Live DDL (80 Tables + RLS)**: [database-schema/SCHEMA_OVERVIEW.md](database-schema/SCHEMA_OVERVIEW.md) · [database-schema/schema.sql](database-schema/schema.sql)
- **Interactive Master Index (PWA)**: [index.html](index.html)

---

## Core Architecture

```
            ┌────────────────────────────────────────────────────────────┐
            │  Web Chat (:5174) · WhatsApp · LiveKit Voice · /go/{code}  │
            │  Meta Lead Ads · Social Auto-Post · MCP v2 (/mcp/v2)       │
            └─────────────────────────────┬──────────────────────────────┘
                                          ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                 BOUNDED AI BRAIN & ORCHESTRATION RUNTIME                     │
│  6-Level Truth Precedence · <retrieved_data> RAG Prompt-Injection Fence      │
│  Immutable AgentVersion Pinning · Tool Loop Detection · Handoff Resume       │
│  Dynamic RBAC & Industry Default Roles · 15-Scenario Readiness Gate          │
└──────────────────┬───────────────────────────────────────┬───────────────────┘
                   ▼                                       ▼
┌─────────────────────────────────────┐ ┌──────────────────────────────────────┐
│  UNIVERSAL COMMERCE & GROWTH ENGINE │ │  SWAGGER ENGINE & UNIVERSAL MCP v2   │
│ • CatalogItem & BusinessRule Engine │ │ • OpenAPI 3.0/3.1 & Swagger 2.0      │
│ • Exact Python Math (GST/EMI/Split) │ │ • Encrypted Vault + SSRF Guard       │
│ • Branded Quotation PDF (QT-...)    │ │ • Per-Tenant Bearer TenantApiKey     │
│ • Live Razorpay & Stripe Webhooks   │ │ • business://brain, schema, KPIs     │
│ • Immutable GST Tax Invoice (INV-)  │ │ • 12 Central Tools (Zero Duplication)│
│ • /go/{code} Smart OS Router        │ │ • 1-Click Claude/Codex/AGY Config    │
│ • Redis BroadcastOffer Claim-Lock   │ └──────────────────────────────────────┘
└─────────────────────────────────────┘
```

---

## Key Capabilities (Live in v1.0)

| Module | What It Does |
| :--- | :--- |
| **Dynamic Role Governance** | Superadmin public/private role templates, industry-specific default customer roles, strict `read`/`add`/`edit`/`delete` separation, and role-aware public password + OTP login. |
| **Universal Catalog, Rules & Math** | Single multi-tenant `CatalogItem`, `BusinessRule`, and `LeadRecord` backbone across 8 pluggable Python Domain Adapters (`general`, `commerce`, `app_sell`, `cab`, `clinic`, `b2b_service`, `finance`, `real_estate`). Exact Python math for CGST/SGST/IGST, EMI, and commission splits. |
| **Quotation-to-Cash & GST Invoices** | Versioned numbered Quotations (`QT-YYYYMM-SEQ`) + Branded PDFs + Live Razorpay/Stripe Payment Links → idempotent webhook settlement auto-closes `LeadRecord` (`closed_won`), deducts stock, emails immutable GST Tax Invoice (`INV-YYYYMM-SEQ`) PDF, and exports GST CSV. |
| **Bounded AI Brain & Handoff** | 5 native commerce tools in central `unified_registry`, 6-level Truth Precedence, `<retrieved_data>` RAG prompt-injection fence, tool-call loop detection, pinned `AgentVersion`, and `POST /api/v1/conversations/{id}/resolve-handoff`. |
| **Growth, App Sell & Broadcast Lock** | Smart `GET /go/{code}` OS router (Android → Play Store, iOS → App Store, Web → `/chat/{slug}?campaign={code}`), 1-click Social Auto-Post (Facebook/Instagram/LinkedIn/X), Meta Lead Ads webhook + 3-day feedback, and Redis `SET NX EX 120` atomic `BroadcastOffer` claim-lock (customer details masked until claim fee is paid). |
| **Universal MCP Server v2** | Standard JSON-RPC 2.0 endpoint `POST /mcp/v2` authenticated via per-tenant `Authorization: Bearer ag_mcp_live_...`, exposing `business://brain`, `business://records/schema`, `business://analytics/today`, and 12 live tools + 1-click Copy Config in Admin UI. |
| **Readiness Gate & 15-Scenario Lab** | Blocks unsafe agent activation (`409 Conflict`) until critical capabilities & all 15 automated regression scenarios pass; includes Unified Operations Timeline and 1-click immutable `AgentVersion` rollback. |

---

## Quick Start (Docker Compose)

```powershell
# 1. Copy environment template
Copy-Item .env.example .env

# 2. Build & start all services (PostgreSQL + pgvector, Redis, API, Workers, Admin UI, Public Chat, Mailpit)
docker compose up -d --build

# 3. Verify live health & Alembic migration head (0043_growth_broadcast_offers)
Invoke-RestMethod http://localhost:8000/health
docker compose exec -T agent-platform-api alembic current
```

### Live Local Endpoints
| Service | URL |
| :--- | :--- |
| **Admin Control Plane (`admin-ui`)** | `http://localhost:5173` |
| **Public Customer Chat (`public-chat-web`)** | `http://localhost:5174` |
| **Backend API & OpenAPI Docs (`agent-platform-api`)** | `http://localhost:8000/docs` |
| **Universal MCP v2 Endpoint (Claude / Codex / Antigravity)** | `http://localhost:8000/mcp/v2` |
| **Local Email Catcher (Mailpit)** | `http://localhost:8025` |

---

## Connecting Claude Desktop / Codex / Antigravity (MCP v2)

1. Open **Admin UI (`:5173`) → Catalog & Rules → Scoped MCP / API Keys**.
2. Generate a scoped key (`read`, `operator`, or `admin`) and click **Copy Claude / Codex / Antigravity Config**:

```json
{
  "mcpServers": {
    "agentos-business-brain": {
      "url": "http://localhost:8000/mcp/v2",
      "headers": {
        "Authorization": "Bearer ag_mcp_live_YOUR_SCOPED_KEY"
      }
    }
  }
}
```

---

## Running Tests & Quality Checks

```powershell
# Backend lint & full Phase 0–6 regression suite
cd projects\agent-platform-api
..\..\.venv\Scripts\ruff.exe check app tests
..\..\.venv\Scripts\python.exe -m pytest tests\test_phase96_dynamic_role_governance.py tests\test_phase97_core_commerce_catalog_rules.py tests\test_phase98_quotation_payment_invoice.py tests\test_phase99_bounded_brain_and_handoff_resume.py tests\test_phase100_growth_and_broadcast_claim.py tests\test_phase101_universal_mcp_v2.py tests\test_phase102_readiness_testlab_and_rollback.py -v

# Frontend TypeScript & Vite production builds
cd ..\admin-ui; npm.cmd run build
cd ..\public-chat-web; npm.cmd run build
```

---

## Repository Structure

```
universal-ai-agent-platform-starter/
├── PRODUCT_BLUEPRINT_AND_ROADMAP.md   # Complete v1.0 implementation & v2.0+ roadmap
├── README.md                          # Project overview & quick start
├── index.html                         # Interactive PWA Master Index
├── database-schema/
│   ├── SCHEMA_OVERVIEW.md             # 80-table PostgreSQL + RLS architecture guide
│   └── schema.sql                     # Fresh live PostgreSQL DDL dump (head 0043)
├── projects/
│   ├── agent-platform-api/            # FastAPI backend, Alembic (0001–0043), pytest
│   ├── admin-ui/                      # React + Vite Admin Control Plane (:5173)
│   ├── public-chat-web/               # React + Vite Public Customer Chat & Checkout (:5174)
│   ├── mcp-servers/                   # Standalone MCP Server (v2 integrated)
│   └── business-api/                  # Sample external business API for Swagger tests
├── docker-compose.yml                 # Local full-stack Docker orchestration
└── docker-compose.prod.yml            # Production compose template
```
