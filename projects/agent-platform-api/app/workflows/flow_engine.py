import time
from typing import Any
from uuid import UUID, uuid4

import httpx
from app.database.models import (
    AgentScheduleConfig,
    AgentTool,
    ApiConnection,
    ApiTool,
    ApprovalRequest,
    Flow,
    FlowRun,
)
from app.orchestration.contracts import CanonicalMessage
from app.orchestration.interfaces import dispatch_agent_turn
from app.tools.executor import execute_api_tool
from app.tools.policy import (
    compute_approval_payload_hash,
    evaluate_tool_policy,
    requires_tool_confirmation,
)
from app.workflows.evaluator import (
    eval_condition as _eval_condition,
)
from app.workflows.evaluator import (
    interpolate_value as _interpolate,
)
from app.workflows.evaluator import (
    lookup_path as _lookup_path,
)
from app.workflows.evaluator import (
    pick_next_node as _next_node_id,
)
from app.workflows.evaluator import (
    resolve_condition_spec as _resolve_condition_spec,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

# Condition evaluation, interpolation, and edge routing live in app.workflows.evaluator
SUPPORTED_NODE_TYPES = {
    "trigger",
    "ask_input",
    "ai_reply",
    "set_state",
    "condition",
    "call_tool",
    "approval_action",
    "end",
}
_RETRYABLE_TOOL_STATUSES = {"error", "timeout", "http_error"}


def validate_flow_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    allowed_node_types: set[str] | None = None,
) -> list[str]:
    """Validate node types, edge endpoints, reachability from start node, and cycles."""
    valid_types = allowed_node_types if allowed_node_types is not None else SUPPORTED_NODE_TYPES
    errors: list[str] = []
    if not nodes:
        return ["Flow has no nodes"]

    nodes_by_id: dict[str, dict[str, Any]] = {}
    for idx, node in enumerate(nodes):
        nid = str(node.get("id") or "").strip()
        if not nid:
            errors.append(f"Node at index {idx} is missing an 'id'")
            continue
        if nid in nodes_by_id:
            errors.append(f"Duplicate node id '{nid}'")
            continue
        nodes_by_id[nid] = node
        ntype = str(node.get("type") or "ai_reply")
        if ntype not in valid_types:
            errors.append(f"Node '{nid}' has unsupported type '{ntype}'")

    adj: dict[str, list[str]] = {nid: [] for nid in nodes_by_id}
    for idx, edge in enumerate(edges or []):
        src = str(edge.get("source") or "").strip()
        tgt = str(edge.get("target") or "").strip()
        if src not in nodes_by_id or tgt not in nodes_by_id:
            errors.append(f"Edge {idx} references invalid source '{src}' or target '{tgt}'")
            continue
        adj[src].append(tgt)

    if not nodes_by_id:
        return errors

    start_node = next((n for n in nodes if n.get("type") == "trigger" and n.get("id") in nodes_by_id), None)
    start_id = str(start_node["id"]) if start_node else next(iter(nodes_by_id))

    visited: set[str] = set()
    stack = [start_id]
    while stack:
        cur = stack.pop()
        if cur in visited:
            continue
        visited.add(cur)
        for nxt in adj.get(cur, []):
            if nxt not in visited:
                stack.append(nxt)

    unreachable = [nid for nid in nodes_by_id if nid not in visited]
    if unreachable:
        errors.append(f"Unreachable node(s): {', '.join(unreachable)}")

    color: dict[str, int] = {}  # 0/absent=unvisited, 1=visiting, 2=visited
    has_cycle = False

    def _dfs(u: str) -> None:
        nonlocal has_cycle
        if has_cycle:
            return
        color[u] = 1
        for v in adj.get(u, []):
            if color.get(v, 0) == 1:
                has_cycle = True
                return
            if color.get(v, 0) == 0:
                _dfs(v)
        color[u] = 2

    for nid in nodes_by_id:
        if color.get(nid, 0) == 0:
            _dfs(nid)
        if has_cycle:
            errors.append("Cycle detected in workflow graph")
            break

    return errors


async def _pause_for_status(
    db: AsyncSession,
    *,
    run: FlowRun,
    status_value: str,
    current_id: str,
    state: dict[str, Any],
    trace: list[dict[str, Any]],
) -> FlowRun:
    """Persist FlowRun in a paused status (waiting_approval or waiting_input) and return it."""
    run.status = status_value
    run.current_node_id = current_id
    run.state_json = dict(state)
    run.steps_trace_json = list(trace)
    flag_modified(run, "state_json")
    flag_modified(run, "steps_trace_json")
    await db.commit()
    await db.refresh(run)
    return run


async def _check_agent_tool_permission(
    db: AsyncSession,
    *,
    flow: Flow,
    api_tool: ApiTool,
) -> str | None:
    """Enforce agent-level permissions and audience_role for API tools invoked inside a flow."""
    if flow.audience_role != "all" and api_tool.audience_role not in {"all", flow.audience_role}:
        return f"Tool '{api_tool.name}' is not permitted for audience role '{flow.audience_role}'"

    allowed_raw = (
        await db.execute(
            select(AgentScheduleConfig.allowed_tool_names_json).where(
                AgentScheduleConfig.agent_id == flow.agent_id,
                AgentScheduleConfig.tenant_id == flow.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if allowed_raw:
        allowed_set = {str(x) for x in allowed_raw if x}
        if allowed_set and api_tool.name not in allowed_set:
            return f"Tool '{api_tool.name}' is not in agent's allowed tool list"

    assigned_ids = (
        await db.execute(select(AgentTool.tool_id).where(AgentTool.agent_id == flow.agent_id))
    ).scalars().all()
    if assigned_ids and api_tool.id not in set(assigned_ids):
        return f"Tool '{api_tool.name}' is not assigned to this agent"

    return None


async def _run_compensation_tools(
    db: AsyncSession,
    *,
    flow: Flow,
    run: FlowRun,
    current_id: str,
    state: dict[str, Any],
    trace: list[dict[str, Any]],
    cfg: dict[str, Any],
    transport: httpx.AsyncBaseTransport | None,
) -> None:
    """Execute configured compensation tool(s) when a call_tool node fails."""
    if cfg.get("run_compensations_on_failure", True) is False:
        return
    comp_items: list[dict[str, Any]] = []
    if cfg.get("compensation_tool_name"):
        comp_items.append(
            {
                "tool_name": str(cfg["compensation_tool_name"]),
                "arguments": _interpolate(dict(cfg.get("compensation_arguments") or {}), state),
            }
        )
    for item in reversed(list(state.get("_compensation_stack") or [])):
        if isinstance(item, dict) and item.get("tool_name"):
            comp_items.append(item)

    if not comp_items:
        return

    results: list[dict[str, Any]] = []
    for idx, item in enumerate(comp_items):
        comp_name = str(item["tool_name"])
        comp_args = _interpolate(dict(item.get("arguments") or {}), state)
        c_row = (
            await db.execute(
                select(ApiTool, ApiConnection)
                .join(ApiConnection, ApiConnection.id == ApiTool.connection_id)
                .where(
                    ApiTool.tenant_id == flow.tenant_id,
                    ApiTool.name == comp_name,
                    ApiTool.status == "approved",
                )
            )
        ).first()
        if c_row is None:
            results.append({"tool_name": comp_name, "status": "skipped", "error": "Compensation tool not found"})
            continue
        c_tool, c_conn = c_row
        if await _check_agent_tool_permission(db, flow=flow, api_tool=c_tool) is not None:
            results.append({"tool_name": comp_name, "status": "skipped", "error": "Compensation tool not permitted"})
            continue
        c_res = await execute_api_tool(
            db,
            tenant_id=flow.tenant_id,
            tool=c_tool,
            connection=c_conn,
            arguments=comp_args,
            agent_id=flow.agent_id,
            conversation_id=run.conversation_id,
            confirmed=True,
            idempotency_key=f"flow-comp:{run.id}:{current_id}:{idx}",
            transport=transport,
        )
        results.append({"tool_name": comp_name, "status": c_res.status, "data": c_res.data})
        trace.append(
            {
                "node_id": current_id,
                "type": "compensation",
                "tool_name": comp_name,
                "status": c_res.status,
            }
        )
    state["compensation_results"] = results
    state["_compensation_stack"] = []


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
        step_t0 = time.perf_counter()

        if node_type == "trigger":
            trace.append(
                {
                    "node_id": current_id,
                    "type": "trigger",
                    "status": "ok",
                    "duration_ms": int((time.perf_counter() - step_t0) * 1000),
                }
            )

        elif node_type == "ask_input":
            var_name = str(cfg.get("variable") or cfg.get("varKey") or "user_input").strip() or "user_input"
            val = state.get(var_name)
            if val is None or (isinstance(val, str) and not val.strip()):
                if "default" in cfg and cfg["default"] is not None and not cfg.get("required"):
                    state[var_name] = _interpolate(cfg["default"], state)
                else:
                    prompt_msg = str(_interpolate(cfg.get("prompt") or f"Please provide {var_name}", state))
                    state["pending_input_variable"] = var_name
                    state["pending_input_prompt"] = prompt_msg
                    trace.append(
                        {
                            "node_id": current_id,
                            "type": "ask_input",
                            "variable": var_name,
                            "prompt": prompt_msg,
                            "status": "waiting_input",
                        }
                    )
                    return await _pause_for_status(
                        db,
                        run=run,
                        status_value="waiting_input",
                        current_id=current_id,
                        state=state,
                        trace=trace,
                    )
            state.pop("pending_input_variable", None)
            state.pop("pending_input_prompt", None)
            trace.append(
                {"node_id": current_id, "type": "ask_input", "variable": var_name, "status": "ok"}
            )

        elif node_type == "set_state":
            key = str(cfg.get("key") or cfg.get("variable") or "").strip()
            if key:
                raw_val = cfg["value"] if "value" in cfg else state.get("message", "")
                state[key] = _interpolate(raw_val, state)
            if isinstance(cfg.get("updates"), dict):
                for upd_k, upd_v in cfg["updates"].items():
                    state[str(upd_k)] = _interpolate(upd_v, state)
            trace.append(
                {
                    "node_id": current_id,
                    "type": "set_state",
                    "key": key,
                    "status": "ok",
                }
            )

        elif node_type == "ai_reply":
            prompt_tpl = str(
                _interpolate(
                    cfg.get("prompt") or cfg.get("template") or state.get("message") or "Hello",
                    state,
                )
            )
            res = await dispatch_agent_turn(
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
                    "duration_ms": int((time.perf_counter() - step_t0) * 1000),
                }
            )

        elif node_type == "condition":
            var_name, cond_op, cond_val = _resolve_condition_spec(cfg)
            actual = _lookup_path(state, var_name) if "." in var_name else state.get(var_name)
            matched = _eval_condition(state, cfg)
            next_edge_label = "true" if matched else "false"
            trace.append(
                {
                    "node_id": current_id,
                    "type": "condition",
                    "matched": matched,
                    "branch_taken": next_edge_label,
                    "expression": f"{var_name} {cond_op} {cond_val!r}",
                    "actual_preview": str(actual)[:120] if actual is not None else "",
                    "status": "ok",
                    "duration_ms": int((time.perf_counter() - step_t0) * 1000),
                }
            )

        elif node_type == "call_tool":
            tool_name = str(cfg.get("tool_name", ""))
            tool_source = str(cfg.get("tool_source") or "").lower()
            args = _interpolate(dict(cfg.get("arguments") or {}), state)

            # 0. Check Pluggable Workflow Action Registry (commerce:*, growth:*, or custom registered actions)
            from app.workflows.action_registry import dispatch_registered_flow_action

            if flow.tenant_id is not None:
                reg_out = await dispatch_registered_flow_action(
                    db,
                    tenant_id=flow.tenant_id,
                    action_name=tool_name,
                    arguments=args,
                )
                if reg_out is not None:
                    out_var = str(cfg.get("output_var") or "tool_result")
                    state[out_var] = reg_out
                    trace.append(
                        {
                            "node_id": current_id,
                            "type": "call_tool",
                            "tool": tool_name,
                            "source": "action_registry",
                            "status": "ok",
                            "duration_ms": int((time.perf_counter() - step_t0) * 1000),
                        }
                    )
                    current_id = _next_node_id(edges, current_id, None)
                    continue

            row = None
            if tool_source != "mcp":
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
                # Resolve via the unified ToolExecutionService contract (MCP, Plugin, Builtin, or custom ToolProviders)
                from app.tools.unified_registry import collect_agent_tools, execute_unified_tool

                clean_tool_name = tool_name.split(":", 1)[1] if tool_name.startswith("mcp:") else tool_name
                all_bindings = (
                    await collect_agent_tools(
                        db,
                        tenant_id=flow.tenant_id,
                        agent_id=flow.agent_id,
                        audience_role=flow.audience_role or "all",
                        respect_agent_allowlist=False,
                    )
                    if flow.tenant_id and flow.agent_id
                    else {}
                )
                matched_binding = next(
                    (
                        b
                        for b_key, b in all_bindings.items()
                        if (not tool_source or b.kind == tool_source)
                        and (
                            b_key == tool_name
                            or b_key == clean_tool_name
                            or b.raw_tool_name == tool_name
                            or b.raw_tool_name == clean_tool_name
                        )
                    ),
                    None,
                )
                if matched_binding is not None:
                    is_confirmed = bool(state.get("approval_request_id"))
                    tool_out = await execute_unified_tool(
                        db,
                        tenant_id=flow.tenant_id,
                        agent_id=flow.agent_id,
                        conversation_id=run.conversation_id,
                        binding=matched_binding,
                        arguments=args if isinstance(args, dict) else {},
                        caller_role=flow.audience_role or "operator",
                        server_approved=is_confirmed,
                        idempotency_key=f"flow:{run.id}:{current_id}",
                        transport=transport,
                        respect_agent_allowlist=False,
                    )
                    if isinstance(tool_out, dict) and tool_out.get("confirmation_required"):
                        p_hash = compute_approval_payload_hash(matched_binding.raw_tool_name, args)
                        appr = ApprovalRequest(
                            tenant_id=flow.tenant_id,
                            agent_id=flow.agent_id,
                            conversation_id=run.conversation_id,
                            flow_run_id=run.id,
                            action_type="tool_call",
                            payload_json={
                                "tool_name": matched_binding.raw_tool_name,
                                "arguments": args,
                                "node_id": current_id,
                            },
                            payload_hash=p_hash,
                            idempotency_key=f"flow-tool:{run.id}:{current_id}:{uuid4().hex[:8]}",
                            status="pending",
                        )
                        db.add(appr)
                        await db.flush()
                        state["approval_request_id"] = str(appr.id)
                        trace.append(
                            {
                                "node_id": current_id,
                                "type": "call_tool",
                                "tool_name": matched_binding.raw_tool_name,
                                "tool_source": matched_binding.kind,
                                "approval_request_id": str(appr.id),
                                "status": "waiting_approval",
                            }
                        )
                        return await _pause_for_status(
                            db,
                            run=run,
                            status_value="waiting_approval",
                            current_id=current_id,
                            state=state,
                            trace=trace,
                        )

                    inner_res = tool_out.get("result") if isinstance(tool_out, dict) else tool_out
                    is_tool_err = bool(
                        isinstance(tool_out, dict)
                        and (
                            tool_out.get("is_error")
                            or tool_out.get("error")
                            or (isinstance(inner_res, dict) and inner_res.get("is_error"))
                        )
                    )
                    tool_data = (
                        inner_res.get("structuredContent") or inner_res.get("result") or inner_res
                        if isinstance(inner_res, dict)
                        else (inner_res if inner_res is not None else tool_out)
                    )
                    state["last_tool_result"] = tool_data
                    if cfg.get("save_as"):
                        state[str(cfg["save_as"])] = tool_data
                    trace.append(
                        {
                            "node_id": current_id,
                            "type": "call_tool",
                            "tool_name": matched_binding.raw_tool_name,
                            "tool_source": matched_binding.kind,
                            "status": "error" if is_tool_err else "success",
                            "attempts": 1,
                            "duration_ms": int((time.perf_counter() - step_t0) * 1000),
                            "output_preview": str(tool_data)[:160],
                            **(
                                {
                                    "error": str(
                                        (tool_out.get("error") if isinstance(tool_out, dict) else None)
                                        or (inner_res.get("error") if isinstance(inner_res, dict) else None)
                                        or "Tool execution failed"
                                    )
                                }
                                if is_tool_err
                                else {}
                            ),
                        }
                    )
                    if not is_tool_err:
                        current_id = _next_node_id(edges, current_id, next_edge_label)
                        run.current_node_id = current_id
                        run.state_json = dict(state)
                        run.steps_trace_json = list(trace)
                        flag_modified(run, "state_json")
                        flag_modified(run, "steps_trace_json")
                        continue
                    error_edge = next(
                        (
                            e
                            for e in edges
                            if e.get("source") == current_id and str(e.get("label", "")).lower() == "error"
                        ),
                        None,
                    )
                    if error_edge is not None and cfg.get("on_error") == "branch":
                        next_edge_label = "error"
                        current_id = _next_node_id(edges, current_id, next_edge_label)
                        run.current_node_id = current_id
                        run.state_json = dict(state)
                        run.steps_trace_json = list(trace)
                        flag_modified(run, "state_json")
                        flag_modified(run, "steps_trace_json")
                        continue
                    await _run_compensation_tools(
                        db,
                        flow=flow,
                        run=run,
                        current_id=current_id,
                        state=state,
                        trace=trace,
                        cfg=cfg,
                        transport=transport,
                    )
                    run.status = "failed"
                    run.current_node_id = current_id
                    break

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
            perm_err = await _check_agent_tool_permission(db, flow=flow, api_tool=api_tool)
            if perm_err is not None:
                trace.append(
                    {
                        "node_id": current_id,
                        "type": "call_tool",
                        "tool_name": tool_name,
                        "status": "error",
                        "error": perm_err,
                    }
                )
                run.status = "failed"
                run.current_node_id = current_id
                break
            policy = evaluate_tool_policy(
                http_method=api_tool.http_method,
                tool_name=api_tool.name,
                risk_level=api_tool.risk_level,
                requires_confirmation=api_tool.requires_confirmation,
                approved=False,
            )
            needs_confirmation = (
                api_tool.risk_level != "restricted"
                and (requires_tool_confirmation(api_tool) or policy.requires_confirmation)
            )

            is_confirmed = False
            approval_payload_hash: str | None = None
            approved_record: ApprovalRequest | None = None

            if needs_confirmation:
                expected_hash = compute_approval_payload_hash(api_tool.name, args)
                raw_appr_id = state.get("approval_request_id")
                appr: ApprovalRequest | None = None
                if raw_appr_id:
                    try:
                        appr = (
                            await db.execute(
                                select(ApprovalRequest).where(
                                    ApprovalRequest.id == UUID(str(raw_appr_id)),
                                    ApprovalRequest.tenant_id == flow.tenant_id,
                                )
                            )
                        ).scalar_one_or_none()
                    except (ValueError, TypeError):
                        appr = None

                if appr is not None and appr.payload_hash == expected_hash:
                    if appr.status == "rejected":
                        trace.append(
                            {
                                "node_id": current_id,
                                "type": "call_tool",
                                "tool_name": tool_name,
                                "approval_request_id": str(appr.id),
                                "status": "rejected",
                            }
                        )
                        run.status = "failed"
                        run.current_node_id = current_id
                        break
                    if appr.status == "approved":
                        is_confirmed = True
                        approval_payload_hash = appr.payload_hash
                        approved_record = appr
                    else:
                        trace.append(
                            {
                                "node_id": current_id,
                                "type": "call_tool",
                                "tool_name": tool_name,
                                "approval_request_id": str(appr.id),
                                "status": "waiting_approval",
                            }
                        )
                        return await _pause_for_status(
                            db,
                            run=run,
                            status_value="waiting_approval",
                            current_id=current_id,
                            state=state,
                            trace=trace,
                        )
                else:
                    appr = ApprovalRequest(
                        tenant_id=flow.tenant_id,
                        agent_id=flow.agent_id,
                        conversation_id=run.conversation_id,
                        flow_run_id=run.id,
                        action_type="tool_call",
                        payload_json={
                            "tool_name": api_tool.name,
                            "arguments": args,
                            "node_id": current_id,
                        },
                        payload_hash=expected_hash,
                        idempotency_key=f"flow-tool:{run.id}:{current_id}:{uuid4().hex[:8]}",
                        status="pending",
                    )
                    db.add(appr)
                    await db.flush()
                    state["approval_request_id"] = str(appr.id)
                    trace.append(
                        {
                            "node_id": current_id,
                            "type": "call_tool",
                            "tool_name": tool_name,
                            "approval_request_id": str(appr.id),
                            "status": "waiting_approval",
                        }
                    )
                    return await _pause_for_status(
                        db,
                        run=run,
                        status_value="waiting_approval",
                        current_id=current_id,
                        state=state,
                        trace=trace,
                    )

            max_retries = min(max(int(cfg.get("max_retries") or 0), 0), 3)
            if max_retries == 0 and cfg.get("retry_policy") == "idempotent_get" and api_tool.http_method == "GET":
                max_retries = 1

            attempts = 0
            tool_res = None
            while attempts <= max_retries:
                attempts += 1
                tool_res = await execute_api_tool(
                    db,
                    tenant_id=flow.tenant_id,
                    tool=api_tool,
                    connection=api_conn,
                    arguments=args,
                    agent_id=flow.agent_id,
                    conversation_id=run.conversation_id,
                    confirmed=is_confirmed,
                    approval_payload_hash=approval_payload_hash,
                    idempotency_key=f"flow:{run.id}:{current_id}",
                    transport=transport,
                )
                if tool_res.status == "success" or tool_res.status not in _RETRYABLE_TOOL_STATUSES:
                    break

            assert tool_res is not None
            if approved_record is not None and tool_res.status == "success":
                approved_record.status = "executed"
                approved_record.result_json = {
                    "status": tool_res.status,
                    "http_status": tool_res.http_status,
                }
            state["last_tool_result"] = tool_res.data
            if cfg.get("save_as"):
                state[str(cfg["save_as"])] = tool_res.data
            trace.append(
                {
                    "node_id": current_id,
                    "type": "call_tool",
                    "tool_name": tool_name,
                    "status": tool_res.status,
                    "attempts": attempts,
                    "duration_ms": int((time.perf_counter() - step_t0) * 1000),
                    "output_preview": str(tool_res.data)[:160] if tool_res.data is not None else "",
                }
            )
            if tool_res.status == "success":
                if cfg.get("compensation_tool_name"):
                    comp_stack = list(state.get("_compensation_stack") or [])
                    comp_stack.append(
                        {
                            "tool_name": str(cfg["compensation_tool_name"]),
                            "arguments": dict(cfg.get("compensation_arguments") or {}),
                        }
                    )
                    state["_compensation_stack"] = comp_stack
            else:
                error_edge = next(
                    (
                        e
                        for e in edges
                        if e.get("source") == current_id and str(e.get("label", "")).lower() == "error"
                    ),
                    None,
                )
                if error_edge is not None and cfg.get("on_error") == "branch":
                    next_edge_label = "error"
                else:
                    await _run_compensation_tools(
                        db,
                        flow=flow,
                        run=run,
                        current_id=current_id,
                        state=state,
                        trace=trace,
                        cfg=cfg,
                        transport=transport,
                    )
                    run.status = "failed"
                    run.current_node_id = current_id
                    break

        elif node_type == "approval_action":
            from app.email.service import create_email_draft_with_approval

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
            return await _pause_for_status(
                db,
                run=run,
                status_value="waiting_approval",
                current_id=current_id,
                state=state,
                trace=trace,
            )

        elif node_type == "end":
            outcome = str(_interpolate(cfg.get("outcome") or "completed", state))
            if cfg.get("reply"):
                state["last_reply"] = str(_interpolate(cfg["reply"], state))
            state["flow_outcome"] = outcome
            trace.append(
                {
                    "node_id": current_id,
                    "type": "end",
                    "outcome": outcome,
                    "status": "ok",
                    "duration_ms": int((time.perf_counter() - step_t0) * 1000),
                }
            )
            run.current_node_id = None
            run.status = "completed"
            break

        else:
            trace.append(
                {
                    "node_id": current_id,
                    "type": node_type,
                    "status": "error",
                    "error": f"Unsupported node type '{node_type}'",
                }
            )
            run.status = "failed"
            run.current_node_id = current_id
            break

        # Persist progress after each completed step
        current_id = _next_node_id(edges, current_id, next_edge_label)
        run.current_node_id = current_id
        run.state_json = dict(state)
        run.steps_trace_json = list(trace)
        flag_modified(run, "state_json")
        flag_modified(run, "steps_trace_json")

    if run.status == "running":
        if current_id is not None and steps >= max_steps:
            run.status = "limit_exceeded"
            trace.append(
                {
                    "node_id": current_id,
                    "type": "engine",
                    "status": "limit_exceeded",
                    "error": f"Workflow exceeded max_steps ({max_steps})",
                }
            )
        else:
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
    graph_errors = validate_flow_graph(flow.nodes_json or [], flow.edges_json or [])
    if graph_errors:
        raise ValueError("; ".join(graph_errors))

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

    from app.core.telemetry import trace_span

    with trace_span(
        "flow.execute",
        tenant_id=flow.tenant_id,
        attributes={"flow_id": str(flow.id), "flow_run_id": str(run.id), "flow_name": flow.name},
    ) as span:
        executed = await _run_from_node(
            db,
            flow=flow,
            run=run,
            start_node_id=trigger_node["id"],
            state=state,
            trace=trace,
            max_steps=max_steps,
            transport=transport,
        )
        span["attributes"]["run_status"] = executed.status
        return executed


async def resume_flow_run(
    db: AsyncSession,
    *,
    flow: Flow,
    run: FlowRun,
    override_state: dict[str, Any] | None = None,
    max_steps: int = 20,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FlowRun:
    """Resume a failed, waiting_approval, waiting_input, or limit_exceeded FlowRun from its saved current_node_id."""
    if run.status not in {"failed", "waiting_approval", "waiting_input", "limit_exceeded"}:
        raise ValueError(f"FlowRun in status '{run.status}' cannot be resumed")

    state = dict(run.state_json or {})
    if override_state:
        state.update(override_state)
        pending_var = state.get("pending_input_variable")
        if pending_var and pending_var not in override_state:
            for fallback_key in ("user_input", "input", "message", "value"):
                if fallback_key in override_state and override_state[fallback_key] is not None:
                    state[str(pending_var)] = override_state[fallback_key]
                    break
    trace = list(run.steps_trace_json or [])

    start_id = run.current_node_id
    if run.status == "waiting_approval" and start_id is not None:
        paused_node = next((n for n in flow.nodes_json if n.get("id") == start_id), None)
        if paused_node is None or paused_node.get("type") != "call_tool":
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
