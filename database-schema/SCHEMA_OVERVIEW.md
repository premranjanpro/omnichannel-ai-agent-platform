# Database Schema Reference (PostgreSQL 16 + pgvector)

> **Alembic Head:** `0036_conversation_feedback` · **Total Tables:** `67` · **RLS-Protected Tables:** `60`

- Full PostgreSQL DDL (tables, constraints, indexes, pgvector HNSW, and Row-Level Security policies): [`schema.sql`](./schema.sql)

## Quick Restore

```bash
psql -U ai_agent -d ai_agent_platform -f database-schema/schema.sql
```

## Schema Drift Classification (`alembic check`)

CI runs `python -m alembic check` as an advisory step (`continue-on-error: true`). All differences detected against fresh PostgreSQL 16 + `pgvector` fall into three intentional categories (zero missing tables or broken columns):

1. **`pgvector` custom column (`document_chunks.embedding_vec`)**: SQLAlchemy's default autogenerate inspector does not recognize the `vector(1536)` extension type (`SAWarning: Did not recognize type 'vector'`).
2. **Stricter PostgreSQL `NOT NULL` on legacy `tenant_id` columns**: Early SQL migrations (`0001`–`0012`) enforce `NOT NULL` on `tenant_id` in PostgreSQL for RLS isolation, whereas older ORM mappings retain `nullable=True` for SQLite test compatibility.
3. **Hand-named SQL indexes & HNSW/composite indexes**: Early migrations created short-named performance indexes (e.g., `ix_audit_logs_tenant_created`, `ix_tool_exec_tenant_created`, `ix_outbox_status_retry`, `ix_plink_short_code`, `ix_wallet_owner_id`) directly in SQL rather than via ORM `__table_args__`.

## Core Entity Relationships

```mermaid
erDiagram
    tenants ||--o{ tenant_memberships : has
    users ||--o{ tenant_memberships : joins
    tenants ||--o{ agents : owns
    agents ||--o{ conversations : handles
    conversations ||--o{ messages : contains
    conversations ||--o| conversation_feedback : rated_by
    tenants ||--o{ customer_profiles : tracks
    customer_profiles ||--o{ conversation_feedback : submits
    tenants ||--o{ knowledge_bases : owns
    knowledge_bases ||--o{ documents : contains
    documents ||--o{ document_chunks : splits_into
    tenants ||--o{ api_connections : connects
    api_connections ||--o{ api_tools : exposes
    tenants ||--o{ flows : defines
    flows ||--o{ flow_runs : executes
    tenants ||--o{ agent_execution_runs : orchestrates
    agent_execution_runs ||--o{ agent_execution_steps : runs
    tenants ||--o{ business_blueprints : compiles
    tenants ||--o{ setup_plans : versions
    tenants ||--o{ platform_incidents : monitors
    tenants ||--o{ knowledge_gaps : learns
```

## All Tables (67)

| # | Table | Columns | RLS Enabled | Key Columns |
| ---: | :--- | ---: | :---: | :--- |
| 1 | `agent_delegation_rules` | 8 | Yes | `id`, `tenant_id`, `source_agent_id`, `target_agent_id`, `task_trigger`, `max_depth`, ... |
| 2 | `agent_execution_runs` | 14 | Yes | `id`, `tenant_id`, `agent_id`, `conversation_id`, `channel`, `user_request`, ... |
| 3 | `agent_execution_steps` | 20 | Yes | `id`, `run_id`, `tenant_id`, `step_key`, `step_order`, `title`, ... |
| 4 | `agent_knowledge_bases` | 5 | Yes | `id`, `tenant_id`, `agent_id`, `knowledge_base_id`, `created_at` |
| 5 | `agent_routines` | 9 | Yes | `id`, `tenant_id`, `agent_id`, `name`, `interval_minutes`, `task_prompt`, ... |
| 6 | `agent_run_logs` | 10 | Yes | `id`, `agent_id`, `tenant_id`, `trigger_type`, `status`, `duration_ms`, ... |
| 7 | `agent_schedule_configs` | 28 | Yes | `id`, `agent_id`, `tenant_id`, `persona_tone`, `persona_goal`, `guardrails`, ... |
| 8 | `agent_tools` | 5 | Yes | `id`, `tenant_id`, `agent_id`, `tool_id`, `created_at` |
| 9 | `agents` | 20 | Yes | `id`, `tenant_id`, `name`, `slug`, `public_slug`, `industry`, ... |
| 10 | `ai_model_configs` | 13 | Yes | `id`, `tenant_id`, `display_name`, `provider`, `model_id`, `base_url`, ... |
| 11 | `alembic_version` | 1 | No | `version_num` |
| 12 | `api_connections` | 13 | Yes | `id`, `tenant_id`, `name`, `base_url`, `auth_type`, `auth_header_name`, ... |
| 13 | `api_request_logs` | 12 | Yes | `id`, `tenant_id`, `actor_user_id`, `actor_email`, `method`, `path`, ... |
| 14 | `api_tools` | 25 | Yes | `id`, `tenant_id`, `connection_id`, `name`, `description`, `http_method`, ... |
| 15 | `approval_requests` | 15 | Yes | `id`, `tenant_id`, `agent_id`, `conversation_id`, `flow_run_id`, `action_type`, ... |
| 16 | `audit_logs` | 8 | Yes | `id`, `tenant_id`, `actor_user_id`, `action`, `target_type`, `target_id`, ... |
| 17 | `broadcast_campaigns` | 10 | Yes | `id`, `tenant_id`, `name`, `channel`, `template_id`, `recipients_json`, ... |
| 18 | `business_blueprints` | 9 | Yes | `id`, `tenant_id`, `version`, `source_json`, `blueprint_json`, `evidence_json`, ... |
| 19 | `capability_matrix` | 10 | Yes | `id`, `tenant_id`, `blueprint_id`, `capability_key`, `title`, `mode`, ... |
| 20 | `channel_outbox` | 12 | Yes | `id`, `tenant_id`, `channel`, `recipient`, `payload_json`, `status`, ... |
| 21 | `contacts` | 12 | Yes | `id`, `tenant_id`, `channel`, `external_id`, `display_name`, `phone_e164`, ... |
| 22 | `conversation_feedback` | 15 | Yes | `id`, `tenant_id`, `agent_id`, `conversation_id`, `customer_profile_id`, `external_user_id`, ... |
| 23 | `conversations` | 13 | Yes | `id`, `tenant_id`, `agent_id`, `channel`, `external_user_id`, `title`, ... |
| 24 | `cost_ledger_entries` | 18 | Yes | `id`, `tenant_id`, `agent_id`, `model_tier`, `model_id`, `input_tokens`, ... |
| 25 | `customer_profiles` | 16 | Yes | `id`, `tenant_id`, `external_user_id`, `channel`, `display_name`, `email`, ... |
| 26 | `document_chunks` | 14 | Yes | `id`, `tenant_id`, `knowledge_base_id`, `document_id`, `chunk_index`, `page_number`, ... |
| 27 | `documents` | 16 | Yes | `id`, `tenant_id`, `knowledge_base_id`, `filename`, `content_type`, `file_size_bytes`, ... |
| 28 | `email_drafts` | 11 | Yes | `id`, `tenant_id`, `agent_id`, `conversation_id`, `approval_request_id`, `to_email`, ... |
| 29 | `eval_suites` | 9 | Yes | `id`, `tenant_id`, `agent_id`, `name`, `test_cases_json`, `min_pass_rate`, ... |
| 30 | `flow_runs` | 10 | Yes | `id`, `tenant_id`, `flow_id`, `conversation_id`, `status`, `current_node_id`, ... |
| 31 | `flows` | 14 | Yes | `id`, `tenant_id`, `agent_id`, `name`, `description`, `nodes_json`, ... |
| 32 | `generated_files` | 6 | Yes | `id`, `tenant_id`, `filename`, `content_type`, `storage_path`, `created_at` |
| 33 | `ingestion_jobs` | 9 | Yes | `id`, `tenant_id`, `knowledge_base_id`, `document_id`, `status`, `chunks_created`, ... |
| 34 | `knowledge_bases` | 11 | Yes | `id`, `tenant_id`, `name`, `description`, `embedding_provider`, `embedding_model`, ... |
| 35 | `knowledge_gaps` | 13 | Yes | `id`, `tenant_id`, `question_text`, `normalized_key`, `occurrences`, `sample_conversation_ids_json`, ... |
| 36 | `lead_records` | 18 | Yes | `id`, `tenant_id`, `customer_profile_id`, `agent_id`, `conversation_id`, `customer_name`, ... |
| 37 | `login_logs` | 9 | Yes | `id`, `tenant_id`, `user_id`, `email`, `ip_address`, `user_agent`, ... |
| 38 | `mcp_connections` | 20 | Yes | `id`, `tenant_id`, `name`, `transport_type`, `server_url`, `allow_private_network`, ... |
| 39 | `mcp_execution_logs` | 12 | Yes | `id`, `tenant_id`, `connection_id`, `kind`, `target_name`, `input_summary`, ... |
| 40 | `messages` | 13 | Yes | `id`, `tenant_id`, `conversation_id`, `role`, `content`, `provider`, ... |
| 41 | `payment_gateway_configs` | 10 | Yes | `id`, `scope`, `tenant_id`, `provider`, `display_name`, `mode`, ... |
| 42 | `payment_links` | 19 | Yes | `id`, `short_code`, `scope`, `tenant_id`, `purpose`, `entity_type`, ... |
| 43 | `payment_transactions` | 13 | No | `id`, `payment_link_id`, `gateway_config_id`, `provider`, `mode`, `provider_order_id`, ... |
| 44 | `platform_default_configs` | 13 | No | `id`, `key`, `plan`, `is_unlimited`, `monthly_token_limit`, `daily_token_limit`, ... |
| 45 | `platform_incidents` | 20 | Yes | `id`, `tenant_id`, `source`, `severity`, `fingerprint`, `title`, ... |
| 46 | `secret_vault_entries` | 7 | Yes | `id`, `tenant_id`, `scope`, `name`, `encrypted_blob`, `created_at`, ... |
| 47 | `setup_actions` | 25 | Yes | `id`, `tenant_id`, `plan_id`, `key`, `type`, `layer`, ... |
| 48 | `setup_plans` | 11 | Yes | `id`, `tenant_id`, `blueprint_id`, `version`, `parent_plan_id`, `base_blueprint_version`, ... |
| 49 | `setup_questions` | 13 | Yes | `id`, `tenant_id`, `plan_id`, `key`, `kind`, `text`, ... |
| 50 | `tenant_control_configs` | 10 | Yes | `id`, `tenant_id`, `is_unlimited`, `daily_token_limit`, `max_agents`, `max_knowledge_bases`, ... |
| 51 | `tenant_memberships` | 7 | Yes | `id`, `tenant_id`, `user_id`, `role`, `created_at`, `allowed_menus_json`, ... |
| 52 | `tenant_plugins` | 7 | Yes | `id`, `tenant_id`, `plugin_id`, `is_enabled`, `config_json`, `vault_entry_id`, ... |
| 53 | `tenant_roles` | 7 | Yes | `id`, `tenant_id`, `role_key`, `display_name`, `industry`, `description`, ... |
| 54 | `tenant_setup_locks` | 5 | Yes | `tenant_id`, `plan_id`, `holder`, `lease_expires_at`, `acquired_at` |
| 55 | `tenant_usage_quotas` | 9 | Yes | `id`, `tenant_id`, `plan`, `monthly_token_limit`, `tokens_used`, `voice_minutes_limit`, ... |
| 56 | `tenants` | 23 | No | `id`, `name`, `slug`, `status`, `plan`, `created_at`, ... |
| 57 | `tool_executions` | 13 | Yes | `id`, `tenant_id`, `agent_id`, `conversation_id`, `tool_id`, `tool_name`, ... |
| 58 | `tool_idempotency_records` | 11 | Yes | `id`, `tenant_id`, `tool_id`, `idempotency_key`, `request_hash`, `status`, ... |
| 59 | `users` | 12 | No | `id`, `email`, `password_hash`, `full_name`, `is_active`, `is_superadmin`, ... |
| 60 | `voice_call_events` | 8 | No | `id`, `tenant_id`, `call_id`, `event_type`, `speaker`, `transcript`, ... |
| 61 | `voice_calls` | 14 | Yes | `id`, `tenant_id`, `voice_channel_id`, `agent_id`, `conversation_id`, `room_name`, ... |
| 62 | `voice_channels` | 14 | Yes | `id`, `tenant_id`, `agent_id`, `provider`, `livekit_url`, `sip_trunk_uri`, ... |
| 63 | `wallet_accounts` | 7 | Yes | `id`, `tenant_id`, `owner_type`, `owner_id`, `currency`, `balance_minor`, ... |
| 64 | `wallet_ledger` | 8 | No | `id`, `wallet_id`, `entry_type`, `amount_minor`, `purpose`, `reference_id`, ... |
| 65 | `whatsapp_channels` | 11 | Yes | `id`, `tenant_id`, `agent_id`, `waba_id`, `phone_number_id`, `display_phone_number`, ... |
| 66 | `whatsapp_sessions` | 6 | Yes | `id`, `tenant_id`, `channel_id`, `customer_wa_id`, `last_inbound_at`, `last_outbound_at` |
| 67 | `whatsapp_templates` | 11 | Yes | `id`, `tenant_id`, `channel_id`, `name`, `category`, `language`, ... |
