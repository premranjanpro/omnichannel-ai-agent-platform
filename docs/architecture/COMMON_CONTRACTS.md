# Common Contracts

This document defines the stable, provider-independent contracts connecting the platform's modules.

---

## 1. Agent Runtime Contract (`app/orchestration/contracts.py` & `app/orchestration/interfaces.py`)

- **`CanonicalMessage`**: Channel-agnostic inbound message (`tenant_id`, `agent_id`, `text`, `channel`, `external_user_id`, `conversation_id`, `reply_to_message_id`, `metadata`).
- **`CanonicalResponse`**: Channel-agnostic agent output (`conversation_id`, `message_id`, `reply`, `channel`, `provider`, `model`, `input_tokens`, `output_tokens`, `latency_ms`, `citations`, `actions_performed`, `paused_for_human`, `cache_hit`, `blocked_by_guardrail`, `rag_confidence`, `rag_low_confidence`, `flow_state`).
- **`AgentBrainRunner` (Protocol)**: `async def __call__(self, db: AsyncSession, msg: CanonicalMessage) -> CanonicalResponse`
- **`dispatch_agent_turn(db, msg, *, engine_name=None)`**: Single entry point used by Channels and Workflow `ai_reply` nodes.

## 2. LLM Provider Contract (`app/llm/base.py` & `app/llm/factory.py`)

- **`LLMProvider` (ABC)**:
  - `provider_name: str`
  - `async def generate(messages, *, model, temperature) -> LLMResponse`
  - `async def generate_with_tools(messages, tools, *, model, temperature) -> LLMToolResponse`
  - `async def stream(messages, *, model, temperature) -> AsyncIterator[StreamChunk]`
- **Provider Registry**: `register_llm_provider(name, builder)`, `unregister_llm_provider(name)`, `list_llm_providers()`, `get_llm_provider(...)`.

## 3. Tool System Contract (`app/tools/contracts.py`)

- **`ToolSpec`**: Provider-neutral tool schema (`name`, `description`, `parameters_schema`).
- **`ToolBinding`**: Common representation of any tool regardless of source (`spec`, `kind`, `raw_tool_name`, `risk_level`, `requires_confirmation`, `timeout_sec`, `retry_policy`, `idempotent`, `cost_estimate_inr`, `provider_payload`).
- **`ToolExecutionContext`**: Execution metadata (`tenant_id`, `agent_id`, `conversation_id`, `caller_role`, `server_approved`, `approval_request_id`, `idempotency_key`, `dry_run`, `transport`).
- **`ToolProvider` (ABC)**:
  - `provider_kind: str`
  - `async def discover_tools(db, *, tenant_id, agent_id, audience_role, allowed_set, ...) -> list[ToolBinding]`
  - `async def execute_tool(db, *, ctx: ToolExecutionContext, binding: ToolBinding, arguments: dict[str, Any]) -> dict[str, Any]`
- **Tool Provider Registry**: `register_tool_provider(provider)`, `unregister_tool_provider(kind)`, `get_tool_provider(kind)`, `list_tool_providers()`.

## 4. RAG & Embedding Contracts (`app/rag/contracts.py` & `app/embeddings/base.py`)

- **`RetrievedChunk`**: Normalized chunk (`chunk_id`, `document_id`, `knowledge_base_id`, `filename`, `page_number`, `chunk_index`, `content`, `lexical_score`, `semantic_score`, `hybrid_score`).
- **`VectorRetriever` (ABC)**:
  - `retriever_name: str`
  - `async def search(db, *, tenant_id, knowledge_base_ids, query, top_k, min_score, document_ids, allowed_roles) -> list[RetrievedChunk]`
- **Retriever Registry**: `register_vector_retriever(name, retriever)`, `get_vector_retriever(name)`.
- **`EmbeddingProvider` (ABC)**: `async def embed_texts(texts, *, model, dimensions) -> list[list[float]]`.

## 5. Channel Contract (`app/channels/contracts.py`)

- **`ChannelInboundEvent`**: Normalized inbound channel payload (`tenant_id`, `agent_id`, `channel`, `external_user_id`, `text`, `conversation_id`, `reply_to_message_id`, `metadata`).
- **`ChannelAdapter` (ABC)**:
  - `channel_name: str`
  - `def to_canonical_message(event: ChannelInboundEvent) -> CanonicalMessage`
  - `def format_outbound(response: CanonicalResponse) -> dict[str, Any]`
  - `async def handle_turn(db, event: ChannelInboundEvent, *, engine_name=None) -> dict[str, Any]` (delegates to `dispatch_agent_turn`).
- **Channel Registry**: `register_channel_adapter(adapter)`, `get_channel_adapter(channel_name)`.
