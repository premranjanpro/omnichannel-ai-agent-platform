from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpx
from app.auth.deps import AuthContext, require_tenant
from app.core.vault import encrypt_secret_dict
from app.database.models import (
    Agent,
    AgentTool,
    ApiConnection,
    ApiTool,
    AuditLog,
    SecretVaultEntry,
    ToolExecution,
)
from app.database.session import get_db
from app.tools.capability_engine import build_capability_graph, classify_capability_group
from app.tools.effects import ToolStatus, classify_tool_effect
from app.tools.executor import execute_api_tool
from app.tools.openapi_importer import (
    diff_openapi_tools,
    parse_openapi_bundle,
)
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", tags=["tools-and-openapi"])


class PreviewOpenAPIUrlRequest(BaseModel):
    spec_url: str | None = Field(default=None, max_length=500)
    spec_raw: str | None = None
    allow_private_network: bool = False


class SelectedEndpointItem(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    http_method: str = Field(default="GET", max_length=16)
    path: str = Field(min_length=1, max_length=500)
    parameters_schema: dict[str, Any] = Field(default_factory=dict)
    risk_level: str = Field(default="read", max_length=32)
    requires_confirmation: bool = False
    example_input: dict[str, Any] = Field(default_factory=dict)
    example_output: dict[str, Any] = Field(default_factory=dict)


class ImportSelectedOpenAPIRequest(BaseModel):
    connection_name: str = Field(min_length=2, max_length=120)
    base_url: str = Field(min_length=8, max_length=500)
    audience_role: str = Field(default="all", max_length=64)
    allow_private_network: bool = False
    auto_approve: bool = True
    spec_version: str = Field(default="1.0.0", max_length=64)
    security_schemes: list[dict[str, Any]] = Field(default_factory=list)
    endpoints: list[SelectedEndpointItem] = Field(min_length=1)


class ImportOpenAPIRequest(BaseModel):
    connection_name: str = Field(min_length=2, max_length=120)
    base_url: str = Field(min_length=8, max_length=500)
    spec_json: dict[str, Any] | None = None
    spec_raw: str | None = None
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
    requires_confirmation: bool = False
    status: str
    audience_role: str = "all"
    response_mapping_json: dict[str, Any] = Field(default_factory=dict)
    example_input_json: dict[str, Any] = Field(default_factory=dict)
    example_output_json: dict[str, Any] = Field(default_factory=dict)
    version: int = 1
    capability_group: str = "general"
    last_tested_at: datetime | None = None
    last_test_status: str = "untested"
    created_at: datetime


class ImportOpenAPIResponse(BaseModel):
    connection_id: UUID
    tools_imported: int
    tools: list[ToolOut]


class ExecuteToolRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


class ConnectionCredentialsRequest(BaseModel):
    auth_type: str = Field(default="bearer", max_length=32)
    auth_header_name: str | None = Field(default=None, max_length=120)
    auth_in: str = Field(default="header", max_length=16)
    api_key: str | None = None
    token: str | None = None
    username: str | None = None
    password: str | None = None
    token_url: str | None = Field(default=None, max_length=500)
    client_id: str | None = None
    client_secret: str | None = None
    refresh_token: str | None = None
    expires_in: int | None = None
    scope: str | None = None


class UpdateToolRequest(BaseModel):
    description: str | None = Field(default=None, max_length=2000)
    risk_level: str | None = Field(default=None, max_length=32)
    requires_confirmation: bool | None = None
    audience_role: str | None = Field(default=None, max_length=64)
    capability_group: str | None = Field(default=None, max_length=80)
    status: str | None = Field(default=None, max_length=32)
    response_mapping_json: dict[str, Any] | None = None


def _infer_capability_group(name: str, path: str, method: str) -> str:
    text = f"{name} {path}".lower()
    if any(k in text for k in ("cancel", "refund", "void", "delete")):
        return "cancellation"
    if any(k in text for k in ("pay", "checkout", "invoice", "wallet")):
        return "payment"
    if any(k in text for k in ("book", "create", "reserve", "schedule", "appointment", "order")) and method.upper() in {"POST", "PUT"}:
        return "booking"
    if any(k in text for k in ("search", "list", "estimate", "fare", "find", "available", "slot", "doctor")):
        return "search"
    if any(k in text for k in ("get", "status", "lookup", "track", "detail")) or method.upper() == "GET":
        return "lookup"
    return "general"


class DiffOpenAPIRequest(BaseModel):
    spec_url: str | None = Field(default=None, max_length=500)
    spec_raw: str | None = None
    spec_json: dict[str, Any] | None = None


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
        requires_confirmation=bool(t.requires_confirmation),
        status=t.status,
        audience_role=t.audience_role or "all",
        response_mapping_json=t.response_mapping_json or {},
        example_input_json=t.example_input_json or {},
        example_output_json=t.example_output_json or {},
        version=t.version or 1,
        capability_group=t.capability_group or "general",
        last_tested_at=t.last_tested_at,
        last_test_status=t.last_test_status or "untested",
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

    spec: dict[str, Any] | str | None = body.spec_json or body.spec_raw
    if spec is None:
        if not body.spec_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide spec_json, spec_raw (JSON/YAML), or spec_url",
            )
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            resp = await client.get(body.spec_url)
            resp.raise_for_status()
            spec = resp.text

    try:
        bundle = parse_openapi_bundle(spec)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    schemes_payload = [
        {"name": s.name, "auth_type": s.auth_type, "header_name": s.header_name, "location": s.location}
        for s in bundle.security_schemes
    ]
    default_scheme = bundle.security_schemes[0] if bundle.security_schemes else None
    conn = ApiConnection(
        tenant_id=auth.tenant.id,
        name=body.connection_name.strip(),
        base_url=(body.base_url or bundle.base_url or "").rstrip("/"),
        auth_type=default_scheme.auth_type if default_scheme else "none",
        auth_header_name=default_scheme.header_name if default_scheme else None,
        auth_in=default_scheme.location if default_scheme else "header",
        spec_version=bundle.version,
        security_schemes_json=schemes_payload,
        allow_private_network=body.allow_private_network,
    )
    db.add(conn)
    await db.flush()

    created_tools: list[ApiTool] = []
    for pt in bundle.tools:
        tool = ApiTool(
            tenant_id=auth.tenant.id,
            connection_id=conn.id,
            name=pt.name,
            operation_id=pt.operation_id,
            schema_hash=pt.schema_hash,
            description=pt.description,
            http_method=pt.http_method,
            path=pt.path,
            parameters_schema=pt.parameters_schema,
            risk_level=pt.risk_level,
            capability_group=_infer_capability_group(pt.name, pt.path, pt.http_method),
            requires_confirmation=pt.requires_confirmation,
            example_input_json=pt.example_input,
            example_output_json=pt.example_output,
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
@router.post("/tools/preview-openapi")
async def preview_openapi_url(
    body: PreviewOpenAPIUrlRequest,
    _auth: AuthContext = Depends(require_tenant),
) -> dict[str, Any]:
    """Fetch a Swagger / OpenAPI URL or parse uploaded JSON/YAML spec and list all endpoints."""
    raw_spec: str | dict[str, Any] | None = body.spec_raw
    origin = ""
    if raw_spec is None:
        if not body.spec_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide either spec_url or spec_raw (JSON/YAML)",
            )
        try:
            validate_outbound_url(body.spec_url, allow_private_network=body.allow_private_network)
        except SSRFBlockedError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        parsed_url = urlparse(body.spec_url)
        origin = f"{parsed_url.scheme}://{parsed_url.netloc}"
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
                resp = await client.get(body.spec_url)
                resp.raise_for_status()
                raw_spec = resp.text
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Could not fetch Swagger/OpenAPI spec: {exc}",
            ) from exc

    try:
        bundle = parse_openapi_bundle(raw_spec)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not parse Swagger/OpenAPI spec: {exc}",
        ) from exc

    base_url = bundle.base_url or origin
    if base_url.startswith("/") and origin:
        base_url = f"{origin}{base_url}".rstrip("/")

    return {
        "title": bundle.title,
        "version": bundle.version,
        "base_url": base_url,
        "security_schemes": [
            {
                "name": s.name,
                "auth_type": s.auth_type,
                "header_name": s.header_name,
                "location": s.location,
            }
            for s in bundle.security_schemes
        ],
        "endpoints": [
            {
                "name": pt.name,
                "description": pt.description,
                "http_method": pt.http_method,
                "path": pt.path,
                "parameters_schema": pt.parameters_schema,
                "risk_level": pt.risk_level,
                "requires_confirmation": pt.requires_confirmation,
                "example_input": pt.example_input,
                "example_output": pt.example_output,
            }
            for pt in bundle.tools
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

    default_scheme = body.security_schemes[0] if body.security_schemes else None
    conn = ApiConnection(
        tenant_id=auth.tenant.id,
        name=body.connection_name.strip(),
        base_url=body.base_url.rstrip("/"),
        auth_type=str(default_scheme.get("auth_type", "none")) if default_scheme else "none",
        auth_header_name=default_scheme.get("header_name") if default_scheme else None,
        auth_in=str(default_scheme.get("location", "header")) if default_scheme else "header",
        spec_version=body.spec_version,
        security_schemes_json=body.security_schemes,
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
            capability_group=_infer_capability_group(ep.name, ep.path, ep.http_method),
            requires_confirmation=ep.requires_confirmation,
            example_input_json=ep.example_input,
            example_output_json=ep.example_output,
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
    tool.last_tested_at = datetime.now(UTC)
    tool.last_test_status = "passed" if run.status == "success" else "failed"
    await db.commit()
    return {
        "status": run.status,
        "http_status": run.http_status,
        "data": run.data,
        "latency_ms": run.latency_ms,
        "last_test_status": tool.last_test_status,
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
    from app.autopilot.capability_resolver import refresh_tenant_capability_matrix

    await db.flush()
    await refresh_tenant_capability_matrix(db, auth.tenant.id)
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


@router.get("/tools/connections")
async def list_api_connections(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List tenant API connections with auth status (secrets are never returned)."""
    assert auth.tenant is not None
    res = await db.execute(
        select(ApiConnection)
        .where(ApiConnection.tenant_id == auth.tenant.id)
        .order_by(desc(ApiConnection.created_at))
    )
    conns = res.scalars().all()
    tools_res = await db.execute(select(ApiTool).where(ApiTool.tenant_id == auth.tenant.id))
    tools_by_conn: dict[UUID, list[ApiTool]] = {}
    for t in tools_res.scalars().all():
        tools_by_conn.setdefault(t.connection_id, []).append(t)

    out: list[dict[str, Any]] = []
    for c in conns:
        c_tools = tools_by_conn.get(c.id, [])
        tested_dates = [t.last_tested_at for t in c_tools if t.last_tested_at is not None]
        latest_test = max(tested_dates).isoformat() if tested_dates else None
        out.append(
            {
                "id": str(c.id),
                "name": c.name,
                "base_url": c.base_url,
                "auth_type": c.auth_type,
                "auth_header_name": c.auth_header_name,
                "auth_in": c.auth_in,
                "has_credentials": c.vault_entry_id is not None,
                "spec_version": c.spec_version,
                "security_schemes": c.security_schemes_json or [],
                "allow_private_network": c.allow_private_network,
                "status": c.status,
                "tools_count": len(c_tools),
                "approved_count": sum(1 for t in c_tools if t.status == "approved"),
                "tested_passed_count": sum(1 for t in c_tools if t.last_test_status == "passed"),
                "last_tested_at": latest_test,
                "created_at": c.created_at.isoformat(),
            }
        )
    return out


@router.put("/tools/connections/{connection_id}/credentials")
async def configure_connection_credentials(
    connection_id: UUID,
    body: ConnectionCredentialsRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Store encrypted per-tenant credentials (API Key, Bearer, Basic, OAuth2) in SecretVaultEntry."""
    assert auth.tenant is not None
    if auth.role not in {"owner", "admin", "platform_super_admin"} and not auth.user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only tenant owner or admin can configure API credentials",
        )
    conn = (
        await db.execute(
            select(ApiConnection).where(
                ApiConnection.id == connection_id,
                ApiConnection.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API connection not found")

    secret_payload: dict[str, str] = {}
    if body.api_key:
        secret_payload["api_key"] = body.api_key
    if body.token:
        secret_payload["token"] = body.token
    if body.username:
        secret_payload["username"] = body.username
    if body.password:
        secret_payload["password"] = body.password
    if body.token_url:
        secret_payload["token_url"] = body.token_url
    if body.client_id:
        secret_payload["client_id"] = body.client_id
    if body.client_secret:
        secret_payload["client_secret"] = body.client_secret
    if body.refresh_token:
        secret_payload["refresh_token"] = body.refresh_token
    if body.scope:
        secret_payload["scope"] = body.scope
    if body.expires_in:
        import time as _time
        secret_payload["expires_at"] = str(int(_time.time()) + int(body.expires_in))

    if conn.vault_entry_id is not None:
        vault = await db.get(SecretVaultEntry, conn.vault_entry_id)
        if vault is not None and vault.tenant_id == auth.tenant.id:
            vault.encrypted_blob = encrypt_secret_dict(secret_payload)
        else:
            vault = None
    else:
        vault = None

    if vault is None:
        vault = SecretVaultEntry(
            tenant_id=auth.tenant.id,
            scope="api_connection",
            name=f"api_conn:{conn.id}",
            encrypted_blob=encrypt_secret_dict(secret_payload),
        )
        db.add(vault)
        await db.flush()
        conn.vault_entry_id = vault.id

    conn.auth_type = body.auth_type
    conn.auth_header_name = body.auth_header_name or (
        "X-API-Key" if body.auth_type == "api_key" else "Authorization"
    )
    conn.auth_in = body.auth_in if body.auth_in in {"header", "query"} else "header"

    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tools.credentials_configured",
            target_type="api_connection",
            target_id=str(conn.id),
            details_json={"auth_type": conn.auth_type, "auth_in": conn.auth_in},
        )
    )
    await db.commit()
    return {
        "connection_id": str(conn.id),
        "auth_type": conn.auth_type,
        "auth_header_name": conn.auth_header_name,
        "auth_in": conn.auth_in,
        "has_credentials": True,
    }


@router.post("/tools/connections/{connection_id}/disable")
async def disable_api_connection(
    connection_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Operator control: disable an API connection and mark its tools disabled."""
    from sqlalchemy import update

    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(ApiConnection).where(
                ApiConnection.id == connection_id,
                ApiConnection.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail="API connection not found")
    conn.status = "disabled"
    await db.execute(
        update(ApiTool)
        .where(ApiTool.connection_id == conn.id, ApiTool.tenant_id == auth.tenant.id)
        .values(status="disabled")
    )
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tools.connection_disabled",
            target_type="api_connection",
            target_id=str(conn.id),
        )
    )
    await db.commit()
    return {"connection_id": str(conn.id), "status": conn.status}


@router.post("/tools/connections/{connection_id}/revoke-credentials")
async def revoke_connection_credentials(
    connection_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Operator control: revoke stored encrypted credentials for an API connection."""
    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(ApiConnection).where(
                ApiConnection.id == connection_id,
                ApiConnection.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail="API connection not found")
    if conn.vault_entry_id is not None:
        vault = await db.get(SecretVaultEntry, conn.vault_entry_id)
        if vault is not None:
            await db.delete(vault)
        conn.vault_entry_id = None
    conn.auth_type = "none"
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tools.credentials_revoked",
            target_type="api_connection",
            target_id=str(conn.id),
        )
    )
    await db.commit()
    return {"connection_id": str(conn.id), "has_credentials": False}


@router.post("/tools/connections/{connection_id}/diff-openapi")
async def diff_connection_openapi(
    connection_id: UUID,
    body: DiffOpenAPIRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Compare a new OpenAPI/Swagger spec against existing tools without silently changing production."""
    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(ApiConnection).where(
                ApiConnection.id == connection_id,
                ApiConnection.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API connection not found")

    raw_spec: dict[str, Any] | str | None = body.spec_json or body.spec_raw
    if raw_spec is None:
        if not body.spec_url:
            raise HTTPException(status_code=400, detail="Provide spec_url, spec_raw, or spec_json")
        try:
            validate_outbound_url(body.spec_url, allow_private_network=conn.allow_private_network)
        except SSRFBlockedError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            resp = await client.get(body.spec_url)
            resp.raise_for_status()
            raw_spec = resp.text

    bundle = parse_openapi_bundle(raw_spec)
    existing = (
        await db.execute(
            select(ApiTool).where(
                ApiTool.connection_id == conn.id,
                ApiTool.tenant_id == auth.tenant.id,
            )
        )
    ).scalars().all()
    existing_dicts = [
        {
            "name": t.name,
            "http_method": t.http_method,
            "path": t.path,
            "parameters_schema": t.parameters_schema,
        }
        for t in existing
    ]
    diff = diff_openapi_tools(existing_dicts, bundle.tools)
    return {
        "connection_id": str(conn.id),
        "current_version": conn.spec_version,
        "new_version": bundle.version,
        **diff,
    }


@router.get("/tools/connections/{connection_id}/capabilities")
async def get_connection_capabilities(
    connection_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return auto-classified business capability groups and inferred tool dependencies for a connection."""
    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(ApiConnection).where(
                ApiConnection.id == connection_id,
                ApiConnection.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API connection not found")

    tools = (
        await db.execute(
            select(ApiTool).where(
                ApiTool.connection_id == conn.id,
                ApiTool.tenant_id == auth.tenant.id,
                ApiTool.status.in_([ToolStatus.APPROVED.value, ToolStatus.PENDING_REVIEW.value]),
            )
        )
    ).scalars().all()
    tool_dicts = [
        {
            "id": str(t.id),
            "name": t.name,
            "http_method": t.http_method,
            "path": t.path,
            "description": t.description,
            "capability_group": t.capability_group or classify_capability_group(t.name, t.path, t.http_method, t.description),
            "parameters_schema": t.parameters_schema,
        }
        for t in tools
    ]
    return {"connection_id": str(conn.id), **build_capability_graph(tool_dicts)}


@router.post("/tools/connections/{connection_id}/auto-configure-agent/{agent_id}")
async def auto_configure_agent_capabilities(
    connection_id: UUID,
    agent_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Automatically bind relevant capability tools from a connection to an agent."""
    assert auth.tenant is not None
    agent = (
        await db.execute(
            select(Agent).where(Agent.id == agent_id, Agent.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    tools = (
        await db.execute(
            select(ApiTool).where(
                ApiTool.connection_id == connection_id,
                ApiTool.tenant_id == auth.tenant.id,
                ApiTool.status == ToolStatus.APPROVED.value,
            )
        )
    ).scalars().all()
    existing_bindings = {
        row.tool_id
        for row in (
            await db.execute(
                select(AgentTool).where(
                    AgentTool.tenant_id == auth.tenant.id,
                    AgentTool.agent_id == agent.id,
                )
            )
        )
        .scalars()
        .all()
    }
    added_names: list[str] = []
    for t in tools:
        if t.id not in existing_bindings:
            db.add(AgentTool(tenant_id=auth.tenant.id, agent_id=agent.id, tool_id=t.id))
            added_names.append(t.name)
    await db.commit()
    return {"agent_id": str(agent.id), "bound_tools": added_names, "total_active_tools": len(tools)}


@router.post("/tools/connections/{connection_id}/apply-openapi")
async def apply_connection_openapi_update(
    connection_id: UUID,
    body: DiffOpenAPIRequest,
    disable_breaking_tools: bool = True,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """API Contract Intelligence: apply Swagger updates safely, disabling removed/incompatible tools."""
    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(ApiConnection).where(
                ApiConnection.id == connection_id,
                ApiConnection.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API connection not found")

    raw_spec: dict[str, Any] | str | None = body.spec_json or body.spec_raw
    if raw_spec is None:
        if not body.spec_url:
            raise HTTPException(status_code=400, detail="Provide spec_url, spec_raw, or spec_json")
        try:
            validate_outbound_url(body.spec_url, allow_private_network=conn.allow_private_network)
        except SSRFBlockedError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            resp = await client.get(body.spec_url)
            resp.raise_for_status()
            raw_spec = resp.text

    bundle = parse_openapi_bundle(raw_spec)
    existing = (
        await db.execute(
            select(ApiTool).where(
                ApiTool.connection_id == conn.id,
                ApiTool.tenant_id == auth.tenant.id,
            )
        )
    ).scalars().all()

    old_by_key = {f"{t.http_method.upper()} {t.path}": t for t in existing}
    new_by_key = {f"{t.http_method.upper()} {t.path}": t for t in bundle.tools}
    diff = diff_openapi_tools(
        [
            {"name": t.name, "http_method": t.http_method, "path": t.path, "parameters_schema": t.parameters_schema}
            for t in existing
        ],
        bundle.tools,
    )

    disabled_tools: list[str] = []
    updated_tools: list[str] = []
    added_tools: list[str] = []

    for key, ot in old_by_key.items():
        if key not in new_by_key:
            ot.status = "disabled"
            disabled_tools.append(ot.name)
        else:
            nt = new_by_key[key]
            old_req = set((ot.parameters_schema or {}).get("required") or [])
            new_req = set((nt.parameters_schema or {}).get("required") or [])
            is_breaking = bool(new_req - old_req)
            ot.parameters_schema = nt.parameters_schema
            ot.description = nt.description
            ot.capability_group = classify_capability_group(nt.name, nt.path, nt.http_method, nt.description)
            if is_breaking and disable_breaking_tools:
                ot.status = "disabled"
                disabled_tools.append(ot.name)
            else:
                updated_tools.append(ot.name)

    for key, nt in new_by_key.items():
        if key not in old_by_key:
            eff = classify_tool_effect(
                http_method=nt.http_method,
                name=nt.name,
                path=nt.path,
                description=nt.description,
                parameters_schema=nt.parameters_schema,
            )
            db.add(
                ApiTool(
                    tenant_id=auth.tenant.id,
                    connection_id=conn.id,
                    name=nt.name,
                    description=nt.description,
                    http_method=nt.http_method,
                    path=nt.path,
                    parameters_schema=nt.parameters_schema,
                    capability_group=classify_capability_group(nt.name, nt.path, nt.http_method, nt.description),
                    risk_level=eff.risk_level,
                    requires_confirmation=eff.requires_confirmation,
                    status=ToolStatus.PENDING_REVIEW.value,
                )
            )
            added_tools.append(nt.name)

    conn.spec_version = bundle.version
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id if auth.user else None,
            action="openapi.contract_applied",
            target_type="api_connection",
            target_id=str(conn.id),
            details_json={
                "added": added_tools,
                "updated": updated_tools,
                "disabled": disabled_tools,
                "has_breaking_changes": diff["has_breaking_changes"],
            },
        )
    )
    await db.commit()
    return {
        "connection_id": str(conn.id),
        "new_version": bundle.version,
        "added_tools": added_tools,
        "updated_tools": updated_tools,
        "disabled": disabled_tools,
        **diff,
    }


@router.patch("/tools/{tool_id}", response_model=ToolOut)
async def update_tool_settings(
    tool_id: UUID,
    body: UpdateToolRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> ToolOut:
    """Update AI description, permissions (read/write/sensitive/restricted), confirmation gate, or response mapping."""
    assert auth.tenant is not None
    tool = (
        await db.execute(
            select(ApiTool).where(ApiTool.id == tool_id, ApiTool.tenant_id == auth.tenant.id)
        )
    ).scalar_one_or_none()
    if tool is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")

    if body.description is not None:
        tool.description = body.description.strip()
    if body.risk_level is not None:
        tool.risk_level = body.risk_level
    if body.requires_confirmation is not None:
        tool.requires_confirmation = body.requires_confirmation
    if body.audience_role is not None:
        tool.audience_role = body.audience_role.strip() or "all"
    if body.capability_group is not None:
        tool.capability_group = body.capability_group.strip() or "general"
    status_changed = False
    if body.status is not None and body.status in {"pending_review", "approved", "disabled"}:
        if tool.status != body.status:
            status_changed = True
        tool.status = body.status
    if body.response_mapping_json is not None:
        tool.response_mapping_json = body.response_mapping_json

    tool.version = (tool.version or 1) + 1
    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="tools.updated",
            target_type="api_tool",
            target_id=str(tool.id),
            details_json={"name": tool.name, "status": tool.status, "risk_level": tool.risk_level},
        )
    )
    if status_changed:
        from app.autopilot.capability_resolver import refresh_tenant_capability_matrix

        await db.flush()
        await refresh_tenant_capability_matrix(db, auth.tenant.id)
    await db.commit()
    await db.refresh(tool)
    return _to_tool_out(tool)


@router.get("/tools/executions")
async def list_tool_executions(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return recent tool execution audit logs with latency & status."""
    assert auth.tenant is not None
    res = await db.execute(
        select(ToolExecution)
        .where(ToolExecution.tenant_id == auth.tenant.id)
        .order_by(desc(ToolExecution.created_at))
        .limit(100)
    )
    return [
        {
            "id": str(e.id),
            "tool_id": str(e.tool_id),
            "tool_name": e.tool_name,
            "arguments": e.arguments_json or {},
            "status": e.status,
            "response_summary": e.response_summary,
            "latency_ms": e.latency_ms,
            "created_at": e.created_at.isoformat(),
        }
        for e in res.scalars().all()
    ]
