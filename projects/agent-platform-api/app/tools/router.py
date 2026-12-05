from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.database.models import Agent, AgentTool, ApiConnection, ApiTool, AuditLog
from app.database.session import get_db
from app.tools.executor import execute_api_tool
from app.tools.openapi_importer import parse_openapi_spec
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url

router = APIRouter(prefix="/api/v1", tags=["tools-and-openapi"])


class PreviewOpenAPIUrlRequest(BaseModel):
    spec_url: str = Field(min_length=8, max_length=500)
    allow_private_network: bool = False


class SelectedEndpointItem(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    http_method: str = Field(default="GET", max_length=16)
    path: str = Field(min_length=1, max_length=500)
    parameters_schema: dict[str, Any] = Field(default_factory=dict)
    risk_level: str = Field(default="read", max_length=32)


class ImportSelectedOpenAPIRequest(BaseModel):
    connection_name: str = Field(min_length=2, max_length=120)
    base_url: str = Field(min_length=8, max_length=500)
    audience_role: str = Field(default="all", max_length=64)
    allow_private_network: bool = False
    auto_approve: bool = True
    endpoints: list[SelectedEndpointItem] = Field(min_length=1)


class ImportOpenAPIRequest(BaseModel):
    connection_name: str = Field(min_length=2, max_length=120)
    base_url: str = Field(min_length=8, max_length=500)
    spec_json: dict[str, Any] | None = None
    spec_url: str | None = None
    allow_private_network: bool = False


class ToolOut(BaseModel):
    id: UUID
    connection_id: UUID
    name: str
    description: str
    http_method: str
    path: str
    parameters_schema: dict[str, Any]
    risk_level: str
    status: str
    audience_role: str = "all"
    created_at: datetime


class ImportOpenAPIResponse(BaseModel):
    connection_id: UUID
    tools_imported: int
    tools: list[ToolOut]


class ExecuteToolRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


def _to_tool_out(t: ApiTool) -> ToolOut:
    return ToolOut(
        id=t.id,
        connection_id=t.connection_id,
        name=t.name,
        description=t.description,
        http_method=t.http_method,
        path=t.path,
        parameters_schema=t.parameters_schema,
        risk_level=t.risk_level,
        status=t.status,
        audience_role=t.audience_role or "all",
        created_at=t.created_at,
    )


@router.post(
    "/tools/import-openapi",
    response_model=ImportOpenAPIResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_openapi(
    body: ImportOpenAPIRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> ImportOpenAPIResponse:
    """Import an OpenAPI spec (JSON or URL) into pending_review tools with SSRF protection."""
    assert auth.tenant is not None
    try:
        validate_outbound_url(
            body.base_url, allow_private_network=body.allow_private_network
        )
        if body.spec_url:
            validate_outbound_url(
                body.spec_url, allow_private_network=body.allow_private_network
            )
    except SSRFBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    spec = body.spec_json
    if spec is None:
        if not body.spec_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide either spec_json or spec_url",
            )
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            resp = await client.get(body.spec_url)
            resp.raise_for_status()
            spec = resp.json()

    try:
        parsed_tools = parse_openapi_spec(spec)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    conn = ApiConnection(
        tenant_id=auth.tenant.id,
        name=body.connection_name.strip(),
        base_url=body.base_url.rstrip("/"),
        allow_private_network=body.allow_private_network,
    )
    db.add(conn)
    await db.flush()

    created_tools: list[ApiTool] = []
    for pt in parsed_tools:
        tool = ApiTool(
            tenant_id=auth.tenant.id,
            connection_id=conn.id,
            name=pt.name,
            description=pt.description,
            http_method=pt.http_method,
            path=pt.path,
            parameters_schema=pt.parameters_schema,
            risk_level=pt.risk_level,
            status="pending_review",
        )
        db.add(tool)
        created_tools.append(tool)

    await db.flush()
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tools.openapi_imported",
            target_type="api_connection",
            target_id=str(conn.id),
            details_json={"count": len(created_tools), "base_url": conn.base_url},
        )
    )
    await db.commit()
    for t in created_tools:
        await db.refresh(t)

    return ImportOpenAPIResponse(
        connection_id=conn.id,
        tools_imported=len(created_tools),
        tools=[_to_tool_out(t) for t in created_tools],
    )


@router.post("/tools/preview-openapi-url")
async def preview_openapi_url(
    body: PreviewOpenAPIUrlRequest,
    _auth: AuthContext = Depends(require_tenant),
) -> dict[str, Any]:
    """Fetch a Swagger / OpenAPI URL and list all discovered endpoints for selective import."""
    try:
        validate_outbound_url(body.spec_url, allow_private_network=body.allow_private_network)
    except SSRFBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(body.spec_url)
            resp.raise_for_status()
            spec = resp.json()
        parsed_tools = parse_openapi_spec(spec)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not parse Swagger/OpenAPI spec: {exc}",
        ) from exc

    parsed_url = urlparse(body.spec_url)
    origin = f"{parsed_url.scheme}://{parsed_url.netloc}"
    servers = spec.get("servers") or []
    base_url = origin
    if isinstance(servers, list) and servers and isinstance(servers[0], dict) and servers[0].get("url"):
        srv = str(servers[0]["url"]).strip()
        if srv.startswith("http://") or srv.startswith("https://"):
            base_url = srv.rstrip("/")
        elif srv.startswith("/"):
            base_url = f"{origin}{srv}".rstrip("/")

    title = str((spec.get("info") or {}).get("title") or parsed_url.netloc)
    return {
        "title": title,
        "base_url": base_url,
        "endpoints": [
            {
                "name": pt.name,
                "description": pt.description,
                "http_method": pt.http_method,
                "path": pt.path,
                "parameters_schema": pt.parameters_schema,
                "risk_level": pt.risk_level,
            }
            for pt in parsed_tools
        ],
    }


@router.post(
    "/tools/import-selected",
    response_model=ImportOpenAPIResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_selected_endpoints(
    body: ImportSelectedOpenAPIRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> ImportOpenAPIResponse:
    """Import user-selected Swagger/OpenAPI endpoints scoped to a User Role."""
    assert auth.tenant is not None
    try:
        validate_outbound_url(body.base_url, allow_private_network=body.allow_private_network)
    except SSRFBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    conn = ApiConnection(
        tenant_id=auth.tenant.id,
        name=body.connection_name.strip(),
        base_url=body.base_url.rstrip("/"),
        allow_private_network=body.allow_private_network,
    )
    db.add(conn)
    await db.flush()

    created_tools: list[ApiTool] = []
    for ep in body.endpoints:
        tool = ApiTool(
            tenant_id=auth.tenant.id,
            connection_id=conn.id,
            name=ep.name.strip(),
            description=ep.description.strip(),
            http_method=ep.http_method.upper(),
            path=ep.path,
            parameters_schema=ep.parameters_schema,
            risk_level=ep.risk_level,
            audience_role=body.audience_role.strip() or "all",
            status="approved" if body.auto_approve else "pending_review",
        )
        db.add(tool)
        created_tools.append(tool)

    await db.flush()
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tools.swagger_selected_imported",
            target_type="api_connection",
            target_id=str(conn.id),
            details_json={"count": len(created_tools), "audience_role": body.audience_role},
        )
    )
    await db.commit()
    for t in created_tools:
        await db.refresh(t)

    return ImportOpenAPIResponse(
        connection_id=conn.id,
        tools_imported=len(created_tools),
        tools=[_to_tool_out(t) for t in created_tools],
    )


@router.get("/tools", response_model=list[ToolOut])
async def list_tools(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[ToolOut]:
    assert auth.tenant is not None
    res = await db.execute(
        select(ApiTool).where(ApiTool.tenant_id == auth.tenant.id).order_by(desc(ApiTool.created_at))
    )
    return [_to_tool_out(t) for t in res.scalars().all()]


@router.post("/tools/{tool_id}/test")
async def sandbox_test_tool(
    tool_id: UUID,
    body: ExecuteToolRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Run a tool in sandbox mode before approving it."""
    assert auth.tenant is not None
    res = await db.execute(
        select(ApiTool, ApiConnection)
        .join(ApiConnection, ApiConnection.id == ApiTool.connection_id)
        .where(ApiTool.id == tool_id, ApiTool.tenant_id == auth.tenant.id)
    )
    row = res.first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    tool, conn = row

    run = await execute_api_tool(
        db,
        tenant_id=auth.tenant.id,
        tool=tool,
        connection=conn,
        arguments=body.arguments,
        sandbox_mode=True,
    )
    return {
        "status": run.status,
        "http_status": run.http_status,
        "data": run.data,
        "latency_ms": run.latency_ms,
    }


@router.post("/tools/{tool_id}/approve", response_model=ToolOut)
async def approve_tool(
    tool_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> ToolOut:
    """Admin/Owner approval gate: promote pending_review tool to approved."""
    assert auth.tenant is not None
    if auth.role not in {"owner", "admin", "platform_super_admin"} and not auth.user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only tenant owner or admin can approve tools",
        )

    res = await db.execute(
        select(ApiTool).where(ApiTool.id == tool_id, ApiTool.tenant_id == auth.tenant.id)
    )
    tool = res.scalar_one_or_none()
    if tool is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")

    tool.status = "approved"
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tools.approved",
            target_type="api_tool",
            target_id=str(tool.id),
            details_json={"name": tool.name},
        )
    )
    await db.commit()
    await db.refresh(tool)
    return _to_tool_out(tool)


@router.post("/agents/{agent_id}/tools/{tool_id}", status_code=status.HTTP_201_CREATED)
async def attach_tool_to_agent(
    agent_id: UUID,
    tool_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Attach an approved tool to a tenant agent."""
    assert auth.tenant is not None
    a_res = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id)
    )
    if a_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    t_res = await db.execute(
        select(ApiTool).where(ApiTool.id == tool_id, ApiTool.tenant_id == auth.tenant.id)
    )
    tool = t_res.scalar_one_or_none()
    if tool is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    if tool.status != "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tool must be approved before attaching to an agent",
        )

    existing = await db.execute(
        select(AgentTool).where(AgentTool.agent_id == agent_id, AgentTool.tool_id == tool_id)
    )
    if existing.scalar_one_or_none() is None:
        db.add(AgentTool(tenant_id=auth.tenant.id, agent_id=agent_id, tool_id=tool_id))
        await db.commit()

    return {"status": "attached", "agent_id": str(agent_id), "tool_id": str(tool_id)}


@router.get("/tools/{tool_id}/events")
async def get_tool_event_hooks(
    tool_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return Email/SMS/WhatsApp event hooks & AI reaction config for a bound API tool."""
    assert auth.tenant is not None
    res = await db.execute(
        select(ApiTool).where(ApiTool.id == tool_id, ApiTool.tenant_id == auth.tenant.id)
    )
    tool = res.scalar_one_or_none()
    if tool is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    return {
        "tool_id": str(tool.id),
        "tool_name": tool.name,
        "event_hooks": tool.event_hooks_json or {},
    }


@router.patch("/tools/{tool_id}/events")
async def update_tool_event_hooks(
    tool_id: UUID,
    body: dict[str, Any],
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Configure Email/SMS/WhatsApp event notifications and AI reaction rules for a bound API tool."""
    assert auth.tenant is not None
    res = await db.execute(
        select(ApiTool).where(ApiTool.id == tool_id, ApiTool.tenant_id == auth.tenant.id)
    )
    tool = res.scalar_one_or_none()
    if tool is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    hooks = body.get("event_hooks") if "event_hooks" in body else body
    tool.event_hooks_json = hooks or {}
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tools.event_hooks_updated",
            target_type="api_tool",
            target_id=tool.name,
            details_json={"has_on_success": bool((hooks or {}).get("on_success"))},
        )
    )
    await db.commit()
    return {"tool_id": str(tool.id), "tool_name": tool.name, "event_hooks": tool.event_hooks_json}
