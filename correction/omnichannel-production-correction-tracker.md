# Omnichannel AI Agent Platform --- Production Correction Tracker

**Repository:**
https://github.com/premranjanpro/omnichannel-ai-agent-platform\
**Purpose:** Single source of truth for tracking corrections required to
move the platform from advanced MVP to a reliable production SaaS
platform.\
**Status convention:** `[ ]` Not started · `[-]` In progress · `[x]`
Verified complete · `[!]` Blocked / needs decision

> This tracker is based on the repository review and the code/docs paths
> inspected during the audit. It is an implementation backlog, not a
> claim that every file has been exhaustively reviewed or that
> production security has been certified. Re-check current code before
> applying changes.

------------------------------------------------------------------------

## 1. Executive production gate

The platform should **not be exposed to untrusted production tenants**
until all P0 items below are fixed and their acceptance tests pass.

  -----------------------------------------------------------------------
  Area                    Audit assessment        Production gate
  ----------------------- ----------------------- -----------------------
  Multi-tenancy /         Enforcement not yet     P0
  PostgreSQL RLS          proven across all       
                          tenant-owned tables     

  Secrets / bootstrap     Development defaults    P0
  configuration           and placeholder secrets 
                          present                 

  Voice webhook           Fail-open paths         P0
  authentication          observed                

  MCP STDIO execution     Package execution risk  P0
                          remains despite command 
                          filtering               

  Tool execution          Process-local cache is  P0
  idempotency             not multi-worker safe   

  Swagger import / SSRF   Needs stronger network  P0
                          boundary and schema     
                          handling                

  Orchestration           Planner exists, but     P1
  durability              durable end-to-end      
                          execution needs proof   

  WhatsApp delivery       Durable inbox/outbox    P1
  reliability             and deduplication need  
                          proof                   

  Realtime replay         In-memory history is    P1
                          not durable             

  RAG quality and         Core flow exists;       P1
  isolation               evaluation and          
                          hardening required      

  Billing / usage         Must be verified as     P1
  enforcement             enforceable, not merely 
                          ledger/UI               

  Observability / backups Production operations   P1
  / release process       need completion         
  -----------------------------------------------------------------------

## 2. P0 --- Security and tenant isolation

### 2.1 Production configuration and secret management

**Inspected path:** `projects/agent-platform-api/app/core/config.py`

-   [x] Remove unsafe production defaults for JWT signing secret,
    encryption key, superadmin password, and provider credentials.
-   [x] Make production startup fail if any required secret is missing,
    weak, or still a known placeholder.
-   [x] Force `dev_otp_bypass=False` whenever `APP_ENV=production`;
    reject startup if bypass is enabled.
-   [x] Replace default superadmin credentials with a one-time bootstrap
    flow; force password rotation and MFA for privileged accounts.
-   [x] Store secrets in a managed secret store or encrypted vault;
    never commit real `.env` files.
-   [x] Add key versioning and a documented encryption-key rotation
    procedure.
-   [x] Separate secrets by environment and tenant integration; never
    reuse platform signing secrets as webhook secrets.
-   [x] Add automated secret scanning to CI.

**Acceptance tests** - \[x\] Production config with missing/placeholder
secrets fails startup. - \[x\] Production config cannot enable OTP
bypass. - \[x\] Secret rotation can decrypt old records during migration
and encrypt new records with the new key. - \[x\] Logs and API errors
never expose secret values.

### 2.2 PostgreSQL Row-Level Security (RLS)

**Inspected paths:** `docker/postgres/init.sql`,
`projects/agent-platform-api/app/auth/deps.py`,
`projects/agent-platform-api/app/database/models.py`

-   [-] Inventory every tenant-owned table and mark whether `tenant_id`
    is mandatory, nullable, or intentionally global.
-   [x] Add RLS policies to every tenant-owned table; do not assume
    creating extensions enables RLS.
-   [x] Enable and use `FORCE ROW LEVEL SECURITY` where appropriate.
-   [x] Ensure the application DB role is not a superuser and does not
    own protected tables / bypass RLS.
-   [x] Set tenant context transaction-locally (for example `SET LOCAL`)
    and guarantee it is set for every request and background job.
-   [x] Prevent tenant context leakage when pooled DB connections are
    reused.
-   [x] Restrict superadmin cross-tenant access to explicit, audited
    code paths.
-   [x] Review nullable tenant foreign keys and global records; document
    intentional exceptions.
-   [x] Add database-level indexes for `tenant_id` and common
    tenant-scoped query patterns.

**Acceptance tests** - \[x\] Tenant A cannot read, update, or delete
Tenant B rows through API, ORM, raw SQL, background jobs, or exports. -
\[x\] A request without tenant context cannot access tenant-owned
rows. - \[x\] Reused pooled connections do not retain the previous
tenant's context. - \[x\] The normal application DB role cannot bypass
RLS. - \[x\] Superadmin cross-tenant actions are explicitly authorized
and audited.

### 2.3 Voice webhook authentication

**Inspected path:**
`projects/agent-platform-api/app/channels/voice/router.py`

-   [x] Remove fail-open returns when channel configuration, vault
    entry, or expected secret is missing.
-   [x] Reject the webhook if authentication configuration is absent or
    invalid.
-   [x] Verify provider signatures over the exact raw request body using
    constant-time comparison.
-   [x] Use a dedicated webhook signing secret; do not reuse LiveKit API
    secrets.
-   [x] Validate timestamp freshness and add replay protection.
-   [x] Persist provider event IDs and reject duplicate events.
-   [-] Validate provider, tenant, call/session, and expected event
    transitions before processing.
-   [x] Add request-size limits and structured security audit events.

**Acceptance tests** - \[x\] Missing secret, invalid signature, stale
timestamp, and duplicate event are rejected. - \[x\] Valid signed events
are accepted. - \[x\] Authentication failure never triggers agent
execution or business tool calls.

### 2.4 MCP STDIO isolation

**Inspected path:** `projects/agent-platform-api/app/mcp/client.py`

-   [x] Keep STDIO MCP disabled by default in production until isolated
    execution is available.
-   [ ] Do not treat `npx` or `uvx` allowlisting as sufficient security;
    these launch arbitrary packages/scripts.
-   [x] Run each STDIO server in a short-lived isolated worker/container
    with non-root user.
-   [x] Enforce read-only filesystem, CPU/memory/PID limits, execution
    timeout, and process cleanup.
-   [x] Deny outbound network by default; allow only explicit
    destinations where needed.
-   [x] Pin exact package versions and trusted registries; maintain an
    approved package allowlist.
-   [x] Scrub environment variables and pass only explicitly approved
    credentials.
-   [ ] Record server identity, package/version, tenant, tool calls,
    duration, exit status, and resource usage.
-   [x] Add per-tenant process and concurrency quotas.

**Acceptance tests** - \[x\] A malicious package cannot read host files,
environment secrets, or another tenant's data. - \[ \] A runaway process
is terminated within the configured timeout. - \[x\] Network access is
denied unless explicitly permitted. - \[x\] One tenant cannot exhaust
the shared worker pool.

### 2.5 Durable tool idempotency

**Inspected path:** `projects/agent-platform-api/app/tools/executor.py`

-   [x] Replace process-local `_IDEMPOTENCY_CACHE` with a shared
    persistent store (PostgreSQL table or Redis with durable design).
-   [x] Scope keys by tenant, integration/connection, tool, and
    caller-provided idempotency key.
-   [x] Store request hash, execution state, result, timestamps, and
    expiry.
-   [x] Atomically claim an idempotency key before executing a mutation.
-   [x] Return the stored result for an identical completed request.
-   [x] Reject reuse of the same key with a different request hash.
-   [x] Define states such as `PENDING`, `RUNNING`, `SUCCEEDED`,
    `FAILED`, and `UNKNOWN`.
-   [x] Handle worker crashes and stale `RUNNING` records safely.
-   [x] Do not blindly retry a mutation when the remote API may have
    completed it but the response was lost.
-   [x] Support remote idempotency headers when the external API
    provides them.

**Acceptance tests** - \[x\] Two simultaneous requests with the same key
cause one remote mutation. - \[x\] A retry after API process restart
returns the original result. - \[x\] Two different tenants can use the
same external key without collision. - \[x\] Same key + different
request body returns a conflict.

### 2.6 SSRF and outbound network controls

**Inspected path:** `projects/agent-platform-api/app/tools/ssrf.py`

-   [x] Enforce scheme, hostname, port, and destination allowlists for
    imported API endpoints.
-   [x] Block loopback, private, link-local, multicast, reserved, and
    cloud metadata destinations by default.
-   [x] Address DNS rebinding / TOCTOU: connect to the validated IP or
    enforce policy at an egress proxy.
-   [x] Revalidate every redirect if redirects are ever enabled; default
    should remain disabled.
-   [x] Do not allow tenant configuration to bypass private-network
    checks without an explicit administrator-controlled policy.
-   [ ] Block metadata endpoints and internal control-plane services at
    the network layer, not only in application code.
-   [x] Apply connect/read/total timeouts, response-size limits, and
    content-type limits.
-   [x] Log blocked requests without logging credentials or sensitive
    query values.

**Acceptance tests** - \[ \] Public hostname resolving to a private IP
is blocked. -   [x] IPv4, IPv6, encoded-IP, alternate numeric-IP, and
redirect bypass attempts are blocked. - \[ \] Metadata IPs and internal
service ranges are unreachable from tool workers. - \[ \] Oversized or
slow responses are terminated safely.

## 3. P0/P1 --- Dynamic Swagger / OpenAPI integration engine

**Inspected path:**
`projects/agent-platform-api/app/tools/openapi_importer.py` and tool
execution modules.

### 3.1 Import correctness and schema preservation

-   [x] Support OpenAPI 3.0, 3.1, and Swagger 2.0 with explicit
    compatibility tests.
-   [x] Resolve local `$ref` safely and define a secure policy for
    external `$ref`; do not fetch arbitrary external references.
-   [x] Detect circular references and cap reference depth, document
    size, and schema complexity.
-   [x] Preserve the complete parameter/request/response JSON Schema,
    including constraints such as `additionalProperties`, `enum`,
    `format`, `pattern`, `minLength`, `maxLength`, `minimum`, `maximum`,
    `oneOf`, `anyOf`, and `allOf`.
-   [x] Validate imported specs and generated schemas against the
    correct OpenAPI/JSON Schema version.
-   [x] Handle path, query, header, cookie, form, multipart, and JSON
    parameters correctly.
-   [x] Handle authentication schemes without exposing credentials to
    the LLM.
-   [x] Support pagination and response extraction as explicit, testable
    configuration.
-   [x] Add import preview showing operations, methods, scopes, risk
    labels, and required credentials before activation.

### 3.2 Tool identity, versioning, and registry

-   [ ] Use a stable tool identity containing `tenant_id`,
    `connection_id`, `operation_id`, tool version, and schema hash.
-   [x] Preserve old versions for running workflows; do not silently
    mutate an existing tool contract.
-   [x] Support re-import diff: added, removed, changed operations and
    breaking changes.
-   [x] Add enable/disable, rollback, deprecation, and per-operation
    activation.
-   [ ] Build one capability registry for OpenAPI tools, MCP tools,
    internal tools, and workflow actions.
-   [ ] Store tool metadata: description, input schema, output schema,
    risk, permissions, cost estimate, timeout, retry policy, and
    idempotency capability.
-   [x] Add top-K retrieval/routing tests for tenants with 100+ tools;
    never expose another tenant's tools.

### 3.3 Permissions and approval

-   [ ] Do not rely only on operation-name keywords to classify risk.
-   [x] Require explicit per-operation policy for read, write, delete,
    payment, messaging, and sensitive-data actions.
-   [ ] Add tenant admin review before activating high-risk operations.
-   [x] Enforce user role, tenant policy, conversation context, and
    approval status at execution time---not only at prompt/planning
    time.
-   [x] Require human approval for configured high-impact actions.
-   [x] Store approval identity, action payload hash, expiry, and final
    execution result.
-   [x] Re-check permissions immediately before the external API call.

**Acceptance tests** - \[x\] Invalid or malicious specs cannot trigger
arbitrary outbound requests. - \[x\] Imported tool input is rejected
when it violates the full schema. - \[x\] Tenant A cannot discover or
execute Tenant B tools. - \[x\] A tool marked approval-required cannot
execute without a valid approval. - \[x\] Re-importing a changed spec
creates a version/diff rather than silently changing active workflow
contracts.

## 4. P1 --- MCP Hub

**Inspected paths:** `projects/agent-platform-api/app/mcp/client.py`,
`app/mcp/hub.py`

-   [ ] Define a normalized MCP server and tool registry with tenant
    ownership and server version.
-   [ ] Support Streamable HTTP as the preferred production transport;
    document SSE compatibility and STDIO restrictions.
-   [ ] Validate server identity and transport configuration at
    registration time.
-   [x] Add health checks, heartbeat, reconnect with bounded exponential
    backoff, and circuit breaker.
-   [ ] Add tool discovery refresh and schema-change detection.
-   [ ] Normalize MCP tool schemas into the same capability registry
    used by OpenAPI.
-   [x] Enforce per-tool authorization, approval, timeout, concurrency,
    and rate limits.
-   [x] Add tenant-scoped credentials and secure credential refresh.
-   [x] Add resource and prompt discovery only where the product
    actually uses them; apply access control to each.
-   [x] Add audit logs and usage/cost metrics for every MCP invocation.
-   [x] Add server quarantine/disable behavior after repeated failures
    or policy violations.
-   [x] Document federation trust model; never assume a remote MCP
    server is trusted because it is registered.

**Acceptance tests** - \[x\] A server outage does not stall unrelated
tenants or tools. - \[x\] A changed tool schema is detected and
versioned. - \[x\] Cross-tenant discovery and invocation are denied. -
\[x\] Circuit breaker opens and recovers correctly. - \[x\] Untrusted
server output is treated as data, never as platform instructions.

## 5. P1 --- Agent orchestration and workflow engine

**Inspected path:**
`projects/agent-platform-api/app/orchestration/planner.py` and
orchestration endpoints/services.

### 5.1 Intent routing

-   [x] Add one entry router that classifies a request into: direct
    answer, single tool call, RAG answer, or multi-step workflow.
-   [ ] Keep simple requests on a low-latency path; do not invoke a
    multi-agent planner unnecessarily.
-   [ ] Route complex tasks to a structured planner with explicit
    allowed tools and budgets.
-   [x] Add deterministic fallback when planner output is invalid or
    unavailable.

### 5.2 Plan validation

-   [x] Validate planner output with strict Pydantic/JSON Schema models.
-   [x] Validate DAG node IDs, dependencies, cycles, input/output
    mappings, and allowed tool references.
-   [x] Reject unknown tools, undeclared fields, invalid expressions,
    and excessive nesting.
-   [x] Enforce maximum steps, depth, parallelism, tokens, wall-clock
    time, and estimated cost.
-   [ ] Keep system policy and authorization outside LLM-generated plan
    content.
-   [x] Treat tool results and retrieved documents as untrusted data.

### 5.3 Durable execution

-   [x] Persist workflow definition, plan, node states, inputs/outputs,
    retries, approvals, and checkpoints.
-   [ ] Use a durable workflow engine or equivalent database-backed
    state machine for long-running workflows.
-   [ ] Make each node restart-safe and idempotent.
-   [ ] Implement bounded retries, timeouts, cancellation, and
    dead-letter handling.
-   [ ] Handle parallel node state updates without race conditions.
-   [ ] Define partial-failure behavior and dependency failure
    propagation.
-   [ ] Implement real compensating actions for reversible business
    operations; do not claim rollback where none exists.
-   [ ] Support human approval, pause/resume, and expiry.
-   [x] Support replay from a checkpoint without repeating completed
    mutations.
-   [ ] Persist the final user-facing summary and references to all
    executed actions.

### 5.4 Specialist agents and governance

-   [ ] Define specialist agent contracts (purpose, allowed tools,
    input/output schema, budget, escalation rule).
-   [ ] Prevent agents from changing their own permissions or tool
    allowlists.
-   [x] Add delegation depth and loop limits.
-   [ ] Add a verifier step for high-impact workflows.
-   [ ] Add human handoff and operator takeover.
-   [ ] Add workflow templates that tenants can configure without
    changing platform code.

**Acceptance tests** - \[x\] Invalid DAGs are rejected before
execution. - \[x\] Process restart resumes from the last durable
checkpoint. - \[x\] A completed mutation is not repeated during
replay. - \[x\] Cancellation stops pending work and handles running work
safely. - \[ \] Tenant budgets and permissions are enforced across all
delegated agents.

## 6. P1 --- RAG and knowledge base

-   [ ] Enforce tenant, knowledge-base, document, and role filters at
    retrieval time.
-   [x] Add hybrid lexical + vector retrieval and evaluate whether
    reranking improves results.
-   [x] Add ingestion queue, retry, status, and dead-letter handling.
-   [x] Support PDF text, scanned PDF/OCR, DOCX, HTML, CSV, and other
    explicitly supported formats.
-   [x] Store document version, checksum, source, owner, visibility,
    ingestion status, and deletion state.
-   [ ] Add deduplication and re-indexing when chunking/embedding models
    change.
-   [ ] Preserve page, section, paragraph, and source metadata for
    citations.
-   [ ] Add query rewrite only when useful; retain original query for
    audit/evaluation.
-   [ ] Add confidence/no-answer behavior; do not invent an answer when
    evidence is weak.
-   [x] Defend against prompt injection inside documents and retrieved
    content.
-   [x] Define document deletion and retention behavior, including
    vector/index cleanup.
-   [x] Add multilingual evaluation for English, Hindi, and Hinglish
    where relevant.
-   [x] Build a fixed evaluation set covering answer correctness,
    retrieval recall, citation accuracy, tenant isolation, and
    refusal/no-answer quality.

**Acceptance tests** - \[x\] A user cannot retrieve a document outside
their tenant or role. - \[x\] Deleted documents no longer appear in
retrieval. - \[x\] Answers cite the correct source/page/section. - \[x\]
Prompt injection in a PDF cannot override system policy or authorize
tools. - \[x\] Low-evidence questions return a clear no-answer or
clarification.

## 7. P1 --- WhatsApp, voice, web chat, and realtime

### 7.1 WhatsApp

**Inspected path:**
`projects/agent-platform-api/app/channels/whatsapp/router.py`

-   [x] Remove placeholder Meta app ID/secret fallbacks; fail clearly
    when platform configuration is missing.
-   [ ] Verify Meta webhook signature and challenge flow.
-   [x] Persist inbound webhook events before acknowledging them.
-   [x] Deduplicate inbound messages using provider message ID (`wamid`)
    with a tenant-scoped unique constraint.
-   [x] Implement durable outbound queue/outbox, retry policy,
    dead-letter queue, and delivery status tracking.
-   [x] Handle out-of-order status callbacks and duplicate callbacks.
-   [ ] Persist conversation/channel state so workers can recover after
    restart.
-   [x] Store media in controlled object storage; validate file type,
    size, malware scanning, and retention.
-   [x] Synchronize actual Meta template approval/status; never mark a
    template approved locally before provider confirmation.
-   [ ] Add per-tenant messaging limits, opt-in/opt-out, template
    policy, and cost tracking.
-   [x] Add delivery failure alerts and tenant-visible message logs.

### 7.2 Voice

-   [x] Define provider adapter interface for telephony, LiveKit, STT,
    LLM, and TTS.
-   [ ] Add provider health checks, timeouts, fallback, and clear
    failure states.
-   [x] Implement a durable call state machine (created, ringing,
    connected, consented, active, transferred, completed, failed).
-   [x] Persist transcript, tool calls, call events, and final outcome
    under tenant retention rules.
-   [x] Add consent notice and recording/transcript retention controls.
-   [x] Support human transfer, transfer failure, and return-to-agent
    behavior.
-   [x] Track provider usage and cost per tenant/call.
-   [ ] Test interruptions, silence, disconnects, duplicate callbacks,
    and provider outage.

### 7.3 Web chat and realtime

**Inspected path:**
`projects/agent-platform-api/app/realtime/ws_manager.py`

-   [x] Replace in-memory-only replay history with Redis Streams or a
    durable event store.
-   [-] Add monotonic event sequence IDs, acknowledgements, replay
    cursor, and retention.
-   [x] Authenticate WebSocket connections and authorize
    tenant/conversation membership.
-   [x] Enforce connection limits, message-size limits, heartbeat, and
    idle timeout.
-   [x] Ensure Redis Pub/Sub is not mistaken for durable delivery.
-   [x] Add reconnect and missed-event recovery tests.
-   [ ] Avoid storing sensitive transcript data in unbounded in-memory
    structures.

**Acceptance tests** - \[ \] Duplicate WhatsApp webhook does not create
duplicate conversation actions. - \[ \] Outbound messages recover after
worker restart. - Realtime client reconnects and receives missed
events from its cursor. - \[ \] Voice call can transfer to a human and
recover from transfer failure.

## 8. P1 --- RBAC, audit, privacy, and data governance

-   [x] Define roles and permissions at resource/action level (read,
    create, update, delete, execute, approve, export, administer).
-   [-] Enforce authorization in backend services for every endpoint and
    tool execution.
-   [x] Treat frontend menu visibility as presentation only, never as
    authorization.
-   [x] Add tenant admin, operator, agent, auditor, and end-user
    permission profiles as appropriate.
-   [x] Add immutable audit events for login, permission changes, tool
    import, credential changes, approvals, executions, exports, and
    cross-tenant admin actions.
-   [x] Redact secrets, tokens, personal data, payment data, and
    sensitive tool inputs from logs by default.
-   [ ] Define retention/deletion policies for prompts, transcripts,
    documents, tool results, and audit records.
-   [x] Add export and deletion workflows for tenant data.
-   [ ] Add rate limits and abuse detection per user, tenant, channel,
    and tool.
-   [x] Add secure session expiry, refresh-token rotation,
    logout/revocation, and MFA for privileged users.

## 9. P1 --- Billing, quotas, and SaaS controls

-   [x] Define plans, included usage, overage, and billable units (LLM
    tokens, tool calls, voice minutes, messages, storage, workflow
    runs).
-   [x] Record usage from the execution path with tenant, provider,
    model, channel, tool, and correlation IDs.
-   [x] Use an append-only usage ledger and idempotent usage events.
-   [x] Enforce quotas before expensive or irreversible operations.
-   [ ] Add tenant-level budget limits, alerts, hard stops, and admin
    override.
-   [x] Reconcile provider usage against internal usage records.
-   [x] Define trial, subscription, grace period, suspension,
    cancellation, and reactivation states.
-   [ ] Keep billing calculations independent from frontend display
    values.
-   [ ] Add invoice/payment integration only after the usage ledger is
    reliable.

**Acceptance tests** - \[x\] Duplicate provider callbacks do not
double-bill. - \[x\] Tenant quota is enforced across multiple API
replicas. - \[x\] A tenant over budget is blocked or handled according
to the configured policy. - \[x\] Usage can be reconciled to underlying
tool/channel/provider events.

## 10. P1 --- API, database, and application reliability

-   [ ] Review every endpoint for authentication, tenant scoping,
    authorization, validation, pagination, and rate limiting.
-   [x] Add request correlation IDs and propagate them across queues,
    workflows, and external API calls.
-   [x] Add database migrations with upgrade and rollback strategy;
    avoid relying only on startup table creation.
-   [x] Add composite indexes for tenant-scoped queries and high-volume event
    tables.
-   [ ] Define transaction boundaries around business state changes and
    outbox writes.
-   [x] Add connection-pool sizing and timeouts.
-   [x] Add bounded HTTP client pools, retries with jitter, circuit
    breakers, and response-size limits.
-   [x] Remove broad silent exception handling; log structured errors
    and expose safe operational signals.
-   [-] Add health endpoints for liveness, readiness, dependencies, and
    worker status.
-   [x] Ensure API process startup does not start duplicate schedulers
    in every replica.
-   [x] Move scheduled jobs to a dedicated worker or use a distributed
    lease/advisory lock.
-   [ ] Review all background jobs for tenant context, idempotency,
    retries, and observability.

## 11. Frontend and operator experience

-   [x] Verify frontend build, type checks, lint, and tests in CI.
-   [ ] Add clear tenant onboarding: create workspace, verify domain,
    add API, import OpenAPI, configure credentials, test connection,
    review permissions, activate tools.
-   [x] Add import preview and API connection test before activation.
-   [x] Show tool risk, required permissions, schema version, and last
    test result.
-   [x] Add workflow run timeline with node status, retry, approval, and
    error details.
-   [ ] Add conversation timeline across WhatsApp, voice, and web chat
    with channel-specific state.
-   [x] Add integration health and webhook delivery status.
-   [ ] Add safe credential rotation UI; never reveal stored secrets.
-   [ ] Add tenant usage, quotas, billing, and audit views.
-   [ ] Add operator controls for pause, resume, disable integration,
    revoke credential, and quarantine MCP server.
-   [ ] Ensure every destructive or high-impact action has confirmation
    and audit trail.

## 12. Testing and quality gates

### Required test layers

-   [ ] Unit tests for configuration, schema validation, tool routing,
    permissions, and state machines.
-   [ ] Integration tests against real PostgreSQL with RLS enabled (not
    SQLite substitutes).
-   [ ] Redis integration tests for queues, locks, deduplication, and
    replay.
-   [ ] Contract tests for OpenAPI import and external API
    request/response mapping.
-   [ ] MCP transport and tool-schema contract tests.
-   [ ] End-to-end tests for tenant onboarding → import API → chat →
    tool execution → audit.
-   [ ] End-to-end WhatsApp webhook and outbound delivery tests using
    provider test fixtures.
-   [ ] Voice webhook signature, replay, and call-state tests.
-   [ ] RAG retrieval and citation evaluation tests.
-   [ ] Workflow restart, replay, cancellation, timeout, and
    partial-failure tests.
-   [ ] Security tests for IDOR, tenant escape, SSRF, prompt injection,
    secret leakage, and privilege escalation.
-   [ ] Load tests for concurrent tenants, tool calls, WebSockets, and
    webhook bursts.
-   [ ] Failure-injection tests for DB, Redis, LLM, MCP server, and
    external API outages.

### CI release gate

-   [x] Format/lint/type-check pass.
-   [x] Backend unit and integration tests pass.
-   [x] Frontend build and tests pass.
-   [ ] Migration validation passes.
-   [ ] Dependency and container vulnerability scans pass.
-   [x] Secret scan passes.
-   [ ] Security regression tests pass.
-   [ ] Docker image is built reproducibly and tagged with commit SHA.
-   [ ] Deployment requires approval for production.

> Do not publish a test count such as "54 passed" as a production
> quality claim unless CI has run against the current commit and the
> report is retained.

## 13. Documentation corrections

**Docs discovered in repository:**

-   `docs/INDEX.md`
-   `docs/FUTURE_FEATURES.md`
-   `docs/dev/01_ARCHITECTURE_AND_SYSTEM_DESIGN.md`
-   `docs/dev/02_DATABASE_SCHEMA_AND_MODELS.md`
-   `docs/dev/03_API_REFERENCE_AND_ENDPOINTS.md`
-   `docs/dev/04_SECURITY_AND_TENANT_ISOLATION.md`
-   `docs/dev/05_MCP_AND_SWAGGER_INTEGRATION_GUIDE.md`
-   `docs/dev/06_ORCHESTRATION_AND_WORKFLOW_GUIDE.md`
-   `docs/dev/07_FRONTEND_DESIGN_SYSTEM_AND_UI_GUIDE.md`
-   `docs/dev/08_OMNICHANNEL_WEBHOOKS_AND_REALTIME.md`
-   `docs/dev/09_LOCAL_DEV_DOCKER_AND_TESTING.md`
-   `docs/dev/10_CONTRIBUTING_AND_CODE_STANDARDS.md`

### Documentation tasks

-   [x] Fix README quickstart path: it currently refers to
    `omnichannel-ai-agent-platform/universal-ai-agent-platform-starter`,
    which does not match the repository root layout seen during the
    audit.
-   [x] Reconcile README production/durability/security claims with
    actual implementation and tests.
-   [x] Update `FUTURE_FEATURES.md` so completed, partial, and planned
    features are clearly separated.
-   [x] Document exact environment variables and which are mandatory in
    development/staging/production.
-   [ ] Document tenant RLS design, DB roles, background jobs, and
    superadmin bypass.
-   [ ] Document OpenAPI import threat model, `$ref` policy, SSRF
    controls, credential handling, and approval lifecycle.
-   [ ] Document MCP trust model and STDIO isolation requirements.
-   [ ] Document orchestration state machine, checkpoint/replay
    semantics, retry and compensation behavior.
-   [ ] Document webhook signature validation, event deduplication,
    outbox/inbox, and retry behavior.
-   [ ] Document data retention, deletion, backups, restore, and
    incident response.
-   [x] Add deployment runbook, rollback runbook, key-rotation runbook,
    and disaster-recovery runbook.
-   [x] Add architecture decision records (ADRs) for major choices
    (workflow engine, event store, MCP transport, secrets store, queue).
-   [x] Add diagrams generated from the actual current architecture, not
    aspirational architecture.

## 14. Deployment and operations

-   [x] Separate local, staging, and production configuration.
-   [x] Deploy behind TLS termination and a hardened reverse proxy/API
    gateway.
-   [x] Restrict database, Redis, object storage, and internal service
    ports to private networks.
-   [ ] Run API, scheduler, queue workers, and isolated MCP workers as
    separate deployable services where appropriate.
-   [ ] Configure CPU/memory limits, autoscaling, and worker
    concurrency.
-   [ ] Configure managed PostgreSQL backups and point-in-time recovery.
-   [ ] Test database restore and object-storage restore on a schedule.
-   [ ] Configure Redis persistence/HA according to its role; do not use
    ephemeral Redis for state that must survive loss.
-   [ ] Add OpenTelemetry traces, metrics, and structured logs.
-   [ ] Add dashboards for API latency, error rate, queue lag, tool
    failures, webhook delivery, workflow duration, provider costs, and
    tenant usage.
-   [ ] Configure alerts and on-call ownership.
-   [ ] Define incident severity, escalation, and customer
    communication.
-   [ ] Add deployment health checks, canary/rolling release, and
    rollback.
-   [ ] Run load and soak tests before onboarding paying tenants.

## 15. Recommended target architecture

``` text
Channels
  Web Chat | WhatsApp | Voice | API
                |
        Auth + Tenant Resolver
                |
     Conversation / Event Gateway
                |
        Intent & Policy Router
          /       |        \\
       RAG     Single Tool   Workflow Planner
        |           |              |
 Knowledge      Capability      Validated DAG
 Retrieval       Registry            |
        |           |         Durable Workflow
        |      ----------------   Runtime
        |      |       |      |       |
        |   OpenAPI   MCP  Internal  Specialist
        |   Adapter   Hub   Tools     Agents
        |      |       |      |       |
        +------+-------+------+-------+
                       |
              Policy / Approval Gate
                       |
            Isolated Tool Execution
                       |
          Tenant APIs / External Systems

Shared platform services:
PostgreSQL + RLS | Redis/Queue | Object Storage
Secrets Vault | Audit Log | Usage Ledger
Event Store | Observability | Admin Console
```

## 16. Suggested implementation order

Do not attempt every feature simultaneously. Use the following gates:

  ----------------------------------------------------------------------------------
  Phase            Work                 Suggested duration Exit condition
  ---------------- ----------------- --------------------- -------------------------
  0                Reproduce                     2--4 days Clean baseline report
                   baseline, map                           
                   code, run tests,                        
                   create CI                               

  1                Secrets, RLS,                1--2 weeks P0 security tests pass
                   voice auth, SSRF,                       
                   STDIO isolation,                        
                   idempotency                             

  2                OpenAPI import               1--2 weeks Tenant can safely import
                   correctness, tool                       and execute approved APIs
                   versioning,                             
                   capability                              
                   registry                                

  3                MCP registry,                1--2 weeks MCP failures isolated and
                   health, policy,                         audited
                   transport                               
                   reliability                             

  4                Intent router,               2--3 weeks Restart/replay/approval
                   validated DAG,                          tests pass
                   durable workflow                        
                   state                                   

  5                RAG isolation,               1--2 weeks RAG benchmark and
                   ingestion,                              isolation tests pass
                   citations,                              
                   evaluation                              

  6                WhatsApp                     1--2 weeks Channel recovery and
                   inbox/outbox,                           dedup tests pass
                   voice state,                            
                   realtime replay                         

  7                RBAC, billing                1--2 weeks Tenant lifecycle and
                   enforcement,                            quotas work end-to-end
                   frontend operator                       
                   workflows                               

  8                Deployment,                  1--2 weeks Production release gate
                   observability,                          passes
                   backup/restore,                         
                   load/security                           
                   tests                                   
  ----------------------------------------------------------------------------------

**Planning estimate only:** a focused secure pilot may take roughly 6--8
weeks; a reliable commercial MVP roughly 8--12 weeks; broader enterprise
hardening may take 3--5 months. Actual duration depends on current code
state, team capacity, test coverage, and integration complexity. These
are not verified delivery commitments.

## 17. Definition of production-ready

A feature is not "done" because its endpoint or UI exists. Mark a task
`[x]` only when all are true:

1.  Implementation is merged to the target branch.
2.  Automated tests cover success, failure, authorization, and tenant
    isolation.
3.  Logs/metrics/audit events exist without leaking sensitive data.
4.  Failure and retry behavior is defined and tested.
5.  Documentation matches the current implementation.
6.  Staging deployment has been exercised.
7.  A rollback or recovery procedure exists where applicable.

### Release sign-off

-   [ ] P0 security tasks complete and independently reviewed.
-   [ ] Tenant isolation test suite passes on production-like
    PostgreSQL.
-   [ ] No known critical/high vulnerabilities remain without an
    approved mitigation.
-   [ ] Backup restore has been demonstrated.
-   [ ] Load and failure-injection tests pass at agreed targets.
-   [ ] All production secrets are configured outside source control.
-   [ ] Monitoring, alerts, incident owner, and rollback process are
    active.
-   [ ] README and developer docs reflect the deployed version.
-   [ ] Pilot tenant onboarding and support process are documented.

------------------------------------------------------------------------

## 18. Audit notes and limitations

The audit inspected the README, listed documentation paths, and selected
backend files including configuration, authentication, database
models/init SQL, tool executor/importer/SSRF, MCP client/hub,
orchestration planner, voice and WhatsApp routers, application startup,
and realtime manager.

The review did **not** establish that every file in the repository was
read line-by-line, did not run the full Docker stack or test suite, and
did not perform a penetration test. Before treating any item as
confirmed fixed, inspect the current implementation and run the
acceptance tests. Re-run the audit after major architectural changes.

**Next review:** record commit SHA, date, reviewer, test report link,
and unresolved risks here.

  Field                     Value
  ------------------------- -------
  Reviewed commit SHA       TODO
  Review date               TODO
  Reviewer                  TODO
  CI run / test report      TODO
  Open P0 count             TODO
  Open P1 count             TODO
  Approved residual risks   TODO
