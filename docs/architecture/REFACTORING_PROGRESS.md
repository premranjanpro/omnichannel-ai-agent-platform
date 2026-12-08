# Refactoring Progress & Final Verification Report

## 1. What Was Wrong (Audit Findings)
- **Circular Dependencies**: `tools <-> mcp`, `tools <-> workflows`, `tools <-> plugins`, `orchestration <-> workflows`, `llm <-> models_registry`, `rag -> tools`.
- **Bypassed Interfaces**: Channels (`public`, `whatsapp`, `voice`) and `workflows/flow_engine.py` bypassed `dispatch_agent_turn()` (`app/orchestration/interfaces.py`) and imported `run_agent_turn` directly from `app/orchestration/runtime.py`.
- **Monolithic Tool Coupling**: `app/tools/unified_registry.py` hardcoded `if binding.kind == ...` branches and statically imported `app.mcp.hub` and `app.workflows.flow_engine`.
- **Duplicated Workflow Logic**: `flow_engine.py` and `conversational_flow.py` duplicated condition evaluation and edge routing with inconsistent operator support. `flow_engine.py` also bypassed `unified_registry.py` and directly imported `app.mcp.hub`.
- **Broken MCP Approval Path**: `flow_engine.py` constructed `ApprovalRequest(tool_name=..., arguments_json=...)` with invalid column names and missing required `action_type` / `idempotency_key` fields.
- **Mock LLM Tool Wrapping Mismatch**: `MockLLMProvider._build_reply` looked for `parsed.get("result")` at top level instead of unwrapping `untrusted_tool_output` sent by `runtime.py`.

## 2. What Was Fixed
1. **LLM Provider Layer (`app/llm/factory.py`, `structured.py`, `mock_adapter.py`)**:
   - Added pluggable `register_llm_provider` / `unregister_llm_provider` / `list_llm_providers` / `reset_llm_providers` registry.
   - Removed `app.models_registry.router` imports from `app/llm/factory.py` and `app/llm/structured.py` (eliminating `llm <-> models_registry` cycle).
   - Fixed `MockLLMProvider._build_reply` to unwrap `untrusted_tool_output`.
2. **Tool System & MCP Isolation (`app/tools/contracts.py`, `unified_registry.py`, `app/mcp/tool_provider.py`, `app/workflows/tool_provider.py`)**:
   - Introduced `ToolProvider` ABC, `ToolExecutionContext`, `RegisteredToolBinding`, and `ToolProviderRegistry`.
   - Extracted `McpToolProvider` into `app/mcp/tool_provider.py` and `WorkflowActionToolProvider` into `app/workflows/tool_provider.py`.
   - Refactored `app/tools/unified_registry.py` to discover and execute tools uniformly via registered `ToolProvider` adapters.
3. **Agent Runtime Contracts (`app/orchestration/contracts.py`, `interfaces.py`, `runtime.py`)**:
   - Extracted `CanonicalMessage`, `CanonicalResponse`, and `QuotaExceededError` into `app/orchestration/contracts.py`.
4. **Workflow Definition & Engine (`app/workflows/evaluator.py`, `conversational_flow.py`, `flow_engine.py`)**:
   - Extracted shared `lookup_path`, `interpolate_value`, `eval_condition`, `resolve_condition_spec`, `pick_next_node` into `app/workflows/evaluator.py`.
   - Updated `flow_engine.py` to invoke `dispatch_agent_turn` for `ai_reply` nodes and `collect_agent_tools` + `execute_unified_tool` for `call_tool` nodes (removing direct `app.mcp.hub` imports).
   - Fixed `ApprovalRequest` creation in `flow_engine.py` to use `action_type="tool_call"`, `payload_json`, and `idempotency_key`.
5. **RAG & Core SSRF (`app/rag/contracts.py`, `retriever.py`, `pipeline.py`, `app/core/ssrf.py`, `app/tools/ssrf.py`)**:
   - Moved SSRF validation to `app/core/ssrf.py` (with re-export in `app/tools/ssrf.py`), removing `rag -> tools` dependency.
   - Added `VectorRetriever` ABC and `register_vector_retriever` / `get_vector_retriever` registry; updated `run_rag_pipeline` to use `get_vector_retriever()`.
6. **Channel Layer (`app/channels/contracts.py`, `public/router.py`, `whatsapp/router.py`, `voice/router.py`)**:
   - Added `ChannelAdapter`, `ChannelInboundEvent`, `DefaultChannelAdapter`, `register_ui_card_builder`, and `build_ui_cards`.
   - Updated all channel routers to route turns through `dispatch_agent_turn` via `app/orchestration/contracts.py` & `interfaces.py`, and removed hardcoded plugin-specific UI card builders from `public/router.py`.

## 3. Replaceability Status
- **Independently Replaceable**: LLM Providers, Tool Providers (Native, Plugin, OpenAPI, Custom), MCP Integration, Agent Brain Runtime, RAG Vector Retriever, Channel Adapters, Channel UI Card Builders, Workflow Action Handlers.
- **Remaining Incremental Coupling (Out of Scope / Future Cleanup)**:
  - `app/orchestration/planner.py` (DAG planner) and `app/workflows/flow_engine.py` remain two distinct execution models (`AgentExecutionRun` vs `FlowRun`).

## 4. Verification Results
- **Full Pytest Suite** (`pytest -q --tb=short`): **227 passed, 3 skipped (Postgres-only RLS tests), 0 failed** in 220.64s.
- **Mandatory Replaceability Suite** (`tests/test_architecture_replaceability.py`): **7 passed** (including native `AnthropicProvider`).
- **Ruff Lint Check** (`ruff check` across all modified/new modules): **All checks passed (0 errors)**.

## 4. Modified & Created Files
- **Created**:
  - `app/llm/anthropic_adapter.py` (native Anthropic `/v1/messages` adapter)
  - `app/core/ssrf.py`
  - `app/tools/contracts.py`
  - `app/mcp/tool_provider.py`
  - `app/workflows/tool_provider.py`
  - `app/workflows/evaluator.py`
  - `app/orchestration/contracts.py`
  - `app/rag/contracts.py`
  - `app/channels/contracts.py`
  - `tests/test_architecture_replaceability.py`
  - `docs/architecture/REPOSITORY_ARCHITECTURE_AUDIT.md`
  - `docs/architecture/DEPENDENCY_MAP.md`
  - `docs/architecture/MODULE_BOUNDARIES.md`
  - `docs/architecture/COMMON_CONTRACTS.md`
  - `docs/architecture/REPLACEABILITY_MATRIX.md`
  - `docs/architecture/REFACTORING_PROGRESS.md`
- **Modified**:
  - `app/llm/factory.py`, `app/llm/structured.py`, `app/llm/mock_adapter.py`
  - `app/tools/unified_registry.py`, `app/tools/ssrf.py`
  - `app/mcp/hub.py`, `app/mcp/router.py`, `app/mcp/universal_v2.py` (decoupled from `app.tools.ssrf` and top-level domain-service imports)
  - `app/orchestration/interfaces.py`, `app/orchestration/planner.py`, `app/orchestration/runtime.py`
  - `app/workflows/conversational_flow.py`, `app/workflows/flow_engine.py`
  - `app/rag/retriever.py`, `app/rag/pipeline.py`, `app/rag/router.py`
  - `tests/test_phase57_production_hardening.py`, `tests/test_phase75_p0_workflow_mcp_enforcement.py`, `tests/test_phase77_p1_security_workflow_gaps.py` (updated monkeypatch targets to `app.core.ssrf.socket.getaddrinfo` and `app.mcp.tool_provider.invoke_mcp_with_governance`)
