from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.database.models import Flow, FlowRun


@dataclass
class FlowNodeOutcome:
    """Result returned by a registered node handler."""

    status: str = "continue"  # continue | wait | handoff | complete
    next_edge_label: str | None = None
    prompt_hint: str = ""


@dataclass
class FlowStepContext:
    """Stateful flow execution context injected into the AI orchestration turn."""

    flow_id: UUID
    flow_run_id: UUID
    flow_name: str
    current_node_id: str | None
    current_node_label: str
    status: str
    handoff_triggered: bool = False
    state: dict[str, Any] = field(default_factory=dict)
    prompt_instruction: str = ""


NodeHandler = Callable[
    [dict[str, Any], dict[str, Any], str],
    Awaitable[FlowNodeOutcome],
]

FLOW_NODE_HANDLERS: dict[str, NodeHandler] = {}


def register_flow_node(node_type: str):
    """Decorator to register extensible conversational flow node handlers."""

    def _decorator(fn: NodeHandler) -> NodeHandler:
        FLOW_NODE_HANDLERS[node_type] = fn
        return fn

    return _decorator


def _eval_condition(state: dict[str, Any], cfg: dict[str, Any], user_message: str) -> bool:
    var_name = str(cfg.get("variable", "last_message"))
    op = str(cfg.get("operator", "contains"))
    expected = str(cfg.get("value", ""))
    actual = user_message if var_name == "last_message" else state.get(var_name, "")
    if op == "equals":
        return str(actual).strip().lower() == expected.strip().lower()
    if op == "contains":
        return expected.strip().lower() in str(actual or "").lower()
    if op == "gt":
        try:
            return float(actual) > float(expected)
        except (TypeError, ValueError):
            return False
    return bool(actual)


@register_flow_node("trigger")
async def _handle_trigger(
    _node: dict[str, Any], _state: dict[str, Any], _msg: str
) -> FlowNodeOutcome:
    return FlowNodeOutcome(status="continue")


@register_flow_node("set_state")
async def _handle_set_state(
    node: dict[str, Any], state: dict[str, Any], user_message: str
) -> FlowNodeOutcome:
    cfg = node.get("data") or {}
    key = str(cfg.get("variable", "")).strip()
    if key:
        state[key] = cfg.get("value", user_message)
    return FlowNodeOutcome(status="continue")


@register_flow_node("condition")
async def _handle_condition(
    node: dict[str, Any], state: dict[str, Any], user_message: str
) -> FlowNodeOutcome:
    cfg = node.get("data") or {}
    matched = _eval_condition(state, cfg, user_message)
    return FlowNodeOutcome(
        status="continue",
        next_edge_label="true" if matched else "false",
    )


@register_flow_node("ask_input")
async def _handle_ask_input(
    node: dict[str, Any], state: dict[str, Any], user_message: str
) -> FlowNodeOutcome:
    cfg = node.get("data") or {}
    var_name = str(cfg.get("variable", "")).strip()
    prompt_text = str(cfg.get("prompt") or node.get("label") or "").strip()
    if var_name and var_name not in state and user_message.strip():
        state[var_name] = user_message.strip()
        return FlowNodeOutcome(status="continue")
    return FlowNodeOutcome(
        status="wait",
        prompt_hint=prompt_text or f"Collect required input: {var_name or 'details'}",
    )


@register_flow_node("ai_reply")
async def _handle_ai_reply(
    node: dict[str, Any], _state: dict[str, Any], _msg: str
) -> FlowNodeOutcome:
    cfg = node.get("data") or {}
    label = str(node.get("label") or cfg.get("prompt") or "Assist the user").strip()
    return FlowNodeOutcome(status="wait", prompt_hint=f"Current Flow Step: {label}")


@register_flow_node("handoff")
async def _handle_handoff(
    node: dict[str, Any], _state: dict[str, Any], _msg: str
) -> FlowNodeOutcome:
    label = str(node.get("label") or "Escalate to human agent").strip()
    return FlowNodeOutcome(
        status="handoff",
        prompt_hint=f"Handoff step reached ({label}). Politely inform the user a human specialist is joining.",
    )


@register_flow_node("end")
async def _handle_end(
    node: dict[str, Any], _state: dict[str, Any], _msg: str
) -> FlowNodeOutcome:
    label = str(node.get("label") or "Wrap up conversation").strip()
    return FlowNodeOutcome(status="complete", prompt_hint=f"Final Step: {label}")


def _pick_next_node(
    edges: list[dict[str, Any]], current_id: str, edge_label: str | None
) -> str | None:
    outgoing = [e for e in edges if e.get("source") == current_id]
    if not outgoing:
        return None
    if edge_label:
        for e in outgoing:
            if str(e.get("label", "")).strip().lower() == edge_label.lower():
                return e.get("target")
    return outgoing[0].get("target")


async def advance_conversation_flow(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    conversation_id: UUID,
    user_role: str,
    user_message: str,
    max_auto_steps: int = 8,
) -> FlowStepContext | None:
    """Advance or initialize the active role-scoped FlowRun for this conversation."""
    flow_res = await db.execute(
        select(Flow)
        .where(
            Flow.agent_id == agent_id,
            Flow.tenant_id == tenant_id,
            Flow.is_active.is_(True),
            Flow.audience_role.in_(["all", user_role]),
        )
        .order_by(desc(Flow.updated_at))
        .limit(1)
    )
    flow = flow_res.scalar_one_or_none()
    if flow is None or not flow.nodes_json:
        return None

    nodes_by_id = {n["id"]: n for n in flow.nodes_json if "id" in n}
    edges = flow.edges_json or []

    run_res = await db.execute(
        select(FlowRun)
        .where(
            FlowRun.flow_id == flow.id,
            FlowRun.conversation_id == conversation_id,
            FlowRun.status.in_(["running", "waiting_input"]),
        )
        .order_by(desc(FlowRun.updated_at))
        .limit(1)
    )
    run = run_res.scalar_one_or_none()

    if run is None:
        start_node = next(
            (n for n in flow.nodes_json if n.get("type") == "trigger"),
            flow.nodes_json[0],
        )
        run = FlowRun(
            tenant_id=tenant_id,
            flow_id=flow.id,
            conversation_id=conversation_id,
            status="running",
            current_node_id=start_node["id"],
            state_json={"last_message": user_message},
            steps_trace_json=[],
        )
        db.add(run)
        await db.flush()
    else:
        # Advance from waiting node to next node on new user turn
        cur_id = run.current_node_id
        if cur_id and cur_id in nodes_by_id:
            nxt = _pick_next_node(edges, cur_id, None)
            if nxt:
                run.current_node_id = nxt

    state = dict(run.state_json or {})
    state["last_message"] = user_message
    trace = list(run.steps_trace_json or [])
    current_id = run.current_node_id
    handoff_triggered = False
    hints: list[str] = []

    for _ in range(max_auto_steps):
        if not current_id or current_id not in nodes_by_id:
            run.status = "completed"
            break
        node = nodes_by_id[current_id]
        node_type = str(node.get("type") or "ai_reply")
        handler = FLOW_NODE_HANDLERS.get(node_type, _handle_ai_reply)
        outcome = await handler(node, state, user_message)
        trace.append({"node_id": current_id, "type": node_type, "outcome": outcome.status})
        if outcome.prompt_hint:
            hints.append(outcome.prompt_hint)

        if outcome.status == "handoff":
            handoff_triggered = True
            run.status = "waiting_input"
            run.current_node_id = current_id
            break
        if outcome.status == "wait":
            run.status = "waiting_input"
            run.current_node_id = current_id
            break
        if outcome.status == "complete":
            run.status = "completed"
            run.current_node_id = current_id
            break

        nxt = _pick_next_node(edges, current_id, outcome.next_edge_label)
        if not nxt:
            run.status = "completed"
            run.current_node_id = current_id
            break
        current_id = nxt
        run.current_node_id = current_id

    run.state_json = state
    run.steps_trace_json = trace
    flag_modified(run, "state_json")
    flag_modified(run, "steps_trace_json")
    await db.flush()

    active_node = nodes_by_id.get(run.current_node_id or "", {})
    node_label = str(active_node.get("label") or active_node.get("type") or "step")
    flow_summary = " -> ".join(
        f"[{n.get('id')}: {n.get('label') or n.get('type')}]"
        for n in flow.nodes_json
    )
    prompt_instruction = (
        f"Active Stateful Flow '{flow.name}' (role: {user_role}, status: {run.status}, "
        f"current_node: {run.current_node_id} '{node_label}').\n"
        f"Flow Path: {flow_summary}\n"
        + ("\n".join(hints) if hints else "")
    ).strip()

    return FlowStepContext(
        flow_id=flow.id,
        flow_run_id=run.id,
        flow_name=flow.name,
        current_node_id=run.current_node_id,
        current_node_label=node_label,
        status=run.status,
        handoff_triggered=handoff_triggered,
        state=state,
        prompt_instruction=prompt_instruction,
    )
