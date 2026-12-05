# Phases and Acceptance Tests

## Phase 0 — Foundation
- Repository structure documented.
- PostgreSQL + pgvector starts through Docker Compose.
- Health check passes.
- `CREATE EXTENSION vector` succeeds.
- `.env.example` contains placeholders only.

## Phase 1 — LLM foundation
- Health endpoint returns success.
- Chat endpoint validates input.
- Mock provider tests pass without network/API key.
- Configured provider can be smoke-tested.
- Errors are safe and actionable.
- Request flow is documented.

## Phase 2 — lexical RAG
- Sample PDFs ingest.
- Text extraction and page metadata work.
- Chunking is deterministic.
- BM25/TF-IDF retrieves relevant chunks.
- Answer includes source file/page.
- Unknown question produces a safe no-answer.

## Phase 3 — embedding RAG
- Embedding model and dimension are recorded.
- Chunks are embedded and stored in pgvector.
- Semantic paraphrase test retrieves the expected chunk.
- Tenant/knowledge-base filters are applied.
- Similarity score and source are visible.
- Manual vector math experiment is separately documented.

## Phase 4 — API and tool calling
- Business API runs independently.
- OpenAPI docs available.
- Agent tool schema validates.
- Tool executor calls only registered endpoints.
- Timeout and API errors are handled.
- Side-effecting API requires approval.

## Phase 5–7 — agents, orchestration and MCP
- Basic agent loop has a bounded step count.
- Tool call proposal is separate from trusted execution.
- Tool results return to the model.
- Multi-step run has traceable state.
- MCP client discovers and calls a sample server tool.
- MCP failures do not crash the platform.

## SaaS security tests
- Tenant A cannot read Tenant B documents.
- Tenant A cannot query Tenant B vectors.
- Tenant A cannot access Tenant B conversations.
- User without role cannot invoke restricted tool.
- Public agent cannot access admin tools.
- Credential values are absent from logs.

## Action tests
- Email draft shown before send.
- Approval is bound to exact recipient/subject/body.
- Duplicate action uses idempotency protection.
- File download checks permissions and expiry.
