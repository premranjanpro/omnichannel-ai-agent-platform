# Omnichannel AI Agent Platform --- Coding-Only Production Audit

**Audit date:** 6 December 2026\
**Repository:**
https://github.com/premranjanpro/omnichannel-ai-agent-platform\
**Branch:** `main`\
**Audited HEAD:** `eee7cfe8b1e068e076cd03725dcec227ef89ed25`\
**Scope:** Application code, API/tool execution, authentication, RLS,
orchestration, MCP, OpenAPI import, RAG/channel code paths, automated
tests and CI.\
**Excluded:** Hosting, VPS sizing, deployment provider selection, server
costs and infrastructure provisioning.

> This is a source-level audit of the current HEAD and the GitHub
> Actions run attached to it. I inspected the critical code paths listed
> below. I did not execute the application locally or run a live
> PostgreSQL/Redis environment. Items marked "verify" require
> runtime/integration evidence before being marked complete.

------------------------------------------------------------------------

## 1. Executive verdict

**Current coding readiness: approximately 6/10 --- advanced MVP, not
production-safe yet.**

The repository has progressed substantially: OpenAPI import/versioning,
MCP governance, workflow replay, RAG ingestion/retrieval,
WhatsApp/Voice, billing, tenant RLS migrations and operator UI have all
received meaningful work.

However, current HEAD still has release-blocking defects:

1.  AI-controlled `_confirmed` can reach the OpenAPI executor as an
    approval signal.
2.  RLS context is set after a tenant-membership query that is itself
    protected by RLS.
3.  Transaction-local RLS context is lost after commit and is not
    automatically re-established.
4.  The SSRF IP-pinning branch has a `req_headers` undefined-variable
    defect; HTTPS is not pinned in the inspected path.
5.  The latest backend CI job fails before tests start because `app`
    cannot be imported.
6.  Workflow plan validation reads `verify_arguments` from a Pydantic
    model that does not declare that field.

**Do not treat the latest README test count as evidence for the current
HEAD.** The current GitHub Actions run for this commit failed.

### Current GitHub Actions result

Run: `47616814498` --- CI Release Gate #11

  ----------------------------------------------------------------------------------------------
  Job                     Result                  Detail
  ----------------------- ----------------------- ----------------------------------------------
  backend-tests           FAILED                  `ModuleNotFoundError: No module named 'app'`
                                                  while importing `tests/conftest.py`

  secret-scan             PASSED                  Tracked-file secret scan passed

  frontend-build          PASSED                  Admin UI and Public Chat build steps passed
  ----------------------------------------------------------------------------------------------

The workflow invokes `pytest -q` from repository root while the backend
package lives under `projects/agent-platform-api`. Fix the job working
directory or `PYTHONPATH`, then rerun the complete suite.

------------------------------------------------------------------------

## 2. P0 --- must fix before any untrusted production tenant

### P0-01 --- AI can self-assert confirmation

**Files** -
`projects/agent-platform-api/app/tools/unified_registry.py` -
`projects/agent-platform-api/app/tools/executor.py` -
`projects/agent-platform-api/app/tools/policy.py`

**Observed path**

`execute_unified_tool()` removes `_confirmed` from the business payload,
but passes its value into:

``` python
confirmed=bool((arguments or {}).get("_confirmed"))
```

The executor then calls `evaluate_tool_policy(... approved=confirmed)`.
This means the model/tool arguments can supply `_confirmed: true` and
cause the policy engine to treat the action as approved. The executor
accepts `approval_payload_hash`, but the unified-registry path does not
pass a trusted approval record/hash.

**Required correction** - Never accept approval from an LLM-generated
argument, request body flag, or planner field. - Create an approval
record server-side, bound to tenant, actor, conversation/run, tool
ID/version, exact normalized arguments hash, expiry and one-time
state. - At execution, load and atomically consume that approval record
using the authenticated actor context. - Re-check current role, tool
status, tenant policy and payload hash immediately before the external
call. - Remove `_confirmed` from all tool schemas and execution
contracts. - Add tests proving `_confirmed=true` from the model, public
chat, API caller or planner cannot approve a mutation.

**Acceptance tests** - Write/payment/delete tool without an approval
record is blocked. - Approval for payload A cannot authorize payload
B. - Approval from Tenant A cannot authorize Tenant B. - Expired,
already-consumed, revoked or wrong-actor approval is rejected. -
Parallel duplicate execution consumes approval once.

### P0-02 --- RLS is applied too late in authentication

**Files** - `projects/agent-platform-api/app/auth/deps.py` -
`projects/agent-platform-api/app/database/session.py` -
`projects/agent-platform-api/alembic/versions/0022_strict_postgres_rls.py`

`get_current_auth()` queries `TenantMembership` before
`require_tenant()` calls `set_tenant_rls_context()`. Migration `0022`
applies default-deny RLS to `tenant_memberships`. On a fresh transaction
with no tenant setting, the membership query can return no rows, so
ordinary tenant authentication may fail under real PostgreSQL RLS.

**Required correction** - Resolve the authenticated user's permitted
tenant membership using a carefully designed bootstrap policy/query that
does not expose other tenants. - Establish the requested tenant context
before tenant-scoped membership reads, after validating that the user is
entitled to request that tenant. - Do not solve this by globally
bypassing RLS or granting application role `BYPASSRLS`. - Add a real
PostgreSQL test using the same non-superuser role as the application.

**Acceptance tests** - Normal tenant member can authenticate and access
own tenant. - Non-member cannot select a tenant by changing JWT/request
data. - Tenant A cannot discover Tenant B membership. - Missing/invalid
tenant context returns no tenant-owned rows.

### P0-03 --- transaction-local RLS context disappears after commit

**File** - `projects/agent-platform-api/app/database/session.py`

`set_tenant_rls_context()` uses PostgreSQL `set_config(..., true)`,
where `true` makes the setting transaction-local. It is therefore reset
when the transaction commits or rolls back. The inspected session module
does not show a transaction lifecycle hook that re-applies the context
after a new transaction begins.

Many service functions commit internally and continue with more database
work. The next transaction can therefore run without tenant context.

**Required correction** - Centralize tenant context in a
transaction-safe session/unit-of-work design. - Re-establish context for
every new transaction before tenant-scoped SQL executes. - Avoid relying
on a one-time dependency call if services commit and continue. - Add
regression tests that commit midway through a request, then read and
write tenant rows again. - Test connection-pool reuse across alternating
Tenant A / Tenant B requests.

### P0-04 --- outbound SSRF IP pinning defect

**Files** - `projects/agent-platform-api/app/tools/ssrf.py` -
`projects/agent-platform-api/app/tools/executor.py`

The executor's IP-pinning branch assigns:

``` python
req_headers["Host"] = orig_host
```

The inspected function builds `req_kwargs` with `headers=auth_headers`;
`req_headers` is not defined in that function. An HTTP request entering
this branch can raise `NameError` before the outbound call.

Also, the inspected pinning condition only rewrites the URL for
`http://`. HTTPS keeps the original hostname URL and can resolve DNS
again at connection time, so the claimed DNS-rebinding/TOCTOU protection
is incomplete for HTTPS.

**Required correction** - Implement a single tested outbound transport
that connects to the validated IP for both HTTP and HTTPS while
preserving the original Host header and TLS SNI/certificate hostname
verification. - Do not disable TLS certificate verification to make IP
pinning work. - Revalidate every redirect (or continue to disallow
redirects). - Restrict `allow_private_network` to an explicit, audited
administrator policy; never trust a tenant-controlled boolean as a
general SSRF bypass. - Apply the same egress policy to OpenAPI import
URLs, MCP server URLs, RAG URL ingestion, OAuth token URLs and any
plugin-supplied URL.

**Acceptance tests** - Public DNS resolving to
loopback/private/link-local IPv4 or IPv6 is blocked. - DNS answer
changing between validation and connect cannot redirect the request. -
HTTPS remains pinned and certificate hostname validation remains
enabled. - Redirects to private/internal destinations are rejected. -
Private-network exception requires authorized policy and is logged.

### P0-05 --- latest CI does not execute backend tests

**File** - `.github/workflows/*` (the CI Release Gate workflow)

Latest run fails at `tests/conftest.py` import with
`ModuleNotFoundError: No module named 'app'`. The failure occurs before
pytest collects/runs the tests.

**Required correction** - Set backend job
`working-directory: projects/agent-platform-api`, or set a correct
`PYTHONPATH`. - Keep dependency installation and pytest invocation
consistent with that package root. - Ensure CI runs the exact same
command documented for local developers. - Make CI fail if tests are
skipped unexpectedly or if collection is incomplete.

**Acceptance** - Latest HEAD has green backend tests, secret scan and
frontend builds. - Keep the run URL/commit SHA with the release
evidence.

### P0-06 --- PostgreSQL RLS is not covered by the default test fixture

**File** - `projects/agent-platform-api/tests/conftest.py`

The shared `test_session_factory` creates an in-memory SQLite database.
In `database/session.py`, `set_tenant_rls_context()` returns immediately
for non-PostgreSQL dialects. Therefore the default suite cannot prove
PostgreSQL RLS behavior.

README says live RLS tests run only when `POSTGRES_TEST_URL` is
supplied. The tracker currently marks multiple RLS acceptance tests
complete, but the current default test fixture does not execute them.

**Required correction** - Keep SQLite for fast unit tests, but add a
mandatory PostgreSQL CI service/job for RLS, migrations and tenant
isolation. - Run tests using the real non-superuser application DB
role. - Test raw SQL, ORM, background jobs, exports and connection-pool
reuse. - Do not mark RLS acceptance checkboxes complete without retained
PostgreSQL test evidence.

------------------------------------------------------------------------

## 3. P1 --- correctness and reliability fixes

### P1-01 --- workflow schema/model mismatch

**File:** `projects/agent-platform-api/app/orchestration/planner.py`

`PlanStepSchema` declares `verify_tool_name` but does not declare
`verify_arguments`. `validate_plan_schema()` later accesses
`s.verify_arguments` while converting the Pydantic model to
`PlannedStep`.

For a plan passing through this conversion, the missing model attribute
can raise `AttributeError`.

**Correction** - Add
`verify_arguments: dict[str, Any] = Field(default_factory=dict)` to
`PlanStepSchema`, or stop reading it if it is not part of the
contract. - Add the equivalent typed fields for compensation inputs and
output mappings where required. - Test a plan with verification and
compensation fields, not just a plan without them.

### P1-02 --- verify/compensation tools are not checked by the allowlist validator

**File:** `app/orchestration/planner.py`

`validate_execution_plan()` checks `step.tool_name` against
`allowed_tool_names`, but the plan also carries `verify_tool_name` and
`compensation_tool_name`, which are executed later.

**Correction** - Validate primary, verification and compensation tool
names against the same tenant/agent/role-scoped capability registry. -
Validate each tool's argument schema and permission before persisting
the plan. - Reject undeclared output mappings and cross-agent capability
escalation.

### P1-03 --- unresolved JSONPath can be passed as a literal

**File:** `app/orchestration/planner.py`

`resolve_step_inputs()` returns the original expression when a
`$.step.field` lookup returns `None`. A missing output mapping can
therefore reach a downstream business API as a literal string rather
than stopping the workflow.

**Correction** - Distinguish a missing value from an actual JSON
`null`. - Raise a typed `UnresolvedWorkflowVariable` error for missing
required variables. - Allow explicit optional/default expressions. -
Validate input mappings against the target tool schema before execution.

### P1-04 --- workflow dependency test is a false-positive test

**File:**
`projects/agent-platform-api/tests/test_phase58_security_and_contracts.py`

`test_workflow_dependency_failure_skips_downstream()` only asserts
`run.status == "FAILED"`. Its custom executor returns success for the
downstream step, and the test does not assert that the downstream step
was never invoked or persisted as `SKIPPED`.

**Correction** - Record every executor call. - Assert downstream tool
was not invoked. - Assert downstream step status is `SKIPPED`. - Assert
no downstream side effect or idempotency record exists. - Test multiple
dependencies, parallel branches, retry and replay.

### P1-05 --- MCP STDIO quota is process-local and non-atomic

**File:** `projects/agent-platform-api/app/mcp/client.py`

`_TENANT_STDIO_ACTIVE` is a process-local dictionary. It is not shared
across workers, is not durable and is not protected by an atomic lock.
Two concurrent calls can race past the quota.

The latest strict mode blocks `npx` and `uvx` in production, but still
allows any executable whose basename is `mcp-server`. Name allowlisting
alone does not prove binary identity or integrity.

**Correction** - Use an atomic distributed lease/quota with owner,
tenant, process identity, expiry and heartbeat. - Enforce process
timeout, kill/reap, cancellation and crash cleanup. - Pin
executable/image digest and verify trusted binary provenance. - Prefer a
dedicated isolated runner; never execute tenant-selected arbitrary
commands in the API process. - Keep STDIO disabled until the complete
runner threat model and tests pass.

### P1-06 --- mutating HTTP calls can retry on retryable status codes

**File:** `projects/agent-platform-api/app/tools/executor.py`

The request loop retries configured retryable HTTP statuses for all
methods. Although request exceptions are treated carefully for
mutations, a POST/PUT/PATCH/DELETE that receives a retryable response
may still be sent again. A remote server may have applied a side effect
before returning a 5xx response.

**Correction** - Retry mutations only when the remote API explicitly
supports and honors an idempotency key, or when a verified
operation-specific retry policy proves safety. - Default mutations to no
retry after an ambiguous result. - Preserve `UNKNOWN` state and require
reconciliation for uncertain remote outcomes.

### P1-07 --- missing configured credentials fail open

**File:** `projects/agent-platform-api/app/tools/executor.py`,
`_resolve_connection_auth()`

When a connection declares an auth type but its vault entry is missing
or belongs to another tenant, the inspected helper returns empty
headers/query auth. The executor may continue to the remote API without
the configured credentials.

**Correction** - If auth is configured and the vault entry is missing,
mismatched or undecryptable, stop with a typed credential error. - Do
not silently downgrade to unauthenticated requests. - Audit the failure
without exposing secret values.

### P1-08 --- OpenAPI schema fidelity is not complete

**File:** `projects/agent-platform-api/app/tools/openapi_importer.py`

Observed limitations: - `_normalize_prop_schema()` collapses a JSON
Schema `type` array to the first non-null type. OpenAPI 3.1 union types
are therefore not fully preserved. - `_resolve_ref()` handles `allOf` by
merging only `properties`, `required` and a description; constraints
such as `additionalProperties`, numeric/string limits and other schema
keywords can be lost. - The parser's response example extraction focuses
on 200/201 and JSON response shapes. - The parser extracts security
scheme definitions, but the inspected normalized tool model does not
retain the full per-operation/global security requirement contract.

**Correction** - Preserve valid JSON Schema unions and nullability. -
Correctly compose `allOf` constraints and validate the normalized schema
with a version-aware validator. - Preserve operation-level and global
security requirements/scopes. - Cover 202, 204, default/error responses,
content negotiation and pagination. - Add property-based/fuzz tests for
malformed and adversarial OpenAPI documents.

### P1-09 --- common governance must cover every capability type

**File:** `projects/agent-platform-api/app/tools/unified_registry.py`

The OpenAPI branch calls `execute_api_tool()`, which applies the
operation policy. The inspected plugin branch directly calls
`plugin.execute_tool()` and does not visibly pass through the same
central policy/approval/budget/audit pipeline. MCP uses its own
governance function.

**Correction** - Create one `authorize_and_execute_capability()`
boundary for OpenAPI, MCP, plugins, built-in lifecycle tools and
workflow actions. - Apply tenant/agent/actor role, scopes, risk,
approval, data classification, budget, rate limit, idempotency and audit
consistently. - Add cross-capability tests to prove a tool cannot become
less restricted merely by being imported through another transport.

### P1-10 --- tracker completion status exceeds test evidence

**Files** - `correction/omnichannel-production-correction-tracker.md` -
`README.md` - `projects/agent-platform-api/tests/conftest.py` -
`projects/agent-platform-api/tests/test_phase58_security_and_contracts.py`

The tracker marks several acceptance tests complete even though the
default test fixture is SQLite and the new workflow test does not prove
its named behavior. Latest CI also fails before tests start.

**Correction** - Use three states: Implemented, Test-proven,
Production-verified. - Mark `[x]` only when a focused test actually
asserts the stated behavior and passes on the current commit. - Keep the
README test count tied to the latest successful CI run, not a manually
maintained number.

------------------------------------------------------------------------

## 4. P2 --- product-quality and advanced capability additions

These are coding/product capabilities, not hosting tasks. Build them
after P0/P1.

### 4.1 Capability Registry v2 --- highest product priority

The platform's main differentiator is that a business can provide its
own Swagger/OpenAPI URL or MCP server and the platform dynamically
discovers business capabilities.

Add a canonical capability contract for every tool:

-   `tenant_id`, integration/connection ID, capability ID and immutable
    version
-   `source_type`: OpenAPI, MCP, plugin, internal or workflow
-   input schema and output schema
-   operation scopes and role permissions
-   risk/data classification and approval policy
-   idempotency support and retry safety
-   timeout, concurrency and rate limits
-   cost/budget estimate and actual usage
-   health, last validation, schema hash and deprecation status

Add a registry lifecycle:
`DISCOVERED → REVIEW_REQUIRED → APPROVED → ACTIVE → DEGRADED → DISABLED/QUARANTINED`.

The planner should only see capabilities that are active and authorized
for the current tenant, agent, user and channel.

### 4.2 Industry-neutral planner and workflow runtime

Replace first-match keyword tool selection with capability-aware
planning: - semantic retrieval over tool name, description, schemas,
examples and business context - disambiguation when multiple tools
match - typed output-to-input mapping - explicit preconditions and
postconditions - approval nodes with server-owned approval references -
compensation contracts with a declared reversibility level - workflow
version pinning so re-importing an API does not silently alter running
workflows - replay that never repeats completed mutations - durable
execution history and operator intervention

A generic workflow should work for Cab, Hospital, Travel, School, Real
Estate and E-commerce without hardcoded industry keywords.

### 4.3 RAG evaluation and trust layer

Add a tenant-owned evaluation suite with: - question, expected
source/document and expected answer facts - retrieval recall@k /
precision@k / MRR - citation correctness and citation coverage - answer
faithfulness and no-answer accuracy - role/tenant isolation tests -
prompt-injection and poisoned-document tests - embedding/chunking
version comparison - regression run before promoting a new embedding or
reranker

Important product rule: RAG can explain documented policies and answer
from stored knowledge. It cannot replace a live API for current
availability, booking creation, payment, cancellation or other
state-changing actions. If the API is unavailable, return a clear
unavailable/pending state rather than inventing a live result from old
documents.

### 4.4 Omnichannel event contract

Normalize all inbound channels into one versioned event envelope: -
tenant, channel, provider, external event ID - conversation/customer
identity - event timestamp and sequence - signature/authentication
result - deduplication key - payload schema version - delivery and
processing state

Add provider fixture tests for WhatsApp duplicate webhooks, out-of-order
status callbacks, retry/DLQ recovery, media scanning, template/window
rules and voice replay/terminal-call transitions.

### 4.5 Billing and usage enforcement

Make the usage ledger authoritative and idempotent: - record LLM
input/output tokens, embedding usage, tool calls, channel messages,
voice duration and generated files - store provider, model, tenant,
agent, conversation, capability and correlation ID - reconcile estimated
versus actual cost - enforce plan quota and hard budget before expensive
or mutating execution - define overage, grace period, hard stop and
owner alert - ensure plugin, MCP, OpenAPI, RAG and voice paths all write
usage records exactly once

### 4.6 Operator governance and incident recovery

Add a single operator control plane for: - pause tenant / agent /
capability / channel - revoke credential and invalidate OAuth refresh
state - quarantine MCP server or OpenAPI connection - retry safe jobs,
reconcile unknown mutations and inspect DLQ - replay webhook events
without repeating business side effects - approve/reject exact action
payloads - export a sanitized execution/audit bundle for support

------------------------------------------------------------------------

## 5. Required coding test matrix

  -----------------------------------------------------------------------
  Test layer              Must prove              Current status from
                                                  inspected evidence
  ----------------------- ----------------------- -----------------------
  Unit                    schemas, risk policy,   Partial
                          approval hash, retry    
                          classification          

  PostgreSQL integration  RLS, membership lookup, Not proven by default
                          context reset,          SQLite fixture
                          non-superuser role      

  Redis integration       locks, dedupe, event    Required; tracker still
                          replay, worker leases   has Redis integration
                                                  unchecked

  OpenAPI contract        2.0/3.0/3.1, refs, auth Partial
                          scopes, schema          
                          fidelity, SSRF,         
                          response mapping        

  MCP contract            HTTP/SSE/STDIO, schema  Partial
                          changes, timeout,       
                          binary identity, quota  

  Orchestration           DAG,                    Partial; plan schema
                          verify/compensation     mismatch found
                          allowlist, unresolved   
                          variables, failure      
                          skip, replay            

  WhatsApp E2E            signature, duplicate    Required
                          wamid, outbox, provider 
                          retries, delivery       
                          callbacks               

  Voice E2E               HMAC, timestamp,        Must be rerun on
                          replay, state           current HEAD
                          transitions, turn       
                          ordering                

  RAG evaluation          retrieval metrics,      Must be rerun on
                          citations, no-answer,   current HEAD
                          tenant/role isolation   

  Billing                 all capability paths,   Partial
                          idempotent ledger,      
                          quota hard-stop         

  Security regression     approval forgery, IDOR, Current CI is failing
                          tenant escape, SSRF,    before test collection
                          secret leakage          

  Failure injection       DB/Redis/LLM/MCP/API    Required
                          outage, timeout, crash, 
                          recovery                
  -----------------------------------------------------------------------

------------------------------------------------------------------------

## 6. Recommended implementation order

### Phase A --- release blockers

1.  Remove `_confirmed` approval bypass; implement server-owned approval
    consumption.
2.  Fix RLS authentication ordering and transaction context lifecycle.
3.  Fix outbound IP pinning for HTTP + HTTPS and add transport-level
    tests.
4.  Fix backend CI working directory/PYTHONPATH; obtain a green run.
5.  Add mandatory PostgreSQL RLS integration job.

### Phase B --- execution correctness

6.  Fix `PlanStepSchema.verify_arguments` mismatch.
7.  Validate primary, verification and compensation tools against
    authorized capabilities.
8.  Fail on unresolved workflow variables.
9.  Fix mutation retry rules and missing-credential fail-open behavior.
10. Replace process-local MCP quota and executable-name trust with
    isolated, atomic execution governance.

### Phase C --- capability and product hardening

11. Preserve full OpenAPI 3.1 schema and operation security contracts.
12. Route OpenAPI, MCP, plugin and built-in tools through one
    authorization/approval/budget/audit boundary.
13. Add complete webhook/provider E2E tests.
14. Add RAG evaluation and billing reconciliation tests.
15. Reconcile tracker and README against passing current-commit
    evidence.

------------------------------------------------------------------------

## 7. Definition of done

Do not call the coding work production-ready until all are true:

-   No model-supplied field can authorize a write.
-   Tenant membership resolution and all tenant-scoped queries pass with
    PostgreSQL RLS enabled and a non-superuser DB role.
-   RLS context remains correct after commit/rollback and pooled
    connection reuse.
-   SSRF protection is effective for HTTP and HTTPS at the actual
    connection layer.
-   Every capability type uses the same authorization, approval,
    idempotency, budget and audit rules.
-   Workflow plan validation, execution, verification, compensation and
    replay have positive and negative tests.
-   MCP STDIO has a verifiable isolated-runner trust model or remains
    disabled.
-   Current GitHub Actions backend tests, frontend builds and security
    scans are green.
-   PostgreSQL, Redis, webhook and cross-tenant E2E tests are retained
    as CI evidence.
-   README/tracker claims match the actual latest successful test run.

**Final recommendation:** Do not add more UI screens or generic AI
features yet. First close Phase A and Phase B. The product's strongest
differentiator is dynamic API/MCP capability ingestion plus safe
orchestration; harden that execution path before expanding the feature
surface.

------------------------------------------------------------------------

## 8. Source files inspected

-   `README.md`
-   `correction/omnichannel-production-correction-tracker.md`
-   `projects/agent-platform-api/app/auth/deps.py`
-   `projects/agent-platform-api/app/database/session.py`
-   `projects/agent-platform-api/app/core/config.py`
-   `projects/agent-platform-api/app/tools/ssrf.py`
-   `projects/agent-platform-api/app/tools/openapi_importer.py`
-   `projects/agent-platform-api/app/tools/policy.py`
-   `projects/agent-platform-api/app/tools/executor.py`
-   `projects/agent-platform-api/app/tools/unified_registry.py`
-   `projects/agent-platform-api/app/mcp/client.py`
-   `projects/agent-platform-api/app/orchestration/planner.py`
-   `projects/agent-platform-api/alembic/versions/0022_strict_postgres_rls.py`
-   `projects/agent-platform-api/alembic/versions/0024_rls_complete_and_auth_hardening.py`
-   `projects/agent-platform-api/tests/conftest.py`
-   `projects/agent-platform-api/tests/test_phase58_security_and_contracts.py`
-   `docs/dev/04_SECURITY_AND_TENANT_ISOLATION.md`
-   GitHub Actions CI Release Gate run `47616814498`, job
    `backend-tests`
