# Implementation Status & Future Roadmap

This document separates **completed**, **partial**, and **planned** items based on the current codebase.

---

## Completed

1. **Production Startup & Secret Validation**: `validate_production_settings` fails fast on weak/placeholder `JWT_SECRET_KEY`, `ENCRYPTION_KEY`, `SUPERADMIN_PASSWORD`, `DATABASE_URL`, and `DEV_OTP_BYPASS=true` in `APP_ENV=production`.
2. **One-Time Superadmin Bootstrap & TOTP MFA**: `POST /api/v1/auth/bootstrap-superadmin`, `POST /api/v1/auth/rotate-password`, `POST /api/v1/auth/mfa/setup`, and `POST /api/v1/auth/mfa/verify`.
3. **Key Versioning & Rotation Support**: `app/core/vault.py` supports versioned prefixes (`v1:`, `v2:`, ...) and `reencrypt_secret_dict` with `PREVIOUS_ENCRYPTION_KEY` fallback.
4. **PostgreSQL Strict RLS & Non-Superuser Role**: `0022_strict_postgres_rls.py` + `0024_rls_complete_and_auth_hardening.py` cover all tenant-scoped tables with `FORCE ROW LEVEL SECURITY`; `docker/postgres/init.sql` creates `agentos_app` (`NOSUPERUSER NOBYPASSRLS`).
5. **Durable Tool Idempotency & SSRF IP Pinning**: `ToolIdempotencyRecord` in PostgreSQL (`executor.py`) and `resolve_and_pin_url` (`ssrf.py`) mitigate TOCTOU/DNS rebinding.
6. **Alembic Migrations**: Schema changes are tracked via Alembic revisions `0001` through `0024`.
7. **Admin UI Controls**: `RagPanel.tsx` URL ingestion, `SettingsPanel.tsx` GDPR export/delete, and `LiveInbox.tsx` `after_seq` WebSocket replay are wired.
8. **Production Compose & Runbooks**: `docker-compose.prod.yml` (Caddy TLS, internal DB/Redis network, Redis AOF, resource limits) and `docs/PRODUCTION_RUNBOOKS.md`.

---

## Partial / Hardening in Progress

1. **Orchestration Planner in Live Chat**: `create_and_run_orchestration` runs via `POST /api/v1/orchestration/plan-and-run`; `run_agent_turn` still uses the single-turn tool loop by default.
2. **WhatsApp & Billing Enforcement**: `ChannelOutbox` + `process_outbox_batch` are wired into the scheduler loop, while `receive_whatsapp_webhook` direct-send migration, 24h window checks, and `enforce_tenant_budget_quota` call-site wiring remain partial.
3. **Realtime Streams**: `RealtimeHub` uses Redis Lists + bounded in-memory fallback; full Redis Streams + client acks are pending.
4. **OpenTelemetry & Load/Chaos Testing**: Structured correlation logging is active; OpenTelemetry spans and k6/Locust load/chaos suites are pending.

---

## Planned (Future Roadmap)

- **Temporal / Durable Worker Adapter** for multi-day waiting workflows and per-node idempotency across restarts.
- **OpenTelemetry Distributed Tracing** (WhatsApp/Voice webhook → Planner → Specialist Agent → MCP/OpenAPI Tool).
- **Consolidated Frontend Operator Console** (step-by-step tenant onboarding wizard, unified omnichannel timeline, MCP quarantine & integration health dashboard).
- **Metered Subscription Invoicing** (automated Stripe/Razorpay usage-based invoicing on top of `CostLedgerEntry`).
