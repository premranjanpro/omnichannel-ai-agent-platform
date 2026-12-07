from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.database.models import Agent, ApiTool, Flow
from app.mcp.hub import get_federated_mcp_catalog
from app.tools.effects import EffectClass, ToolStatus
from app.workflows.flow_engine import validate_flow_graph
from pydantic import BaseModel, Field
from sqlalchemy import select


@dataclass
class _WorkflowToolSpec:
    name: str
    source_kind: str  # "openapi" | "mcp"
    http_method: str = "POST"
    parameters_schema: dict[str, Any] = field(default_factory=dict)
    output_fields: set[str] = field(default_factory=set)


def _extract_declared_output_fields(tool: ApiTool) -> set[str]:
    """Extract explicit output field names from response_mapping_json and example_output_json."""
    out: set[str] = set()
    rmap = tool.response_mapping_json or {}
    if isinstance(rmap, dict):
        for k, v in rmap.items():
            if k in {"fields", "output_fields"} and isinstance(v, list):
                out.update(str(x).strip() for x in v if str(x).strip())
            elif k not in {"log_fields"} and isinstance(k, str):
                out.add(k.strip())
    ex = tool.example_output_json or {}
    if isinstance(ex, dict):
        out.update(str(k).strip() for k in ex.keys() if str(k).strip())
    return out


class WorkflowBranchRule(BaseModel):
    after_step: int = Field(default=-1, description="1-based tool index after which condition executes (-1 = last tool)")
    variable: str = Field(min_length=1, max_length=160)
    operator: str = Field(default="gt", max_length=32)
    value: Any = None
    true_outcome: str = Field(default="approval", pattern=r"^(approval|reply|end)$")
    true_label: str = Field(default="Threshold or escalation rule triggered", max_length=160)
    true_reply_template: str = Field(default="", max_length=500)
    approval_subject: str = Field(default="Manager review required for workflow request", max_length=200)


class GenerateWorkflowPayload(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    agent_slug: str = Field(min_length=2, max_length=120)
    tool_sequence: list[str] = Field(min_length=1)
    reply_template: str = Field(default="Completed workflow for your request.", max_length=500)
    branches: list[WorkflowBranchRule] = Field(default_factory=list)


async def _undo_generate_workflow(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    raw_id = undo.get("flow_id")
    if not raw_id:
        return {"deleted": False}
    fl = await ctx.db.get(Flow, UUID(str(raw_id)))
    if fl is not None and fl.tenant_id == ctx.tenant_id:
        await ctx.db.delete(fl)
        await ctx.db.flush()
        return {"deleted": True, "flow_id": str(raw_id)}
    return {"deleted": False}


def _compile_linear_flow_graph(
    tool_rows: list[_WorkflowToolSpec],
    reply_template: str,
    branches: list[WorkflowBranchRule] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compile an ordered list of OpenAPI/MCP tools (plus optional conditional branches) into a validated Flow graph."""
    y_cursor = 40
    nodes: list[dict[str, Any]] = [
        {"id": "n_trigger", "type": "trigger", "position": {"x": 80, "y": y_cursor}, "data": {}}
    ]
    edges: list[dict[str, Any]] = []
    prev_id = "n_trigger"
    pending_edge_label: str | None = None
    # Track (save_key, output_fields) for every upstream step
    prior_steps: list[tuple[str, set[str]]] = []

    resolved_branches: dict[int, list[WorkflowBranchRule]] = {}
    last_idx = len(tool_rows)
    for br in branches or []:
        target_step = br.after_step if 1 <= br.after_step <= last_idx else last_idx
        resolved_branches.setdefault(target_step, []).append(br)

    def _connect(src: str, tgt: str, label: str | None = None) -> None:
        edge: dict[str, Any] = {"id": f"e_{src}_{tgt}", "source": src, "target": tgt}
        if label:
            edge["label"] = label
            edge["sourceHandle"] = label
        edges.append(edge)

    for idx, tool in enumerate(tool_rows, start=1):
        y_cursor += 130
        schema = tool.parameters_schema or {}
        req_fields = list(schema.get("required") or [])
        args: dict[str, Any] = {}
        io_mappings: list[dict[str, str]] = []

        for field_name in req_fields:
            mapped_expr: str | None = None
            mapping_source = "trigger_input"

            # 1. Explicit exact match against upstream declared response schema fields
            for save_key, out_fields in reversed(prior_steps):
                if field_name in out_fields:
                    mapped_expr = f"{{{{{save_key}.{field_name}}}}}"
                    mapping_source = "response_schema_exact"
                    break

            # 2. Explicit `id` field match when downstream expects `<entity>_id`
            if mapped_expr is None and field_name.endswith("_id"):
                for save_key, out_fields in reversed(prior_steps):
                    if "id" in out_fields:
                        mapped_expr = f"{{{{{save_key}.id}}}}"
                        mapping_source = "response_schema_id"
                        break

            # 3. Fallback heuristic ONLY when upstream step declared no explicit output schema
            if mapped_expr is None and field_name.endswith("_id"):
                for save_key, out_fields in reversed(prior_steps):
                    if not out_fields:
                        mapped_expr = f"{{{{{save_key}.{field_name}}}}}"
                        mapping_source = "heuristic_id"
                        break

            if mapped_expr is None:
                mapped_expr = f"{{{{{field_name}}}}}"

            args[field_name] = mapped_expr
            io_mappings.append(
                {"input_field": field_name, "expression": mapped_expr, "source": mapping_source}
            )

        save_key = f"step_{idx}_out"
        nid = f"n_tool_{idx}"
        node_data: dict[str, Any] = {
            "tool_name": tool.name,
            "tool_source": tool.source_kind,
            "arguments": args,
            "io_mappings": io_mappings,
            "save_as": save_key,
        }
        if tool.source_kind == "openapi" and tool.http_method.upper() == "GET":
            node_data["retry_policy"] = "idempotent_get"
        nodes.append({"id": nid, "type": "call_tool", "position": {"x": 80, "y": y_cursor}, "data": node_data})
        _connect(prev_id, nid, pending_edge_label)
        prev_id = nid
        pending_edge_label = None
        prior_steps.append((save_key, set(tool.output_fields)))

        for b_idx, br in enumerate(resolved_branches.get(idx, []), start=1):
            y_cursor += 130
            cond_id = f"n_cond_{idx}_{b_idx}"
            nodes.append(
                {
                    "id": cond_id,
                    "type": "condition",
                    "position": {"x": 80, "y": y_cursor},
                    "data": {
                        "variable": br.variable,
                        "operator": br.operator,
                        "value": br.value,
                        "conditionExpr": f"{br.variable} {br.operator} {br.value}",
                        "label": br.true_label,
                    },
                }
            )
            _connect(prev_id, cond_id, pending_edge_label)
            if br.true_outcome == "approval":
                appr_id = f"n_branch_appr_{idx}_{b_idx}"
                end_id = f"n_branch_end_{idx}_{b_idx}"
                nodes.append(
                    {
                        "id": appr_id,
                        "type": "approval_action",
                        "position": {"x": 400, "y": y_cursor},
                        "data": {
                            "actionType": "human_approval",
                            "subject": br.approval_subject,
                            "body": br.true_reply_template or f"Escalation ({br.true_label}) requires approval.",
                        },
                    }
                )
                nodes.append(
                    {
                        "id": end_id,
                        "type": "ai_reply",
                        "position": {"x": 680, "y": y_cursor},
                        "data": {
                            "template": br.true_reply_template
                            or "Approved and completed after manager confirmation."
                        },
                    }
                )
                _connect(cond_id, appr_id, "true")
                _connect(appr_id, end_id)
            elif br.true_outcome == "end":
                end_id = f"n_branch_end_{idx}_{b_idx}"
                nodes.append(
                    {
                        "id": end_id,
                        "type": "end",
                        "position": {"x": 400, "y": y_cursor},
                        "data": {
                            "outcome": br.true_label,
                            "reply": br.true_reply_template or f"Stopped on rule: {br.true_label}",
                        },
                    }
                )
                _connect(cond_id, end_id, "true")
            else:
                rep_id = f"n_branch_reply_{idx}_{b_idx}"
                nodes.append(
                    {
                        "id": rep_id,
                        "type": "ai_reply",
                        "position": {"x": 400, "y": y_cursor},
                        "data": {"template": br.true_reply_template or f"Handled branch: {br.true_label}"},
                    }
                )
                _connect(cond_id, rep_id, "true")

            prev_id = cond_id
            pending_edge_label = "false"

    y_cursor += 130
    reply_id = "n_reply"
    nodes.append(
        {"id": reply_id, "type": "ai_reply", "position": {"x": 80, "y": y_cursor}, "data": {"template": reply_template}}
    )
    _connect(prev_id, reply_id, pending_edge_label)
    return nodes, edges


@register_action(
    "generate_workflow",
    schema=GenerateWorkflowPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_generate_workflow,
)
async def generate_workflow_action(ctx: ActionContext, p: GenerateWorkflowPayload) -> ActionResult:
    existing = (
        await ctx.db.execute(
            select(Flow).where(Flow.tenant_id == ctx.tenant_id, Flow.name == p.name.strip())
        )
    ).scalar_one_or_none()

    diff = {
        "name": p.name.strip(),
        "agent_slug": p.agent_slug,
        "tool_sequence": list(p.tool_sequence),
        "already_exists": existing is not None,
    }
    if ctx.dry_run:
        return ActionResult(
            action_type="generate_workflow",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if existing is not None:
        return ActionResult(
            action_type="generate_workflow",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            applied={"flow_id": str(existing.id)},
            undo=None,
        )

    agent = (
        await ctx.db.execute(
            select(Agent).where(Agent.tenant_id == ctx.tenant_id, Agent.slug == p.agent_slug.strip().lower())
        )
    ).scalar_one_or_none()
    if agent is None:
        return ActionResult(
            action_type="generate_workflow",
            status="failed",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            error=f"Agent '{p.agent_slug}' not found",
        )

    clean_seq = [n.strip() for n in p.tool_sequence if (n or "").strip()]
    openapi_names = [
        n.split(":", 1)[1] if n.startswith("openapi:") else n
        for n in clean_seq
        if not n.startswith("mcp:")
    ]
    api_tools = (
        (
            await ctx.db.execute(
                select(ApiTool).where(
                    ApiTool.tenant_id == ctx.tenant_id,
                    ApiTool.name.in_(openapi_names),
                    ApiTool.status == ToolStatus.APPROVED.value,
                )
            )
        ).scalars().all()
        if openapi_names
        else []
    )
    resolved_map: dict[str, _WorkflowToolSpec] = {}
    for t in api_tools:
        spec = _WorkflowToolSpec(
            name=t.name,
            source_kind="openapi",
            http_method=t.http_method,
            parameters_schema=t.parameters_schema or {},
            output_fields=_extract_declared_output_fields(t),
        )
        resolved_map[t.name] = spec
        resolved_map[f"openapi:{t.name}"] = spec

    # Also resolve approved MCP tools from the tenant's federated MCP catalog
    mcp_catalog = await get_federated_mcp_catalog(ctx.db, tenant_id=ctx.tenant_id)
    for item in mcp_catalog.get("tools") or []:
        if (
            item.get("enabled") is False
            or item.get("permission") == "restricted"
            or str(item.get("status") or ToolStatus.APPROVED.value).lower() != ToolStatus.APPROVED.value
        ):
            continue
        fq = str(item.get("fq_name") or "").strip()
        raw = str(item.get("name") or "").strip()
        out_schema = item.get("output_schema") or {}
        out_fields = set((out_schema.get("properties") or {}).keys()) if isinstance(out_schema, dict) else set()
        if fq:
            spec = _WorkflowToolSpec(
                name=fq,
                source_kind="mcp",
                http_method="POST" if item.get("permission") not in {None, "read"} else "GET",
                parameters_schema=item.get("input_schema") or {},
                output_fields=out_fields,
            )
            resolved_map[fq] = spec
            resolved_map[f"mcp:{fq}"] = spec
            if raw:
                resolved_map.setdefault(raw, spec)
                resolved_map.setdefault(f"mcp:{raw}", spec)

    ordered_tools = [resolved_map[name] for name in clean_seq if name in resolved_map]
    if not ordered_tools:
        return ActionResult(
            action_type="generate_workflow",
            status="failed",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            error="No approved tools found for workflow sequence",
        )

    nodes, edges = _compile_linear_flow_graph(ordered_tools, p.reply_template, branches=p.branches)
    graph_errors = validate_flow_graph(nodes, edges)
    if graph_errors:
        return ActionResult(
            action_type="generate_workflow",
            status="failed",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            error="; ".join(graph_errors),
        )

    flow = Flow(
        tenant_id=ctx.tenant_id,
        agent_id=agent.id,
        name=p.name.strip(),
        description=p.description.strip(),
        is_active=True,
        audience_role="all",
        nodes_json=nodes,
        edges_json=edges,
    )
    ctx.db.add(flow)
    await ctx.db.flush()

    return ActionResult(
        action_type="generate_workflow",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff=diff,
        applied={"flow_id": str(flow.id), "node_count": len(nodes)},
        undo={"flow_id": str(flow.id)},
    )
