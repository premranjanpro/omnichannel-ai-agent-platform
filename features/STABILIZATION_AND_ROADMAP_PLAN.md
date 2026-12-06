# Stabilization & Production Readiness Plan (Phase-by-Phase)

> **Purpose:** Audit analysis + concrete, phase-by-phase execution plan to turn the existing codebase from "implemented in parts" into a verified, CI-green, production-ready platform.

---

## 1. Audit Analysis: What Will Actually Change

After cross-checking the audit against the live repository (`projects/agent-platform-api` and `.github/workflows/ci.yml`), here is the exact state and what needs to change:

| Priority | Area | Verified Codebase State | What Will Change |
| :--- | :--- | :--- | :--- |
| **P0** | **RAG Confidence Gate** (`app/rag/retriever.py`, `app/rag/pipeline.py`) | `rrf_k = 60.0` gives max RRF `2/61 ≈ 0.0328`, plus max coverage boost `0.02` = **max `0.0528`**. `pipeline.py` sets `min_confidence = 0.08`, so **every** query fails the confidence gate. | Normalize `hybrid_score` to `[0.0, 1.0]` (normalized RRF + semantic/lexical signal + coverage) and calibrate `min_confidence` against real relevant vs. irrelevant queries. |
| **P1** | **Backend CI Failure** (`.github/workflows/ci.yml`) | `ci.yml` runs `pytest -q` in `projects/agent-platform-api`. Running `pytest -q` directly fails immediately in `tests/conftest.py:6` with `ModuleNotFoundError: No module named 'app'`. | Switch CI to `python -m pytest -q` (and/or configure `pythonpath = ["."]` in `pyproject.toml`), run the full suite to fix any failing tests, and add a PostgreSQL service job for PG-only features. |
| **P1** | **Chat ↔ Durable Orchestration** (`app/orchestration/runtime.py`, `app/orchestration/planner.py`) | `runtime.py` already has a partial hook (`_is_compound_multi_step_request` → `create_and_run_orchestration`), **but** it silently swallows exceptions (`except Exception: dag_handled = False`), doesn't pass conversation context/entities, and doesn't handle pause/confirmation/clarification loops in chat. | Unify `run_agent_turn()` and `create_and_run_orchestration()` with structured context passing, visible fallback diagnostics, and interactive confirmation/clarification resume across turns. |
| **P1** | **Deterministic Planner** (`app/orchestration/planner.py`) | `create_dynamic_plan_from_tools()` generates steps (`s1_search`, `s2_fare`, `s3_book`, `s4_payment`) with **empty `arguments={}`**. Also `build_structured_llm_plan()` silently swallows exceptions without surfacing failure reasons. | Add schema-aware argument extraction from user message + conversation memory, dependency-based output→input mapping (`{{steps.<key>.output.<field>}}`), clarification prompts for missing required args, and explicit `fallback_reason` logging. |
| **P1** | **WhatsApp Template Status** (`app/channels/whatsapp/router.py`) | `POST /templates` and `POST /templates/seed-defaults` hardcode `status="approved"`, bypassing Meta approval even though `sync_whatsapp_template_status()` already exists. | Default new/seeded templates to `status="pending"` (unless synced from Meta or explicitly marked sandbox/mock), wire Meta Graph API template registration + status sync, and block sending unapproved templates in live mode. |
| **High** | **OpenAPI `allOf` Merging** (`app/tools/openapi_importer.py`) | `_resolve_ref()` merges `properties`, `required`, and `description` in `allOf`, dropping validation constraints (`minLength`, `maxLength`, `minimum`, `maximum`, `pattern`, `enum`, `format`, `additionalProperties`). | Preserve and merge JSON Schema constraints across `allOf` sub-schemas (including nested property schemas) and enforce them during tool argument validation. |
| **High** | **RAG Retriever Scalability** (`app/rag/retriever.py`) | Loads all `DocumentChunk` rows for the KB(s) into Python memory and computes BM25 in Python. | Use PostgreSQL full-text search (`tsvector` + `ts_rank_cd` with GIN index) for lexical candidate pre-filtering on PostgreSQL, keeping Python BM25 only as the SQLite test fallback. |
| **Medium** | **RAG Ingestion Retry Idempotency** (`app/rag/ingestion.py`) | Commits `DocumentChunk` rows first, then syncs `pgvector` `embedding_vec`. Failure in pgvector sync leaves partial/stale chunks; retries insert duplicates. | Clean up prior chunks for `document_id` (or replace atomically in a single transaction) before inserting on retry, and make pgvector sync part of the atomic commit path. |
| **High** | **PostgreSQL vs SQLite Test Gap** (`tests/`, `ci.yml`) | Tests run only on SQLite (`aiosqlite`), leaving Alembic migrations, `pgvector`, `tsvector`, and RLS policies untested in CI. | Add a PostgreSQL + `pgvector` CI job running migrations and integration tests for retrieval, ingestion, and tenant RLS isolation. |

---

## 2. Phase-by-Phase Execution Plan

### Phase 1 — Emergency Stabilization (CI Green + RAG Confidence Fix)
**Goal:** Stop CI from failing on every commit and fix the P0 RAG confidence bug that breaks grounded answers.

1. **Fix Backend CI (`.github/workflows/ci.yml` & `pyproject.toml`):**
   - Change `run: pytest -q` to `run: python -m pytest -q` in `ci.yml`.
   - Add `pythonpath = ["."]` under `[tool.pytest.ini_options]` in `pyproject.toml` so `pytest` works regardless of invocation style.
   - Run the full backend test suite locally (`python -m pytest -q`) and fix any latent test failures.
2. **Calibrate RAG Scoring & Confidence Gate (`app/rag/retriever.py`, `app/rag/pipeline.py`):**
   - Normalize RRF score to `[0.0, 1.0]` relative to theoretical max `2.0 / (rrf_k + 1.0)` (or compute a bounded `[0.0, 1.0]` hybrid confidence combining normalized RRF, top semantic cosine, and query-term coverage).
   - Recalibrate `min_confidence` in `RAGPipelineConfig` (e.g., `0.35`–`0.45` on the normalized `[0.0, 1.0]` scale) and verify with unit tests covering:
     - Exact/relevant match → passes confidence gate.
     - Unrelated/empty query → triggers low-confidence fallback cleanly.

**Exit Criteria:** `python -m pytest -q` passes 100%, CI `backend-tests` passes, and RAG confidence gate accurately separates relevant vs. irrelevant queries.

---

### Phase 2 — Data & Ingestion Reliability (RAG Scalability, Idempotency & OpenAPI Schema Fidelity)
**Goal:** Fix data-layer correctness and performance bottlenecks before scaling orchestration.

1. **RAG Ingestion Idempotency (`app/rag/ingestion.py`):**
   - Before inserting new `DocumentChunk` rows on ingestion or retry, delete any existing `DocumentChunk` rows for `doc.id` within the same transaction.
   - Write `embedding_vec` atomically (or ensure failure rolls back the chunk insert so failed jobs never leave half-indexed documents).
   - Add retry test: simulate failure after chunk prep / pgvector step → retry → verify exact chunk count (zero duplicates).
2. **RAG Hybrid Retrieval Scalability (`app/rag/retriever.py`, Alembic migration if needed):**
   - On PostgreSQL, push lexical candidate selection to SQL (`to_tsvector` / `plainto_tsquery` + `ts_rank_cd`, limited to `top_k * 8`) instead of `SELECT *` on all KB chunks.
   - Keep Python BM25 fallback strictly for SQLite tests.
3. **OpenAPI `allOf` Constraint Preservation (`app/tools/openapi_importer.py`):**
   - Preserve schema validation keywords (`minLength`, `maxLength`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`, `pattern`, `enum`, `format`, `default`, `additionalProperties`) when merging `allOf` sub-schemas.
   - Add unit tests in `tests/test_phase55_openapi_importer.py` for complex `allOf` + `$ref` schemas with constraints.

**Exit Criteria:** Retry ingestion produces zero duplicate chunks, PG lexical retrieval avoids full-table Python loads, and `allOf` schemas retain all validation constraints.

---

### Phase 3 — Planner, Chat-to-Orchestration & WhatsApp Lifecycle Fixes
**Goal:** Make multi-step workflows, argument collection, and WhatsApp templates actually work end-to-end.

1. **Planner Argument Extraction, Mapping & Diagnostics (`app/orchestration/planner.py`):**
   - Replace silent `except Exception:` in `build_structured_llm_plan()` with structured logging + storing `planner_fallback_reason` in `AgentExecutionRun.context_json`.
   - Upgrade `create_dynamic_plan_from_tools()` to:
     - Inspect each selected tool's JSON Schema (`parameters.properties`, `required`).
     - Extract matching entities/arguments from `user_request` and `initial_context` (e.g., `pickup`, `drop`, `date`, `passengers`, `vehicle_type`).
     - Wire dependency-based data mappings between steps (e.g., passing `fare`/`quote` or `booking_id` from `s1_search` / `s3_book` output into `s4_payment`).
     - Emit a structured `needs_clarification` / `missing_arguments` step or pause state when required fields are missing instead of calling tools with `{}`.
2. **Unify Normal Chat & Durable Orchestration (`app/orchestration/runtime.py`):**
   - Pass extracted conversation context, customer memory, and recent turns into `create_and_run_orchestration(..., initial_context=...)`.
   - Surface orchestration failures/pauses (clarification needed, awaiting human approval) cleanly back to the chat user and support resuming the paused `AgentExecutionRun` on the next user reply.
   - Log and record incidents/diagnostics when orchestration falls back instead of swallowing exceptions silently.
3. **WhatsApp Template Approval Sync (`app/channels/whatsapp/router.py`):**
   - Change default status in `POST /templates` and `POST /templates/seed-defaults` from `"approved"` to `"pending"` (with an explicit `sandbox_auto_approve` or mock-mode flag only for local/mock testing).
   - Wire Meta Graph API template submission + status fetch into `sync_whatsapp_template_status()`, and add a `POST /api/v1/channels/whatsapp/templates/sync` endpoint + webhook handler for `message_template_status_update`.

**Exit Criteria:** Compound booking/payment requests in chat populate real tool arguments, ask clarifying questions when inputs are missing, resume paused runs, and WhatsApp templates follow real `pending → approved/rejected` lifecycle.

---

### Phase 4 — PostgreSQL Integration CI & End-to-End Verification
**Goal:** Close the SQLite-vs-PostgreSQL test gap so production behavior is verified automatically.

1. **PostgreSQL CI Job (`.github/workflows/ci.yml`):**
   - Add a `backend-pg-tests` job using `pgvector/pgvector:pg16` service container.
   - Run `alembic upgrade head`, pgvector retrieval/ingestion tests, and tenant RLS isolation tests.
2. **End-to-End Smoke Verification:**
   - Verify the complete flow: Tenant signup → Industry template apply → Swagger import → RAG ingest → Playground multi-step booking + payment link → Live Inbox replay.

**Exit Criteria:** Both SQLite unit tests and PostgreSQL integration tests pass in CI.

---

### Phase 5 — The 6 Core Product Improvements (Turning Architecture into a Verified Product)
Once Phases 1–4 stabilize the core engine, build out the 6 strategic improvements in order:

1. **Universal Business Capability Engine:**
   - Auto-classify imported Swagger/OpenAPI endpoints into capability groups (`search`, `booking`, `lookup`, `cancellation`, `payment`).
   - Auto-infer tool dependencies and input/output field mappings, and auto-bind relevant tools to industry agents.
2. **Intelligent Business Onboarding Pipeline:**
   - One cohesive pipeline: Register → Detect Industry → Clone Agent Template → Import Swagger + Auth → Ingest RAG KB → Validate Tools/Health → Run Automated Test Conversation → Publish.
3. **Real Workflow Orchestrator (Full Loop):**
   - `User → Intent → Planner → Specialist Agents → MCP/API Tools → Verification → Response` with persistent checkpoints, retries, human-in-the-loop approvals, and compensation rollbacks wired into live chat.
4. **API Contract Intelligence:**
   - Swagger re-import diffing: detect added tools, removed tools, and breaking schema changes; flag/disable incompatible tool bindings and notify the tenant before breaking live agents.
5. **RAG Intelligence Upgrade:**
   - Document versioning, incremental re-indexing, chunk deduplication, calibrated hybrid retrieval + reranking, source-level citation verification, and automated retrieval evaluation metrics.
6. **Agent Testing Playground (Pre-Publish Verification):**
   - Interactive & automated test runner before Publish showing: exact API tools called, exact arguments sent, RAG chunks retrieved, hallucination/grounding check, multi-step booking completion, and payment link generation.
