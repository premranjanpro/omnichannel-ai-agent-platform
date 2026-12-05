# System Architecture

## 1. High-level view

```text
Web / API / later WhatsApp / Voice
              |
        FastAPI Gateway
              |
  Authentication + Tenant Resolver
              |
     Agent/Conversation Service
              |
         Orchestrator
              |
      Agent Runtime / LLM
        /      |       \
      RAG    Tooling   Memory
       |       |        |
   PostgreSQL  |     PostgreSQL
   + pgvector  |
        REST API adapters / MCP client
              |
    Approval + Policy Enforcement
              |
     Response + Audit + Metrics
```

## 2. Separate deployable projects

- `projects/agent-platform-api`: SaaS control plane, chat endpoint, RAG, tools, orchestration.
- `projects/business-api`: independent mock business system with its own OpenAPI schema.
- `projects/frontend`: React UI later.
- `projects/mcp-servers`: independent MCP servers, introduced after tool calling works.

Do not import business API internals into the agent platform. Connect over HTTP like a real external service.

## 3. Suggested repository layout

```text
universal-ai-agent-platform/
├── README.md
├── PROJECT_PLAN.md
├── ARCHITECTURE.md
├── CODEX_RULES.md
├── .env.example
├── docker-compose.yml
├── docs/
├── codex/
├── sample-data/
├── experiments/
└── projects/
    ├── agent-platform-api/
    │   ├── app/
    │   │   ├── main.py
    │   │   ├── core/
    │   │   ├── auth/
    │   │   ├── tenants/
    │   │   ├── users/
    │   │   ├── agents/
    │   │   ├── llm/
    │   │   ├── orchestration/
    │   │   ├── rag/
    │   │   ├── embeddings/
    │   │   ├── vector_store/
    │   │   ├── tools/
    │   │   ├── mcp/
    │   │   ├── memory/
    │   │   ├── email/
    │   │   ├── files/
    │   │   ├── workflows/
    │   │   ├── audit/
    │   │   └── database/
    │   └── tests/
    ├── business-api/
    │   ├── app/
    │   └── tests/
    ├── mcp-servers/
    └── frontend/
```

Codex may refine the layout but must preserve the separation of responsibilities.

## 4. PostgreSQL database strategy

Use PostgreSQL as the platform's primary relational database. Enable `pgvector` for embedding columns and similarity search. Use Alembic migrations.

Suggested logical tables:
- `tenants`
- `users`
- `tenant_memberships`
- `roles`, `permissions` (or a carefully designed role/permission mapping)
- `agents`, `agent_versions`, `agent_configs`
- `knowledge_bases`
- `documents`, `document_chunks`
- `api_connections`, `api_tools`
- `mcp_connections`
- `email_connections`
- `conversations`, `messages`
- `tool_executions`
- `workflow_runs`, `workflow_steps`
- `approval_requests`
- `audit_logs`
- `usage_records`

Use UUID primary keys. Add `tenant_id` to every tenant-owned table and appropriate composite indexes. Use foreign keys and uniqueness constraints. Do not store plaintext credentials.

### pgvector
Use a vector column with dimensions matching the chosen embedding model. Keep model name/version and dimensions in knowledge-base/index metadata. Do not mix vectors from incompatible models in one index. Filter by tenant and knowledge base before returning results. Consider HNSW/IVFFlat only after data volume and query plans justify them; begin with a simple exact search.

### Tenant isolation
- Resolve tenant from authenticated membership or trusted public-agent lookup.
- Scope repository/service methods by tenant.
- Apply PostgreSQL RLS policies as defence in depth.
- Set tenant context transaction-locally; never leak connection/session tenant state through pooled connections.
- Add cross-tenant negative tests for relational rows, vectors, files, conversations and tools.

## 5. Tool execution safety

The model may request a registered tool. The server:
1. Confirms tool is enabled for this agent and tenant.
2. Validates JSON arguments against a schema.
3. Checks user/role/action permissions.
4. Applies allowlisted host/path and network restrictions.
5. Enforces timeout, response size and rate limits.
6. Applies approval/idempotency policy for side effects.
7. Executes through a trusted adapter.
8. Redacts secrets and stores an audit record.
9. Returns a bounded, validated result to the model.

No unrestricted shell, SQL, filesystem or arbitrary HTTP tool.

## 6. Swagger/OpenAPI import

Treat imported schema as untrusted input. Parse and validate OpenAPI version, server URLs, operations, parameters, request/response schemas and auth requirements. Block localhost, private, link-local, metadata and other prohibited network destinations; defend against DNS rebinding and redirects. Require tenant admin review, test and approval before a tool becomes active. Never expose imported secrets in generated schemas or logs.

## 7. Email and file safety

Email send is a side effect: create draft first, show recipient/subject/body, require approval, then send through a tenant-authorized provider. Store provider tokens encrypted. File downloads must check tenant, user and document permissions and use short-lived signed URLs when object storage is added.

## 8. Observability

Each request should have a trace/request ID and record:
- tenant and agent IDs (not secrets)
- conversation/run ID
- model/provider and token/cost metadata where available
- retrieval sources and scores
- tool name, duration, status and redacted result summary
- approval state
- final status and errors

Do not log raw credentials or unnecessary sensitive content.
