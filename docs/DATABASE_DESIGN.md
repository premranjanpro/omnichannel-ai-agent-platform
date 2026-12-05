# PostgreSQL Database Design

## Confirmed decision
PostgreSQL is the primary database for the AI platform. Use pgvector extension for embeddings. The user's existing SQL Server business systems can remain external systems accessed through APIs.

## Initial local services
Use a PostgreSQL image that includes pgvector (for example, a pgvector/pgvector image compatible with the selected PostgreSQL major version). Pin a tested version; do not use `latest` in a production deployment.

## Entity groups
### Identity and tenancy
- tenants
- users
- tenant_memberships
- roles
- permissions
- role_permissions

### Agent configuration
- agents
- agent_versions
- agent_tools
- agent_knowledge_bases
- agent_channels

### Knowledge
- knowledge_bases
- documents
- document_chunks (text, page_number, metadata, embedding)
- ingestion_jobs

### Integrations
- api_connections
- api_tools
- mcp_connections
- email_connections
- secret references (actual secret material encrypted and access controlled)

### Runtime
- conversations
- messages
- tool_executions
- workflow_runs
- workflow_steps
- approval_requests

### Operations
- audit_logs
- usage_records
- evaluation_runs

## Design rules
- UUID primary keys.
- `tenant_id` on tenant-owned data.
- Foreign keys and unique constraints.
- Index common filters: tenant_id, agent_id, conversation_id, knowledge_base_id, status, created_at.
- Use Alembic migrations.
- Store timestamps in UTC (`timestamptz`).
- Store credentials encrypted; never plaintext.
- Store embedding model identifier and vector dimensions.
- Never compare vectors produced by incompatible embedding models.
- Enforce tenant filters in SQL and vector queries.
- Add RLS policies after a clear transaction-local tenant-context pattern is implemented and tested.

## pgvector notes
Use a vector column whose dimensions match the chosen model. Start with exact similarity search for simplicity. Add HNSW/IVFFlat only after representative data and EXPLAIN ANALYZE justify it. Apply tenant and knowledge-base filters. Test that cross-tenant chunks cannot be retrieved even when their text is highly similar.
