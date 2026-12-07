# AI Autopilot & Self-Healing Plan — "AI sets up my business, I only approve"

> Date: 2026-12-07 · Scope: `projects/agent-platform-api`, `admin-ui`, `agent-workers`
>
> **Goal:** Tenant describes the business once (text / voice / website / docs / Swagger). AI builds the whole setup
> (roles, agents, knowledge, APIs, workflows, guardrails, tests), explains what it did, fixes its own errors, and asks the
> owner only the few things it truly cannot infer. Manual UI stays available as an **override**, not the main path.
>
> **Tags:** ✅ = I opened the code and saw it. 🔎 = inferred, needs confirmation. Nothing below was executed against a live
> LLM/Meta/Razorpay. Effort numbers are my estimates, not measurements.
>
> **Relation to existing plans in `features/`:** `FULL_CODE_ANALYSIS_AND_MASTER_PLAN.md` §F lists 7 pillars (workflow
> generator, capability registry, orchestrator, memory graph, execution intelligence, simulation lab, marketplace) and
> `NEXT_FEATURES_PLAN.md` §6-16 details them. This file does **not** repeat them. It adds the missing layer *above* them:
> the thing that **drives** all of those automatically, plus self-healing and a low-input UI.

---

## 1. What the code does today (✅ verified by reading)

| # | Finding | Evidence | Why it blocks "AI does my setup" |
|---|---|---|---|
| 1 | Onboarding = **6 fixed templates** chosen by regex `^(cab\|hospital\|ecommerce\|salon\|hotel\|school)$`; unknown key → `_INDUSTRY_TEMPLATES[...]` `KeyError` (500). | `tenants/router.py` L1026-1031, L1216 | A gym, pharmacy, CA firm, or "my own mix" cannot onboard. |
| 2 | `Tenant.description` (business description) is saved but **never read by any AI code**. | grep: only template-render helpers touch `.description` | The one field where the owner explains the business is thrown away. |
| 3 | "AI Setup Coach" (`ai_coach/diagnostics.py`) is **7 hard-coded if/else checks** that return `target_page` + button label; no LLM, **no fix action**. `persona_analyzer.py` is also rule-based scoring. | `diagnostics.py` L22-248, `persona_analyzer.py` | It tells the user *where to click*, it never *does* the fix. |
| 4 | "Admin AI Copilot" (`tools/admin_copilot.py`) is **keyword matching** (`"mail" in low and "lead" in low`). Only leads/email/skip/analytics. It cannot configure anything. | `admin_copilot.py` L20-120 | Not an AI operator; any rephrase falls to the default analytics reply. |
| 5 | `LLMProvider` has only `generate`, `generate_with_tools`, `stream`. **No structured-JSON / schema-validated generation**, no repair loop. | `llm/base.py` L56-91 | Every AI-setup feature needs reliable JSON; each caller would reinvent parsing. |
| 6 | On LLM failure `run_agent_turn` reports an incident then **`break`s and returns an error string**. No automatic failover to another model. | `orchestration/runtime.py` L644-670 | One bad/expired key = chat is down until a human opens Models and fixes it. |
| 7 | Incidents have fingerprint, dedupe, auto-resolve, `target_page` — but **no diagnosis, no suggested fix, no auto-fix**. | `incidents/service.py`, `incidents/router.py` | Detection exists; the "correct error by AI or manual" half does not. |
| 8 | **Tool status vocabulary is inconsistent → pipeline-bound tools never execute.** `apply-openapi` (L1064) and `onboarding-pipeline` create tools `status="active"`; `capabilities` + `auto-configure-agent` select `"active"`; but `collect_agent_tools` requires `"approved"`, `execute_api_tool` blocks anything `!= "approved"`, flow engine requires `"approved"`. Manual import uses `approved`/`pending_review`. | `tools/router.py` L403/907/948/1064, `unified_registry.py` L96, `tools/executor.py` L262, `tenants/router.py` L1405 | The "1-click onboarding" can bind tools the agent can never call. (Not reproduced at runtime; follows from the filters above — add a test first.) |
| 9 | Onboarding pipeline hard-codes `auth_type="none"` for imported Swagger and `status="completed"` even if a step fails; it is one synchronous request (no per-step retry/resume). | `tenants/router.py` L1381-1389, L1522 | APIs needing a key silently fail later; half-done setup is invisible. |
| 10 | `tenants/router.py` is 1556 lines and **defines the same routes twice** (`/me/analytics` L232 & L580, `/me/ip-policy`, `/me/reports/*`, `/me/audit-logs`, `/me/admin-ai/chat`). Only the first registration is reachable. | grep of `@router.get("/me/analytics")` | ~350 dead lines; edits to the second copy do nothing. |
| 11 | Business logic lives **inside routers** (`apply_industry_template` is called from the pipeline as a function taking `auth`). | `tenants/router.py` L1365 | AI cannot call "create agent / import API" as reusable actions without going through HTTP-shaped code. |
| 12 | `App.tsx` 2001 lines, 20+ tabs, `AgentsPage` 1179, `FlowBuilder` 1011. Setup coach only deep-links to tabs. | `admin-ui/src` | The more features, the more manual fields — exactly the irritation you described. |

**What already helps (reuse, don't rebuild):** `get_default_public_global_model` (superadmin default model auto-bind), `classify_capability_group` + `build_capability_graph`, `execute_unified_tool(dry_run=True)`, `EvalSuite` + publish gate (`enforce_eval_gate`), `PlatformIncident` store, `AuditLog`, `AgentExecutionRun` checkpoints, `agent-workers` Redis/arq tasks, `apply-openapi` contract diff.

---

## 2. Target product model

```
          ┌────────────── Owner input (any one) ──────────────┐
          │ text · Hinglish voice note · website URL · PDFs · Swagger │
          └───────────────────────────┬───────────────────────┘
                                      ▼
                 ① Business Brain  (BusinessBlueprint, versioned JSON)
                                      ▼
                 ② Setup Planner   (SetupPlan = ordered typed SetupActions)
                                      ▼
        ③ Action Registry  (existing logic refactored into services, each with dry-run + undo)
                                      ▼
   ④ Executor — mode per tenant:  autopilot | copilot (approve each) | manual (today's UI)
                                      ▼
   ⑤ Verify (dry-run eval suite) ──▶ ⑥ Self-Healing (Incident → Diagnosis → Fix) ──▶ ⑦ Learning loop
```

### Three automation levels (one tenant setting `automation_level`)
| Level | Behaviour | Who it is for |
|---|---|---|
| `manual` | Today's UI. AI only suggests. | Power users / compliance-heavy tenants |
| `copilot` (default) | AI builds the plan, shows a **diff preview**, owner approves in one click (or per item). | Most tenants |
| `autopilot` | AI auto-applies **safe** actions, asks only for secrets / risky actions. Everything undoable. | Owners who want zero setup effort |

### Never auto-applied (hard rule, in code, not prompt)
Payments config & live payment-link generation, credential/secret entry, deletions, making an agent **public** (unless level=`autopilot` **and** eval gate passed), WhatsApp template submission to Meta, any tool with `risk_level in {write_confirm, sensitive, restricted}`.

---

## 3. New backend modules (code-level)

```
app/llm/structured.py          # generate_structured(), JSON repair, failover, cost ledger
app/autopilot/
    schemas.py                 # Pydantic: BusinessBlueprint, SetupPlan, SetupActionSpec, FixProposal
    blueprint.py               # analyze_business() -> BusinessBlueprint  (LLM + website/doc ingestion)
    planner.py                 # build_setup_plan(blueprint, current_state) -> SetupPlan
    state.py                   # snapshot_tenant_state(db, tenant_id) -> dict (what exists already)
    actions/__init__.py        # ACTION_REGISTRY + @register_action
    actions/roles.py           # create_roles
    actions/agents.py          # create_agent (persona, guardrails, tool allowlist)
    actions/knowledge.py       # create_kb, ingest_faq, ingest_url, ingest_document
    actions/apis.py            # import_openapi, classify_capabilities, approve_tools(safe-only), bind_tools
    actions/workflows.py       # generate_workflow (wraps NEXT_FEATURES §6 compiler)
    actions/channels.py        # prepare_web_chat, prepare_whatsapp (needs secret → question)
    actions/evals.py           # create_eval_suite (generated test conversations)
    actions/publish.py         # publish_agent (respects eval gate + hard rules)
    executor.py                # apply_plan(), apply_action(), undo_action(), idempotency
    questions.py               # SetupQuestion generation (only unresolved fields)
    fixes/__init__.py          # FIX_REGISTRY + @register_fix(code)
    fixes/llm.py  fixes/tools.py  fixes/rag.py  fixes/channels.py  fixes/config.py
    knowledge_gaps.py          # mine unanswered/low-confidence chats -> draft FAQ answers
    copilot.py                 # Admin Copilot v2 (tool-calling over ACTION_REGISTRY + analytics)
    router.py                  # /api/v1/autopilot/*
```

### 3.1 `app/llm/structured.py` — the foundation (do this first)
```python
async def generate_structured(
    db, *, tenant_id, schema: type[BaseModel], system: str, user: str,
    tier: Literal["fast", "deep"] = "deep", max_repairs: int = 2,
    model_config_id: UUID | None = None,
) -> StructuredResult[BaseModel]:
    """LLM call -> extract JSON -> validate with Pydantic -> on failure feed the validation error back
    (repair loop) -> on provider error fail over through the model chain (see 3.6). Records token cost."""
```
- Reuses `resolve_llm_from_config` + provider `.generate`. No change to adapters needed.
- Strips ```json fences, accepts Hinglish input, returns `StructuredResult(value, model_used, attempts, cost_inr)`.
- Every autopilot feature calls only this → one place to add caching, budget caps (`autopilot_budget_inr` per tenant/day), and a deterministic **mock mode** for tests (existing `mock_adapter` extended to return schema-shaped JSON).

### 3.2 Business Brain — `blueprint.py`
```python
class BusinessBlueprint(BaseModel):
    business_name: str; industry: str; sub_industry: str | None
    languages: list[str]            # e.g. ["hi", "en", "hinglish"]
    offerings: list[Offering]       # name, price_hint, booking_required
    user_types: list[UserType]      # customer / driver / patient / stylist …
    journeys: list[Journey]         # e.g. search → quote → book → pay → confirm
    policies: list[Policy]          # refund, cancellation, hours, escalation
    risk_rules: list[str]           # "never diagnose", "never quote without API"
    channels_wanted: list[str]      # web_chat, whatsapp, voice
    integrations_needed: list[IntegrationHint]   # "booking API", "payment gateway", "calendar"
    tone: str
    unknowns: list[str]             # things AI could NOT infer -> become SetupQuestions
    confidence: float
```
- `analyze_business(db, tenant_id, *, text, website_url=None, doc_ids=None, swagger=None)`:
  1. website → reuse `app/rag` URL ingestion to fetch text; docs → reuse chunk text; swagger → `parse_openapi_bundle` + `build_capability_graph` (gives *real* offerings/journeys, not guesses).
  2. One `generate_structured(BusinessBlueprint)` call. `unknowns` is mandatory — the model must list what it is unsure of instead of guessing.
  3. Persist as new row `business_blueprints` (version +1). **Also writes `Tenant.description`** (fixes finding #2) and sets `Tenant.industry` freely (no 6-key regex).
- Existing 6 hard-coded templates become **seeds/few-shot examples** inside the prompt and a fallback when no LLM key exists — not the only path.

### 3.3 Setup Planner — `planner.py`
```python
class SetupActionSpec(BaseModel):
    key: str                  # stable id, e.g. "agent.public_support"
    type: Literal["create_roles","create_agent","create_kb","ingest_faq","import_openapi",
                  "classify_capabilities","bind_tools","generate_workflow","create_eval_suite",
                  "prepare_channel","publish_agent"]
    title: str; why: str      # shown to the owner in plain language
    payload: dict             # validated against the action's own schema
    depends_on: list[str]
    risk: Literal["safe","review","needs_secret","blocked"]   # decided by CODE from type+payload, not by the LLM
    reversible: bool
```
- `build_setup_plan(blueprint, state)` = LLM proposes actions → **code** validates payload schemas, topologically sorts `depends_on`, skips anything already satisfied by `snapshot_tenant_state()` (idempotent: re-running never duplicates), assigns `risk` from a static policy table.
- Reuses: persona prompt style from `persona_analyzer.suggested_*`, role/KB creation from `_INDUSTRY_TEMPLATES` code, tool binding from `auto_configure_agent_capabilities`.

### 3.4 Action Registry + Executor — makes everything reusable (fixes finding #11)
```python
@register_action("create_agent", schema=CreateAgentPayload, risk="safe", reversible=True)
async def create_agent_action(ctx: ActionContext, p: CreateAgentPayload) -> ActionResult:
    ...  # moved out of agents/router.py; router now calls the same function
    return ActionResult(applied={"agent_id": ...}, undo={"delete_agent": agent_id})
```
- `ActionContext(db, tenant_id, actor_user_id, actor_kind: "user"|"ai_autopilot", dry_run: bool)`.
- Every action supports `dry_run=True` (returns the diff, writes nothing) → powers the preview screen.
- `apply_plan()` runs actions in dependency order, **per-action commit + status** (fixes finding #9: no more all-or-nothing request; resumable; `failed` action doesn't mark plan `completed`).
- Each applied action writes `AuditLog(action="autopilot.<type>", actor_user_id=approver, details_json={"actor_kind": "ai_autopilot", "plan_id", "action_key", "undo"})` — satisfies the "log every activity" requirement already started in `agents/router.py::_record_agent_audit`.
- `undo_action()` replays the stored undo payload (delete created agent/KB/tool binding; restore previous snapshot). Hard-rule actions have `reversible=False` and always require explicit approval.
- **Refactor, don't rewrite:** extract `apply_industry_template`, `run_intelligent_onboarding_pipeline`, `auto_configure_agent_capabilities`, `apply_connection_openapi_update` into `actions/*`; routers become 10-line wrappers. Existing tests keep passing because endpoint behaviour is unchanged.

### 3.5 Questions instead of forms — `questions.py`
```python
class SetupQuestion(BaseModel):
    id: str; text: str; kind: Literal["choice","text","secret","file","confirm"]
    options: list[str] | None; affects_actions: list[str]; priority: int
```
- Generated **only** from `blueprint.unknowns` + actions with `risk="needs_secret"`.
- Cap: ask ≤ 5 at a time, highest-priority first; answers patch the blueprint and re-plan (cheap, since plan is idempotent).
- This replaces most manual input screens: the owner answers "Do you take cancellations after pickup?" in a chat bubble instead of finding a settings field.

### 3.6 Self-healing — `fixes/` (the "correct error by AI **or** manual" requirement)
Extend `PlatformIncident` (Alembic) with `error_code`, `diagnosis_json`, `fix_options_json`, `auto_fix_status` (`none|proposed|applied|failed|dismissed`), `fixed_by` (`ai|user`).
```python
@register_fix("llm.auth_error", auto=True, risk="safe")
async def fix_llm_auth(ctx, incident) -> FixResult:
    # switch agent(s) to next healthy model in chain, mark old model "needs key", keep incident open as "action needed: replace key"
```
Initial fix catalog (each is code + test; LLM is used only to *explain*/rank when ambiguous):

| Error code | Detected in | Auto-fix (safe) | Needs human |
|---|---|---|---|
| `llm.auth_error` / `llm.rate_limit` | `runtime.py` L644 | **Model failover chain**: try `fallback_model_ids_json` → superadmin default → mock-with-notice; retry the same turn | Replace expired BYOK key |
| `tool.status_mismatch` | executor/pipeline | Normalize `active`→`approved` for non-risky GET tools; one-time migration | Approve write tools |
| `tool.schema_drift` (4xx 422 after contract change) | `execute_api_tool` | Re-run `diff-openapi`, remap renamed params, re-validate with dry-run | Breaking removals |
| `tool.auth_missing` | `_resolve_connection_auth` | — | Ask for secret via `SetupQuestion(kind="secret")` (no AI guess) |
| `rag.zero_hits` / mock embeddings | `rag/pipeline.py` | Re-index with live embeddings (`resolve_default_embedding_config`) | Upload missing docs → Knowledge Gap flow |
| `channel.template_pending` | WhatsApp router | Resubmit / sync status | Meta rejection reason |
| `config.no_public_agent`, `config.mock_model`, `config.unapproved_tools` | diagnostics | Auto-bind default model, mark safe tools approved | Choose public agent if >1 |

- **Model failover** is implemented in `app/llm/factory.py::resolve_llm_with_failover(db, agent, cfg)` returning an ordered list; `runtime.py` iterates it instead of `break`ing on the first exception (replaces L644-670). New column `agent_schedule_configs.fallback_model_ids_json`.
- Each incident in the UI shows: **What happened (plain language) · Why (AI diagnosis) · [Fix it for me] · [Fix manually →]**. "Fix it for me" calls `POST /api/v1/autopilot/incidents/{id}/fix`; if the fix is not `safe`, it shows the diff first.
- AI diagnosis is optional and cached per `error_code + fingerprint`; if no LLM is available the rule text is shown (self-healing must not depend on the thing that is broken).
- Replace `ai_coach/diagnostics.py` hard-coded checks with a **check registry** where every check owns a `fix_code` (button becomes "Fix", not just "Go to page").

### 3.7 Learning loop — `knowledge_gaps.py` + worker
- New table `knowledge_gaps(tenant_id, question_text, occurrences, sample_conversation_ids, status[new|drafted|approved|ignored], draft_answer, resolved_document_id)`.
- Capture points (already available): low `rag_confidence` below `min_confidence`, "human handoff" events, thumbs-down, tool `confirmation_required` loops.
- `agent-workers/tasks/knowledge_gaps.py` (nightly): cluster similar questions (embedding cosine), `generate_structured` a draft answer **only from tenant documents/API data** (if none → mark "owner must answer"), surface in Autopilot Home: *"37 customers asked about parking — approve this answer?"* → one click ingests into the KB.
- Guardrail: drafts for price/medical/legal topics are never auto-approved.

### 3.8 Admin Copilot v2 — `copilot.py`
- Replace keyword `if/elif` in `tools/admin_copilot.py` with `generate_with_tools` over a **tool list generated from `ACTION_REGISTRY` + read-only analytics queries** (leads, conversations, costs, incidents).
- Mutating tools go through the same risk policy and `AuditLog`; `copilot` level asks confirmation, `autopilot` applies safe ones.
- Keep the old keyword handlers as a no-LLM fallback so existing tests/UX do not regress.

---

## 4. Database changes (one Alembic revision `0032_autopilot`)

| Table / column | Purpose |
|---|---|
| `business_blueprints(id, tenant_id, version, source_json, blueprint_json, confidence, created_by, created_at)` | Versioned "AI understanding" of the business; diffable, user-editable |
| `setup_plans(id, tenant_id, blueprint_id, status, mode, created_at)` | One plan per run |
| `setup_actions(id, plan_id, key, type, status, risk, payload_json, applied_json, undo_json, error, depends_on_json, applied_by, applied_at)` | Resumable, undoable, auditable steps |
| `setup_questions(id, tenant_id, plan_id, kind, text, options_json, answer_json, status)` | Replaces forms |
| `knowledge_gaps(...)` | §3.7 |
| `tenants.automation_level` (`manual|copilot|autopilot`), `tenants.ui_mode` (`simple|advanced`), `tenants.autopilot_budget_inr` | Per-tenant control |
| `platform_incidents.error_code, diagnosis_json, fix_options_json, auto_fix_status, fixed_by` | Self-healing |
| `agent_schedule_configs.fallback_model_ids_json` | Model failover chain |

All tenant tables get RLS policies consistent with the existing pattern (🔎 check `0022`/`0025` for the exact policy template). Add the Alembic-vs-`Base.metadata` drift test already recommended in the master plan so these columns cannot ship without a migration.

## 5. API surface (`/api/v1/autopilot`)

| Method & path | Purpose |
|---|---|
| `POST /blueprint` | `{text, website_url?, doc_ids?, swagger?}` → creates blueprint + plan (async job id) |
| `GET /blueprint/latest` · `PATCH /blueprint/{id}` | View/edit what AI understood |
| `GET /plans/{id}` | Plan + per-action status + diff previews (`dry_run`) |
| `POST /plans/{id}/apply` | `{action_keys?: [...]}` apply all-safe or selected |
| `POST /actions/{id}/undo` | Undo one applied action |
| `GET /questions` · `POST /questions/{id}/answer` | The only "form" the owner sees |
| `POST /incidents/{id}/diagnose` · `POST /incidents/{id}/fix` | Self-healing |
| `GET /knowledge-gaps` · `POST /knowledge-gaps/{id}/approve` | Learning loop |
| `GET /home` | Single payload for Autopilot Home (what AI did, needs attention, suggestions) |
| `PATCH /settings` | `automation_level`, `ui_mode`, budget |

All routes: `require_permission("autopilot", ...)`, per-route rate limit (LLM-heavy → stricter), and every mutation → `AuditLog`.

## 6. Frontend plan (`admin-ui`) — fewer inputs, not more screens

1. **`AutopilotHome.tsx`** (new default landing for `ui_mode=simple`): three columns — *AI did this* (with Undo), *Needs your attention* (incidents + questions + approvals), *AI suggests* (knowledge gaps, cost savings).
2. **`SetupChat.tsx`**: one big box "Tell me about your business" (text/voice/URL/file/Swagger drop). Streams plan steps live; renders `SetupQuestion`s as chips/inputs inline.
3. **`PlanPreview.tsx`**: list of actions with risk badges + diff; [Apply safe] [Apply all] [Edit].
4. **`IncidentCenterCard.tsx`** (exists): add diagnosis text + **Fix it for me** / **Fix manually** buttons.
5. **Simple vs Advanced mode toggle**: Simple shows Home, Inbox, Agents (read-only summary), Reports. Advanced = current tabs. Every Simple-mode item has "Edit manually" deep link → today's page. Nothing is removed.
6. **Split `App.tsx`** into routed feature modules (already planned in master plan Phase E) *as part of this work* — new Autopilot pages must not be added to the 2001-line file.
7. Keep the Browser-history fix (`setTab` + `popstate`) when splitting into routes; add a Playwright back-button test.

## 7. Changes to old code vs new code

| Area | Change | Type |
|---|---|---|
| `tenants/router.py` | Delete duplicated route copies (finding #10); move `apply-template` / `onboarding-pipeline` logic to `autopilot/actions`; remove template regex; fall back to blueprint | **Old code – refactor/delete** |
| `tools/router.py`, `tenants/router.py`, `unified_registry.py` | One `ToolStatus` enum (`pending_review`, `approved`, `disabled`) + migration mapping `active→approved` (safe GET) / `pending_review` (write); update 4 filters | **Old code – bug fix** |
| `orchestration/runtime.py` | Replace `break` on LLM error with failover loop; emit `error_code` on incident | **Old code – change** |
| `incidents/*` | Add diagnosis/fix columns + fix registry | Extend |
| `ai_coach/diagnostics.py` | Convert to check registry with `fix_code` | **Old code – rewrite** |
| `tools/admin_copilot.py` | Keep as fallback; new `autopilot/copilot.py` is primary | New + keep |
| `llm/` | Add `structured.py`, `resolve_llm_with_failover` | New |
| `autopilot/*`, migration `0032`, `AutopilotHome/SetupChat/PlanPreview` | Everything else | **New** |

## 8. Phased delivery (each phase ends: tests green locally + CI green + docs updated)

### Phase 0 — Fix what blocks the idea (≈1-2 days)
- [ ] Test that proves finding #8 (pipeline-bound tool cannot execute) → then unify `ToolStatus`.
- [ ] Delete duplicate routes in `tenants/router.py`; assert route table has no duplicate `(method, path)` in a test.
- [ ] Onboarding pipeline: stop reporting `completed` when a step failed; accept `auth_type`.
- [ ] Persist `Tenant.description` from the profile endpoint and expose it to prompts (read side comes in Phase 2).
**Exit:** pipeline-created agent can actually call its tools in a test using `httpx.MockTransport`.

### Phase 1 — Foundations (≈3-4 days)
- [ ] `llm/structured.py` + mock-mode schema outputs + unit tests (valid JSON, fenced JSON, invalid → repair → success, provider error → failover).
- [ ] `resolve_llm_with_failover` + runtime loop + `fallback_model_ids_json` + test: key-A 401 → turn succeeds via model B and incident says "auto-switched".
- [ ] Action Registry skeleton + move **3** actions (`create_roles`, `create_agent`, `create_kb`) behind unchanged endpoints.
**Exit:** existing 25 workflow/agent tests + new tests green; no endpoint behaviour change.

### Phase 2 — Business Brain & Planner (≈4-5 days)
- [ ] `business_blueprints/setup_plans/setup_actions/setup_questions` + migration `0032` + RLS.
- [ ] `blueprint.py`, `planner.py`, `state.py`; remaining actions (`ingest_faq/url`, `import_openapi`, `classify_capabilities`, `bind_tools` (safe-only approval), `create_eval_suite`).
- [ ] `/autopilot/blueprint`, `/plans/{id}`, `/apply`, `/undo`, `/questions`.
- [ ] **Golden tests:** 5 free-text businesses (cab, clinic, gym, CA firm, pharmacy — English/Hinglish) with mocked LLM output → assert plan shape, risk labels, idempotency (apply twice = no duplicates), undo restores state.
**Exit:** a gym (not in the 6 templates) reaches a published-ready agent with ≤ 5 questions.

### Phase 3 — Self-healing (≈3-4 days)
- [ ] Incident columns + fix registry + the 7 fixes in §3.6 with tests (each: break something → incident → fix → incident auto-resolves).
- [ ] Checks registry replaces `diagnostics.py`; Setup Coach "Fix" buttons.
- [ ] Rate limit + audit on all fix endpoints.
**Exit:** expired-key, rate-limit, schema-drift, mock-embedding scenarios recover without a human, or show one precise manual step.

### Phase 4 — UI: Autopilot Home & Simple mode (≈5-6 days)
- [ ] Split `App.tsx` into routes; `AutopilotHome`, `SetupChat`, `PlanPreview`; incident Fix buttons; `ui_mode` toggle.
- [ ] Playwright: signup → describe business → approve → agent answers in playground; back-button regression.
**Exit:** new tenant to working agent with **only** the business description + answers to AI's questions.

### Phase 5 — Learning loop + Copilot v2 (≈4-5 days)
- [ ] `knowledge_gaps` + nightly worker + approve-to-ingest UI.
- [ ] `copilot.py` with registry tools, confirmation policy, keyword fallback retained.

### Phase 6 — Plug into the 7 pillars already planned (ongoing)
Autopilot actions call: Workflow Generator (`ai_generator.py`), Capability Registry top-K, Simulation Lab (replace the 2-3 case `create_eval_suite` with 100+ generated conversations), Marketplace bundles (industry pack = pre-built blueprint).

## 9. Safety, cost & quality controls (built in from Phase 1)
- **Risk is decided by code**, never by the LLM output (static table by action type / tool `risk_level` / HTTP method).
- **Everything AI does is visible and undoable** (`setup_actions.undo_json`) and audit-logged with `actor_kind="ai_autopilot"` + approver id.
- **Budget cap** per tenant per day (`autopilot_budget_inr`); `generate_structured` refuses over-budget calls and falls back to rules/templates.
- **No LLM available** → planner uses the 6 industry templates + rule-based checks; product still works (just less smart).
- **Prompt-injection safety:** website/doc text is passed as quoted data, never as instructions; action payloads are schema-validated, unknown fields dropped; URLs go through the existing SSRF validator.
- **Tenant isolation:** every action/fix takes `tenant_id` from auth context only; RLS on all new tables.
- **Evaluation of the AI planner itself:** a labelled set of business descriptions → score plan coverage (roles/KB/tools/risk labels correct). Do not trust prompts without this (same lesson as the RAG eval in master plan §B).

## 10. Success metrics (measure from Phase 2 onward)
| Metric | Today (🔎 estimate – not measured) | Target |
|---|---|---|
| Steps/fields a new owner must fill to reach a working agent | many (profile + template + models + KB + APIs + approve + test + publish) | ≤ 1 description + ≤ 5 answers |
| Time to first correct answer in playground | not measured | < 10 min |
| % incidents resolved without human | 0% (no fix engine) | > 60% for the 7 fix codes |
| Chat turns lost to a single bad model key | 100% until human fixes | ~0% (failover) |
| Manual-edit rate of AI-created config | n/a | tracked; tune prompts when > 40% |

## 11. Open decisions for you
1. **Default automation level for new tenants:** `copilot` (recommended) or `autopilot`?
2. **Voice/WhatsApp-voice-note input for the business description** in v1, or text/URL/files first? (voice adds STT cost + Hinglish accuracy work)
3. **Who pays for autopilot LLM calls:** platform (superadmin default model, with per-tenant cap) or tenant BYOK only?
4. **Auto-approve write tools?** Current plan: never. Confirm you want to keep "owner approves every write/payment tool".
5. Is a **deprecation window** acceptable for the `active` tool status (migrate to `approved` automatically), or must old values keep working?

## 12. What I did *not* verify
- No LLM was called; all prompts/schemas here are design, not tested output. Quality of `BusinessBlueprint` on real Hinglish input is unknown until Phase 2 golden + live tests.
- Finding #8 (tool-status mismatch) comes from reading five filters; I have not run a test that reproduces it.
- Exact RLS policy template and arq worker wiring for new tables/tasks need a look at `alembic/versions/0022*`, `0025*` and `agent-workers/worker.py` when implementing.
- Effort estimates are rough single-developer guesses.
