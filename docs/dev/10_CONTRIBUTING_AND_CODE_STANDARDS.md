# 10. Contributing & Code Standards

## Module Boundaries (Keep Code Split & Merge-Safe)
- Keep each domain isolated under `projects/agent-platform-api/app/<domain>/` (`router.py`, `service.py`, `schemas.py`).
- Never hardcode industry logic (cab/hospital/school/travel) inside core engines (`tools/`, `mcp/`, `orchestration/`, `workflows/`). Industry behavior must come from Swagger specs, MCP servers, RAG documents, and tenant configuration.

## Adding a New Backend Feature
1. Define or extend SQLAlchemy models in `app/database/models.py` (+ add safe `ALTER TABLE ... IF NOT EXISTS` or Alembic migration).
2. Implement business logic in a dedicated `service.py` / `hub.py` module, keeping routers thin.
3. Enforce `require_tenant` / `require_permission(...)` on every endpoint and filter all queries by `auth.tenant.id`.
4. Never log decrypted secrets, tokens, or passwords; use `redact_sensitive()` for replay/observability logs.
5. Add tests in `tests/test_phase*.py` and run `pytest -q` before pushing.

## Adding a New Admin UI Panel
1. Create a focused component in `projects/admin-ui/src/` using `apiRequest` from `src/api.ts`.
2. Reuse `Modal.tsx` and existing `.card` / `.btn` / `.data-table` styles.
3. Run `npm.cmd run build` (`tsc -b && vite build`) to guarantee zero TypeScript or bundler errors.
