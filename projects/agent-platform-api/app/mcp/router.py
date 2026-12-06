from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.core.rbac import require_action
from app.core.config import get_settings
from app.core.vault import encrypt_secret_dict
from app.database.models import McpConnection, McpExecutionLog, SecretVaultEntry
from app.database.session import get_db
from app.mcp.hub import (
    get_federated_mcp_catalog,
    invoke_mcp_with_governance,
    refresh_mcp_connection,
)
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url

router = APIRouter(prefix="/api/v1/mcp", tags=["mcp-hub"])


class CreateMcpServerRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    transport_type: str = Field(default="streamable_http", pattern=r"^(streamable_http|http|sse|stdio)$")
    server_url: str = Field(min_length=2, max_length=500)
    allow_private_network: bool = False
    bearer_token: str | None = None
    api_key: str | None = None
    header_name: str | None = None


class UpdateMcpToolPolicyRequest(BaseModel):
    kind: str = Field(default="tool", pattern=r"^(tool|resource|prompt)$")
    tool_name: str = Field(min_length=1, max_length=500)
    permission: str = Field(default="read", pattern=r"^(read|write|sensitive|restricted)$")
    requires_confirmation: bool = False
    enabled: bool = True


class IngestMcpResourceToRagRequest(BaseModel):
    uri: str = Field(min_length=1, max_length=500)
    knowledge_base_id: UUID


class ReadMcpResourceRequest(BaseModel):
    uri: str = Field(min_length=1, max_length=500)


class RenderMcpPromptRequest(BaseModel):
    prompt_name: str = Field(min_length=1, max_length=160)
    arguments: dict[str, str] = Field(default_factory=dict)


@router.get("/servers")
async def list_mcp_servers(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """List all tenant MCP servers with health, circuit breaker, and discovered counts."""
    assert auth.tenant is not None
    res = await db.execute(
        select(McpConnection)
        .where(McpConnection.tenant_id == auth.tenant.id)
        .order_by(desc(McpConnection.created_at))
    )
    return [
        {
            "id": str(c.id),
            "name": c.name,
            "transport_type": c.transport_type,
            "server_url": c.server_url,
            "health_status": c.health_status,
            "circuit_state": c.circuit_state,
            "avg_latency_ms": c.avg_latency_ms,
            "consecutive_failures": c.consecutive_failures,
            "schema_version": c.schema_version,
            "has_credentials": c.vault_entry_id is not None,
            "tools_count": len(c.discovered_tools_json or []),
            "resources_count": len(c.discovered_resources_json or []),
            "prompts_count": len(c.discovered_prompts_json or []),
            "tools": c.discovered_tools_json or [],
            "resources": c.discovered_resources_json or [],
            "prompts": c.discovered_prompts_json or [],
            "tool_policies": c.tool_policies_json or {},
            "status": c.status,
        }
        for c in res.scalars().all()
    ]


@router.post("/servers", status_code=status.HTTP_201_CREATED)
async def register_mcp_server(
    body: CreateMcpServerRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Connect an MCP server (Streamable HTTP, SSE, or STDIO), store encrypted credentials, and discover capabilities."""
    assert auth.tenant is not None
    settings = get_settings()
    if body.transport_type == "stdio":
        if not settings.enable_local_stdio_mcp or not auth.user.is_superadmin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "STDIO MCP execution on the API host is disabled for tenant security. "
                    "Use an isolated remote Streamable HTTP MCP runner instead."
                ),
            )
    else:
        try:
            validate_outbound_url(body.server_url, allow_private_network=body.allow_private_network)
        except SSRFBlockedError as exc:
            from app.core.correlation import log_structured_error

            log_structured_error("ssrf_blocked_mcp", exc, tenant_id=str(auth.tenant.id))
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    vault_id = None
    if body.bearer_token or body.api_key:
        vault = SecretVaultEntry(
            tenant_id=auth.tenant.id,
            scope="mcp_server",
            name=f"mcp:{body.name.strip()}:{auth.tenant.id}",
            encrypted_blob=encrypt_secret_dict(
                {
                    "bearer_token": body.bearer_token or "",
                    "api_key": body.api_key or "",
                    "header_name": body.header_name or "X-API-Key",
                }
            ),
        )
        db.add(vault)
        await db.flush()
        vault_id = vault.id

    conn = McpConnection(
        tenant_id=auth.tenant.id,
        name=body.name.strip(),
        transport_type=body.transport_type,
        server_url=body.server_url.strip(),
        allow_private_network=body.allow_private_network,
        vault_entry_id=vault_id,
    )
    db.add(conn)
    await db.commit()
    await db.refresh(conn)

    discovery = await refresh_mcp_connection(db, conn)
    return {"id": str(conn.id), "name": conn.name, "discovery": discovery}


@router.post("/servers/{server_id}/refresh")
async def refresh_mcp_server(
    server_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Run health check, reset circuit breaker if healthy, and diff Tools/Resources/Prompts."""
    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(McpConnection).where(
                McpConnection.id == server_id, McpConnection.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail="MCP server not found")
    return await refresh_mcp_connection(db, conn)


@router.patch("/servers/{server_id}/policy")
async def update_mcp_tool_policy(
    server_id: UUID,
    body: UpdateMcpToolPolicyRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Set permission (read/write/sensitive/restricted), confirmation gate, or enabled flag on an MCP tool."""
    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(McpConnection).where(
                McpConnection.id == server_id, McpConnection.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail="MCP server not found")
    policies = dict(conn.tool_policies_json or {})
    key = body.tool_name if body.kind == "tool" else f"{body.kind}:{body.tool_name}"
    policies[key] = {
        "kind": body.kind,
        "permission": body.permission,
        "requires_confirmation": body.requires_confirmation,
        "enabled": body.enabled,
    }
    conn.tool_policies_json = policies
    await db.commit()
    return {"server_id": str(conn.id), "tool_policies": conn.tool_policies_json}


@router.post("/servers/{server_id}/resources/ingest-rag", status_code=status.HTTP_201_CREATED)
async def ingest_mcp_resource_to_rag(
    server_id: UUID,
    body: IngestMcpResourceToRagRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Read an authorized MCP Resource and ingest its text into a tenant RAG Knowledge Base."""
    import re
    from app.database.models import Document, IngestionJob, KnowledgeBase
    from app.rag.ingestion import run_ingestion_job

    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(McpConnection).where(
                McpConnection.id == server_id, McpConnection.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail="MCP server not found")

    kb = (
        await db.execute(
            select(KnowledgeBase).where(
                KnowledgeBase.id == body.knowledge_base_id,
                KnowledgeBase.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=404, detail="KnowledgeBase not found")

    res = await invoke_mcp_with_governance(db, conn=conn, kind="resource", target_name=body.uri)
    if res.get("is_error"):
        raise HTTPException(status_code=400, detail=str(res.get("error") or "Resource read failed"))

    contents = res.get("contents") or []
    joined = "\n\n".join(str(c.get("text") or "") for c in contents if c.get("text")).strip()
    if not joined:
        raise HTTPException(status_code=422, detail="MCP resource returned empty text")

    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", f"mcp_{conn.name}_{body.uri}")[:80] + ".txt"
    doc = Document(
        tenant_id=auth.tenant.id,
        knowledge_base_id=kb.id,
        filename=safe_name,
        content_type="text/plain",
        size_bytes=len(joined.encode("utf-8")),
        status="pending",
    )
    db.add(doc)
    await db.flush()
    job = IngestionJob(
        tenant_id=auth.tenant.id,
        knowledge_base_id=kb.id,
        document_id=doc.id,
        status="pending",
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    job = await run_ingestion_job(db, job_id=job.id, file_bytes=joined.encode("utf-8"))
    return {
        "document_id": str(doc.id),
        "job_id": str(job.id),
        "status": job.status,
        "chunks_created": job.chunks_created,
    }


@router.post("/servers/{server_id}/resources/read")
async def read_server_resource(
    server_id: UUID,
    body: ReadMcpResourceRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Read an MCP Resource (contextual document/data) from a connected server."""
    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(McpConnection).where(
                McpConnection.id == server_id, McpConnection.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail="MCP server not found")
    return await invoke_mcp_with_governance(db, conn=conn, kind="resource", target_name=body.uri)


@router.post("/servers/{server_id}/prompts/render")
async def render_server_prompt(
    server_id: UUID,
    body: RenderMcpPromptRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Render an MCP Prompt template from a connected server."""
    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(McpConnection).where(
                McpConnection.id == server_id, McpConnection.tenant_id == auth.tenant.id
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail="MCP server not found")
    return await invoke_mcp_with_governance(
        db, conn=conn, kind="prompt", target_name=body.prompt_name, arguments=body.arguments
    )


@router.get("/catalog")
async def get_mcp_federated_catalog(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Federated catalog of all MCP Tools, Resources, and Prompts across all tenant MCP servers."""
    assert auth.tenant is not None
    return await get_federated_mcp_catalog(db, tenant_id=auth.tenant.id)


@router.get("/logs")
async def list_mcp_execution_logs(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Observability logs for MCP tool/resource/prompt executions (with redacted inputs/outputs)."""
    assert auth.tenant is not None
    res = await db.execute(
        select(McpExecutionLog)
        .where(McpExecutionLog.tenant_id == auth.tenant.id)
        .order_by(desc(McpExecutionLog.created_at))
        .limit(100)
    )
    return [
        {
            "id": str(l.id),
            "connection_id": str(l.connection_id),
            "kind": l.kind,
            "target_name": l.target_name,
            "input_summary": l.input_summary,
            "output_summary": l.output_summary,
            "status": l.status,
            "latency_ms": l.latency_ms,
            "error_message": l.error_message,
            "created_at": l.created_at.isoformat(),
        }
        for l in res.scalars().all()
    ]


@router.post("/servers/{server_id}/quarantine")
async def quarantine_mcp_server(
    server_id: UUID,
    auth: AuthContext = Depends(require_action("mcp", "administer")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Operator control: quarantine an MCP server and open its circuit breaker."""
    from app.core.rbac import record_audit_event

    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(McpConnection).where(
                McpConnection.id == server_id,
                McpConnection.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail="MCP server not found")
    conn.status = "quarantined"
    conn.circuit_state = "open"
    conn.health_status = "quarantined"
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        action="mcp.server.quarantined",
        target_type="mcp_connection",
        target_id=str(conn.id),
    )
    await db.commit()
    return {"id": str(conn.id), "status": conn.status}


@router.post("/servers/{server_id}/restore")
async def restore_mcp_server(
    server_id: UUID,
    auth: AuthContext = Depends(require_action("mcp", "administer")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Operator control: restore a quarantined MCP server to active."""
    from app.core.rbac import record_audit_event

    assert auth.tenant is not None
    conn = (
        await db.execute(
            select(McpConnection).where(
                McpConnection.id == server_id,
                McpConnection.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=404, detail="MCP server not found")
    conn.status = "active"
    conn.circuit_state = "closed"
    conn.health_status = "healthy"
    conn.consecutive_failures = 0
    await record_audit_event(
        db,
        tenant_id=auth.tenant.id,
        actor_user_id=auth.user.id,
        action="mcp.server.restored",
        target_type="mcp_connection",
        target_id=str(conn.id),
    )
    await db.commit()
    return {"id": str(conn.id), "status": conn.status}
