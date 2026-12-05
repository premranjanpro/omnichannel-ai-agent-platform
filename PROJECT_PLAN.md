# Product Plan — Universal Multi-Tenant AI Agent Platform

## 1. Product vision

Build a configurable SaaS platform where an organisation can register, invite users, create one or more agents, upload its own knowledge, connect approved APIs, configure email, test the agent and publish a tenant-specific chat URL.

The same core engine should support school, healthcare, cab/fleet, HR, e-commerce, hotel, real estate and other workflows through tenant configuration, knowledge bases, tools, prompts and permissions—not industry-specific forks of the core engine.

## 2. Product outcomes

A tenant should be able to:
1. Register and create an organisation (tenant).
2. Invite users and assign roles.
3. Create multiple agents.
4. Upload PDF/DOCX/TXT/CSV knowledge sources.
5. Create knowledge bases and attach them to agents.
6. Connect APIs manually or import an OpenAPI/Swagger document.
7. Review generated API tools, test them and explicitly approve them.
8. Configure an email provider.
9. Test the agent in a private playground.
10. Publish a public URL or embed/API endpoint.
11. Inspect conversations, tool runs, workflow runs, costs and audit events.

## 3. First milestone

Build a **School Assistant** as a vertical slice:
- Sample prospectus PDF is indexed.
- User asks exact and paraphrased questions.
- Lexical and embedding retrieval can be compared.
- Agent calls a sample school API for current fee/course information.
- Agent can prepare an email draft.
- Sending email requires explicit approval.
- Retrieved answer shows source file/page/chunk.
- All data is tenant-scoped.
- Automated tests verify retrieval, tool execution and tenant isolation.

## 4. Core architecture

User channel → API gateway → authentication → tenant/agent resolution → orchestrator → context builder → agent loop → retrieval and/or tools → policy/approval checks → response → conversation/audit persistence.

Channels:
- First: web chat API and simple playground.
- Later: embeddable widget, voice/phone, WhatsApp.

## 5. Components and responsibilities

### LLM provider layer
A provider-neutral interface for chat completion, structured output and streaming. Provider credentials are environment/secret-store configuration, never source literals. Keep model names configurable.

### Agent runtime
Receives a validated task, tenant/agent configuration, conversation context, allowed tools and knowledge bases. It decides whether to answer, retrieve, call a tool, ask a clarification or request approval. The runtime itself must not have unrestricted network, shell, SQL or filesystem access.

### Orchestrator
Coordinates deterministic workflows and agent runs. Start with a clear Python loop and explicit state. Add LangGraph when workflows need durable state, branching, retries, checkpoints or human-in-the-loop steps.

### RAG
Document ingestion, extraction, chunking, metadata, lexical retrieval, embeddings, vector retrieval, hybrid retrieval, optional reranking, context assembly and source citations.

### Tool registry/executor
Stores approved tool definitions and maps each tool to a controlled implementation. Validates schema, permissions, tenant, arguments, timeouts and result size. The LLM proposes tool calls; trusted application code executes them.

### MCP
MCP is an interoperability protocol for exposing/discovering tools and resources. It is not an agent or replacement for every REST API. Start with ordinary internal tools, then expose selected capabilities through MCP servers and connect using an MCP client.

### SaaS control plane
Tenant registration, users, memberships, RBAC, agents, configurations, knowledge bases, API connections, email connections, publication and usage limits.

## 6. Learning labs

1. LLM API, messages, roles, tokens, prompts, structured output, streaming.
2. PDF text extraction and chunking.
3. Keyword search and BM25 without embeddings.
4. Embeddings and semantic retrieval.
5. Manual vector math with toy vectors; understand cosine similarity and dot product.
6. pgvector storage and tenant/knowledge-base metadata filters.
7. Tool calling using a sample business API.
8. Basic agent loop and conversation state.
9. Memory: distinguish conversation history, user profile memory and retrieved knowledge.
10. Orchestration and multi-step workflows.
11. MCP server/client and tool discovery.
12. Multi-tenant SaaS, security, evaluation and deployment.

## 7. RAG experiments

### Experiment A — lexical retrieval (no embeddings)
Extract PDF text, split into chunks, normalize, index with BM25 or TF-IDF, retrieve top-k chunks, pass only relevant context to the LLM. Test exact terms, synonyms and paraphrases. Explain why lexical search can miss meaning-equivalent wording.

### Experiment B — embeddings
Embed each chunk and query with the same compatible embedding model. Store vectors in pgvector. Retrieve by similarity with tenant_id and knowledge_base_id filters. Return source document and page metadata.

### Experiment C — manual vectors
Use tiny hand-authored vectors to calculate dot product and cosine similarity. This is a math demonstration only. Do not claim manual/random vectors provide real semantic understanding.

### Production path
Start with lexical baseline; add embedding retrieval; then hybrid search (lexical + vector); evaluate recall/precision and answer faithfulness; add reranking only when evaluation shows value.

## 8. Tool/API integration

Create a separate sample-business-api project, independently runnable and documented through OpenAPI/Swagger. Initial examples:
- School: fees, courses, admissions information.
- Cab: rate estimate, available vehicles, booking create, booking status.
- Hospital: clinic information and appointment availability (mock/sample only).

The platform imports an OpenAPI schema, parses operations, generates proposed tool descriptions/schemas, and presents them for admin review. It must not automatically execute imported endpoints before validation and approval.

## 9. Agent task catalogue

- Answer from knowledge base with citations.
- Search tenant-approved APIs.
- Draft email; send only after approval or a narrowly scoped pre-approved policy.
- Generate report from approved data API.
- Create a downloadable report/file with access controls.
- Compare documents.
- Summarise a document.
- Create a booking after collecting required details and confirming price/terms.
- Check appointment availability and create an appointment after confirmation.
- Run multi-step workflow: fetch data → analyse → generate file → request approval → email.
- Scheduled and event-triggered workflows (later).

## 10. Industry templates

- School: admission, fees, courses, calendar, notices, forms.
- Doctor/clinic: clinic information, appointment availability, reminders; no autonomous diagnosis or emergency-care replacement.
- Hospital: department information, appointment workflows, approved patient-facing FAQs; strict privacy and access controls.
- Cab/fleet: fare estimate, vehicle availability, booking, trip status, driver/dispatch integration.
- HR: job search, candidate application, interview scheduling, approved HR policy answers.
- E-commerce: product/order lookup, returns policy, order status.
- Hotel: room availability and booking through approved APIs.
- Real estate: property search and enquiry capture.
- Finance: general information and application status only through approved integrations; sensitive transactions need strong authentication and approval.

## 11. Multi-tenant and multi-user model

A user may belong to multiple tenants with different roles in each tenant. Resolve tenant from authenticated membership or a validated public agent identifier—not an arbitrary untrusted tenant_id supplied by the client.

Every tenant-owned query, vector search, file operation, tool execution, conversation and audit event must enforce tenant scope. Use PostgreSQL Row Level Security as defence in depth, plus application authorization. Never rely only on frontend filtering.

Suggested roles:
- Platform super admin
- Tenant owner
- Tenant admin
- Manager
- Operator
- Viewer
- Public end customer (restricted anonymous/public-agent scope)

## 12. Public agent URL

Initial URL pattern: `/chat/{public_agent_slug}`. Resolve slug to published agent and tenant server-side. Apply rate limits, abuse protection, allowed-origin settings, usage quotas and public tool restrictions. Later support custom domains and embeddable widget.

## 13. Non-functional requirements

- Clear module boundaries and typed schemas.
- Migrations for every database change.
- Automated unit/integration tests.
- Structured logs and trace IDs.
- Tool execution timeout and retry policy.
- Idempotency for side-effecting actions.
- Rate and usage limits by tenant.
- Secrets encrypted at rest and redacted from logs.
- File size/type limits and malware scanning strategy for production.
- Backups and restore procedure.
- Model/provider fallback strategy.
- Evaluation dataset and regression tests.

## 14. Explicitly out of scope for initial phases

- Kubernetes
- Autonomous unrestricted browser/computer use
- Self-modifying agents
- Automatic arbitrary API activation
- Medical diagnosis
- Unreviewed financial transactions
- Full billing marketplace
- Production WhatsApp/phone channel
- Fine-tuning and self-hosted model serving

## 15. Definition of done

A phase is complete only when code, tests, run instructions, documentation, security considerations, known limitations and a manual verification checklist are present. Codex must report what was actually tested and must not claim success for unrun tests.
