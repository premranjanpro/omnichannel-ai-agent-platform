from typing import Any
from uuid import UUID

from app.autopilot.actions import register_action
from app.autopilot.schemas import ActionContext, ActionResult, Reversibility
from app.database.models import Agent, AgentScheduleConfig, AgentTool, ApiConnection, ApiTool
from app.tools.capability_engine import classify_capability_group
from app.tools.effects import EffectClass, ToolStatus, classify_tool_effect
from app.tools.openapi_importer import parse_openapi_bundle
from pydantic import BaseModel, Field
from sqlalchemy import select


class ImportOpenApiPayload(BaseModel):
    api_name: str = Field(default="Business API", min_length=2, max_length=120)
    base_url: str = Field(default="", max_length=500)
    auth_type: str = Field(default="none", max_length=32)
    vault_entry_id: UUID | None = None
    spec_json: dict[str, Any]
    auto_approve_reads: bool = False


class BindToolsPayload(BaseModel):
    agent_slug: str = Field(min_length=2, max_length=120)
    tool_names: list[str] = Field(min_length=1)


async def _undo_import_openapi(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    raw_id = undo.get("connection_id")
    if not raw_id:
        return {"deleted": False}
    conn = await ctx.db.get(ApiConnection, UUID(str(raw_id)))
    if conn is not None and conn.tenant_id == ctx.tenant_id:
        await ctx.db.delete(conn)
        await ctx.db.flush()
        return {"deleted": True, "connection_id": str(raw_id)}
    return {"deleted": False}


@register_action(
    "import_openapi",
    schema=ImportOpenApiPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_import_openapi,
)
async def import_openapi_action(ctx: ActionContext, p: ImportOpenApiPayload) -> ActionResult:
    bundle = parse_openapi_bundle(p.spec_json)
    existing_conn = (
        await ctx.db.execute(
            select(ApiConnection).where(
                ApiConnection.tenant_id == ctx.tenant_id,
                ApiConnection.name == p.api_name.strip(),
            )
        )
    ).scalar_one_or_none()

    classified: list[dict[str, Any]] = []
    for pt in bundle.tools:
        eff = classify_tool_effect(
            http_method=pt.http_method,
            name=pt.name,
            path=pt.path,
            description=pt.description,
            parameters_schema=pt.parameters_schema,
        )
        classified.append(
            {
                "name": pt.name,
                "method": pt.http_method,
                "path": pt.path,
                "effect_class": eff.effect_class.value,
                "requires_confirmation": eff.requires_confirmation,
            }
        )

    diff = {
        "api_name": p.api_name.strip(),
        "already_exists": existing_conn is not None,
        "tool_count": len(classified),
        "tools": classified,
    }

    if ctx.dry_run:
        return ActionResult(
            action_type="import_openapi",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if existing_conn is not None:
        return ActionResult(
            action_type="import_openapi",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            applied={"connection_id": str(existing_conn.id)},
            undo=None,
        )

    conn = ApiConnection(
        tenant_id=ctx.tenant_id,
        name=p.api_name.strip(),
        base_url=bundle.base_url or p.base_url or "https://api.example.com",
        auth_type=(p.auth_type or "none").strip().lower(),
        vault_entry_id=p.vault_entry_id,
        spec_version=bundle.version,
        status="active",
    )
    ctx.db.add(conn)
    await ctx.db.flush()

    created_names: list[str] = []
    for pt in bundle.tools:
        cap = classify_capability_group(pt.name, pt.path, pt.http_method, pt.description)
        eff = classify_tool_effect(
            http_method=pt.http_method,
            name=pt.name,
            path=pt.path,
            description=pt.description,
            parameters_schema=pt.parameters_schema,
        )
        # Hard rule: write/financial/messaging/destructive NEVER auto-approved
        tool_status = (
            ToolStatus.APPROVED.value
            if (p.auto_approve_reads and eff.effect_class == EffectClass.READ)
            else ToolStatus.PENDING_REVIEW.value
        )
        tool = ApiTool(
            tenant_id=ctx.tenant_id,
            connection_id=conn.id,
            name=pt.name,
            description=pt.description,
            http_method=pt.http_method,
            path=pt.path,
            parameters_schema=pt.parameters_schema,
            capability_group=cap,
            capability_key=pt.name,
            effect_class=eff.effect_class.value,
            risk_level=eff.risk_level,
            requires_confirmation=eff.requires_confirmation,
            status=tool_status,
        )
        ctx.db.add(tool)
        created_names.append(pt.name)

    await ctx.db.flush()
    return ActionResult(
        action_type="import_openapi",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff=diff,
        applied={"connection_id": str(conn.id), "tool_names": created_names},
        undo={"connection_id": str(conn.id)},
    )


async def _undo_bind_tools(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    raw_agent_id = undo.get("agent_id")
    if not raw_agent_id:
        return {"unbound": 0}
    agent_id = UUID(str(raw_agent_id))
    removed = 0
    for raw_tid in undo.get("bound_tool_ids") or []:
        row = (
            await ctx.db.execute(
                select(AgentTool).where(
                    AgentTool.agent_id == agent_id,
                    AgentTool.tool_id == UUID(str(raw_tid)),
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            await ctx.db.delete(row)
            removed += 1
    cfg = (
        await ctx.db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent_id))
    ).scalar_one_or_none()
    if cfg is not None and "previous_allowed" in undo:
        cfg.allowed_tool_names_json = list(undo["previous_allowed"] or [])
    await ctx.db.flush()
    return {"unbound": removed}


@register_action(
    "bind_tools",
    schema=BindToolsPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_bind_tools,
)
async def bind_tools_action(ctx: ActionContext, p: BindToolsPayload) -> ActionResult:
    agent = (
        await ctx.db.execute(
            select(Agent).where(Agent.tenant_id == ctx.tenant_id, Agent.slug == p.agent_slug.strip().lower())
        )
    ).scalar_one_or_none()

    diff = {"agent_slug": p.agent_slug, "tool_names": list(p.tool_names)}
    if ctx.dry_run:
        return ActionResult(
            action_type="bind_tools",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if agent is None:
        return ActionResult(
            action_type="bind_tools",
            status="failed",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            error=f"Agent '{p.agent_slug}' not found",
        )

    from app.mcp.hub import get_federated_mcp_catalog

    requested_clean = [n.strip() for n in p.tool_names if (n or "").strip()]
    openapi_lookup_names = [
        n.split(":", 1)[1] if n.startswith("openapi:") else n
        for n in requested_clean
        if not n.startswith("mcp:")
    ]
    tools = (
        (
            await ctx.db.execute(
                select(ApiTool).where(
                    ApiTool.tenant_id == ctx.tenant_id,
                    ApiTool.name.in_(openapi_lookup_names),
                    ApiTool.status == ToolStatus.APPROVED.value,
                )
            )
        ).scalars().all()
        if openapi_lookup_names
        else []
    )

    # Also resolve approved MCP tools from the tenant's federated MCP catalog
    mcp_catalog = await get_federated_mcp_catalog(ctx.db, tenant_id=ctx.tenant_id)
    approved_mcp_by_key: dict[str, str] = {}
    for item in mcp_catalog.get("tools") or []:
        if (
            item.get("enabled") is False
            or item.get("permission") == "restricted"
            or str(item.get("status") or ToolStatus.APPROVED.value).lower() != ToolStatus.APPROVED.value
        ):
            continue
        fq = str(item.get("fq_name") or "").strip()
        raw = str(item.get("name") or "").strip()
        if fq:
            approved_mcp_by_key[fq] = fq
            approved_mcp_by_key[f"mcp:{fq}"] = fq
        if raw and fq:
            approved_mcp_by_key[raw] = fq
            approved_mcp_by_key[f"mcp:{raw}"] = fq

    existing_ids = {
        row.tool_id
        for row in (await ctx.db.execute(select(AgentTool).where(AgentTool.agent_id == agent.id))).scalars().all()
    }
    newly_bound_ids: list[str] = []
    bound_names: list[str] = []
    bound_sources: dict[str, str] = {}
    matched_requests: set[str] = set()

    for t in tools:
        bound_names.append(t.name)
        bound_sources[t.name] = "openapi"
        matched_requests.add(t.name)
        matched_requests.add(f"openapi:{t.name}")
        if t.id not in existing_ids:
            ctx.db.add(AgentTool(tenant_id=ctx.tenant_id, agent_id=agent.id, tool_id=t.id))
            newly_bound_ids.append(str(t.id))

    for req_name in requested_clean:
        if req_name in matched_requests:
            continue
        mcp_fq = approved_mcp_by_key.get(req_name)
        if mcp_fq:
            if mcp_fq not in bound_names:
                bound_names.append(mcp_fq)
            bound_sources[mcp_fq] = "mcp"
            matched_requests.add(req_name)

    skipped_unapproved = [n for n in requested_clean if n not in matched_requests]
    diff["skipped_unapproved"] = skipped_unapproved
    diff["bound_sources"] = bound_sources

    cfg = (
        await ctx.db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()
    prev_allowed = list(cfg.allowed_tool_names_json or []) if cfg else []
    if cfg is None and bound_names:
        cfg = AgentScheduleConfig(
            tenant_id=ctx.tenant_id,
            agent_id=agent.id,
            allowed_tool_names_json=list(dict.fromkeys(bound_names)),
        )
        ctx.db.add(cfg)
    elif cfg is not None:
        merged = list(dict.fromkeys([*prev_allowed, *bound_names]))
        cfg.allowed_tool_names_json = merged

    await ctx.db.flush()
    return ActionResult(
        action_type="bind_tools",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff=diff,
        applied={"agent_id": str(agent.id), "bound_tools": bound_names, "bound_sources": bound_sources},
        undo={"agent_id": str(agent.id), "bound_tool_ids": newly_bound_ids, "previous_allowed": prev_allowed},
    )


class ApproveToolsPayload(BaseModel):
    api_name: str | None = Field(default=None, max_length=120)
    tool_names: list[str] = Field(default_factory=list)


async def _undo_approve_tools(ctx: ActionContext, undo: dict[str, Any]) -> dict[str, Any]:
    """Revert tools approved by this action back to their previous status and refresh capability matrix."""
    from app.autopilot.capability_resolver import refresh_tenant_capability_matrix

    reverted = 0
    for item in undo.get("previous_statuses") or []:
        tid = item.get("tool_id")
        prev_status = item.get("status") or ToolStatus.PENDING_REVIEW.value
        if not tid:
            continue
        t = await ctx.db.get(ApiTool, UUID(str(tid)))
        if t is not None and t.tenant_id == ctx.tenant_id:
            t.status = prev_status
            reverted += 1
    await ctx.db.flush()
    await refresh_tenant_capability_matrix(ctx.db, ctx.tenant_id)
    return {"reverted": reverted}


@register_action(
    "approve_tools",
    schema=ApproveToolsPayload,
    effect_class=EffectClass.WRITE,
    reversibility=Reversibility.REVERSIBLE,
    undo_handler=_undo_approve_tools,
)
async def approve_tools_action(ctx: ActionContext, p: ApproveToolsPayload) -> ActionResult:
    """Explicit owner-reviewed action to approve pending_review ApiTools and refresh the Capability Matrix."""
    from app.autopilot.capability_resolver import refresh_tenant_capability_matrix

    stmt = select(ApiTool).where(
        ApiTool.tenant_id == ctx.tenant_id,
        ApiTool.status == ToolStatus.PENDING_REVIEW.value,
    )
    if p.tool_names:
        stmt = stmt.where(ApiTool.name.in_(p.tool_names))
    elif p.api_name:
        conn = (
            await ctx.db.execute(
                select(ApiConnection).where(
                    ApiConnection.tenant_id == ctx.tenant_id,
                    ApiConnection.name == p.api_name.strip(),
                )
            )
        ).scalar_one_or_none()
        if conn is not None:
            stmt = stmt.where(ApiTool.connection_id == conn.id)

    pending_tools = list((await ctx.db.execute(stmt)).scalars().all())
    diff = {
        "api_name": p.api_name,
        "tool_names": list(p.tool_names) or [t.name for t in pending_tools],
        "pending_count": len(pending_tools),
    }

    if ctx.dry_run:
        return ActionResult(
            action_type="approve_tools",
            status="dry_run",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            dry_run=True,
            diff=diff,
        )

    if not pending_tools:
        return ActionResult(
            action_type="approve_tools",
            status="skipped",
            reversibility=Reversibility.REVERSIBLE,
            effect_class=EffectClass.WRITE,
            diff=diff,
            applied={"approved_tools": []},
            undo=None,
        )

    prev_statuses: list[dict[str, str]] = []
    approved_names: list[str] = []
    for t in pending_tools:
        prev_statuses.append({"tool_id": str(t.id), "status": t.status})
        t.status = ToolStatus.APPROVED.value
        approved_names.append(t.name)

    await ctx.db.flush()
    await refresh_tenant_capability_matrix(ctx.db, ctx.tenant_id)
    return ActionResult(
        action_type="approve_tools",
        status="applied",
        reversibility=Reversibility.REVERSIBLE,
        effect_class=EffectClass.WRITE,
        diff={**diff, "approved_count": len(approved_names)},
        applied={"approved_tools": approved_names},
        undo={"previous_statuses": prev_statuses},
    )
