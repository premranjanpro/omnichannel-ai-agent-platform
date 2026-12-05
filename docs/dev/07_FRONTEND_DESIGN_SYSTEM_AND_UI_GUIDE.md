# 07. Frontend Design System & UI Guide

## Stack & Structure
- **Admin UI**: React 18 + TypeScript + Vite (`projects/admin-ui/src/`)
- **Public Chat Widget**: React + TypeScript + Vite (`projects/public-chat-web/src/`)
- **Graph Canvas**: `@xyflow/react` (`FlowBuilder.tsx`)

## Key Pages & Modular Components
- `App.tsx`: Top-level auth, tenant switching, navigation, and shared data loading.
- `DashboardPanel.tsx` + `IncidentCenterCard.tsx` + `CostSavingsPanel.tsx`: Live KPIs, deduplicated Incident Center (`Fix Now` / `Mark Resolved`), and Fast vs Deep model savings.
- `BusinessApisPage.tsx`: 6-step Swagger/OpenAPI importer (URL + JSON/YAML upload), encrypted credentials modal, sandbox `Test API`, `Edit` permissions, `Check API Updates` (diff), and `Execution Logs`.
- `PluginsPage.tsx` + `McpHubCard.tsx`: Marketplace plugins + Enterprise MCP Hub (Servers, Federated Tools, Resources, Prompts, Health/Circuit Breaker).
- `AgentsPage.tsx` + `SetupCoachBar.tsx` + `AdminCopilotDrawer.tsx`: Agent creation, Fast/Deep model tiers, Heartbeat timers, OpenClaw external runner config, and AI coach.
- `ReportsPanel.tsx` + `RunReplayPanel.tsx`: API traffic inspection, login/audit logs, and chronological **Agent Run Replay** with **Approve & Resume** / **Resume from Checkpoint**.

## Design & Coding Conventions
- Use `apiRequest<T>(path, options, token)` from `src/api.ts` for all backend calls.
- Keep modals wrapped in the shared `Modal.tsx` component.
- Use CSS utility classes (`.card`, `.btn`, `.btn-primary`, `.data-table`, `.badge`, `.badge-ok`, `.badge-warn`, `.page-header`) from `src/styles.css` for consistent spacing, contrast, and responsive behavior.
- Always run `npm.cmd run build` (`tsc -b && vite build`) before committing UI changes.
