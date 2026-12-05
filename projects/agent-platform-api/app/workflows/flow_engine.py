import re
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.database.models import ApiConnection, ApiTool, Flow, FlowRun
from app.email.service import create_email_draft_with_approval
from app.orchestration.runtime import CanonicalMessage, run_agent_turn
from app.tools.executor import execute_api_tool

_TEMPLATE_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")


def _lookup_path(state: dict[str, Any], dotted: str) -> Any:
    cur: Any = state
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return ""
    return cur


def _interpolate(val: Any, state: dict[str, Any]) -> Any:
    if isinstance(val, str):
        full_match = _TEMPLATE_RE.fullmatch(val.strip())
        if full_match:
            resolved = _lookup_path(state, full_match.group(1))
            return resolved if resolved != "" else val
        return _TEMPLATE_RE.sub(lambda m: str(_lookup_path(state, m.group(1))), val)
    if isinstance(val, dict):
        return {k: _interpolate(v, state) for k, v in val.items()}
    if isinstance(val, list):
        return [_interpolate(v, state) for v in val]
    return val


def _eval_condition(state: dict[str, Any], cfg: dict[str, Any]) -> bool:
    var_name = str(cfg.get("variable", ""))
    op = str(cfg.get("operator", "equals"))
    expected = cfg.get("value")
    actual = _lookup_path(state, var_name) if "." in var_name else state.get(var_name)
    if op == "equals":
        return str(actual).lower() == str(expected).lower()
    if op == "contains":
        return str(expected).lower() in str(actual or "").lower()
    if op == "gt":
        try:
            return float(actual) > float(expected)
        except (TypeError, ValueError):
            return False
    return bool(actual)


def _next_node_id(edges: list[dict[str, Any]], current_id: str, next_edge_label: str | None) -> str | None:
    outgoing = [e for e in edges if e.get("source") == current_id]
    if not outgoing:
        return None
    if next_edge_label is not None:
        matched_edge = next(
            (e for e in outgoing if str(e.get("label", "")).lower() == next_edge_label),
            outgoing[0],
        )
        return matched_edge.get("target")
    return outgoing[0].get("target")


async def _run_from_node(
    db: AsyncSession,
    *,
    flow: Flow,
    run: FlowRun,
    start_node_id: str | None,
    state: dict[str, Any],
    trace: list[dict[str, Any]],
    max_steps: int = 20,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FlowRun:
    nodes_by_id = {n["id"]: n for n in flow.nodes_json if "id" in n}
    edges = flow.edges_json
    current_id = start_node_id
    steps = 0
    run.status = "running"

    while current_id is not None and steps < max_steps:
        steps += 1
        node = nodes_by_id.get(current_id)
        if node is None:
            break

        node_type = node.get("type", "ai_reply")
        cfg = node.get("data") or {}
        next_edge_label: str | None = None

        if node_type == "trigger":
            trace.append({"node_id": current_id, "type": "trigger", "status": "ok"})

        elif node_type == "ask_input":
            var_name = str(cfg.get("variable", "user_input"))
            if var_name not in state and "default" in cfg:
                state[var_name] = cfg["default"]
            trace.append(
                {"node_id": current_id, "type": "ask_input", "variable": var_name, "status": "ok"}
            )

        elif node_type == "ai_reply":
            prompt_tpl = str(_interpolate(cfg.get("prompt") or state.get("message") or "Hello", state))
            res = await run_agent_turn(
                db,
                CanonicalMessage(
                    tenant_id=flow.tenant_id,
                    agent_id=flow.agent_id,
                    text=prompt_tpl,
                    channel="flow",
                ),
            )
            state["last_reply"] = res.reply
            run.conversation_id = res.conversation_id
            trace.append(
                {
                    "node_id": current_id,
                    "type": "ai_reply",
                    "status": "ok",
                    "reply": res.reply[:200],
                }
            )

        elif node_type == "condition":
            matched = _eval_condition(state, cfg)
            next_edge_label = "true" if matched else "false"
            trace.append(
                {
                    "node_id": current_id,
                    "type": "condition",
                    "matched": matched,
                    "status": "ok",
                }
            )

        elif node_type == "call_tool":
            tool_name = str(cfg.get("tool_name", ""))
            args = _interpolate(dict(cfg.get("arguments") or {}), state)
            t_res = await db.execute(
                select(ApiTool, ApiConnection)
                .join(ApiConnection, ApiConnection.id == ApiTool.connection_id)
                .where(
                    ApiTool.tenant_id == flow.tenant_id,
                    ApiTool.name == tool_name,
                    ApiTool.status == "approved",
                )
            )
            row = t_res.first()
            if row is None:
                trace.append(
                    {
                        "node_id": current_id,
                        "type": "call_tool",
                        "tool_name": tool_name,
                        "status": "error",
                        "error": "Approved tool not found",
                    }
                )
                run.status = "failed"
                run.current_node_id = current_id
                break
            api_tool, api_conn = row
            tool_res = await execute_api_tool(
                db,
                tenant_id=flow.tenant_id,
                tool=api_tool,
                connection=api_conn,
                arguments=args,
                agent_id=flow.agent_id,
                confirmed=True,
                idempotency_key=f"flow:{run.id}:{current_id}",
                transport=transport,
            )
            state["last_tool_result"] = tool_res.data
            if cfg.get("save_as"):
                state[str(cfg["save_as"])] = tool_res.data
            trace.append(
                {
                    "node_id": current_id,
                    "type": "call_tool",
                    "tool_name": tool_name,
                    "status": tool_res.status,
                }
            )
            if tool_res.status != "success":
                run.status = "failed"
                run.current_node_id = current_id
                break

        elif node_type == "approval_action":
            to_email = str(_interpolate(cfg.get("to_email") or state.get("to_email") or "parent@example.com", state))
            subject = str(_interpolate(cfg.get("subject") or "Update from AI Agent", state))
            body = str(_interpolate(cfg.get("body") or state.get("last_reply") or "Automated draft", state))
            draft, approval = await create_email_draft_with_approval(
                db,
                tenant_id=flow.tenant_id,
                to_email=to_email,
                subject=subject,
                body=body,
                agent_id=flow.agent_id,
                conversation_id=run.conversation_id,
                flow_run_id=run.id,
            )
            state["approval_request_id"] = str(approval.id)
            state["email_draft_id"] = str(draft.id)
            trace.append(
                {
                    "node_id": current_id,
                    "type": "approval_action",
                    "approval_request_id": str(approval.id),
                    "status": "waiting_approval",
                }
            )
            run.status = "waiting_approval"
            run.current_node_id = current_id
            run.state_json = dict(state)
            run.steps_trace_json = list(trace)
            flag_modified(run, "state_json")
            flag_modified(run, "steps_trace_json")
            await db.commit()
            await db.refresh(run)
            return run

        # Persist progress after each completed step
        current_id = _next_node_id(edges, current_id, next_edge_label)
        run.current_node_id = current_id
        run.state_json = dict(state)
        run.steps_trace_json = list(trace)
        flag_modified(run, "state_json")
        flag_modified(run, "steps_trace_json")

    if run.status == "running":
        run.status = "completed"
    run.state_json = dict(state)
    run.steps_trace_json = list(trace)
    flag_modified(run, "state_json")
    flag_modified(run, "steps_trace_json")
    await db.commit()
    await db.refresh(run)
    return run


async def execute_flow_graph(
    db: AsyncSession,
    *,
    flow: Flow,
    initial_state: dict[str, Any],
    max_steps: int = 20,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FlowRun:
    """Compile and execute a visual @xyflow/react JSON graph with per-step persistence, idempotency, and approval pauses."""
    trigger_node = next(
        (n for n in flow.nodes_json if n.get("type") == "trigger"),
        flow.nodes_json[0] if flow.nodes_json else None,
    )
    if trigger_node is None:
        raise ValueError("Flow has no nodes")

    state = dict(initial_state)
    trace: list[dict[str, Any]] = []
    run = FlowRun(
        tenant_id=flow.tenant_id,
        flow_id=flow.id,
        status="running",
        current_node_id=trigger_node["id"],
        state_json=dict(state),
        steps_trace_json=[],
    )
    db.add(run)
    await db.flush()

    return await _run_from_node(
        db,
        flow=flow,
        run=run,
        start_node_id=trigger_node["id"],
        state=state,
        trace=trace,
        max_steps=max_steps,
        transport=transport,
    )


async def resume_flow_run(
    db: AsyncSession,
    *,
    flow: Flow,
    run: FlowRun,
    override_state: dict[str, Any] | None = None,
    max_steps: int = 20,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FlowRun:
    """Resume a failed or waiting_approval FlowRun from its saved current_node_id without re-running completed steps."""
    if run.status not in {"failed", "waiting_approval"}:
        raise ValueError(f"FlowRun in status '{run.status}' cannot be resumed")

    state = dict(run.state_json or {})
    if override_state:
        state.update(override_state)
    trace = list(run.steps_trace_json or [])

    start_id = run.current_node_id
    if run.status == "waiting_approval" and start_id is not None:
        start_id = _next_node_id(flow.edges_json, start_id, None)

    return await _run_from_node(
        db,
        flow=flow,
        run=run,
        start_node_id=start_id,
        state=state,
        trace=trace,
        max_steps=max_steps,
        transport=transport,
    )
