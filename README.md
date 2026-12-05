# Universal AI Agent Platform — Codex Starter Pack

A practical, phased blueprint for building a multi-tenant AI Agent SaaS platform.

## Confirmed technology decisions

- **Backend:** Python + FastAPI
- **Platform database:** PostgreSQL
- **Vector search:** PostgreSQL + pgvector
- **Frontend:** React + TypeScript, but build after the AI/backend foundation
- **Local development:** Docker Compose
- **Orchestration:** Start with a transparent Python agent loop; introduce LangGraph after the fundamentals
- **MCP:** Official Python MCP SDK, introduced after ordinary tool calling
- **Business API:** A separate FastAPI sample project, independent from the AI platform API
- **LLM:** Provider adapter interface; configure a provider through environment variables

## How to start with Codex

1. Unzip this folder.
2. Open the extracted folder as the Codex workspace/repository.
3. Read `CODEX_RULES.md`, `PROJECT_PLAN.md`, and `ARCHITECTURE.md`.
4. Give Codex the instructions in `codex/START_HERE.md`.
5. Ask Codex to implement **Phase 0 foundation only**, then Phase 1 after reviewing the foundation.
6. Do not ask Codex to generate all phases in one pass.

## Included

- Complete product and technical plan
- Architecture and data isolation principles
- Codex working rules and phased start prompt
- PostgreSQL schema design guidance
- RAG experiments: lexical, embeddings, and manual vector mathematics
- Tool calling, agent, orchestration, MCP, Swagger import and integrations plans
- Multi-tenant/RBAC/security requirements
- Industry scenarios
- Acceptance tests and future roadmap
- Sample school, cab and hospital documents
- Sample OpenAPI document for tool discovery exercises

## Important

This ZIP is a **planning and starter-documentation pack**, not a completed running application. Codex should create the implementation incrementally. Never put real API keys, passwords, customer records or production data in this starter pack or source control.
