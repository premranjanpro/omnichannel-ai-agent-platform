# Platform Index & Detailed Visual Guide

This guide explains every module currently implemented in the **Omnichannel Enterprise AI Agent Platform**, how each subsystem works, where its code lives, and how to use it in the UI.

---

## Table of Contents
1. [Authentication, Multi-Tenancy & Superadmin Console](#1-authentication-multi-tenancy--superadmin-console)
2. [Dashboard, Incident Center & Admin Copilot](#2-dashboard-incident-center--admin-copilot)
3. [Dynamic Swagger-to-Tool Engine (Business APIs)](#3-dynamic-swagger-to-tool-engine-business-apis)
4. [Enterprise MCP Hub & Tool Federation](#4-enterprise-mcp-hub--tool-federation)
5. [Option C Agent Orchestration, Specialists & Run Replay](#5-option-c-agent-orchestration-specialists--run-replay)
6. [Visual Flow Builder & Resumable Workflows](#6-visual-flow-builder--resumable-workflows)
7. [Role-Scoped RAG Knowledge Base & Website Ingestion](#7-role-scoped-rag-knowledge-base--website-ingestion)
8. [Omnichannel Channels (WhatsApp, Voice/LiveKit, Public Chat) & Realtime Inbox](#8-omnichannel-channels-whatsapplivekit-public-chat--realtime-inbox)
9. [Reports, Traffic Inspection, Cost Ledger & GDPR Export/Delete](#9-reports-traffic-inspection-cost-ledger--gdpr-exportdelete)

---

## 1. Authentication, Multi-Tenancy & Superadmin Console

- **Backend**: `projects/agent-platform-api/app/auth/`, `projects/agent-platform-api/app/tenants/router.py`, `projects/agent-platform-api/app/admin/`
- **Frontend**: `projects/admin-ui/src/App.tsx`, `SuperadminQuotaModal.tsx`, `TeamPanel.tsx`
- **How it works**:
  - Workspaces are isolated by `tenant_id` across every database query, vault secret, tool, and conversation.
  - Platform Superadmins can inspect system health (Postgres, Redis, SMTP/Mailpit), apply tenant token/RPM quotas, and perform audited silent logins into any tenant workspace.
  - Role-Based Access Control (RBAC) controls per-menu and per-action permissions (`owner`, `admin`, `manager`, `operator`, `viewer`).

![Workspace Sign In & Create Tenant](screenshots/01-auth-workspace.jpg)

![Superadmin Console & Quota Management](screenshots/02-superadmin-console.jpg)

![Team & RBAC Permissions](screenshots/team-rbac.png)

---

## 2. Dashboard, Incident Center & Admin Copilot

- **Backend**: `app/incidents/service.py`, `app/incidents/router.py`, `app/tools/admin_copilot.py`, `app/billing_cost/ledger.py`
- **Frontend**: `DashboardPanel.tsx`, `IncidentCenterCard.tsx`, `CostSavingsPanel.tsx`, `AdminCopilotDrawer.tsx`
- **How it works**:
  - **Unified Deduplicated Incident Center**: LLM key/rate-limit errors (`429`/`401`/`403`), MCP server circuit-breaker opens, agent execution failures, RAG failures, and worker errors are deduplicated by fingerprint (`occurrence_count`) into `platform_incidents` and shown on the Dashboard with **Fix Now** and **Mark Resolved** actions. Resolving an incident clears it from the active dashboard.
  - **Model Routing & Cost Ledger**: Short queries route to Fast tier models while complex queries route to Deep tier models; savings and per-tier costs are tracked in `CostSavingsPanel.tsx`.
  - **Admin AI Copilot**: Built-in assistant (`POST /api/v1/tenants/me/admin-ai/chat`) to query live leads, analytics, and agent health.

![Admin Dashboard](screenshots/admin-dashboard.png)

![Admin AI Copilot](screenshots/admin-copilot.png)

---

## 3. Dynamic Swagger-to-Tool Engine (Business APIs)

- **Backend**:
  - `app/tools/openapi_importer.py` — OpenAPI 3.0/3.1 & Swagger 2.0 parser (JSON + YAML, `$ref`/`allOf`, `securitySchemes`, `diff_openapi_tools`)
  - `app/tools/executor.py` — `jsonschema` input validation, encrypted `SecretVaultEntry` auth injection, `Idempotency-Key` deduplication, transient retries, AI response field filtering, and error normalization
  - `app/tools/discovery.py` — `discover_relevant_tools` (Top-K ranking for 100–500+ tools) & `search_tools_catalog`
  - `app/tools/ssrf.py` — Private IP / localhost / cloud metadata (`169.254.169.254`) blocking + DNS resolution check
  - `app/tools/router.py` — Preview, selective import, credentials, diff, edit, sandbox test, approve, and execution logs
- **Frontend**: `BusinessApisPage.tsx`
- **6-Step Business Setup Flow**:
  1. **Connect API**: Paste Swagger/OpenAPI URL or upload a `.json` / `.yaml` / `.yml` file.
  2. **Import & Parse**: Auto-detects endpoints, parameters, request/response schemas, security schemes, and risk level (`read`, `write_confirm`, `sensitive`, `restricted`).
  3. **Configure Credentials**: Save encrypted `Bearer`, `API Key` (header or query), `Basic`, or `OAuth2` credentials in `SecretVaultEntry`.
  4. **Review, Edit & Test**: Edit AI-friendly descriptions, set confirmation gates (`requires_confirmation`), and run **Test API** in sandbox mode.
  5. **Version Diff**: Use **Check API Updates** (`diff-openapi`) to preview added/removed/breaking changes before touching production tools.
  6. **Publish & Discover**: Only approved, role-scoped tools are exposed to agents, and `discover_relevant_tools` passes only the top relevant tools per user message.

![Plugins & Role-Scoped Business APIs](screenshots/05-plugins-business-apis.jpg)

---

## 4. Enterprise MCP Hub & Tool Federation

- **Backend**: `app/mcp/client.py`, `app/mcp/hub.py`, `app/mcp/router.py`, `app/tools/unified_registry.py`
- **Frontend**: `McpHubCard.tsx` (embedded in `PluginsPage.tsx`)
- **Key Capabilities**:
  - **Multi-Transport**: `streamable_http`, legacy `sse`, and `stdio`.
  - **Separate Primitives**: Discovers and invokes **Tools**, **Resources** (`POST /api/v1/mcp/servers/{id}/resources/read`), and **Prompts** (`POST /api/v1/mcp/servers/{id}/prompts/render`) independently.
  - **Tool Federation**: `GET /api/v1/mcp/catalog` unifies tools across multiple MCP servers (e.g., Booking MCP + Payment MCP + Driver MCP) into one searchable catalog.
  - **Circuit Breaker & Governance**: Opens circuit after 3 consecutive failures, raises a deduplicated `PlatformIncident`, enforces per-tool permissions & confirmation gates, diffs schemas on refresh, and logs redacted call summaries in `mcp_execution_logs`.

---

## 5. Option C Agent Orchestration, Specialists & Run Replay

- **Backend**: `app/orchestration/planner.py`, `app/orchestration/router.py`, `app/orchestration/runtime.py`, `app/delegation/broker.py`, `app/heartbeats/service.py`
- **Frontend**: `AgentsPage.tsx`, `RunReplayPanel.tsx` (inside `ReportsPanel.tsx`)
- **How it works**:
  - **Dynamic Planner**: `create_dynamic_plan_from_tools` builds an `ExecutionPlan` with dependencies, `parallel_group`s, confirmation gates, verification tools, and compensation policies.
  - **Tool-Enabled Specialist Delegation**: `delegate_task_to_specialist` runs specialist agents with their own role-scoped tools, budgets, and depth limits.
  - **Durable Checkpoints**: Every step is saved in PostgreSQL (`agent_execution_runs` & `agent_execution_steps`: `PENDING → RUNNING → WAITING_APPROVAL → COMPLETED / FAILED / COMPENSATED`).
  - **Verification & Compensation**: Verifies critical mutations (e.g., `get_booking_status`) and applies safe compensation (e.g., `booking_kept_pending_payment`) instead of blindly deleting bookings on downstream payment errors.
  - **Agent Run Replay**: `GET /api/v1/orchestration/runs/{id}/replay` renders the chronological timeline with sensitive keys (`token`, `password`, `secret`, `api_key`, `otp`, `cvv`) redacted.
  - **Heartbeats & Routines**: Agents can run on optional heartbeat timers (`5m`–`60m`), recurring `AgentRoutine`s, or HMAC-signed external webhooks (OpenClaw), while `@mention` alone never wakes an agent.

---

## 6. Visual Flow Builder & Resumable Workflows

- **Backend**: `app/workflows/flow_engine.py`, `app/workflows/conversational_flow.py`, `app/workflows/router.py`
- **Frontend**: `FlowBuilder.tsx`
- **How it works**:
  - Drag-and-drop `@xyflow/react` canvas supporting `trigger`, `ask_input`, `ai_reply`, `condition`, `call_tool`, and `approval_action` nodes.
  - Supports `{{variable}}` and `{{last_tool_result.field}}` interpolation, per-step persistence, deterministic `Idempotency-Key` per `(run_id, node_id)`, and `POST /api/v1/workflows/runs/{run_id}/resume` to resume from failed or `waiting_approval` checkpoints.

![Visual Flow Builder](screenshots/04-flow-builder.jpg)

---

## 7. Role-Scoped RAG Knowledge Base & Website Ingestion

- **Backend**: `app/rag/extractor.py`, `app/rag/chunker.py`, `app/rag/ingestion.py`, `app/rag/retriever.py`, `app/rag/pipeline.py`, `app/rag/router.py`
- **Frontend**: `RagPanel.tsx`
- **How it works**:
  - Ingests **PDF, DOCX, TXT, MD, CSV, JSON**, and **public website URLs** (`POST /api/v1/knowledge-bases/{id}/ingest-url` with SSRF validation).
  - Knowledge Bases are scoped by `audience_role` (`all`, `customer`, `associate`, `driver`, etc.) so internal SOPs never leak to external customers.
  - `run_rag_pipeline` performs conversational query rewriting, hybrid retrieval, confidence gating, and inline source citations.

![Role-Scoped RAG Knowledge Base](screenshots/03-rag-knowledge.jpg)

---

## 8. Omnichannel Channels (WhatsApp, Voice/LiveKit, Public Chat) & Realtime Inbox

- **Backend**:
  - `app/channels/whatsapp/router.py` — Meta signature verification (`X-Hub-Signature-256`), `wamid` deduplication (`_claim_wamid`), audio voice-note STT, and template messaging
  - `app/channels/voice/router.py` — LiveKit/SIP call lifecycle, `X-Voice-Secret` / `X-Voice-Signature` webhook auth, and dynamic per-tenant `stt_provider`, `tts_provider`, `voice_id`
  - `app/channels/public/` — Customer-facing web chat API
  - `app/realtime/ws_manager.py` & `app/realtime/router.py` — WebSocket hub with monotonic `seq`, `delivery_status`, 200-event replay buffer, and `GET /api/v1/realtime/events?after_seq=`
- **Frontend**: `WhatsAppPanel.tsx`, `VoicePanel.tsx`, `LiveInbox.tsx`, `projects/public-chat-web/`

![Public Web Chat](screenshots/public-chat-puruva.png)

![Rich UI Chat Blocks](screenshots/public-chat-rich-ui.png)

---

## 9. Reports, Traffic Inspection, Cost Ledger & GDPR Export/Delete

- **Backend**: `app/admin/`, `app/tenants/router.py` (`/me/export`, `/me/data`), `app/billing_cost/ledger.py`
- **Frontend**: `ReportsPanel.tsx`, `AuditTrailPanel.tsx`, `RunReplayPanel.tsx`
- **How it works**:
  - Inspect API request/response traffic with masked sensitive fields, login logs, and audit logs.
  - Export workspace data (`GET /api/v1/tenants/me/export`) without secrets, or run owner-confirmed GDPR data deletion (`DELETE /api/v1/tenants/me/data?confirm=DELETE`).

![API Traffic & Reports](screenshots/06-reports-traffic.jpg)
