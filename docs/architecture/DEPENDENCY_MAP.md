# Dependency Map

## 1. Current State (Pre-Refactoring AST Import Scan)

Observed direct cross-module imports in `projects/agent-platform-api/app/`:

```text
channels       -> orchestration.runtime (direct), rag, customers, email, feedback, realtime, database
workflows      -> orchestration.runtime (direct), tools.executor (direct), mcp.hub (direct), email.service (direct), growth
orchestration  -> workflows.conversational_flow, tools.unified_registry, tools.discovery, rag.pipeline, llm.factory, delegation, domains, realtime, contacts, customers
tools          -> mcp.hub, plugins.registry, workflows.flow_engine, payments.service, integrations.google_oauth, commerce, llm.base, autopilot
mcp            -> tools.commerce_tools, workflows, orchestration, rag.pipeline, payments.service, email.dispatcher, growth.service, domains
rag            -> embeddings.factory, tools.ssrf, incidents, database
llm            -> models_registry.router, billing_cost.ledger, core, database
```

### Critical Circular Dependencies (Pre-Refactoring)
1. `tools <-> mcp`
2. `tools <-> workflows`
3. `tools <-> plugins`
4. `orchestration <-> workflows`
5. `llm <-> models_registry`
6. `payments <-> commerce` / `payments <-> growth`

---

## 2. Target Architecture (Dependency Inversion)

```text
Channels (Web Chat / WhatsApp / Voice)
   │  (depends only on ChannelAdapter + AgentRuntimeContract)
   ▼
Agent Runtime (orchestration/interfaces.py + orchestration/contracts.py)
   ├──► LLMContract (app/llm/base.py + registry) ◄── OpenAI / Gemini / Anthropic / Groq / Local / Mock Adapters
   ├──► ToolExecutionContract (app/tools/contracts.py)
   │       ├──► NativePluginToolProvider (app/plugins/)
   │       ├──► OpenAPIToolProvider (app/tools/providers/openapi_provider.py)
   │       ├──► BuiltinToolProvider (app/tools/providers/builtin_provider.py)
   │       ├──► WorkflowActionToolProvider (registered by app/workflows/)
   │       └──► McpToolProvider (registered by app/mcp/ — optional & replaceable)
   ├──► RagRetrieverContract (app/rag/contracts.py) ◄── HybridPgVectorRetriever / InMemoryRetriever
   │       └──► EmbeddingContract (app/embeddings/base.py) ◄── OpenAI / Gemini / Ollama / Mock Adapters
   └──► ConversationalFlowContract / MemoryContract

Workflow Engine (app/workflows/flow_engine.py + evaluator.py)
   ├──► AgentRuntimeContract (dispatch_agent_turn)
   └──► ToolExecutionContract (execute_tool_by_name)
```

### Dependency Rules Enforced
- **No static imports of `app.mcp` inside `app.tools`, `app.orchestration`, or `app.workflows`.**
- **No static imports of `app.workflows` inside `app.tools`.**
- **No static imports of `app.orchestration.runtime` inside `app.channels` or `app.workflows`.**
- **No static imports of `app.tools` inside `app.rag`.**
- **No static imports of `app.models_registry.router` inside `app.llm`.**
