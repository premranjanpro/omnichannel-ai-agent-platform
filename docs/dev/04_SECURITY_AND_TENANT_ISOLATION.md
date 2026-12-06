# 04. Security & Tenant Isolation

## 1. Strict Tenant Isolation
- Every query filters by `tenant_id` from the authenticated `AuthContext` (`require_tenant`).
- Cross-tenant access to agents, tools, vault secrets, MCP connections, KBs, or conversations returns `404` / `403`.

## 2. Encrypted Credential Vault (`app/core/vault.py`)
- API keys, Bearer tokens, OAuth2 tokens, WhatsApp `app_secret`/`access_token`, LiveKit secrets, and MCP credentials are encrypted with Fernet (`encrypt_secret_dict` / `decrypt_secret_dict`) in `secret_vault_entries`.
- Secrets are decrypted only in-memory at execution time and are **never** returned in API responses or written to logs.
- **Production Note**: Override `jwt_secret_key` and `encryption_key` in `.env` before deploying.

## 3. SSRF Protection (`app/tools/ssrf.py`)
- Blocks `http://127.0.0.1`, `localhost`, `.local`, `.internal`, `169.254.169.254` (cloud metadata), and all private/loopback/link-local/reserved IPs.
- Performs DNS resolution (`socket.getaddrinfo`) to prevent DNS rebinding attacks.
- Outbound HTTP requests set `follow_redirects=False` to block redirect-based SSRF bypasses.

## 4. Webhook & External Runner Authentication
- **WhatsApp**: Verifies `X-Hub-Signature-256` against the tenant's encrypted `app_secret` + deduplicates `wamid`.
- **Voice**: Verifies `X-Voice-Secret`, `Authorization: Bearer ...`, or `X-Voice-Signature: sha256=...` HMAC.
- **OpenClaw External Runners**: Signs outbound webhook payloads with `X-AgentOS-Signature` HMAC-SHA256.

## 5. Execution Guardrails & Secret Redaction
- Sensitive tools (`requires_confirmation=True`) pause execution for explicit confirmation.
- `restricted` tools are excluded from public discovery and blocked from AI execution.
- `redact_sensitive()` masks `token`, `password`, `secret`, `api_key`, `authorization`, `otp`, and `cvv` in Run Replay and MCP logs.


---

## Nullable `tenant_id` & Intentional Global Record Exceptions

| Table | `tenant_id` Nullability | Reason & RLS Policy Behavior |
| :--- | :--- | :--- |
| `users` | Not tenant-owned (linked via `tenant_memberships`) | Platform identity; `is_superadmin` users can access cross-tenant only through explicit `set_tenant_rls_context(..., is_superadmin=True)` |
| `secret_vault_entries` | Nullable | `NULL` reserved for platform-wide LLM/SMTP defaults; tenant-scoped vault entries require `tenant_id = app.current_tenant_id` |
| `ai_model_configs` | Nullable | `NULL` represents platform Fast/Deep baseline models shared across tenants; tenant-custom models are strictly tenant-scoped |
| `audit_logs` & `api_request_logs` | Nullable | Platform-level auth/superadmin actions have `tenant_id = NULL`; tenant audit queries enforce strict `tenant_id` match |

---

## Complete Tenant-Owned Table Inventory (RLS Enforced via `0022` + `0024`)

| Category | Tables | `tenant_id` Policy |
| :--- | :--- | :--- |
| **Tenancy & RBAC** | `tenant_memberships`, `tenant_usage_quotas`, `tenant_control_configs`, `tenant_roles`, `login_logs` | `FORCE ROW LEVEL SECURITY` (`0022` / `0024`) |
| **Agents & Orchestration** | `agents`, `agent_schedule_configs`, `agent_routines`, `agent_delegation_rules`, `agent_execution_runs`, `agent_execution_steps`, `agent_run_logs`, `flows`, `flow_runs`, `approval_requests` | `FORCE ROW LEVEL SECURITY` (`0022` / `0024`) |
| **RAG & Knowledge** | `knowledge_bases`, `agent_knowledge_bases`, `documents`, `document_chunks`, `ingestion_jobs` | `FORCE ROW LEVEL SECURITY` (`0022` / `0024`) |
| **Conversations & CRM** | `conversations`, `messages`, `customer_profiles`, `customer_memories`, `lead_records`, `contacts`, `email_drafts`, `generated_files`, `broadcast_campaigns`, `eval_suites` | `FORCE ROW LEVEL SECURITY` (`0022` / `0024`) |
| **Tools & MCP** | `api_connections`, `api_tools`, `agent_tools`, `tool_executions`, `tool_idempotency_records`, `mcp_connections`, `mcp_execution_logs`, `tenant_plugins` | `FORCE ROW LEVEL SECURITY` (`0022` / `0024`) |
| **Channels & Outbox** | `whatsapp_channels`, `whatsapp_sessions`, `whatsapp_templates`, `voice_channels`, `voice_calls`, `channel_outbox` | `FORCE ROW LEVEL SECURITY` (`0022` / `0024`) |
| **Billing & Ops** | `cost_ledger_entries`, `payment_gateway_configs`, `wallet_accounts`, `wallet_ledger`, `payment_links`, `payment_transactions`, `platform_incidents` | `FORCE ROW LEVEL SECURITY` (`0022` / `0024`) |
| **Global Platform Tables** | `tenants`, `users`, `platform_default_configs` | Intentionally global (no `tenant_id`; guarded by `require_superadmin` / `require_tenant`) |
