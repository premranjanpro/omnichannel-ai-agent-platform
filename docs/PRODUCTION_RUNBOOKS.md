# Production Operations, Security & Runbooks

## 1. Environment Variables Matrix

| Variable | Dev | Staging / Production | Notes |
|---|---|---|---|
| `APP_ENV` | `development` | `production` | Enables strict startup security gates (`validate_production_settings`). |
| `DEV_OTP_BYPASS` | `true` | `false` (mandatory) | Startup fails if `true` in production. |
| `DATABASE_URL` | local `ai_agent` | `agentos_app` (non-superuser `NOBYPASSRLS`) | Must not contain `CHANGE_ME`. |
| `REDIS_URL` | `redis://localhost:6379/0` | `redis://:<pass>@redis:6379/0` | AOF persistence enabled in prod. |
| `JWT_SECRET_KEY` | dev placeholder | 32+ char random secret | Startup fails if `<32` chars or `CHANGE_ME`. |
| `ENCRYPTION_KEY` | dev placeholder | 32+ char random secret | Used for Fernet key derivation (`SecretVaultEntry` & MFA). |
| `ENCRYPTION_KEY_VERSION` | `v1` | `v1`, `v2`, ... | Prefix for newly encrypted blobs. |
| `PREVIOUS_ENCRYPTION_KEY` | `""` | Previous `ENCRYPTION_KEY` during rotation | Enables zero-downtime decryption of older secrets. |
| `SUPERADMIN_BOOTSTRAP_TOKEN` | `""` | 32+ char one-time token | Used once via `POST /api/v1/auth/bootstrap-superadmin`. |
| `MCP_STDIO_SANDBOX_ENABLED` | `false` | `false` (or `true` with isolated Docker runner) | STDIO is blocked in prod unless sandboxed. |

---

## 2. Deployment & Rollback Runbook

### Deploy
1. Verify all production secrets are set in the secret manager / `.env.prod` (never committed to git).
2. Run database migrations before starting new API replicas:
   ```bash
   alembic upgrade head
   ```
3. Bring up the production stack behind TLS termination:
   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   ```
4. Verify `/health` and `/health/ready` return `200 OK` (`database: ok`, `redis: ok`, `scheduler: running`).
5. On first production boot, bootstrap the superadmin via `POST /api/v1/auth/bootstrap-superadmin` and immediately enable TOTP MFA via `POST /api/v1/auth/mfa/setup` + `/mfa/verify`.

### Rollback
1. Roll back application containers to the previous known-good image tag.
2. If a migration must be reverted:
   ```bash
   alembic downgrade -1
   ```
3. Re-verify `/health/ready` and critical tenant login/chat paths.

---

## 3. Encryption Key-Rotation Runbook

1. Set `PREVIOUS_ENCRYPTION_KEY=<current ENCRYPTION_KEY>`.
2. Generate a new 32+ char `ENCRYPTION_KEY` and bump `ENCRYPTION_KEY_VERSION=v2`.
3. Restart API and worker services (new writes use `v2:`; reads decrypt both `v2:` and `v1:` via `decrypt_secret_dict`).
4. Run a migration script calling `reencrypt_secret_dict(entry.encrypted_blob)` across `secret_vault_entries` and `users.mfa_secret_encrypted`.
5. Once all rows are `v2:`, remove `PREVIOUS_ENCRYPTION_KEY` and restart.

---

## 4. Backup, Restore & Disaster Recovery Runbook

1. **PostgreSQL:** Schedule automated daily `pg_dump` / managed PITR snapshots with WAL archiving.
2. **Restore test (monthly):** Restore latest snapshot to an isolated staging DB, run `alembic current` and `pytest tests/test_phase48_postgres_rls_live.py`.
3. **Redis:** `docker-compose.prod.yml` runs Redis with `--appendonly yes` (`redis_data` volume). Ephemeral caches recover automatically; replay/idempotency truth is backed by PostgreSQL.
4. **Data retention & GDPR:**
   - `prune_old_execution_logs(retention_days=30)` runs in the scheduler loop.
   - Tenant data export: `GET /api/v1/tenants/me/export` (audited).
   - Tenant customer wipe: `DELETE /api/v1/tenants/me/data?confirm=DELETE` (audited).

---

## 5. Security Architecture Summary

- **PostgreSQL RLS:** Enforced via `0022_strict_postgres_rls.py` + `0024_rls_complete_and_auth_hardening.py` with `FORCE ROW LEVEL SECURITY` and `agentos_app` (`NOSUPERUSER NOBYPASSRLS`).
- **SSRF Controls:** `resolve_and_pin_url` validates schemes, blocks private/metadata IPs, and pins resolved HTTP IPs to prevent DNS rebinding/TOCTOU.
- **MCP Trust Model:** Streamable HTTP preferred; STDIO disabled in production unless sandboxed with `--read-only --network=none --user=65534:65534 --cap-drop=ALL`, version-pinned `APPROVED_STDIO_PACKAGES`, and per-tenant slot quotas.
- **Voice & WhatsApp Webhooks:** Fail-closed signature verification (`X-Voice-Signature` HMAC-SHA256 in prod; `X-Hub-Signature-256` for Meta), timestamp freshness, event-ID replay protection, and durable `ChannelOutbox` retries/DLQ.
