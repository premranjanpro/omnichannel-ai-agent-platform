# 01. Architecture & System Design

## High-Level Topology

```
┌─────────────────────┐   ┌─────────────────────┐   ┌─────────────────────┐
│  Admin UI (5173)    │   │ Public Chat (5174)  │   │ WhatsApp / LiveKit  │
└──────────┬──────────┘   └──────────┬──────────┘   └──────────┬──────────┘
           │ HTTP / WS               │ HTTP / WS               │ Webhooks
           └─────────────────────────┼─────────────────────────┘
                                     ▼
                    ┌────────────────────────────────┐
                    │   agent-platform-api (8000)    │
                    │  FastAPI · Async SQLAlchemy    │
                    └───────┬────────────────┬───────┘
                            │                │
              ┌─────────────▼──┐          ┌──▼─────────────┐
              │ PostgreSQL     │          │ Redis (6379)   │
              │ (5432)         │          │ Pub/Sub + ARQ  │
              │ State, Vault,  │          │ Dedup + Cache  │
              │ Checkpoints    │          └────────┬───────┘
              └────────────────┘                   │
                                          ┌────────▼───────┐
                                          │ agent-workers  │
                                          │ ARQ Cron/Jobs  │
                                          └────────────────┘
```

## Three Core Engines
1. **Dynamic Integration Engine (`app/tools/`, `app/mcp/`, `app/plugins/`)**:
   - OpenAPI 2.0/3.0/3.1 & Swagger YAML/JSON importer, encrypted credential vault, JSON Schema validator, SSRF guard, idempotent HTTP executor, and Top-K tool discovery.
   - Enterprise MCP Hub supporting Streamable HTTP, SSE, and STDIO with separate **Tools**, **Resources**, and **Prompts**, multi-server federation, and 3-failure circuit breakers.
2. **Agent Orchestration Engine (`app/orchestration/`, `app/delegation/`, `app/workflows/`, `app/heartbeats/`)**:
   - Option C: Dynamic Planner (`ExecutionPlan` DAG), tool-enabled specialist delegation, parallel (`asyncio.gather`) & conditional steps, durable PostgreSQL checkpoints (`AgentExecutionRun` / `AgentExecutionStep`), post-mutation verifier, compensation policies, and Run Replay.
   - Paperclip-style heartbeat timers (`5m`–`60m`), recurring `AgentRoutine`s, and strict wakeup rules (`@mention` alone never wakes).
3. **Agent Intelligence & Channel Engine (`app/rag/`, `app/llm/`, `app/channels/`, `app/realtime/`, `app/incidents/`)**:
   - Role-scoped RAG (PDF, DOCX, TXT, MD, CSV, JSON, and SSRF-safe website URLs) with query rewriting, confidence gating, and citations.
   - Fast/Deep LLM model tier routing + real-time cost ledger + unified deduplicated Incident Center.
