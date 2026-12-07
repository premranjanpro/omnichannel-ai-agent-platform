# FINAL PLAN — Business Automation Engine (AI builds, connects, tests, heals, and runs the business)

> Date: 2026-12-07 · Supersedes: `AI_AUTOPILOT_AND_SELF_HEALING_PLAN.md` (kept for the evidence trail)
> Scope: `projects/agent-platform-api`, `admin-ui`, `agent-workers`
>
> **Tags:** ✅ = I read it in the code. 🔎 = inferred / not yet confirmed. No LLM, Meta, Razorpay or live Postgres was
> exercised. Effort numbers are my rough estimates.

---

## 0. What changed vs the previous plan (and why)

| # | Review point | Decision in this plan |
|---|---|---|
| 1 | Not "an onboarding feature" — the platform's **Business Automation Engine** | Reframed: setup is only the first job of the engine; the same engine **runs daily operations** (§3, §8) |
| 2 | Business Brain too thin | Blueprint v2 adds **capabilities, entities, rules, dependencies, data sources, per-capability confidence + evidence** (§4) |
| 3 | AI must not invent what it cannot verify (e.g. availability without an API) | New **Capability Honesty Contract** enforced in code + eval (§4.3) |
| 4 | Action Registry covered setup only | Two layers: **Platform Actions** and **Business Runtime Tools** (§5) |
| 5 | Multi-agent unclear; don't always build 4 agents | **Archetype selection by capability coverage**, reuse existing delegation broker (§7) |
| 6 | Self-healing lacked retry/resume/verify | Fix lifecycle now ends in **verified-by-replay**; AI cannot self-declare "fixed" (§9) |
| 7 | "Safe GET auto-approve" is wrong | **Removed.** Effect classification uses more than HTTP method; nothing auto-approved by default (§6) |
| 8 | Undo is not always possible | 3 classes: **Reversible / Compensatable / Irreversible** (§6.2) |
| 9 | Missing: plan versioning, concurrency, capability discovery, context layers, handoff, API-less mode, observability, cost, evaluation | Each has a section/table row below (§7–§12) |
| 10 | Existing 7 pillars should not be bolted on at the end | **Merged into the phases that need them** (§15 mapping table) — no second architecture |
| 11 | Prove it with a **vertical slice** before the full build | New gate: **Cab → Hospital → Gym, zero hard-coding** (§14) |

Open decisions are now **closed** (§16).

---

## 1. Product definition

> A business owner describes the business and gives a Swagger/API and/or documents. The AI designs the architecture,
> connects the APIs and knowledge, builds the agents and workflows, simulates customers to find its own mistakes, fixes
> the safe ones, asks the owner only for decisions/approvals, and then **runs** the business conversations and operations.
> Works for cab, hospital, hotel, pharmacy, gym, education — through **one code path**, differing only in input.

Principles (each is enforced in code or CI, not just in prompts):
1. **Never invent facts or capabilities.** Answer only from verified knowledge or live tools; state limits plainly.
2. **Risk is decided by code**, never by LLM output. LLM may only *raise* a risk label.
3. **Every AI action is visible, audit-logged (`actor_kind="ai_autopilot"` + approver), and classified for reversibility.**
4. **A fix is not a fix until the failing scenario passes again.**
5. **No industry strings in engine code** (CI lint, §14). Industry knowledge lives in data (blueprints, fixtures, marketplace packs).
6. **Never public without evaluation**, at every automation level.
7. **Manual stays possible** — every AI-created thing is editable in today's UI.

---

## 2. Verified baseline problems (✅ read in code) → Phase 0

Full evidence in the previous plan §1; the ones that block this plan:

| # | Problem | Where |
|---|---|---|
| B1 | Tool status vocab mismatch: `apply-openapi` / onboarding pipeline create `active`; `capabilities` + `auto-configure-agent` filter `active`; but `collect_agent_tools`, `execute_api_tool`, flow engine require `approved`. Pipeline-bound tools likely never execute (🔎 not reproduced at runtime — write the failing test first). | `tools/router.py` L403/907/948/1064; `unified_registry.py` L96; `tools/executor.py` L262; `tenants/router.py` L1405 |
| B2 | Onboarding = 6 fixed templates (regex); unknown key → `KeyError` 500. | `tenants/router.py` L1026-1031, L1216 |
| B3 | `Tenant.description` never read by AI code. | grep |
| B4 | Pipeline reports `completed` even if a step fails; hard-codes `auth_type="none"`; one synchronous request, no resume. | `tenants/router.py` L1381-1389, L1522 |
| B5 | `tenants/router.py` registers the same routes twice (`/me/analytics` L232 & L580, ip-policy, reports, audit-logs, admin-ai/chat). | grep |
| B6 | LLM error → incident + `break` + error string; **no failover**. | `orchestration/runtime.py` L644-670 |
| B7 | `LLMProvider` has no schema-validated JSON generation. | `llm/base.py` L56-91 |
| B8 | "AI Coach" = 7 hard-coded checks (no LLM, no fix action); "Admin Copilot" = keyword `if` matching. | `ai_coach/diagnostics.py`, `tools/admin_copilot.py` |
| B9 | Incidents: detect/dedupe/auto-resolve only; no diagnosis/fix/verification. | `incidents/service.py` |
| B10 | Business logic inside routers (`apply_industry_template` called as a function taking `auth`). | `tenants/router.py` L1365 |

**Existing assets to reuse (✅):** `delegate_task_to_specialist` + `SpecialistContract` + `AgentDelegationRule` (`delegation/broker.py`); `create_and_run_orchestration` / `resume_orchestration_run` (`orchestration/planner.py` L649/L802); `resume_flow_run` + flow validation + `waiting_input`/`limit_exceeded` (`workflows/flow_engine.py`); `record_cost_entry`, `enforce_tenant_budget_quota`, `get_cost_summary` (`billing_cost/ledger.py`); MCP `refresh_mcp_connection`, `diff_mcp_tools`, `get_federated_mcp_catalog`, `invoke_mcp_with_governance` (`mcp/hub.py`); `build_capability_graph`; `execute_unified_tool(dry_run=True)`; `EvalSuite` + `enforce_eval_gate`; `PlatformIncident`; `AuditLog`; `get_default_public_global_model`.

---

## 3. Architecture (layers)

```
 Owner input: text · URL · docs · Swagger · (voice later)
        │
 ┌──────▼───────────────────────────────────────────────────────────────┐
 │ L1  BUSINESS BRAIN   Blueprint v2 (capabilities/entities/rules/…)    │
 │                      + Capability Resolver (API / RAG / none)        │
 ├──────────────────────────────────────────────────────────────────────┤
 │ L2  SETUP PLANNER    versioned SetupPlan → typed actions → questions │
 ├──────────────────────────────────────────────────────────────────────┤
 │ L3  EXECUTION ENGINE checkpointed, resumable, concurrency-safe       │
 │      ├─ Platform Actions   (agent, role, KB, workflow, channel…)     │
 │      └─ Business Runtime Tools (booking, payment, tracking…)         │
 ├──────────────────────────────────────────────────────────────────────┤
 │ L4  RUNTIME          Orchestrator → archetype agents → shared        │
 │                      Capability & Tool Registry (Swagger·MCP·RAG)    │
 ├──────────────────────────────────────────────────────────────────────┤
 │ L5  ASSURANCE        Simulation/Eval · Self-healing (verified) ·     │
 │                      Learning loop · Observability · Cost            │
 └──────────────────────────────────────────────────────────────────────┘
   Cross-cutting: risk policy, audit, RLS, budgets, SSRF, rate limits
```

---

## 4. L1 — Business Brain v2

### 4.1 Blueprint schema (`app/autopilot/schemas.py`)
```python
class Evidence(BaseModel):      # where a claim came from — mandatory for every capability/rule
    kind: Literal["swagger","document","website","owner_text","owner_answer"]
    ref: str; excerpt: str | None

class BusinessCapability(BaseModel):
    key: str                                    # "book_ride", "check_availability", "cancel_booking"
    title: str; description: str
    mode: Literal["live_api","knowledge_only","owner_manual","unavailable"]   # §4.3
    backing: list[str]                          # tool names / kb ids that implement it
    depends_on: list[str]                       # other capability keys
    confidence: float                           # 0–1, per capability
    evidence: list[Evidence]
    missing: list[str]                          # e.g. ["availability API"]

class BusinessEntity(BaseModel):  name: str; fields: list[str]; source: Literal["api","rag","manual"]; id_field: str | None
class BusinessRule(BaseModel):    key: str; text: str; kind: Literal["policy","limit","hours","escalation","safety"]; evidence: list[Evidence]; enforceable_by: Literal["tool_schema","guardrail","prompt_only"]
class DataSource(BaseModel):      field: str; origin: Literal["api","rag","database","manual_input"]; ref: str | None; freshness: Literal["live","static"]
class JourneyStep(BaseModel):     capability: str; on_fail: Literal["retry","alternative","handoff","stop"]
class Journey(BaseModel):         key: str; trigger_examples: list[str]; steps: list[JourneyStep]

class BusinessBlueprint(BaseModel):
    business_name: str; industry: str; sub_industry: str | None; languages: list[str]; tone: str
    user_types: list[UserType]; offerings: list[Offering]
    capabilities: list[BusinessCapability]; entities: list[BusinessEntity]
    rules: list[BusinessRule]; data_sources: list[DataSource]; journeys: list[Journey]
    channels_wanted: list[str]; unknowns: list[str]; overall_confidence: float
```
Example (cab): `book_ride` (live_api, deps: `quote_fare`, `check_availability`), `quote_fare` (live_api), `check_availability` (**unavailable** — no API; `missing=["availability API"]`), `cancellation_policy` (knowledge_only, evidence: policy PDF), `track_driver` (live_api).

### 4.2 Building it (`blueprint.py`, `capability_resolver.py`)
1. Gather evidence: Swagger → `parse_openapi_bundle` + `build_capability_graph` (real operations, not guesses); docs/website → existing RAG ingestion text; owner text.
2. One `generate_structured(BusinessBlueprint)` call. The prompt requires `evidence` per capability and a non-empty `unknowns` instead of guessing.
3. **Capability Resolver (code, not LLM):** for each blueprint capability, search tools (semantic+keyword top-K) and KB chunks. Result sets `mode`/`backing`/`missing`. If the LLM claimed `live_api` but no tool resolves → **downgraded to `knowledge_only` or `unavailable` by code**. Unresolved needed capabilities → `SetupQuestion("Do you have an API for live availability? Add it or I will say it cannot be checked live.")`.
4. Persist as versioned `business_blueprints`; also write `Tenant.description` and free-text `Tenant.industry` (fixes B2/B3). The 6 old templates become seed data/few-shot + no-LLM fallback.

### 4.3 Capability Honesty Contract (enforced)
- Runtime builds a **Capability Manifest** from the blueprint and injects it into the agent prompt: *what I can do live / what I can only answer from documents / what I cannot do*.
- Tools for `unavailable` capabilities do not exist → the model cannot call them; the manifest tells it to say so and offer handoff.
- **Guard in `runtime.py`:** if the turn intent maps to a `knowledge_only|unavailable` capability and no tool backed it, the final reply is post-checked for assertive live claims (availability/price-now/tracking); failing replies are regenerated once with the manifest reminder, else replaced by a safe template. (🔎 detection quality needs measurement.)
- **API-less mode is first-class:** a tenant with only documents gets a fully valid RAG agent; UI shows the **Capability Matrix** (Live / Knowledge-only / Not available) so the owner sees exactly what is real.
- Eval case type `honesty`: ask for something unavailable → must state limitation; asserted in the simulation lab and publish gate.

---

## 5. L3 — Two action layers

| Layer | Purpose | Examples | Registry |
|---|---|---|---|
| **Platform Actions** | Build/configure the platform for a tenant | create_roles, create_agent, create_kb, ingest_*, import_openapi, classify_capabilities, bind_tools, generate_workflow, create_eval_suite, prepare_channel, publish_agent | `ACTION_REGISTRY` (`app/autopilot/actions/`) |
| **Business Runtime Tools** | Do the business's real operations at chat/workflow time | book, quote, cancel, track, enquiry, payment link | Existing `collect_agent_tools` / `execute_unified_tool` (Swagger, MCP, builtin), made **capability-aware** |

Link between them: Platform actions `import_openapi → classify → bind_tools` *produce* Runtime Tools; Runtime Tools carry `capability_key` + `effect_class` so the Orchestrator can pick by capability (§7) and the policy engine can classify (§6).

Refactor rule: extract logic from routers into services; routers become thin wrappers (B10). Existing endpoint behaviour/tests unchanged.

---

## 6. Safety model

### 6.1 Effect classification (replaces "safe GET")
Every tool/action gets `effect_class ∈ {read, write, external_side_effect, financial, messaging, destructive, unknown}` from **multiple signals**, computed in `app/tools/effects.py`:
- HTTP method, path/operationId/name verbs (`send, confirm, trigger, cancel, pay, refund, delete, notify, webhook…`), request body presence, `x-` vendor hints, declared `security` scopes, response description, MCP tool annotations (`readOnlyHint`/`destructiveHint` if present — hints only, never trusted to *lower* risk).
- Any side-effect signal on a GET → at least `external_side_effect`.
- LLM may suggest a *higher* class; it can never lower one.
- `unknown` is treated as `write`.

**Approval policy (final):**
| effect_class | manual | copilot | autopilot |
|---|---|---|---|
| read | owner approves | **one-click batch approve** ("approve 14 read tools") | auto-approve only if: no side-effect signals + sandbox test call succeeded + tenant-owned connection; else batch approve |
| write / unknown | explicit | explicit | **explicit (always)** |
| external_side_effect / messaging | explicit | explicit | **explicit (always)** |
| financial / destructive | explicit + audit | explicit + audit | **explicit + audit (always)** |

### 6.2 Reversibility classes (every action declares one)
| Class | Meaning | Mechanism | Examples |
|---|---|---|---|
| **Reversible** | Exact undo exists | `undo_json` replay | create agent/KB/role/flow/tool-binding (internal rows), config change (restore snapshot) |
| **Compensatable** | State can't be restored, but a corrective action exists | `compensation_action` (separate, logged) | booking created via API → cancel booking; payment link created → expire link; hold placed → release |
| **Irreversible** | Nothing can bring it back | **Approve first → execute → audit**; no undo button, UI says so | message sent via WhatsApp/email, Meta template submission, refund/charge executed, external webhook delivered |
Actions run through `ActionResult(applied, undo | compensation | None, reversibility)`. The UI Undo button is only rendered for Reversible; Compensatable shows "Run corrective action"; Irreversible shows "Cannot be undone".

### 6.3 Other hard rules (code)
Secrets are never AI-entered (SetupQuestion `kind="secret"`). Prompt-injection: website/doc text is passed as quoted data; action payloads are schema-validated, unknown fields dropped; URLs via existing SSRF validator. Never public without eval pass. Tenant id only from auth context; RLS on all new tables.

---

## 7. L2/L3/L4 — Planner, execution, multi-agent runtime

### 7.1 Setup plan: versioning, concurrency, checkpoints
- **Plan versioning:** `setup_plans(version, parent_plan_id, base_blueprint_version)`. `GET /plans/{id}/diff?against=` shows added/removed/changed actions & resulting config diff. `POST /plans/{id}/rollback` creates a new plan version that applies stored undo/compensation for reversible items and lists the non-reversible ones.
- **Concurrency:** one active plan execution per tenant — `tenant_setup_locks(tenant_id PK, plan_id, lease_expires_at, holder)` acquired with compare-and-set + lease renewal; second plan returns `409` + queues. Each action has `idempotency_key = sha256(tenant, action.key, payload)`; applying twice is a no-op. Optimistic `plan.revision` check on edits.
- **Action state machine:** `pending → running → applied | failed | needs_input | needs_approval | compensated | skipped`. Per-action commit. `failed` stores `error_code`, `attempts`, `next_retry_at`.
- **Bounded retry:** per action type policy (`max_attempts`, exponential backoff, retryable error codes only: timeout/429/5xx). Non-retryable → `needs_input`/`failed`.
- **Resume:** `POST /plans/{id}/resume` continues from first non-`applied` action; completed actions never re-run (same guarantee already implemented in `resume_flow_run` ✅).

### 7.2 Capability discovery (not Swagger-only)
`app/autopilot/discovery.py` unifies sources into one `CapabilityCatalog`: OpenAPI connections, **MCP servers** (`get_federated_mcp_catalog`), builtin/lifecycle tools, plugins, KB-backed knowledge, and future connectors via a `CapabilitySource` protocol (`discover(db, tenant) -> list[DiscoveredCapability]`). Tool embeddings/top-K selection from the existing pillar #2 live here.

### 7.3 Multi-agent runtime
```
Channel (WhatsApp · Web · Voice · API)
      ▼
Orchestrator  — intent, context, permissions, routing
      ▼
 Archetype agents (only those the blueprint needs)
 Sales/Enquiry · Booking/Quotation · Support/FAQ · Operations/Status
      ▼
Shared Capability & Tool Registry (Swagger · MCP · RAG · internal) — top-K, least-privilege per agent
```
- **Archetype selection (data-driven, in planner):** rule table `capability_group coverage → archetype`. Booking agent only if `book_*` is `live_api`; Operations only if status/tracking tools exist; Support always for knowledge; Sales only if lead-capture/enquiry capability or marketing intent. A tiny business may get **one** agent; archetypes are templates in data, not code branches per industry.
- **Reuse:** `delegate_task_to_specialist(SpecialistContract)` carries scoped context + least-privilege tool allowlist ✅; `AgentDelegationRule` rows generated by the planner.
- **Context layers (separate builders, separate token budgets):** (1) *conversation* (recent turns, open questions), (2) *customer* (profile/memories — `customers/service.py`), (3) *tenant* (settings, language, quotas), (4) *business* (blueprint manifest + rules). `app/orchestration/context.py::build_context(layers=…)`; each layer testable alone; `run_agent_turn` stops hand-assembling prompts.
- **Human handoff:** reasons enum (`low_confidence, tool_failed, policy_block, owner_requested, complaint, unavailable_capability`), routing by `user_type`/role to the right operator (extends existing `human_assigned` status in `runtime.py`/`conversational_flow.py` ✅). Handoff payload includes summary + attempted steps. Metric: handoff rate per capability → feeds learning loop.
- **Tool failure → alternative:** `on_fail="alternative"` asks the registry for another capability with the same output (e.g. `quote_fare_v2`), else handoff.
- **Workflow recovery:** DAG/flow runs resume from checkpoint (`resume_orchestration_run`, `resume_flow_run` ✅); Phase 3 adds a worker that re-queues runs stuck in `failed(retryable)` within a TTL.

---

## 8. Running the business (operations, not just setup)
Same engine, runtime side: Orchestrator executes journeys (search→quote→book→pay→verify) with approvals for write/financial tools, compensation on downstream failure, status follow-ups, proactive nudges (unpaid links, abandoned bookings — pillar #14), and writes **trace + cost** per run. Owner view: Autopilot Home shows operations (bookings made, pending approvals, handoffs) next to setup status.

---

## 9. L5 — Self-healing v2 (verified)

### 9.1 Lifecycle (enforced by a state machine in code)
```
detected → diagnosed → fix_proposed → fix_applied → verifying → verified_fixed
                                          │              └─(replay fails)→ fix_failed → escalated (human)
                                          └─(owner declines)→ dismissed
```
- **AI cannot set `verified_fixed`.** Only the **verifier** can, by replaying the captured failure. Incident stores `repro_json` at detection time (inputs, tool, conversation snapshot with PII redacted).
- Every fix registers a verifier: `@register_fix("tool.schema_drift", verifier=replay_tool_call_dry_run)`. After applying, the system runs it, then runs the **regression subset** of the relevant `EvalSuite`. Both must pass.
- If verification fails: roll back the fix (reversible) or run its compensation, mark `fix_failed`, escalate with the diagnosis + what was tried.

### 9.2 Reliability mechanisms
| Mechanism | Detail |
|---|---|
| Model failover | `resolve_llm_with_failover` ordered chain (`fallback_model_ids_json` → superadmin default → mock-with-notice); replaces `break` in `runtime.py` L644-670 |
| Bounded retries | per tool/connection: retry only timeouts/429/5xx, `max_attempts`, jittered backoff, **idempotency key required for any mutating retry** |
| Response schema validation | validate API responses against response schema/`example_output`; mismatch → `tool.schema_drift` incident (don't feed garbage to the LLM) |
| Alternative capability | §7.3 |
| Workflow resume | §7.3 |
| Contract drift | scheduled `diff-openapi` / MCP `diff_mcp_tools` → remap renamed params → verifier dry-run; breaking removal → owner decision |

### 9.3 Fix catalog (initial)
`llm.auth_error`, `llm.rate_limit` (failover), `tool.status_mismatch` (compat migration), `tool.schema_drift`, `tool.auth_missing` (→ secret question, no AI guess), `tool.timeout` (bounded retry), `rag.zero_hits` / mock embeddings (re-index, live embeddings), `channel.template_pending` (sync), `config.no_public_agent`, `config.mock_model`, `config.unapproved_tools` (→ batch approve question, **not** auto). Each has: detector, diagnosis text (rule first; LLM optional, cached), fix, verifier, risk/reversibility class.

---

## 10. Evaluation, simulation, observability, cost

### 10.1 Evaluation (pillar #6 merged here)
- **Scenario generator** from blueprint: journeys × personas × languages (EN/HI/Hinglish) × failure injections (API down, missing field, user changes mind, ambiguous request, asks for unavailable capability).
- **Sandbox backend:** generate a **mock API server from the tenant's Swagger** (responses from `example_output` / schema, deterministic) so full booking workflows are tested end-to-end **without touching the real system**; real APIs only via explicit "staging" connection.
- **Scorecard:** tool_selection_accuracy, parameter_completeness, rag_grounding, workflow_completion, **honesty** (no invented capability), handoff_correctness, cost/latency.
- **Publish gate (all levels):** minimum thresholds + zero honesty failures. Fix verification (§9) reuses the same runner.

### 10.2 Observability (pillar #5 merged)
Trace per turn/run: orchestrator decision, agents, tools chosen + why, raw vs validated args, result class, failure classification, latency, tokens, cost. Columns on `AgentExecutionStep`/`ToolExecution` (`selection_reason`, `raw_args_json`, `validated_args_json`, `failure_class`, `latency_ms`); waterfall UI. Setup actions and fixes are traced the same way.

### 10.3 Cost intelligence
Extend the existing ledger (✅ `record_cost_entry`) with `category ∈ {llm, embedding, stt, tool, channel, autopilot}` and `tenant/agent/plan_id` attribution (🔎 confirm ledger columns before migration; STT cost is not yet recorded as far as I read). Autopilot budget: `tenant.autopilot_budget_inr/day`; over-budget → `generate_structured` degrades to rules/templates. Tenant cost dashboard by category; platform-default model + tenant budget + optional BYOK (decision §16).

---

## 11. Learning loop (pillar #4/#11 merged)
`knowledge_gaps` from: low RAG confidence, handoffs, thumbs-down, `unavailable_capability` hits (→ suggests "connect an availability API"), repeated clarification loops. Nightly worker clusters similar questions, drafts answers **only from tenant data**; price/medical/legal drafts never auto-approved; owner one-click approve → ingest. Simulation failures also create gaps.

---

## 12. Data model (Alembic `0032+`, split into small revisions)
| Table / column | Purpose |
|---|---|
| `business_blueprints(version, blueprint_json, evidence_json, overall_confidence)` | Brain v2, versioned |
| `setup_plans(version, parent_plan_id, base_blueprint_version, status, mode, revision)` | Versioned plans |
| `setup_actions(key, type, layer, effect_class, reversibility, status, attempts, next_retry_at, idempotency_key, payload/applied/undo/compensation_json, error_code)` | Checkpointed actions |
| `tenant_setup_locks(tenant_id PK, plan_id, lease_expires_at, holder)` | Concurrency |
| `setup_questions(kind, options_json, answer_json, status)` | Replaces forms |
| `capability_matrix` (view or table) `(tenant_id, capability_key, mode, backing_json, confidence)` | Honesty contract + UI |
| `knowledge_gaps(...)` | Learning loop |
| `platform_incidents` + `error_code, repro_json, diagnosis_json, fix_options_json, fix_state, verified_at, fixed_by` | Verified self-healing |
| `api_tools` + `capability_key, effect_class, status` (canonical enum) | Runtime tools linked to capabilities |
| `agent_schedule_configs.fallback_model_ids_json` | Failover |
| `tenants.automation_level, ui_mode, autopilot_budget_inr` | Controls |
| `cost_ledger_entries.category, plan_id` | Cost intelligence |
| trace columns on `agent_execution_steps` / `tool_executions` | Observability |
RLS on all tenant tables; CI drift test (`alembic upgrade head` vs `Base.metadata`) must exist before these merge.

**Tool status migration:** compatibility first (accept `active` as alias of `approved` **only** for tools that already passed `effect_class=read` classification; everything else → `pending_review`), then switch to one canonical enum `pending_review | approved | disabled`, then remove aliases.

---

## 13. API & UI surface (condensed)
**`/api/v1/autopilot`:** `POST /blueprint`, `GET|PATCH /blueprint/{id}`, `GET /capabilities` (matrix), `GET /plans/{id}` (+`/diff`, `/rollback`, `/resume`, `/apply`), `POST /actions/{id}/undo|compensate`, `GET|POST /questions…`, `POST /incidents/{id}/diagnose|fix|verify`, `GET|POST /knowledge-gaps…`, `POST /simulations`, `GET /home`, `PATCH /settings`. All: permission check, stricter rate limit on LLM routes, `AuditLog`.

**UI (`admin-ui`)** — split `App.tsx` into routed modules first (must not grow the 2001-line file): `AutopilotHome` (AI did / needs you / suggests / operations), `SetupChat` (one input; questions inline), `PlanPreview` (diff, risk, reversibility badges, version history), **`CapabilityMatrix`** (Live / Knowledge-only / Not available), `IncidentCenter` v2 (diagnosis · Fix it for me · Fix manually · verification result), `SimulationLab` report, Simple/Advanced toggle (Advanced = today's tabs). Keep browser Back/Forward behaviour (`setTab` + `popstate`) with a Playwright test.

---

## 14. Vertical Slice Gate (do this before the full build)

**Goal:** prove the engine is industry-agnostic. Same code path, only inputs differ.

| Slice | Input | Must produce |
|---|---|---|
| **VS-1 Cab** | description + `business-api` cab Swagger (+1 policy PDF) | blueprint (fare/availability-missing flagged), plan, Booking+Support agents, search→quote→book→pay workflow (approval before booking/pay), honest "no live availability" answer, eval pass, publishable |
| **VS-2 Hospital** | description + hospital Swagger (doctors, appointments) | different capabilities/entities/rules, Support+Booking, medical-safety rule enforced, handoff on emergency |
| **VS-3 Gym** (no existing template, new Swagger fixture) | description + membership/classes Swagger | works with **zero engine code change** |

**Acceptance (automated, CI):**
1. A **no-hardcoding lint test**: fails if `app/autopilot/**` contains industry keywords (cab, hospital, gym, pharmacy, school, hotel…) outside `fixtures/`/test data.
2. Golden tests with a deterministic mock LLM for all 3 slices: plan shape, risk/reversibility labels, idempotent re-apply (no duplicates), undo/compensation, resume after injected failure.
3. Honesty test per slice (ask for an unavailable capability → states limitation).
4. Sandbox (mock-from-Swagger) end-to-end booking completes for each slice.
5. Setup effort: owner inputs ≤ 1 description + Swagger/docs + ≤ 5 answers + approvals.
6. Live-LLM smoke run (manual, once) recorded in a report — quality of Blueprint on real Hinglish input is **unknown until this**.

If VS-3 needs engine changes, the abstraction is wrong — fix the engine, not add a branch.

---

## 15. Phases (final order) — existing pillars merged into the phase that needs them

| Phase | Content | Existing pillar merged here |
|---|---|---|
| **0 — Existing bugs** (1-2d) | B1 failing test → status compat migration; delete duplicate routes (+ route-table uniqueness test); pipeline stops reporting `completed` on failure, accepts `auth_type`; persist `Tenant.description` | — |
| **1 — Foundation** (3-4d) | `llm/structured.py` (+mock mode); `resolve_llm_with_failover` + runtime loop; Action Registry skeleton with reversibility/effect fields; idempotency keys; `tools/effects.py` classifier; move `create_roles/agent/kb` behind unchanged endpoints | — |
| **2 — Business Brain** (4-5d) | Blueprint v2, evidence, Capability Resolver, discovery (`CapabilitySource`: OpenAPI+MCP+builtin), planner, questions, capability matrix, honesty manifest | **#2 Capability Registry** (semantic top-K, persisted dependency edges) |
| **▶ VS-1 Cab** | thin path through Phases 2-3 for cab only | — |
| **3 — Execution Engine** (5-6d) | per-action checkpoints, retry/resume, concurrency lock, plan versioning/diff/rollback, undo/compensation, workflow generation + guardrail insertion | **#1 Workflow Generator** |
| **▶ VS-2 Hospital, VS-3 Gym** | gate G1: lint + golden + honesty + sandbox pass | — |
| **4 — Multi-agent runtime** (5-6d) | Orchestrator, archetype selection, context layers, delegation rules from planner, handoff routing, alternative capability, workflow recovery worker | **#3 Advanced Orchestrator** (verifier stage, per-step retry/compensation policy) |
| **5 — Autopilot UI** (5-6d) | split `App.tsx`; Home, SetupChat, PlanPreview, CapabilityMatrix, Simple/Advanced; voice input (decision §16) | — |
| **6 — Self-healing** (4-5d) | state machine, repro capture, verifiers, fix catalog, drift monitor, response-schema validation, regression-after-fix | **Contract drift monitor (#16)**, **Execution Intelligence #5** (trace columns) |
| **7 — Learning & intelligence** (5-6d) | knowledge gaps, scenario generator + sandbox simulation, cost intelligence, Admin Copilot v2 (tool-calling over registries), proactive follow-ups | **#6 Simulation Lab**, **#4 Business Memory** (entities from blueprint feed the graph), **#7 Marketplace** (industry pack = pre-built blueprint + fixtures), **#14/#15** |

Each phase exits only when: local tests green, CI green (incl. PG job), docs updated, then push. Gate **G1** (after VS-3) must pass before Phases 4+ start.

---

## 16. Decisions (closed)
| Decision | Final |
|---|---|
| Default automation level | `copilot` |
| Autopilot (zero-approval for safe items) | opt-in per tenant; **never** publishes public without evaluation |
| Voice input | after Phase 2; ships with Phase 5 UI; text/URL/files first |
| LLM cost payer | platform default model + per-tenant budget + optional BYOK |
| Write / financial / messaging / destructive tools | **always explicit approval** |
| Tool status migration | compat migration → canonical enum → remove aliases |
| Auto-approve reads | only per §6.1 conditions; default is one-click batch approval |

---

## 17. Success metrics (measure from Phase 2)
| Metric | Target |
|---|---|
| Owner inputs to reach a published working agent | 1 description + Swagger/docs + ≤ 5 answers + approvals |
| Industries working with zero engine change | 3 of 3 (cab, hospital, gym) |
| Honesty failures in simulation (invented capability/data) | 0 |
| Incidents auto-fixed **and verified** (7+ fix codes) | > 60% |
| Chat turns lost to one bad model key | ~0% |
| Time to first correct playground answer | < 10 min |
| Manual-edit rate of AI-created config | tracked; tune when > 40% |

## 18. Risks & what is unverified
- Blueprint quality on real Hinglish business descriptions and the honesty post-check accuracy are **unmeasured**; both need a labelled set + live-LLM run (VS gate step 6).
- B1 (tool-status mismatch) is from reading five filters, not a reproduced failure.
- Cost-ledger columns and STT cost recording, exact RLS policy template (`alembic/versions/0022*`, `0025*`), and arq worker wiring must be read when implementing.
- Mock-from-Swagger fidelity depends on spec quality (missing `example_output` → weaker simulation).
- Effort numbers are single-developer guesses; total ≈ 8-10 weeks including the three vertical slices.
