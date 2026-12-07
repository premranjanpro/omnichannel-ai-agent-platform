# Full Code Analysis & Master Plan

> Last updated: 2026-12-07 · Scope: `projects/agent-platform-api`, `admin-ui`, workers, CI, Docker, docs.
>
> **How to read this file:** every finding is tagged
> - ✅ **Verified** — code inspected and command/test executed locally.
> - 🔎 **Inferred** — follows from code structure; treat as needing confirmation.
>
> **Verification boundary:** Backend SQLite tests (`186 passed, 3 skipped`), fresh PostgreSQL `alembic upgrade head` (`0001 -> 0035_learning_and_cost_intel`) + PG integration/RLS tests (`3 passed`), `ruff check` (0 errors), `pip-audit` (0 vulnerabilities), and `admin-ui` (`npm test` + `vite build`) are **verified locally**. Real external SaaS providers (Meta WABA, LiveKit SIP, Razorpay live, paid Gemini/OpenAI/Groq calls) are **unverified** without live credentials, and the GitHub Actions run for the latest push must be checked on GitHub.

---

## 0. Corrections to my own earlier work (read first)

While re-checking Phases 1–5, I found problems in what I delivered. These matter more than any new feature.

| # | Problem | Status | Impact |
|---|---|---|---|
| 0.1 | The `backend-pg-tests` CI job I added used `postgresql+asyncpg://…`, but `requirements.txt` only has `psycopg` (no `asyncpg`). The job would fail on connect. | ✅ Verified. **Fixed locally in `ci.yml` (switched to `postgresql+psycopg://`) — not yet committed/pushed.** | The PG gate I claimed was added could not have passed. |
| 0.2 | **Retrieval regression on PostgreSQL.** In `hybrid_search`, on PG I restrict candidate chunks to `(lexical hits) ∪ (pgvector hits)`. But pgvector scoring only runs when `embedding_dimensions == 1536`, and `resolve_default_embedding_config` returns **128** dims for real Gemini/OpenAI. So for 128-dim KBs on PG, only chunks with a literal keyword match are considered → synonym / Hinglish / paraphrase queries lose semantic recall. | ✅ Verified by reading code (`retriever.py`, `embeddings/factory.py`). Not reproduced on a live PG. | Silent quality drop on exactly the queries RAG is supposed to help with. |
| 0.3 | The new PG test (`test_pg_integration.py`) is **skipped locally** and I never ran it against Postgres. SQLite tests passing says nothing about the `tsvector`/`pgvector` SQL I wrote. | ✅ Verified (skipped in the 142-pass run). | The SQL in `_pg_lexical_scores` is untested. |
| 0.4 | `playground-verify` and the onboarding test turn call `run_agent_turn` with the **real** tool bindings. If the agent has live booking/payment tools, a "test" prompt can fire real mutating API calls. | 🔎 Inferred (no dry-run mode exists in the code I added). | Risk of real bookings/charges during pre-publish tests. |
| 0.5 | Chat↔DAG resume: any `WAITING_APPROVAL` run in a conversation grabs the next user message. A later unrelated message that is not yes/no/clarification is ignored by the resume branch and falls through; clarification detection also reuses `WAITING_APPROVAL` for "needs input". | 🔎 Inferred from `runtime.py`. | Possible stuck/confusing runs; needs a dedicated `WAITING_INPUT` status and TTL. |
| 0.6 | Confidence calibration (`min_confidence=0.35`, weights 0.5/0.3/0.2) was picked by reasoning plus 1–2 test queries, **not** measured on a labelled set. | ✅ Verified (no eval set exists in repo). | Threshold may be too strict or too loose on real data. |
| 0.7 | Phase 3 WhatsApp `pending` default: the `/sync` endpoint hits Meta Graph API but template **submission** to Meta is still not implemented. Templates stay `pending` until someone syncs a template that was created manually in Meta. | ✅ Verified (no create-template call to Meta in router). | Out of the box, nobody can send a template created via our API. |

**Recommended immediate action:** Phase A below (fix 0.1–0.3, 0.5, then measure 0.6).

---

## 1. Codebase Snapshot (✅ measured)

| Area | Size | Notes |
|---|---|---|
| Backend `app/` | ~30 modules | largest: `tools` (3.7k lines), `channels` (2.4k), `core` (2.4k), `orchestration` (2.0k), `rag` (1.6k), `tenants` (1.4k) |
| Biggest files | `tenants/router.py` 1384, `database/models.py` 1197, `tools/router.py` 1065, `planner.py` 1049, `rag/router.py` 918, `agents/router.py` 893, `runtime.py` 789 | routers contain business logic |
| Tests | 70 backend test files, 142 pass / 2 skip; 1 Playwright spec in `projects/e2e` | **0 frontend unit tests** |
| Migrations | 31 Alembic versions | no migration was added for my Phase 5 changes (see 2.9) |
| Frontend | `App.tsx` 1998 lines, `AgentsPage` 1080, `FlowBuilder` 1011, `BusinessApisPage` 857 | monolithic components |
| Services (compose) | postgres, redis, mailpit, api, workers, admin-ui, public-chat-web, business-api | no LiveKit media worker |
| CI jobs | secret-scan, backend-tests, backend-pg-tests (just added), frontend-build | **no lint, type-check, dependency audit, or e2e** |

---

## 2. Issues Found

Severity: **P0** breaks correctness/security now · **P1** high risk · **P2** should fix · **P3** polish.

### 2.1 RAG
| Sev | Issue | Status |
|---|---|---|
| P1 | Regression 0.2 (semantic candidates dropped on PG for non-1536 dims). | ✅ |
| P1 | Real embeddings are created at **128 dims** (`resolve_default_embedding_config`) → pgvector HNSW path (1536 only) never used for them; accuracy of 128-dim truncated vectors is also lower. | ✅ |
| P1 | Default `KnowledgeBase.embedding_provider="mock"` (128-dim hash-style). Production blocks mock, but dev/staging silently runs with it and quality looks fine in demos. | ✅ |
| P2 | Embeddings are stored twice: JSON column `embedding_vector` + pgvector `embedding_vec`. Doubles storage; JSON path is what SQLite uses. | ✅ |
| P2 | No incremental re-indexing / document versioning / duplicate detection (checksum is computed but only used in an error string). | ✅ |
| P2 | Chunking is fixed-strategy; no table/heading-aware chunking for PDFs. | 🔎 |
| P2 | No retrieval evaluation (recall@k, MRR) or labelled Hindi/Hinglish set. | ✅ |
| P3 | `rerank_chunks` is a deterministic phrase booster; no cross-encoder / LLM rerank. | ✅ |

### 2.2 Orchestration, Planner, Chat runtime
| Sev | Issue | Status |
|---|---|---|
| P1 | Resume/clarification state machine issue 0.5. | 🔎 |
| P1 | `_is_compound_multi_step_request` is a keyword/intent-group heuristic. Misclassification either sends simple chat into DAG (latency + confirmation prompts) or keeps real workflows on the single-turn loop. No metrics on how often each path is taken. | ✅ heuristic, 🔎 impact |
| P1 | Entity extraction in `planner.py` is regex-only (`from X to Y`, `tomorrow`, `N passengers`). Fails on Hinglish ("Noida se Airport kal"), addresses, relative dates ("next Monday"), names. Real arguments should come from the LLM with schema-constrained output, regex only as fallback. | ✅ |
| P2 | `run_agent_turn` is a ~700-line function mixing quota, guardrails, memory, RAG, flows, DAG routing, tool loop, persistence. Very hard to test or change safely. | ✅ |
| P2 | Parallel-group DAG steps and compensation exist, but there is no test with a real HTTP tool failing mid-DAG (tests use `custom_executor`). | ✅ |
| P2 | Fallback from DAG to tool loop on any exception hides the root cause from the end user and from metrics (now logged, not alerted). | ✅ |
| P3 | JSONPath mapping supports only `$.a.b.c`; no array indexing or defaults. | ✅ |

### 2.3 Tools / OpenAPI / MCP
| Sev | Issue | Status |
|---|---|---|
| P1 | `_CONSTRAINT_KEYS` merge for `allOf` is "last writer wins". Conflicting constraints (e.g. two `maximum`s) should take the stricter one; `enum` should intersect. | ✅ |
| P1 | `apply-openapi` marks tools `disabled` but does **not** remove them from agents' `allowed_tool_names` snapshots or warn agents already published with that tool. | 🔎 |
| P2 | `apply-openapi` + onboarding create ApiTools without a DB-level uniqueness guard against races (`uq_tenant_tool_name` exists, so a conflict will 500 rather than merge). | ✅ constraint, 🔎 behaviour |
| P2 | Capability classification (`capability_engine.py`) is keyword-based; `GET`⇒`lookup` and `DELETE`⇒`cancellation` are blunt. Names like `get_fare` land in `fare_quote` only if text matches first. No tenant override UI. | ✅ |
| P2 | Module-level mutable state: `_HTTP_CIRCUIT_FAILS`, `_TENANT_STDIO_ACTIVE`, `_SEEN_WAMIDS`, `_SEEN_VOICE_EVENTS`, plugin `_REGISTRY`. Breaks under multiple API replicas (circuit breaker and dedup are per-process). WhatsApp dedup is documented as Redis-backed, but the in-process dict is still there as the fallback. | ✅ |
| P3 | `tools/router.py` is 1065 lines with 12 `AuditLog(...)` blocks copy-pasted. | ✅ |

### 2.4 Channels (WhatsApp, Voice)
| Sev | Issue | Status |
|---|---|---|
| P1 | Template submission to Meta is missing (0.7). | ✅ |
| P1 | No WhatsApp 24-hour customer-service-window enforcement: free-form sends outside the window will be rejected by Meta; code should fall back to an approved template. | 🔎 |
| P2 | No `message_template_status_update` webhook handling (status only changes on manual `/sync`). | ✅ |
| P2 | Voice: no always-on LiveKit media worker container; voice relies on webhooks only. | ✅ (compose) |
| P2 | `ws_manager.py` has 10 broad `except Exception`; swallowed errors can hide dropped realtime events. | ✅ count, 🔎 impact |

### 2.5 Security & configuration
| Sev | Issue | Status |
|---|---|---|
| P1 | Dev defaults exist for JWT, encryption key and superadmin password (`CHANGE_ME…`). Production validation rejects `CHANGE_ME`, which is good — but there is no startup warning in dev and the superadmin password default is a well-known string committed in repo. | ✅ |
| P1 | Rate limiting exists in 7 files but not centrally on all write endpoints (e.g. new `onboarding-pipeline`, `playground-verify`, `apply-openapi` have none; `playground-verify` runs LLM calls ×10 per request). | ✅ |
| P2 | 111 `scalars().all()` vs 52 `.limit(` in `app/`: many list endpoints are unbounded. | ✅ counts, 🔎 per endpoint |
| P2 | 27 bare `pass` statements and ~40 `except Exception` blocks across `app/` — some are legitimate cleanup, some hide failures. Needs a pass to classify. | ✅ counts |
| P2 | No dependency vulnerability scanning (`pip-audit`, `npm audit`) in CI. `requirements.txt` mixes runtime and test deps (pytest, aiosqlite in prod image). | ✅ |
| P3 | No `.gitattributes`; every `git add` warns about LF→CRLF, and diffs will be noisy for Windows/Linux contributors. | ✅ |

### 2.6 Database & migrations
| Sev | Issue | Status |
|---|---|---|
| P1 | SQLite tests (create_all) ≠ production schema (31 Alembic migrations, RLS, pgvector). Only 2 tests touch Postgres, both skipped locally. There is no check that `alembic upgrade head` matches `Base.metadata` (schema drift). | ✅ |
| P2 | Phase 5/4 changes use existing columns, but nothing guards that new model fields get migrations. Add an Alembic autogenerate-diff check in CI. | 🔎 |
| P2 | RLS tests (`test_phase48_postgres_rls_live.py`) need `POSTGRES_TEST_URL`; not wired into CI. | ✅ |

### 2.7 Frontend (`admin-ui`)
| Sev | Issue | Status |
|---|---|---|
| P1 | None of the Phase 3–5 backend features (clarification status, capability graph, contract diff apply, onboarding pipeline, playground verify) have UI. Users can only reach them by API. | ✅ (no references in `src`) 🔎 not grep-exhaustive |
| P2 | `App.tsx` 1998 lines; several 1000-line pages. Hard to maintain, slow to review. | ✅ |
| P2 | Zero unit/component tests; only 1 Playwright spec; e2e not in CI. | ✅ |
| P3 | No accessibility or i18n pass (the product serves Hindi/Hinglish users). | 🔎 |

### 2.8 CI / DevOps
| Sev | Issue | Status |
|---|---|---|
| P1 | No lint (`ruff` is configured in `pyproject.toml` but never run), no `mypy`, no `bandit`. | ✅ |
| P1 | CI result after my push is **unknown** to me. Previously 18 consecutive runs reportedly failed on `backend-tests`; I fixed the `ModuleNotFoundError` cause I could reproduce, but did not see a green run. | ✅ unknown |
| P2 | No Docker image build/scan in CI; no release/deploy workflow. | ✅ |
| P2 | Single Python version (3.12) tested; `pyproject` says `>=3.11`. | ✅ |
| P3 | No coverage reporting or minimum threshold. | ✅ |

### 2.9 Documentation
- ✅ `README.md`/`index.html` still describe items inconsistently with the code (e.g. "130 passed" in older sections, "STDIO sandbox pending" vs README claiming implemented). I updated headline numbers only; a full docs audit is outstanding.
- 🔎 `docs/dev/03_API_REFERENCE_AND_ENDPOINTS.md` almost certainly lacks the endpoints added in Phases 3–5.

---

## 3. Feature Opportunities (ordered by value ÷ effort)

### Tier 1 — Make the existing product trustworthy
1. **RAG evaluation harness** — labelled Q/A set (English + Hindi + Hinglish), recall@k / MRR / "answerable vs refuse" accuracy, run in CI, used to *tune* `min_confidence` and fusion weights. (Fixes 0.6; prerequisite for every other RAG change.)
2. **Dry-run / sandbox mode for tools** — `playground` channel executes tools with `dry_run=True` (validate args, call a "simulate" path or mock response) so pre-publish tests can't mutate real systems. (Fixes 0.4.)
3. **LLM-based argument extraction** — schema-constrained JSON extraction with the agent's own model, regex as fallback; supports Hinglish and relative dates; asks only for genuinely missing required fields.
4. **Dedicated workflow states** — `WAITING_INPUT` vs `WAITING_APPROVAL`, TTL, "cancel anytime", resume only when the message plausibly answers the open question.
5. **Meta template lifecycle** — submit template to Meta, store `meta_template_id`, handle `message_template_status_update` webhook, 24-hour window fallback to templates.

### Tier 2 — Differentiating features
6. **Capability Engine v2** — LLM-assisted endpoint classification, tenant override UI, auto-generated *workflow templates* (search→quote→book→pay) from the dependency graph, response-field mapping learned from `example_output`.
7. **API Contract Intelligence v2** — scheduled spec polling, breaking-change notifications, auto-update of agent tool allow-lists, per-tool "compatibility report", and rollback to previous spec version.
8. **Agent Test Suites** — saved regression cases per agent (prompt → expected tools/args/citations/keywords), run on every publish and on spec change; pass/fail gate before `is_public=True`.
9. **Onboarding as a resumable job** — each step recorded (`OnboardingRun` table), retries per step, UI progress; currently it is one synchronous request that can half-complete.
10. **Retrieval upgrades** — document versioning, incremental re-index by checksum, dedupe, hybrid with cross-encoder or LLM rerank, citation verification ("does the cited chunk actually support the sentence?").

### Tier 3 — Platform & scale
11. **Observability** — OpenTelemetry traces across chat→planner→tool→LLM, per-tenant cost & latency dashboards, DAG-vs-loop routing metrics, alert on fallback rate.
12. **Distributed state** — move circuit breakers, dedup caches, STDIO slot counters to Redis; remove per-process dicts.
13. **Central rate-limit & quota middleware** with per-route policies (LLM-heavy routes get stricter limits).
14. **Multi-language UX** — Hindi UI strings, language auto-detect for replies.
15. **Admin UI for new backend features** (capabilities graph view, contract diff & apply, onboarding wizard progress, playground verify results with tool/arg/citation panels).
16. **Voice** — LiveKit media worker container with health checks.
17. **Billing** — metered usage → invoices (cost ledger already exists).

---

## 4. Phased Plan

Each phase ends with: tests green locally, CI green on GitHub (I will check the actual run), docs updated, **then** push.

### Phase A — Fix what I broke & establish a trustworthy baseline (1–2 days)
- [x] Commit the `asyncpg → psycopg` CI fix and make `0032`/`0033`/`0034`/`0035` migrations idempotent on fresh PostgreSQL (`alembic upgrade head` `0001 -> 0035_learning_and_cost_intel` verified locally; check GitHub Actions run after push).
- [x] Fix retrieval regression 0.2: on PG, always include semantic candidates (skip SQL pre-filter when any KB's dims don't match the `1536`-dim `pgvector` column).
- [x] Run `test_pg_integration.py` and the RLS live test against a real local Postgres (`pgvector/pgvector:pg16`); verified `3 passed`.
- [x] Add `.gitattributes` (`* text=auto eol=lf`).
- [x] Add `ruff check` to CI and resolve all lint errors (`ruff check` passes with 0 errors).
- [x] Add `pip-audit` and `npm audit --omit=dev` and upgrade `pypdf` / `cryptography` (`pip-audit`: 0 known vulnerabilities).
- [x] Split `requirements.txt` into runtime vs `requirements-dev.txt`.
**Exit:** local PG migration chain, PG tests, `ruff`, `pip-audit`, and `pytest` are green; confirm GitHub Actions green after push.

### Phase B — Measure, then tune RAG (2–3 days)
- [x] Build `tests/rag_eval/` dataset (64 Q/A: 44 answerable EN/HI/Hinglish + 20 unanswerable) and `run_eval.py` reporting recall@k, MRR, refusal precision/recall/F1.
- [x] Re-tune `min_confidence` (`0.45`) and fusion weights + EN/HI/Hinglish stopword filtering from data; report committed in `tests/rag_eval/EVAL_REPORT.md` (Recall@1=0.9773, MRR=0.9773, Refusal F1=0.9744, 0 false refusals).
- [x] Align live embedding dimension strategy (`resolve_default_embedding_config` returns `1536` for Gemini/OpenAI so live KBs use `pgvector` HNSW `embedding_vec`).
- [x] Checksum-based duplicate detection across upload, URL ingest, and paste text.
**Exit:** eval report committed; threshold justified by numbers.

### Phase C — Safe execution & workflow correctness (3–4 days)
- [x] `dry_run` plumbing in `execute_unified_tool`; `playground` and onboarding tests use it by default (validates JSON Schema without mutating live systems).
- [x] Add `WAITING_INPUT` state + TTL (`clarification_ttl_sec=1800`) + unrelated-message guard; unit tests for expiry and non-hijack.
- [x] LLM-based argument extraction (`extract_entities_with_llm_fallback`) with regex fallback; Hinglish test cases.
- [x] Conflict-aware `allOf` merging (stricter min/max bounds, `enum` intersection) with tests.
- [x] Extract `_handle_dag_turn` stage from `run_agent_turn` while preserving behaviour.
- [x] Tool failure mid-DAG test using real `httpx.MockTransport` (not `custom_executor`) — also caught & fixed `_run_step_executor` `requires_confirmation` AttributeError.
**Exit:** playground can never mutate real systems; workflow state machine documented and tested.

### Phase D — Channels & integrations (3–4 days; needs real credentials to verify)
- [x] Meta template create/submit (`/templates/{id}/submit`) + `message_template_status_update` webhook + 24-hour window fallback (`/send-message`).
- [ ] Verify end-to-end against a Meta test WABA (unverified — requires real Meta WABA credentials).
- [x] Redis-backed HTTP circuit breaker (`api:cb:{connection_id}`), dedup, and STDIO slots (with in-process fallback).
- [x] Replace silent `except Exception: pass` in `ws_manager.py` with `logger.warning(...)` diagnostics.
**Exit:** templates go draft → pending → approved with no manual DB edits.

### Phase E — Frontend for new capabilities (4–6 days)
- [x] Onboarding Pipeline UI (`Run Full Onboarding Pipeline` in `BusinessOnboardingBanner.tsx`).
- [x] Capability Graph & Contract Safe Sync UI (`BusinessApisPage.tsx`).
- [x] Pre-Publish Playground Verify results panel (`AgentsPage.tsx` showing `ready_to_publish`, confidence, tools, citations).
- [x] Typed API contracts module (`apiContracts.ts`) + frontend unit tests (`npm test` in CI `frontend-build`).
- [ ] Split `App.tsx` (1998 lines) into routed feature modules & wire Playwright e2e into CI.
**Exit:** every Phase 3–5 backend endpoint is reachable from the UI and has at least one test.

### Phase F — Product differentiators (ongoing)
- [x] Agent Regression Gate on Publish (`enforce_eval_gate=true` on `POST /api/v1/agents/{id}/publish` running `EvalSuite` cases in `dry_run` mode).
- [x] Orchestration Observability Metrics (`GET /api/v1/ops/orchestration-metrics` — status breakdown + `planner_fallback_rate`).
- [x] Onboarding Run Tracking (`AuditLog` persistence + `GET /api/v1/tenants/me/onboarding-status`).
- [ ] **Strategic Future Plan (7 Pillars):**
  1. **Intelligent Workflow Generator *(High Priority)*:** Swagger connect → AI auto-generates `Search → Fare → Booking → Payment → Verify` workflow.
  2. **Intelligent Capability Registry:** Top-K selection out of 500+ tools + dependency/schema/permission graph.
  3. **Advanced Agent Orchestrator:** `Supervisor → Specialist → Tool → Verifier → Response` with retry, recovery & compensation.
  4. **Business Memory & Knowledge Graph:** Structured entity & relationship memory (past bookings, preferences, policies) across conversations.
  5. **Agent Execution Intelligence:** Full decision trace (tool chosen, why, arguments built, result, failure root cause).
  6. **Agent Simulation & Regression Lab:** Pre-publish 100–500 simulated customer conversations with API/param/answer/workflow failure reports.
  7. **Industry Capability Marketplace:** Ready-made agent templates, MCP servers, workflows, and API mappings per industry.
- [ ] Remaining engineering cleanup: `App.tsx` route splitting, Playwright CI job, `ruff` enforcement, and live external provider verification.

---

## 5. Priorities If You Only Do Five Things
1. Push the CI fix and **look at the real GitHub run** (Phase A).
2. Fix the PG semantic-candidate regression and run the PG tests on a real Postgres.
3. Build the RAG eval set and tune the confidence threshold from data.
4. Add dry-run to the playground so tests can't touch production APIs.
5. Add the UI for onboarding/playground/contract diff so the new backend is actually usable.

## 6. Verification Status (Verified vs. Unverified)
**Verified locally (2026-12-07):**
- Backend SQLite/API test suite (`pytest -q`: `186 passed, 3 skipped`).
- Live PostgreSQL (`pgvector/pgvector:pg16`): fresh-DB `alembic upgrade head` (`0001 -> 0035_learning_and_cost_intel`) + `test_pg_integration.py` + `test_phase48_postgres_rls_live.py` (`3 passed`).
- Static analysis & dependency audit: `ruff check` (`0 errors`) and `pip-audit` (`0 known vulnerabilities`).
- Admin UI: `npm test` (`2/2`) and `tsc -b && vite build`.

**Not verified (requires external credentials or CI execution):**
- Real behaviour against live external providers: Meta WhatsApp WABA, LiveKit SIP, Razorpay live, paid Gemini / OpenAI / Groq APIs.
- Browser E2E (Playwright) in CI.
- GitHub Actions run status for the latest push (check GitHub Actions tab after push).
- Load / concurrency behaviour, multi-replica behaviour.
