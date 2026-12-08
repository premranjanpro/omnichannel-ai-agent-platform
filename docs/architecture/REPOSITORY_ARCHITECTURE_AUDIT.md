# Repository Architecture Audit

**Repository:** `universal-ai-agent-platform-starter` (`projects/agent-platform-api`)  
**Audit Scope:** Full Python backend (`app/`), database models, LLM layer, Tool system, MCP integration, Agent runtime, Workflow engine, RAG/Memory, Channels, and Business services.

---

## 1. Executive Summary

The existing codebase implements a rich, multi-tenant Omnichannel AI Agent Platform with FastAPI, SQLAlchemy (async), pgvector/BM25 hybrid RAG, OpenAPI/Plugin/MCP tool execution, a graph-based Workflow Engine, a DAG Planner, and WhatsApp/Web/Voice channels.

However, incremental feature growth across ~100 phases introduced **significant architectural coupling, circular dependencies, duplicated execution paths, and bypassed abstractions**:

1. **Circular Module Dependencies** exist between:
   - `tools <-> mcp` (`tools/unified_registry.py` imports `mcp/hub.py`, while `mcp/universal_v2.py` imports `tools/commerce_tools.py`).
   - `tools <-> workflows` (`tools/unified_registry.py` imports `workflows/flow_engine.py`, while `workflows/flow_engine.py` imports `tools/executor.py`, `tools/policy.py`, and `workflows/action_registry.py` imports `tools/commerce_tools.py`).
   - `tools <-> plugins` (`tools/unified_registry.py` imports `plugins/registry.py`, while `plugins/router.py` imports `tools`).
   - `orchestration <-> workflows` (`orchestration/runtime.py` imports `workflows/conversational_flow.py`, while `workflows/flow_engine.py` imports `orchestration/runtime.py`).
   - `llm <-> models_registry` (`llm/factory.py` and `llm/structured.py` import `models_registry/router.py`, while `models_registry/router.py` imports `llm/factory.py`).
   - `rag -> tools` (`rag/router.py` imports `tools/ssrf.py`).
2. **Bypassed Interfaces**:
   - `app/orchestration/interfaces.py` defines `AgentBrainRunner` and `dispatch_agent_turn()`, yet `channels/public/router.py`, `channels/whatsapp/router.py`, `channels/voice/router.py`, and `workflows/flow_engine.py` all bypass it and import `run_agent_turn` directly from `app/orchestration/runtime.py`.
3. **Duplicated Execution & Evaluation Logic**:
   - Three separate orchestration/workflow runners exist: `orchestration/runtime.py` (tool loop), `orchestration/planner.py` (DAG `AgentExecutionRun`), and `workflows/flow_engine.py` (`FlowRun`), plus `workflows/conversational_flow.py` (`FlowRun` conversational state).
   - `workflows/flow_engine.py` and `workflows/conversational_flow.py` each implement their own `_eval_condition` and `_next_node_id`/`_pick_next_node` with inconsistent operator support.
   - `workflows/flow_engine.py` re-implements tool resolution (`ApiTool` SQL query + `execute_api_tool` + `get_federated_mcp_catalog` + `invoke_mcp_with_governance`) instead of calling a unified `ToolExecutionService` contract.
4. **Actual Runtime Bugs Found During Audit**:
   - **Broken MCP Approval Path in `workflows/flow_engine.py` (lines 583–591):** Constructs `ApprovalRequest(tenant_id=..., flow_run_id=..., tool_name=..., arguments_json=..., payload_hash=..., status="pending")`. `ApprovalRequest` in `database/models.py` has no `tool_name` or `arguments_json` columns and requires non-null `action_type` and `idempotency_key` — this raises `TypeError` at runtime if an MCP tool requiring confirmation is invoked in a workflow.
   - **Tool Output Wrapping Mismatch in `llm/mock_adapter.py` (lines 28–39):** `orchestration/runtime.py` wraps tool output in `{"untrusted_tool_output": tool_out, "security_note": ...}`, whereas `MockLLMProvider._build_reply` reads `parsed.get("result")` at the top level and misses the nested result.

---

## 2. Component-by-Component Audit

| Component | Implemented | Partially Implemented / Issues | Tightly Coupled / Direct Calls |
|---|---|---|---|
| **Agent Runtime** (`app/orchestration/runtime.py`, `interfaces.py`, `planner.py`, `context.py`) | `AgentBrainRunner` protocol, `dispatch_agent_turn`, multi-step tool loop, DAG planner, layered context, handoff, working memory. | `CanonicalMessage` / `CanonicalResponse` live inside `runtime.py` instead of a contracts module. Channels and workflows bypass `dispatch_agent_turn`. | Directly imports `rag.pipeline`, `tools.unified_registry`, `workflows.conversational_flow`, `llm.factory`, `delegation.broker`, `realtime.ws_manager`, `contacts.service`, `customers.service`. |
| **LLM Layer** (`app/llm/base.py`, `factory.py`, `mock_adapter.py`, `openai_compatible_adapter.py`, `structured.py`) | `LLMProvider` ABC, `ChatMessage`, `ToolSpec`, `LLMResponse`, `LLMToolResponse`, failover chain. | No provider adapter registry; `factory.py` hardcodes `mock` vs `OpenAICompatibleProvider`. `anthropic` is mapped to `OpenAICompatibleProvider`. | `factory.py` and `structured.py` import `database.models` and `models_registry.router` (cycle). |
| **Tool System** (`app/tools/unified_registry.py`, `executor.py`, `discovery.py`, `policy.py`, `ssrf.py`) | Unified `RegisteredToolBinding`, OpenAPI HTTP executor with SSRF/idempotency/retries, lifecycle/commerce tools, policy/RBAC checks. | No `ToolProvider` / `ToolExecutionService` abstraction; `unified_registry.py` uses a monolithic `if binding.kind == ...` switch. `ssrf.py` lives under `tools/` but is used by `rag/`. | Directly imports `mcp.hub`, `plugins.registry`, `workflows.flow_engine`, `payments.service`, `integrations.google_oauth`. |
| **MCP Layer** (`app/mcp/client.py`, `hub.py`, `universal_v2.py`, `router.py`, `v2_router.py`) | `stdio`/`sse`/`streamable_http` client, circuit breaker, OAuth token refresh, schema diffing, inbound MCP v2 server. | `hub.py` is called directly by `tools/unified_registry.py` and `workflows/flow_engine.py` instead of acting as a registered `ToolProvider`. | `universal_v2.py` directly imports `tools.commerce_tools`, `rag.pipeline`, `payments.service`, `email.dispatcher`, `growth.service`. |
| **Workflow Definition & Engine** (`app/workflows/flow_engine.py`, `conversational_flow.py`, `action_registry.py`, `recovery.py`) | `validate_flow_graph`, `execute_flow_graph`, `resume_flow_run`, `action_registry`, `conversational_flow`. | `conversational_flow.py` duplicates condition/edge logic. `flow_engine.py` bypasses `unified_registry.py` and breaks on MCP `ApprovalRequest`. | Directly imports `orchestration.runtime.run_agent_turn`, `tools.executor`, `mcp.hub`, `email.service`. |
| **RAG & Memory** (`app/rag/pipeline.py`, `retriever.py`, `ingestion.py`, `chunker.py`, `extractor.py`, `app/embeddings/`) | Hybrid BM25/tsvector + pgvector cosine + RRF, query rewriting, confidence gate, prompt injection fencing. | `pipeline.py` directly calls `hybrid_search` (pgvector/SQLAlchemy) with no `VectorRetriever` interface to swap vector stores. | `rag/router.py` imports `tools.ssrf`. `retriever.py` directly queries `DocumentChunk` SQLAlchemy model. |
| **Channels** (`app/channels/public/`, `whatsapp/`, `voice/`, `outbox.py`) | Inbound/outbound handling for Web Chat, WhatsApp, LiveKit Voice, durable outbox. | No common `ChannelAdapter` interface. Plugin-specific UI card logic (`google-calendar`, `razorpay-payments`) is hardcoded in `public/router.py`. | All three channel routers directly import `run_agent_turn` from `orchestration.runtime`. |
| **Business & Integrations** (`commerce/`, `payments/`, `growth/`, `email/`, `contacts/`, `customers/`, `plugins/`) | Full vertical domain services, Stripe/Razorpay adapters, email dispatcher, Tier 1 plugin auto-discovery. | `payments` and `commerce`/`growth` have bidirectional imports. | `plugins` and `tools` are bidirectionally coupled. |

---

## 3. Broken / Fragile Integration Paths Identified

1. **`flow_engine.py` -> MCP `ApprovalRequest`**: Missing `action_type`, `payload_json`, `idempotency_key`; passes invalid `tool_name` and `arguments_json` kwargs.
2. **`flow_engine.py` -> `call_tool` inconsistency**: `action_registry` branch writes result to `state[output_var]` (default `tool_result`) and skips `last_tool_result` / `save_as`, whereas OpenAPI and MCP branches write to `state["last_tool_result"]` and `state[save_as]`.
3. **Workflow `ai_reply` -> `run_agent_turn` bypass**: Ignores any alternative `AgentBrainRunner` registered via `register_brain_engine`.
4. **Channels -> `run_agent_turn` bypass**: Ignores `register_brain_engine` / `dispatch_agent_turn`.
5. **MCP Disabling**: Because `tools/unified_registry.py` and `workflows/flow_engine.py` statically import `app.mcp.hub`, MCP cannot be cleanly disabled or replaced as an independent provider.
