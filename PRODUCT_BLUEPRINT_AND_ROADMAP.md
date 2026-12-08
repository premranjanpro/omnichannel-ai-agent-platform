# Universal AI Agent, Commerce & Growth Platform — Master Blueprint & Roadmap

> **Single Source of Truth** covering everything **Built & Live Today (v1.0 — Phases 0–6)** and the **Future Expansion Roadmap (v2.0+)**.

---

## 1. Product Vision & Core Architecture

A **Multi-Tenant, Multi-Industry AI Commerce, Operations, Growth & MCP Platform** where any business (E-Commerce, Mobile App Sell, Cab/Mobility, Clinic/Hospital, B2B Services, Finance/Loans, Real Estate, Support) launches an autonomous AI operator in minutes — **without per-industry SQL tables or custom backend code**.

### Architectural Pillars
1. **Common Multi-Tenant Core Tables + PostgreSQL RLS**: Every industry shares 8 universal commerce & growth tables (`catalog_items`, `business_rules`, `lead_records`, `quotations`, `quotation_line_items`, `business_invoices`, `growth_campaign_links`, `broadcast_offers`) isolated by strict PostgreSQL Row-Level Security (`app.current_tenant_id`).
2. **Lightweight Python Domain Adapters (`app/domains/registry.py`)**: 8 pluggable adapters (`general`, `commerce`, `app_sell`, `cab`, `clinic`, `b2b_service`, `finance`, `real_estate`) define required slots, validation, and quote templates dynamically.
3. **Deterministic Engine First, LLM Second**: Pricing, GST (CGST/SGST vs IGST), EMI, commission splits, discount caps, and serviceability are computed in deterministic Python (`app/commerce/rules_engine.py`) — the LLM never hallucinates prices or taxes.
4. **Universal Self-Describing MCP v2 (`/mcp/v2`)**: Any external AI client (**Claude Desktop, Codex, Cursor, Antigravity, or remote A2A agent**) connects with a single scoped Bearer `TenantApiKey` (`ag_mcp_live_...`), reads `business://brain`, and operates the exact same central engine.

---

## 2. What Is Built & Live Today (Completed v1.0)

### A. Multi-Tenant & Multi-Industry Dynamic Role Governance (`Migration 0040`)
- **Superadmin Public/Private Role Templates**: Global role templates carry `template_public` (`true` = visible to tenants, `false` = private/platform-only).
- **Industry Default Public Roles**: Each tenant automatically receives an industry-tailored default customer role (e.g., *Passenger*, *Patient*, *Shopper*, *Student*, *Buyer*) that chat signups inherit automatically, while tenant admins can rename and tune limits.
- **Strict Action Separation & Guardrails**: Separate `read` / `add` / `edit` / `delete` permissions (`app/core/rbac.py`), blocking public/customer roles from RAG mutation, record deletion, or unauthorized tool execution.
- **Public Role-Aware Password + OTP Login**: `POST /api/v1/public/auth/{slug}/login` and OTP verification apply the user's assigned tenant role and limits inside public chat.

### B. Universal Catalog, Business Rules, Math Engine & Scoped API Keys (`Phase 1 — Migration 0041`)
- **Unified `CatalogItem` & `BusinessRule` Store**: Products, apps, subscriptions, services, rate cards, and packages with SKU, HSN/SAC, tax bps, stock tracking, and 1-click starter packs.
- **Deterministic Rules & Math (`app/commerce/rules_engine.py`)**:
  - Serviceability / city allow-lists & block-lists
  - Bulk discounts & `max_negotiable_discount` human-approval cap
  - Advance payment policies
  - Exact GST breakup (intra-state CGST+SGST vs inter-state IGST), reducing-balance EMI, and partner commission splits
- **Immutable `AgentVersion` & Scoped `TenantApiKey`**: Versioned agent snapshots (`draft` / `tested` / `active` / `archived` / `rolled_back`) and SHA-256 hashed scoped API keys (`read` / `operator` / `admin`).
- **Admin UI**: `CatalogRulesPanel.tsx` for managing Catalog, Rules, Quotations, Tax Invoices, Math/Rule Tester, and MCP API Keys.

### C. Universal Quotation-to-Cash, Branded PDFs & Immutable GST Tax Invoices (`Phase 2 — Migration 0042`)
- **Numbered Quotations (`QT-YYYYMM-SEQ`)**: Normalized `Quotation` + `QuotationLineItem` with version revisions (`v1 -> v2`), expiry tracking, and automatic `ApprovalRequest` creation if requested discount exceeds the tenant's rule cap.
- **Branded PDFs (`app/commerce/pdf_renderer.py`)**: Generates downloadable Quotation PDFs and Tax Invoice PDFs stored via `GeneratedFile` with 24-hour signed download URLs.
- **Live Payment Gateways & Idempotent Webhook Settlement (`app/payments/adapters.py`, `app/payments/router.py`)**:
  - Live Razorpay Payment Links & Stripe Checkout Sessions APIs (with safe test/mock mode).
  - Signed webhook settlement (`payment.captured` / `checkout.session.completed`) idempotently marks `PaymentLink` paid, transitions `Quotation -> paid`, closes `LeadRecord -> closed_won`, deducts tracked `CatalogItem.stock_qty`, issues an immutable **`BusinessInvoice` (`INV-YYYYMM-SEQ`)** + PDF, emails the buyer via `TenantEmailConfig`, and exports GST CSV (`/api/v1/commerce/invoices/export/gst-csv`).
- **Public Chat Cards**: Interactive Official Quotation Card (Accept & Pay + Download Quote PDF) and Tax Invoice Receipt Card directly in `public-chat-web`.

### D. Advanced Bounded AI Brain & Handoff Recovery (`Phase 3`)
- **5 Native Deterministic Brain Tools (`app/tools/commerce_tools.py`)**: `search_catalog_and_compare`, `check_business_rule`, `calculate_math`, `create_and_send_quotation`, `query_business_records` — auto-wired into `unified_registry.py` with full audit trail.
- **6-Level Truth Precedence & RAG Prompt-Injection Fence (`app/orchestration/context.py`)**: Strict conflict hierarchy (RBAC → Business Rules → Live Tool Output → CRM State → Fenced `<retrieved_data>` RAG → History) preventing prompt injection from uploaded documents.
- **Bounded Tool Loop & Pinned `AgentVersion` (`app/orchestration/runtime.py`)**: Loads active pinned `AgentVersion` snapshot and blocks repeated identical tool-call loops (`seen_tool_signatures`).
- **Human Handoff Resolve & Resume (`app/orchestration/handoff.py`)**: `POST /api/v1/conversations/{id}/resolve-handoff` writes a `[Human Resolution Checkpoint]` and cleanly resumes AI execution.

### E. Product & App Selling Growth Engine + Two-Sided Broadcast Claim-Lock (`Phase 4 — Migration 0043`)
- **Smart OS Router (`GET /go/{short_code}`)**: Detects Android (`play_store_url`), iOS (`app_store_url`), or Web/Desktop (`/chat/{slug}?campaign={code}` direct to AI checkout) with full click/OS/lead/conversion/revenue funnel attribution.
- **1-Click Social Auto-Poster**: Connects Facebook Page, Instagram Business, LinkedIn, and X/Twitter (`SocialChannelConfig`, tokens encrypted in `SecretVaultEntry`) and publishes AI-composed post copy + `/go/{code}` CTA links.
- **Meta Lead Ads & Social DM Webhook (`POST /api/v1/growth/webhooks/meta-leads/{tenant_slug}`)**: Captures ad leads into `LeadRecord`, queues instant follow-up in `ChannelOutbox`, and schedules 3-day post-delivery feedback.
- **Two-Sided `BroadcastOffer` Atomic Claim-Lock**: Redis `SET NX EX 120` atomic lock (with thread-safe fallback) ensures only 1 driver/partner wins a broadcast job (`409 Conflict` for concurrent contenders); customer contact remains strictly masked until the claim-fee `PaymentLink` webhook settles (`fee_paid`), unlocking full customer details and auto-expiring sibling offers.
- **UI**: `GrowthSocialPanel.tsx` in Admin UI + `?campaign={code}` promoted Product/App banner in Public Chat.

### F. Universal Self-Describing MCP Server v2 & A2A Interoperability (`Phase 5`)
- **Standard MCP JSON-RPC 2.0 Streamable HTTP (`POST /mcp/v2`)**: Per-tenant `Authorization: Bearer ag_mcp_live_...` auth with PostgreSQL RLS and `read` / `operator` / `admin` scope enforcement.
- **3 Self-Describing Resources**: `business://brain`, `business://records/schema`, `business://analytics/today`.
- **12 Universal Central Tools**: `search_knowledge`, `get_catalog_and_rules`, `calculate_math`, `query_records`, `upsert_record`, `create_and_send_quotation`, `create_payment_link`, `check_payment`, `get_invoice`, `execute_business_api`, `send_business_email`, `publish_social_campaign`.
- **1-Click Copy Config**: Ready-to-paste Claude Desktop / Codex / Antigravity `mcpServers` JSON button in Admin UI.

### G. Production Readiness Gate, 15-Scenario Test Lab & Operations Control (`Phase 6`)
- **Strict Readiness Gate (`GET /api/v1/readiness/agents/{id}` & `POST .../activate-gated`)**: Classifies `Ready & Tested`, `Missing Catalog/Rules`, `Missing Payment/Email`, `Missing API Integration`, `Needs Human Approval`, and blocks unsafe activation with `409 Conflict`.
- **15-Scenario Automated Test Lab (`POST .../test-lab/run`)**: Repeatable regression suite verifying catalog, GST, EMI, commission split, domain slot validation, rules, discount approval gate, RAG prompt-injection fence, Truth Precedence, loop guard, webhook idempotency, RBAC, handoff resume, version immutability, and MCP v2 scopes.
- **Unified Operations Timeline & 1-Click Version Rollback**: Single chronological trace (`Conversation -> AgentExecutionRun -> ToolExecution -> Quotation -> PaymentTransaction -> BusinessInvoice -> EmailDeliveryLog`) + 1-click rollback to any immutable `AgentVersion` snapshot (`ReadinessAndOpsPanel.tsx`).

### H. Modular Plug-and-Play Architecture & Autonomous Event Loops (Connected Brain v1.1)
- **Pluggable Brain, Tool-Selector & Event-Hook Registries (`app/orchestration/interfaces.py`)**: Swap or add new Agent Brains (`register_brain_engine`), custom Tool Selectors (`register_tool_selector`), or async Domain Event subscribers (`register_event_hook("payment.settled", ...)`) without touching routers, DB schemas, or MCP servers.
- **Structured Per-Conversation Working Memory (`app/orchestration/working_memory.py`)**: Persists `collected_slots`, `active_lead_id`, `active_quotation_id`, `active_quote_number`, and `campaign_code` across 15+ turns and injects them into any Brain's prompt.
- **Pluggable Workflow Action Registry (`app/workflows/action_registry.py`)**: Visual Flow Builder `call_tool` nodes natively execute `commerce:*` (Catalog, Rules, GST/EMI Math, Quotations), `growth:dispatch_broadcast`, `growth:publish_social`, OpenAPI tools, and federated External MCP tools.
- **MCP v2 Full Operational Control (15 Universal Tools)**: Added `trigger_workflow`, `dispatch_broadcast_offer`, and `resolve_handoff` alongside the 12 core commerce/API tools.
- **Autonomous Background Workers (`app/orchestration/autonomous_jobs.py`)**: Scheduler automatically reopens expired `BroadcastOffer` locks (`locked_pending_fee` → `sent`), queues idempotent 3-day post-delivery feedback & `follow_up_at` nudges into `ChannelOutbox`, and fires `on_payment_settled` tenant workflows.

### I. Omnichannel, Swagger Engine, RAG & Platform Operations (Core Foundation)
- **Dynamic Swagger/OpenAPI-to-Tool Engine**: URL/JSON/YAML import, encrypted vault auth, SSRF protection, top-K tool discovery, approval workflow.
- **Hybrid RAG Pipeline**: BM25 + pgvector semantic search, calibrated confidence gate, inline citations, role-scoped KBs.
- **Omnichannel**: Public Web Chat (`:5174`), WhatsApp Cloud API + Templates + Campaigns, LiveKit Voice AI, Live Inbox with Human Takeover, Smart Anti-Fatigue Post-Chat CSAT Feedback, AI Copilot Drawer, Self-Healing Incident Center, and Superadmin Console.

---

## 3. What To Add Next (Future Roadmap — v2.0+)

| Priority | Initiative | Scope & Commercial Value |
| :--- | :--- | :--- |
| **P1** | **Interactive OAuth2 Social Connect Flows** | Browser popup OAuth2 flows for Meta (Facebook/Instagram), LinkedIn, X/Twitter, and YouTube Shorts with automatic token refresh & scheduled post calendar. |
| **P1** | **Multi-Currency & International Tax (VAT / Sales Tax)** | Auto FX conversion, Stripe Connect / Razorpay Route split-settlement payouts to marketplace partners, and region-specific invoice templates (US/EU/UAE/India). |
| **P2** | **Live Voice Commerce & SIP Telephony Checkout** | Real-time voice quote readback + simultaneous WhatsApp/SMS payment link delivery during an active LiveKit/SIP call. |
| **P2** | **Visual Flow-to-Commerce Trigger Builder** | Connect drag-and-drop Flow Builder nodes directly to `Quotation`, `BroadcastOffer`, `GrowthCampaignLink`, and 3-day automated feedback nudges. |
| **P3** | **Cohort Analytics, Attribution & Revenue Forecasting** | Campaign ROI dashboards, funnel drop-off heatmaps, LTV by channel, and automated weekly executive digest emails. |
| **P3** | **Enterprise Compliance Pack (SOC2 / GDPR / SSO)** | SAML/OIDC Enterprise SSO, automated PII anonymization/retention jobs, KMS-backed key rotation, and Terraform/Helm production deployment charts. |
