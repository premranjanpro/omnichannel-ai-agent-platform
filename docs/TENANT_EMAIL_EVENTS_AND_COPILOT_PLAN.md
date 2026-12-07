# Multi-Tenant Business Email, Event Notification Ownership & Admin Lead-Report Architecture Plan

> **Goal**: Replace global `.env` email defaults and ad-hoc Copilot keyword matching with a **multi-tenant, multi-industry Business Email + Event Ownership + Unified Lead Intelligence architecture** that works cleanly whether a tenant has:
> 1. Full external Business APIs that send their own emails,
> 2. External Business APIs that only update databases without sending emails, or
> 3. Zero Business APIs (RAG + Chat Lead Capture only).

---

## 1. Current State Audit (Observed in Codebase Today)

| Area | Current File | Current Behavior & Real Gaps |
| --- | --- | --- |
| **Platform Mailer** | `app/core/mailer.py`, `app/core/config.py` | Only reads global `.env` (`smtp_host`, `smtp_port`, `smtp_user`, `smtp_password`, `smtp_from="no-reply@agentos.local"`). When `smtp_host` is blank, `send_email()` appends to an in-memory `sent_outbox` (`"logged_local"`). **No per-tenant sender domain, credentials, or reply-to.** |
| **Approval Email Service** | `app/email/service.py` | Supports SHA-256 `payload_hash` + `ApprovalRequest` + `EmailDraft`, but `default_smtp_sender()` defaults to `smtp_host="localhost", smtp_port=1025, from_email="noreply@local.test"` with no tenant config/Vault lookup. |
| **Gmail Plugin** | `app/plugins/builtin/gmail.py` | Per-tenant Gmail OAuth REST plugin (`send_gmail`, `create_gmail_draft`), but requires Google OAuth tokens; most SMB/enterprise businesses use Zoho, M365, Google Workspace SMTP, cPanel SMTP, Resend, SendGrid, or SES. |
| **Tool Allowlist Filtering** | `app/tools/unified_registry.py` (line 271) | When `AgentScheduleConfig.allowed_tool_names_json` is populated (e.g. OpenAPI-bound agents), `respect_agent_allowlist` filters out `LIFECYCLE_TOOL_SPECS` and email plugins unless explicitly listed. |
| **RAG-Only Booking/Lead Tools** | `app/tools/lifecycle_tools.py` | `book_appointment_or_service` writes a `LeadRecord` row (`status="scheduled"`), **sends zero emails** to the customer or tenant team, and returns a short ID. |
| **API Tool Notification Blindness** | `app/database/models.py` (`ApiTool.event_hooks_json`) | `event_hooks_json` exists on `ApiTool` but is unused at runtime. Agents do not know if calling `POST /bookings` already triggered a backend email (risking duplicate emails or missed emails). |
| **Admin Copilot & Hot Leads** | `app/autopilot/copilot.py`, `app/tools/admin_copilot.py` | **3 critical gaps**: (a) `"mail" in low and "hot" in low` triggers `bulk_email_leads` which emails **the leads themselves** instead of emailing the Admin when asked *"mujhe mail krdo"*; (b) only reads `LeadRecord` in Postgres and never queries external CRM Business APIs; (c) ignores `actor_user.email` and uses UTC midnight instead of `tenant.timezone`. |

---

## 2. Pillar 1 — Per-Tenant Business Email Setup (`TenantEmailConfig`)

Every tenant chooses **one of 4 zero-friction to enterprise transport modes**, stored in PostgreSQL (`tenant_email_configs`) with credentials encrypted in `SecretVaultEntry`:

| Transport Mode | When Used | Who Authenticates | Sender Identity (`From` / `Reply-To`) |
| --- | --- | --- | --- |
| **`platform_relay`** *(Default Day-0)* | Tenant has not configured SMTP/API yet | Platform SES / Postmark / Mailpit in dev | `From: "{tenant.name} via AgentOS" <notifications@platform-domain>` <br> `Reply-To: tenant_owner_email` |
| **`custom_smtp`** *(Most common SMB)* | Business uses Zoho Mail, Google Workspace SMTP, Microsoft 365, cPanel/Hostinger | Tenant Vault (`smtp_host`, `smtp_port`, `username`, encrypted `password`, `use_tls`) | `From: "{from_name}" <bookings@clientdomain.com>` |
| **`api_provider`** *(High deliverability)* | Tenant uses Resend, SendGrid, AWS SES, or Postmark | Tenant Vault API Key + verified domain status | `From: "{from_name}" <noreply@clientdomain.com>` |
| **`gmail_oauth`** | Existing Gmail plugin connection | Tenant's connected `gmail` `TenantPlugin` OAuth vault entry | Tenant's Google account |

### Key Schema Additions
1. **`TenantEmailConfig`** (`tenant_id` unique):
   - `mode`: `"platform_relay" | "custom_smtp" | "api_provider" | "gmail_oauth"`
   - `provider_name`: `"smtp" | "resend" | "sendgrid" | "ses" | "gmail" | "mailpit"`
   - `from_name`, `from_email`, `reply_to_email`
   - `admin_alert_emails_json`: `list[str]` (fallback/CC team recipients for escalations, new RAG bookings, & digests)
   - `vault_entry_id`: FK -> `secret_vault_entries.id`
   - `smtp_host`, `smtp_port`, `use_tls`
   - `verification_status`: `"unverified" | "test_passed" | "domain_verified"`
   - `fallback_to_platform_relay`: `bool = True` (if tenant SMTP fails/expires, optionally fall back + log `PlatformIncident` so customer never misses a confirmation!)
2. **`EmailDeliveryLog`** (immutable audit per send):
   - `tenant_id`, `conversation_id`, `event_type`, `recipient_email`, `recipient_role` (`customer|admin|team`), `subject`, `transport_used`, `status` (`sent|skipped_api_native|failed|queued_approval`), `idempotency_key` (unique per tenant), `error_detail`, `created_at`.

### Unified Runtime Service (`app/email/dispatcher.py`)
Single entry point used everywhere (`flow_engine`, `lifecycle_tools`, `copilot`, `approval execution`):
- `dispatch_tenant_email(db, tenant_id=..., to_email=..., subject=..., text_body=..., html_body=..., event_type=..., idempotency_key=..., require_approval=False)`
- Enforces idempotency, rate limit, Vault decryption, fallback, `EmailDeliveryLog`, and `PlatformIncident` reporting on auth/SMTP failures.

---

## 3. Pillar 2 — Industry-Agnostic Event & Notification Ownership Engine

Instead of hardcoding `"booking"` or `"cab"` or `"hospital"` `if/else` logic, model **Canonical Business Events** + **Notification Ownership** uniformly across every industry:

### A. Canonical Events (Works for All Industries)
| Canonical Event | Cab | Hospital | Shop / E-Commerce | School / RealEstate / Salon / Legal |
| --- | --- | --- | --- | --- |
| `booking.created` | Ride booked | OPD appointment booked | Service / pickup slot | Admission visit / Site visit / Salon slot / Consult |
| `booking.requested` *(RAG-only / no API)* | Ride inquiry logged | OPD request logged | Callback / custom order | Tour / callback / fee inquiry logged |
| `booking.cancelled` | Ride cancelled | Appointment cancelled | Order cancelled | Visit / slot cancelled |
| `booking.rescheduled` | Time changed | OPD slot changed | Delivery rescheduled | Visit rescheduled |
| `quote.estimated` | Fare quote | Package estimate | Bulk quote | Fee structure / EMI estimate |
| `invoice.ready` | GST ride invoice | Hospital bill | Tax invoice | Fee receipt |
| `lead.hot_captured` | Corporate fleet inquiry | Surgery / ICU inquiry | Bulk B2B order | High-budget buyer / admission lead |
| `admin.digest` | Daily ops summary | Claims/beds digest | Order summary | Daily hot leads digest |

### B. Notification Ownership Policy (Eliminating Duplicate & Missed Emails)
Stored on **`ApiTool.event_hooks_json`** (already exists on `ApiTool`!) and **`TenantEventPolicy`** table:

```json
{
  "emits_event": "booking.created",
  "notification_owner": "api_native | platform_on_success | platform_with_approval | disabled",
  "api_response_sent_flag_path": "email_sent",
  "customer_email_arg_path": "email",
  "notify_customer": true,
  "notify_admin": false
}
```

### C. Runtime Decision Matrix (User says: *"Mera booking bna ke email kar dena"*)

1. **Case 1 — Tenant HAS an approved Booking API & `notification_owner == "api_native"`**:
   - Agent collects required fields + passes customer's verified email (if the API accepts an email parameter) and calls the Business API (`POST /api/...`).
   - Business API executes and returns HTTP 200.
   - Dispatcher checks optional runtime override: if response explicitly contains `{"email_sent": false}` (or `notifications.email == false`), platform automatically triggers `platform_on_success` fallback! Otherwise, platform logs `EmailDeliveryLog(status="skipped_api_native")` -> **ZERO double emails**.
   - Agent accurately replies: *"Booking `CAB-2026-9005` confirmed! Our system has triggered your confirmation email to `aarav@swiftride.in`."*

2. **Case 2 — Tenant HAS a Booking API & `notification_owner == "platform_on_success"`** *(API only saves DB row, doesn't email)*:
   - Agent calls Business API (`POST /api/...`) -> succeeds (`200 OK`, returns `booking_id` / `appointment_id`).
   - Post-tool event hook runs `TenantEventDispatcher` for `booking.created` using `idempotency_key=f"{tenant_id}:booking.created:{reference_id}"`.
   - `TenantEmailConfig` sends a branded confirmation email directly to the user's verified `CustomerProfile.email` (or email stated in chat) AND optionally CCs `admin_alert_emails_json`.
   - Note: If the user has **no email on profile**, the agent asks once before emailing, or sends to the email they provided in that turn and updates `CustomerProfile.email`.

3. **Case 3 — Tenant is RAG-Only (No Booking API bound at all!)**:
   - Unified tool registry always exposes universal lifecycle tools (`capture_and_analyze_lead`, `record_service_request` — even when `allowed_tool_names_json` is restricted, lifecycle/notify capability is governed cleanly by a separate `enable_rag_capture: bool` flag instead of accidentally stripping it!).
   - Agent collects required details from KB rules (e.g. name, contact, service, preferred time) and calls `record_service_request`.
   - Backend saves structured `LeadRecord(intent_type="booking_request", status="pending_confirmation")` AND emits `booking.requested`:
     - **Email 1 (To Customer)**: *"We received your request (Ref #REQ-88A1). Our team will confirm your slot shortly."* (**Truthfulness rule**: NEVER claim a live ERP booking is finalized when running in RAG-only mode!)
     - **Email 2 (To Tenant Ops/Admin `admin_alert_emails_json`)**: *"New customer request #REQ-88A1 from Aarav (+919810000001) — action required."*

4. **Case 4 — API Returned Error / Timed Out (`4xx/5xx`)**:
   - **Never** send a "Booking Confirmed" email! Either trigger `booking.failed` recovery / human handoff or log a fallback callback request if user agrees.

---

## 4. Pillar 3 — Admin Query Architecture ("Aaj ka sara hot lead dikhao aur mujhe mail krdo")

### Sub-Problem 1: *"Admin ka email kounsa hai?"* (Identity & Security Resolution)
Never guess or rely on hardcoded emails:
1. **Path A — Admin UI Dashboard (`POST /api/v1/tenants/me/admin-ai/chat`)**:
   - Request is authenticated via Admin JWT (`AuthContext.user` + `require_permission("dashboard", "read")`).
   - Primary `"mujhe"` recipient = **`auth.user.email`** (verified tenant member email from `users` table).
   - Optional override: if `auth.user` explicitly asks *"send to sales@company.com"*, validate domain/allowlist (`TenantMembership` user emails + `TenantEmailConfig.admin_alert_emails_json`) before sending bulk PII!
2. **Path B — Public/Channel Admin Agent (`/chat/<admin-slug>`)**:
   - Require OTP-verified `CustomerProfile` with `audience_role == "admin"` (or linked `User.email`).
   - Recipient = verified `CustomerProfile.email` (or `TenantEmailConfig.admin_alert_emails_json`).
   - **Security Guard**: If an unverified or `"customer"` role user asks for hot leads or admin email digest, deny immediately (`403` / polite refusal).

### Sub-Problem 2: *"Hot lead kaha se search karega — API se ya Platform DB se?"* (`LeadSourceAdapter`)
Use a unified `LeadSourceAdapter` configured on `TenantControlConfig` / `CapabilityMatrix` (`lead_source_mode`: `"auto" | "external_api" | "platform_db" | "hybrid"`):

1. **Detect External CRM Lead Tools (`ApiTool` tagged `capability_group="crm_leads"` or `role="admin"` + lead query schema)**:
   - In **`external_api`** or **`hybrid`** mode: execute the tenant's approved CRM API tool (passing tenant-timezone date filters, e.g. `date_from = today 00:00 in tenant.timezone` converted to ISO/UTC!).
2. **Query Platform `LeadRecord` Table**:
   - Every customer chat automatically captures/updates `LeadRecord` via `capture_and_analyze_lead` (plus lightweight post-turn intent/score extraction when enabled so leads aren't missed even if the customer doesn't book!).
   - Fix existing UTC bug in `app/autopilot/copilot.py`: compute `"aaj"` / `"today"` using `ZoneInfo(tenant.timezone)` (e.g. `Asia/Kolkata`) converted to UTC bounds!
3. **In `hybrid` mode**:
   - Combine External CRM leads + unsynced Chat `LeadRecord`s, deduplicate by canonical last-10 phone digits or lowercase email, and mark `"Source: CRM API"` vs `"Source: AI Chat"`.

### Sub-Problem 3: Intent Disambiguation (*"Mujhe mail krdo"* vs *"Leads ko mail krdo"*)
Replace `copilot.py` string matching (`if "mail" in low and "hot" in low`) with **LLM Structured Tool Calling** backed by **3 strictly separated, typed Copilot tools**:

| Tool Name | Who Receives Email? | Approval / Confirmation Rule |
| --- | --- | --- |
| `query_tenant_leads(score="hot", date_scope="today", source="auto")` | *None (read-only)* | Runs immediately; renders KPI + Table UI blocks (`Name`, `Phone`, `Email`, `Intent`, `Summary`, `Source`, `Time`). |
| `email_admin_lead_digest(recipient_email, date_scope, score_filter)` | **Verified Admin (`auth.user.email`) ONLY** | Safe to run immediately when `"mujhe mail krdo"` is requested by the signed-in admin. Includes full summary + table + CSV attachment option. |
| `outreach_to_captured_leads(lead_ids, subject, body_template)` | **External Customers / Leads** | **Mandatory Preview + Confirmation (`ApprovalRequest` or explicit user confirm)** when `count > 1` or `require_human_approval_for_email=True` — **never** triggered by `"mujhe mail krdo"`! |

---

## 5. Phased Implementation Plan & Verification Checklist

### Phase A — Data Model, Vault & Email Setup UI
- Add `TenantEmailConfig` + `EmailDeliveryLog` models + Alembic migration `0039_tenant_email_and_events`.
- Add `/api/v1/tenants/me/email-config` (`GET`, `PUT`, `POST /test`) in `app/tenants/router.py` + Email Settings wizard card in `admin-ui` (`Platform Relay`, `Custom SMTP`, `Resend/SendGrid`, `Gmail OAuth`, plus `Admin Alert Emails`).
- Add `ApiTool.event_hooks_json` editor in Tool Governance UI (`notification_owner`: `api_native` vs `platform_on_success`).

### Phase B — Unified `EmailDispatcher` & Event Hooks
- Implement `app/email/dispatcher.py` supporting `platform_relay` (fallback to global SMTP/Mailpit), `custom_smtp`, `api_provider` (Resend/SendGrid HTTP), and `gmail_oauth`, with `EmailDeliveryLog` idempotency.
- Refactor `app/core/mailer.py`, `app/email/service.py`, `app/autonomous/executor.py`, and `app/workflows/flow_engine.py` to route via `dispatch_tenant_email`.
- Hook post-tool event notification into `app/orchestration/runtime.py` (`api_native` dedup + `platform_on_success` confirmation send) and into `app/tools/lifecycle_tools.py` for RAG-only requests (`booking.requested` -> customer ack + admin alert).
- Fix `app/tools/unified_registry.py` so `builtin_lifecycle` + notification tools obey a tenant-level RAG fallback toggle rather than being silently hidden by OpenAPI `allowed_tool_names_json`.

### Phase C — Copilot v3 (Admin Identity + Unified Lead Adapter + Timezone Fix)
- Upgrade `app/autopilot/copilot.py` (`run_admin_copilot_v2`) to:
  - Accept `actor_email` + `tenant.timezone` (query `"today"` in local timezone!).
  - Use LLM tool calling with `query_tenant_leads`, `email_admin_lead_digest`, and approval-gated `outreach_to_captured_leads` so `"mujhe mail krdo"` **only** emails the admin, never the customers.
  - Connect `LeadSourceAdapter` (`external_api` -> `platform_db` -> `hybrid`).

### Phase D — Automated Test Coverage
1. **Zero Duplicate Email Test**: `ApiTool` with `notification_owner="api_native"` -> Business API called, `EmailDeliveryLog.status == "skipped_api_native"`, 0 platform emails sent.
2. **Platform Fallback Email Test**: `ApiTool` with `notification_owner="platform_on_success"` (or `api_native` returning `{"email_sent": false}`) -> exactly 1 email sent via `TenantEmailConfig` + idempotent on retry.
3. **RAG-Only Tenant Booking Test**: Tenant with 0 API connections receives *"Book me a demo for tomorrow 11am and email me"* -> `LeadRecord` saved, honest ack email sent to customer + alert email sent to `admin_alert_emails_json`.
4. **Admin Copilot Disambiguation & Source Test**:
   - *"Aaj ke hot leads dikhao aur mujhe mail krdo"* -> emails ONLY `auth.user.email` with `tenant.timezone` today's leads (0 emails sent to leads), tested across both `platform_db` mode and mocked external CRM `ApiTool` mode!
