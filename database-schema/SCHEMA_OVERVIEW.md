# PostgreSQL Database Schema Overview (`0043_growth_broadcast_offers`)

- **Engine**: PostgreSQL 16 + `pgvector` (HNSW semantic indexes) + **Row-Level Security (RLS)** on all tenant-scoped tables.
- **Full Live DDL Dump**: [schema.sql](schema.sql) (auto-dumped directly from the running PostgreSQL container at Alembic head `0043_growth_broadcast_offers` — **80 tables**).
- **RLS Isolation Policy**: Every request binds `SET LOCAL app.current_tenant_id = '<tenant_uuid>'` via `app/database/session.py`, ensuring database-level tenant isolation across API, background workers, and MCP v2.

---

## Core Table Groups

### 1. Identity, Multi-Tenancy & Dynamic Role Governance (`0001`–`0040`)
| Table | Purpose |
| :--- | :--- |
| `tenants` | Isolated tenant workspaces (`slug`, `plan`, `status`, branding, `custom_domain`). |
| `users`, `memberships` | Platform users, superadmins, and tenant staff memberships with granular menu permissions. |
| `tenant_roles` | Dynamic per-tenant & global staff/audience roles (`template_public`, `is_industry_default`, `industry`, `menu_permissions_json`, `limits_json`). |
| `tenant_control_configs`, `tenant_usage_quotas` | Per-tenant feature controls, daily/monthly token & API rate limits. |
| `secret_vault_entries` | AES-encrypted credentials for OpenAPI tools, payment gateways, email SMTP/API, and social OAuth tokens. |

### 2. Universal Commerce, Catalog, Rules & Versioning (`0041`)
| Table | Purpose |
| :--- | :--- |
| `catalog_items` | Industry-agnostic SKUs (products, apps, services, subscriptions, rate cards, packages) with price in minor units, `tax_rate_bps`, `hsn_sac_code`, `stock_qty`. |
| `business_rules` | Deterministic rules (`serviceability`, `bulk_discount`, `max_negotiable_discount`, `advance_policy`) evaluated in priority order. |
| `lead_records` | Unified common business record (`domain_adapter`, `workflow_stage`, `ai_score`, `quoted_total_minor`, `paid_minor`, `closed_at`, `metadata_json`) used across all industries. |
| `agent_versions` | Immutable versioned agent snapshots (`version`, `status`, `domain_adapter`, `spec_json` including `system_prompt` & `eval_summary`, `activated_at`). |
| `tenant_api_keys` | SHA-256 hashed scoped Bearer keys (`ag_mcp_live_...`) for MCP v2 and A2A integrations (`role_scope`, `scopes_json`, `last_used_at`). |

### 3. Quotation-to-Cash, Payments & GST Tax Invoices (`0042`)
| Table | Purpose |
| :--- | :--- |
| `quotations` | Versioned official quotes (`QT-YYYYMM-SEQ`, `version`, `superseded_by_id`, GST `tax_breakup_json`, `advance_due_minor`, `valid_until`, `pdf_file_id`). |
| `quotation_line_items` | Normalized itemized quote lines linked to `catalog_items`. |
| `business_invoices` | Immutable GST Tax Invoices & Receipts (`INV-YYYYMM-SEQ`, seller/buyer snapshots, CGST/SGST/IGST breakup, `paid_minor`, `balance_due_minor`, `pdf_file_id`). |
| `payment_gateway_configs`, `payment_links`, `payment_transactions` | Live Razorpay/Stripe gateway configs, dynamic `/pay/{short_code}` links, and idempotent webhook settlement ledger. |
| `wallet_accounts`, `wallet_ledger_entries` | Tenant & partner wallet balances and immutable credit/debit ledger. |

### 4. Growth, App Sell, Social & Two-Sided Broadcasts (`0043`)
| Table | Purpose |
| :--- | :--- |
| `social_channel_configs` | Connected Facebook Page, Instagram Business, LinkedIn, and X/Twitter accounts linked to `secret_vault_entries`. |
| `growth_campaign_links` | Smart `/go/{short_code}` OS router (`play_store_url`, `app_store_url`, `public_agent_slug`) + click/Android/iOS/Web/lead/conversion/revenue funnel counters. |
| `broadcast_offers` | Two-sided masked job/booking offers (`lead_record_id`, `claim_fee_minor`, `customer_payout_minor`, `lock_expires_at`, `status`, `unlocked_details_json`). |

### 5. AI Agents, Orchestration, RAG, Channels & Operations
| Table | Purpose |
| :--- | :--- |
| `agents`, `agent_schedule_configs`, `agent_routines`, `agent_execution_runs` | Agent definitions, background schedules, recurring routines, and execution traces. |
| `conversations`, `messages`, `conversation_feedback`, `customer_profiles` | Omnichannel sessions, message transcripts, anti-fatigue CSAT ratings, and returning customer profiles. |
| `knowledge_bases`, `documents`, `document_chunks` | Role-scoped RAG knowledge bases and `pgvector` embeddings. |
| `api_connections`, `api_tools`, `tool_executions`, `mcp_server_configs`, `installed_plugins` | Swagger/OpenAPI tools, MCP hub servers, plugin installs, and execution audit logs. |
| `flows`, `workflow_runs`, `workflow_step_runs`, `approval_requests` | Visual flow definitions, durable workflow checkpoints, and human-in-the-loop approvals. |
| `whatsapp_channels`, `whatsapp_templates`, `voice_channels`, `voice_calls`, `channel_outbox` | Omnichannel configs and transactional outbound retry queue. |
| `tenant_email_configs`, `email_delivery_logs`, `generated_files`, `audit_logs`, `api_request_logs` | Branded email delivery, signed PDF/CSV files, and full security/operations audit trails. |

---

## Refreshing the Schema Dump

Whenever a new Alembic migration is added, regenerate `database-schema/schema.sql` directly from Docker PostgreSQL:

```powershell
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --schema-only --no-owner --no-privileges' | Out-File -Encoding utf8 database-schema\schema.sql
```
