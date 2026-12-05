# Codex Start Instructions

Open this extracted project folder in Codex and send the prompt below.

---

You are working in the repository `universal-ai-agent-platform-starter`.

First read:
- `README.md`
- `PROJECT_PLAN.md`
- `ARCHITECTURE.md`
- `CODEX_RULES.md`

The confirmed stack is:
- Python + FastAPI
- PostgreSQL as the primary database
- pgvector for vector search
- Docker Compose for local development
- Separate `business-api` and `agent-platform-api`
- React frontend later
- Basic Python agent loop before LangGraph
- Normal tool calling before MCP

## Task 0 — Foundation plan only

Do not build all features now.

1. Inspect the starter pack.
2. Propose the final implementation folder structure.
3. Create a phase-by-phase task checklist in `docs/IMPLEMENTATION_STATUS.md`.
4. Create a dependency map and identify risks.
5. Prepare a minimal Docker Compose for PostgreSQL with pgvector.
6. Prepare `.env.example` with safe placeholders.
7. Do not add real credentials.
8. Do not start implementing RAG, agents, MCP or SaaS features yet.
9. Explain how to start/stop PostgreSQL and verify the pgvector extension.
10. Report exact files created and commands tested.

Wait for approval.

## Task 1 — Phase 1 after approval

Implement only the LLM foundation:
- FastAPI app and health endpoint
- provider-neutral LLM interface
- one configurable provider adapter
- chat request/response schemas
- system prompt support
- basic conversation history (initially in-memory or a clearly documented temporary store; PostgreSQL persistence can be introduced with the database phase)
- structured response and error handling
- tests using a mock provider so tests do not require a paid API key
- optional real-provider smoke test only when credentials are configured
- Swagger docs and exact run commands

Show the request execution flow from `main.py` to provider adapter and response.

Do not implement RAG, tool calling, MCP, LangGraph, frontend or multi-tenancy in this phase.

After tests and documentation, stop and wait for approval.
