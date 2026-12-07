from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.database.models import Agent, ApiTool, Flow
from app.tools.effects import EffectClass, ToolStatus
from app.workflows.flow_engine import validate_flow_graph


class GenerateWorkflowPayload(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    agent_slug: str = Field(min_length=2, max_length=120)
    tool_sequence: list[str] = Field(min_length=1)
    reply_template: str = Field(default="Completed workflow for your request.", max_length=500)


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
    tool_rows: list[ApiTool],
    reply_template: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compile an ordered list of ApiTools into a validated Flow graph with automatic I/O wiring."""
    nodes: list[dict[str, Any]] = [{"id": "n_trigger", "type": "trigger", "data": {}}]
    edges: list[dict[str, Any]] = []
    prev_id = "n_trigger"
    prior_saves: list[str] = []

    for idx, tool in enumerate(tool_rows, start=1):
        schema = tool.parameters_schema or {}
        req_fields = list(schema.get("required") or [])
        args: dict[str, Any] = {}
        for field_name in req_fields:
            if prior_saves and field_name.endswith("_id"):
                args[field_name] = f"{{{{{prior_saves[-1]}.{field_name}}}}}"
            else:
                args[field_name] = f"{{{{{field_name}}}}}"

        save_key = f"step_{idx}_out"
        nid = f"n_tool_{idx}"
        node_data: dict[str, Any] = {
            "tool_name": tool.name,
            "arguments": args,
            "save_as": save_key,
        }
        if tool.http_method.upper() == "GET":
            node_data["retry_policy"] = "idempotent_get"
        nodes.append({"id": nid, "type": "call_tool", "data": node_data})
        edges.append({"id": f"e_{prev_id}_{nid}", "source": prev_id, "target": nid})
        prev_id = nid
        prior_saves.append(save_key)

    reply_id = "n_reply"
    nodes.append({"id": reply_id, "type": "ai_reply", "data": {"template": reply_template}})
    edges.append({"id": f"e_{prev_id}_{reply_id}", "source": prev_id, "target": reply_id})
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

    all_tools = {
        t.name: t
        for t in (
            await ctx.db.execute(
                select(ApiTool).where(
                    ApiTool.tenant_id == ctx.tenant_id,
                    ApiTool.name.in_(p.tool_sequence),
                    ApiTool.status != ToolStatus.DISABLED.value,
                )
            )
        ).scalars().all()
    }
    ordered_tools = [all_tools[name] for name in p.tool_sequence if name in all_tools]
    if not ordered_tools:
        return ActionResult(
            action_type="generate_workflow",
            status="failed",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            error="No matching tools found for workflow sequence",
        )

    nodes, edges = _compile_linear_flow_graph(ordered_tools, p.reply_template)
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
