from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.database.models import ApiConnection, ApiTool, Flow, FlowRun
from app.email.service import create_email_draft_with_approval
from app.orchestration.runtime import CanonicalMessage, run_agent_turn
from app.tools.executor import execute_api_tool


def _eval_condition(state: dict[str, Any], cfg: dict[str, Any]) -> bool:
    var_name = str(cfg.get("variable", ""))
    op = str(cfg.get("operator", "equals"))
    expected = cfg.get("value")
    actual = state.get(var_name)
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


async def execute_flow_graph(
    db: AsyncSession,
    *,
    flow: Flow,
    initial_state: dict[str, Any],
    max_steps: int = 20,
) -> FlowRun:
    """Compile and execute a visual @xyflow/react JSON graph with trace and approval pauses."""
    nodes_by_id = {n["id"]: n for n in flow.nodes_json if "id" in n}
    edges = flow.edges_json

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
        state_json={},
        steps_trace_json=[],
    )
    db.add(run)
    await db.flush()

    current_id: str | None = trigger_node["id"]
    steps = 0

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
            prompt_tpl = str(cfg.get("prompt") or state.get("message") or "Hello")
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
            args = dict(cfg.get("arguments") or {})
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
                break
            api_tool, api_conn = row
            tool_res = await execute_api_tool(
                db,
                tenant_id=flow.tenant_id,
                tool=api_tool,
                connection=api_conn,
                arguments=args,
                agent_id=flow.agent_id,
            )
            state["last_tool_result"] = tool_res.data
            trace.append(
                {
                    "node_id": current_id,
                    "type": "call_tool",
                    "tool_name": tool_name,
                    "status": tool_res.status,
                }
            )

        elif node_type == "approval_action":
            to_email = str(cfg.get("to_email") or state.get("to_email") or "parent@example.com")
            subject = str(cfg.get("subject") or "Update from AI Agent")
            body = str(cfg.get("body") or state.get("last_reply") or "Automated draft")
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

        # Advance to next edge
        outgoing = [e for e in edges if e.get("source") == current_id]
        if not outgoing:
            current_id = None
        elif next_edge_label is not None:
            matched_edge = next(
                (
                    e
                    for e in outgoing
                    if str(e.get("label", "")).lower() == next_edge_label
                ),
                outgoing[0],
            )
            current_id = matched_edge.get("target")
        else:
            current_id = outgoing[0].get("target")

    if run.status == "running":
        run.status = "completed"
    run.current_node_id = current_id
    run.state_json = dict(state)
    run.steps_trace_json = list(trace)
    flag_modified(run, "state_json")
    flag_modified(run, "steps_trace_json")
    await db.commit()
    await db.refresh(run)
    return run
