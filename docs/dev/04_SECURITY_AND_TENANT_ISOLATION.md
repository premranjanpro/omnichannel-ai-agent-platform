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
