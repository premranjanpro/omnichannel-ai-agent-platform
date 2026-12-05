# 02. Database Schema & Models

All SQLAlchemy 2.0 async models live in `projects/agent-platform-api/app/database/models.py`.

## Core Multi-Tenant & Auth Tables
- `tenants`: Workspace metadata (`id`, `name`, `slug`, `status`, `plan`, `branding_json`, `ip_policy_json`).
- `users`, `tenant_memberships`: User accounts, RBAC role (`owner`, `admin`, `manager`, `operator`, `viewer`), `allowed_menus_json`, `menu_permissions_json`.
- `secret_vault_entries`: Encrypted per-tenant secrets (`scope`, `name`, `encrypted_blob` using Fernet).

## Dynamic Tools & MCP Hub Tables
- `api_connections`: Tenant external API base URLs, `auth_type`, `auth_header_name`, `auth_in`, `vault_entry_id`, `spec_version`, `security_schemes_json`, `allow_private_network`.
- `api_tools`: Imported/approved endpoints (`name`, `http_method`, `path`, `parameters_schema`, `risk_level`, `requires_confirmation`, `status`, `audience_role`, `response_mapping_json`, `example_input_json`, `example_output_json`, `version`).
- `tool_executions`: Audit trail of every API tool call (`status`, `arguments_json`, `response_summary`, `latency_ms`).
- `mcp_connections`: Tenant MCP servers (`transport_type`, `server_url`, `vault_entry_id`, `discovered_tools_json`, `discovered_resources_json`, `discovered_prompts_json`, `tool_policies_json`, `health_status`, `circuit_state`, `consecutive_failures`, `avg_latency_ms`, `schema_version`).
- `mcp_execution_logs`: Redacted MCP tool/resource/prompt execution logs (`kind`, `target_name`, `input_summary`, `output_summary`, `latency_ms`, `status`).

## Agents, Orchestration & Workflows Tables
- `agents`, `agent_schedule_configs`, `agent_routines`, `agent_delegation_rules`: Agent definitions, Fast/Deep model tiers, heartbeat intervals, external webhook runners (OpenClaw), and delegation boundaries.
- `agent_execution_runs`, `agent_execution_steps`: Durable Option C checkpoints (`PENDING → RUNNING → WAITING_APPROVAL → COMPLETED / FAILED / COMPENSATED`) for parallel execution, verification, compensation, and Run Replay.
- `flows`, `flow_runs`: Visual `@xyflow/react` workflow definitions and resumable run state (`current_node_id`, `state_json`, `steps_trace_json`).

## Omnichannel, RAG & Operations Tables
- `conversations`, `messages`, `customer_profiles`, `customer_memories`, `lead_records`.
- `whatsapp_channels`, `whatsapp_sessions`, `whatsapp_templates`, `voice_channels`, `voice_calls`.
- `knowledge_bases`, `documents`, `document_chunks`, `ingestion_jobs`.
- `platform_incidents`: Deduplicated live operational incidents (`source`, `fingerprint`, `occurrence_count`, `status`).
- `tenant_usage_quotas`, `tenant_control_configs`, `cost_ledger_entries`, `audit_logs`, `api_request_logs`.
