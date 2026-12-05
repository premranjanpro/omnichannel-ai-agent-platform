# 06. Orchestration & Workflow Guide (Option C)

## 1. Option C Durable Orchestration (`app/orchestration/planner.py`)
Combines **Dynamic Planning** with **Multi-Agent Delegation**:
- **Dynamic Planner**: `create_dynamic_plan_from_tools` converts a user request into `PlannedStep`s with `step_key`, `depends_on`, `parallel_group`, `assigned_agent_slug`, `tool_name`, `requires_confirmation`, `verify_tool_name`, and `compensation_policy`.
- **Parallel Execution**: Ready steps in the same batch execute concurrently via `asyncio.gather`.
- **Durable Checkpoints**: Every run (`AgentExecutionRun`) and step (`AgentExecutionStep`) is saved in PostgreSQL (`PENDING → RUNNING → WAITING_APPROVAL → COMPLETED / FAILED / COMPENSATED`).
- **Verification**: Steps with `verify_tool_name` run a post-mutation read check (e.g. `get_booking_status`) and store `verification_status`.
- **Compensation**: If payment generation fails after a booking was created, `compensation_policy="pending_payment"` keeps the booking in `pending_payment` state instead of blindly deleting it.
- **Run Replay**: `build_run_replay` returns the chronological timeline with sensitive fields redacted.

## 2. Tool-Enabled Specialist Delegation (`app/delegation/broker.py`)
- `delegate_task_to_specialist` runs specialist agents with their **own** role-scoped tools, `allowed_tool_names_json`, model config, and depth limit (`max_depth=2`).

## 3. Resumable Visual Flow Engine (`app/workflows/flow_engine.py`)
- Executes `@xyflow/react` graphs (`trigger`, `ask_input`, `ai_reply`, `condition`, `call_tool`, `approval_action`).
- Supports `{{variable}}` / `{{last_tool_result.field}}` interpolation, per-step `Idempotency-Key` (`flow:{run.id}:{node_id}`), and `resume_flow_run` (`POST /api/v1/workflows/runs/{run_id}/resume`).

## 4. Heartbeats & Routines (`app/heartbeats/`)
- Agents can wake on `assigned_work`, `follow_up`, `heartbeat_timer` (`5m`/`15m`/`30m`/`60m`), or `routine` (`AgentRoutine`), or dispatch to external runners (OpenClaw) via HMAC-signed webhooks. `@mention` alone never wakes an agent.
