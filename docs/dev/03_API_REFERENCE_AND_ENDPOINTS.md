# 03. API Reference & Endpoints

Interactive Swagger UI is available at `http://localhost:8000/docs`.

## Auth & Tenants
- `POST /api/v1/auth/register-tenant`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`
- `GET /api/v1/tenants/me/members`, `GET /api/v1/tenants/me/export`, `DELETE /api/v1/tenants/me/data?confirm=DELETE`
- `POST /api/v1/tenants/me/admin-ai/chat`

## Dynamic Swagger & Tools (`app/tools/router.py`)
- `POST /api/v1/tools/preview-openapi` (and `/preview-openapi-url`) — Parse URL or JSON/YAML spec
- `POST /api/v1/tools/import-selected` — Selective role-scoped import
- `GET /api/v1/tools/connections` — List API connections with credential status
- `PUT /api/v1/tools/connections/{id}/credentials` — Store encrypted API Key/Bearer/Basic/OAuth2
- `POST /api/v1/tools/connections/{id}/diff-openapi` — Version diffing & breaking-change check
- `GET /api/v1/tools`, `PATCH /api/v1/tools/{id}`, `POST /api/v1/tools/{id}/test`, `POST /api/v1/tools/{id}/approve`, `GET /api/v1/tools/executions`

## Enterprise MCP Hub (`app/mcp/router.py`)
- `GET /api/v1/mcp/servers`, `POST /api/v1/mcp/servers`, `POST /api/v1/mcp/servers/{id}/refresh`
- `PATCH /api/v1/mcp/servers/{id}/policy`
- `POST /api/v1/mcp/servers/{id}/resources/read`, `POST /api/v1/mcp/servers/{id}/prompts/render`
- `GET /api/v1/mcp/catalog` (Federated Tools/Resources/Prompts), `GET /api/v1/mcp/logs`

## Orchestration, Workflows & Heartbeats
- `POST /api/v1/orchestration/plan-and-run`, `GET /api/v1/orchestration/runs`, `GET /api/v1/orchestration/runs/{id}/replay`, `POST /api/v1/orchestration/runs/{id}/resume`
- `POST /api/v1/flows/{id}/run`, `GET /api/v1/workflows/runs/{id}`, `POST /api/v1/workflows/runs/{id}/resume`
- `POST /api/v1/heartbeats/agents/{id}/wake`, `PUT /api/v1/heartbeats/agents/{id}/config`, `GET/POST/DELETE /api/v1/heartbeats/routines`

## RAG, Channels, Realtime & Incidents
- `POST /api/v1/knowledge-bases/{id}/documents`, `POST /api/v1/knowledge-bases/{id}/ingest-url`
- `GET/POST /webhooks/whatsapp/{tenant_slug}`, `POST /webhooks/voice/{tenant_slug}/call-start|turn|call-end`
- `WS /ws/inbox?token=...&after_seq=N`, `GET /api/v1/realtime/events?after_seq=0`
- `GET /api/v1/incidents`, `POST /api/v1/incidents/{id}/resolve`
