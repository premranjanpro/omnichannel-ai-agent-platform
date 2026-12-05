from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthContext, require_tenant
from app.core.vault import decrypt_secret_dict, encrypt_secret_dict, redact_secrets
from app.database.models import AuditLog, McpConnection, SecretVaultEntry, TenantPlugin
from app.database.session import get_db
from app.mcp.client import call_mcp_tool_http, discover_mcp_tools_http
from app.plugins.registry import discover_plugins, get_plugin
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url

router = APIRouter(prefix="/api/v1", tags=["plugins-vault-mcp"])


class InstallPluginRequest(BaseModel):
    credentials: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)


class ExecutePluginRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)


class CreateMcpRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    server_url: str = Field(min_length=8, max_length=500)
    allow_private_network: bool = False
    discovered_tools: list[dict[str, Any]] | None = None


class CallMcpToolRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.get("/plugins/marketplace")
async def list_marketplace_plugins() -> list[dict[str, Any]]:
    """List all auto-discovered Tier 1 platform plugins and their manifests."""
    plugins = discover_plugins()
    return [
        {
            "plugin_id": p.manifest.plugin_id,
            "name": p.manifest.name,
            "version": p.manifest.version,
            "category": p.manifest.category,
            "description": p.manifest.description,
            "credential_fields": p.manifest.credential_fields,
            "tools": [
                {
                    "name": t.name,
                    "description": t.description,
                    "parameters_schema": t.parameters_schema,
                    "risk_level": t.risk_level,
                }
                for t in p.manifest.tools
            ],
        }
        for p in plugins.values()
    ]


@router.post("/plugins/{plugin_id}/install", status_code=status.HTTP_201_CREATED)
async def install_plugin(
    plugin_id: str,
    body: InstallPluginRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Install a Tier 1 plugin for the active tenant, storing credentials encrypted in Vault."""
    assert auth.tenant is not None
    plugin = get_plugin(plugin_id)
    if plugin is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plugin not found")

    try:
        plugin.validate_credentials(body.credentials)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    encrypted_blob = encrypt_secret_dict(body.credentials)
    v_res = await db.execute(
        select(SecretVaultEntry).where(
            SecretVaultEntry.tenant_id == auth.tenant.id,
            SecretVaultEntry.scope == "plugin",
            SecretVaultEntry.name == plugin_id,
        )
    )
    vault_entry = v_res.scalar_one_or_none()
    if vault_entry is None:
        vault_entry = SecretVaultEntry(
            tenant_id=auth.tenant.id,
            scope="plugin",
            name=plugin_id,
            encrypted_blob=encrypted_blob,
        )
        db.add(vault_entry)
        await db.flush()
    else:
        vault_entry.encrypted_blob = encrypted_blob

    tp_res = await db.execute(
        select(TenantPlugin).where(
            TenantPlugin.tenant_id == auth.tenant.id,
            TenantPlugin.plugin_id == plugin_id,
        )
    )
    tp = tp_res.scalar_one_or_none()
    if tp is None:
        tp = TenantPlugin(
            tenant_id=auth.tenant.id,
            plugin_id=plugin_id,
            is_enabled=True,
            config_json=body.config,
            vault_entry_id=vault_entry.id,
        )
        db.add(tp)
    else:
        tp.is_enabled = True
        tp.config_json = body.config
        tp.vault_entry_id = vault_entry.id

    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="plugin.installed",
            target_type="tenant_plugin",
            target_id=plugin_id,
            details_json={"credentials": redact_secrets(body.credentials)},
        )
    )
    await db.commit()
    return {"status": "installed", "plugin_id": plugin_id, "vault_entry_id": str(vault_entry.id)}


@router.post("/plugins/{plugin_id}/execute")
async def execute_installed_plugin(
    plugin_id: str,
    body: ExecutePluginRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Execute a tool from an installed tenant plugin using decrypted Vault credentials."""
    assert auth.tenant is not None
    plugin = get_plugin(plugin_id)
    if plugin is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plugin not found")

    tp_res = await db.execute(
        select(TenantPlugin).where(
            TenantPlugin.tenant_id == auth.tenant.id,
            TenantPlugin.plugin_id == plugin_id,
            TenantPlugin.is_enabled.is_(True),
        )
    )
    tp = tp_res.scalar_one_or_none()
    if tp is None or tp.vault_entry_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plugin not installed")

    vault_entry = await db.get(SecretVaultEntry, tp.vault_entry_id)
    if vault_entry is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Vault entry missing")

    credentials = decrypt_secret_dict(vault_entry.encrypted_blob)
    try:
        result = await plugin.execute_tool(body.tool_name, body.arguments, credentials)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return {"plugin_id": plugin_id, "tool_name": body.tool_name, "result": result}


@router.post("/mcp/connections", status_code=status.HTTP_201_CREATED)
async def create_mcp_connection(
    body: CreateMcpRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Register an external MCP server and discover its tools (SSRF-protected)."""
    assert auth.tenant is not None
    try:
        validate_outbound_url(body.server_url, allow_private_network=body.allow_private_network)
    except SSRFBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    tools = body.discovered_tools
    if tools is None:
        try:
            tools = await discover_mcp_tools_http(body.server_url)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to discover MCP server tools: {exc}",
            ) from exc

    conn = McpConnection(
        tenant_id=auth.tenant.id,
        name=body.name.strip(),
        transport_type="http",
        server_url=body.server_url,
        allow_private_network=body.allow_private_network,
        discovered_tools_json=tools,
    )
    db.add(conn)
    await db.commit()
    await db.refresh(conn)
    return {
        "connection_id": str(conn.id),
        "name": conn.name,
        "tools_discovered": len(tools),
        "tools": tools,
    }


@router.post("/mcp/connections/{conn_id}/call")
async def call_mcp_connection_tool(
    conn_id: UUID,
    body: CallMcpToolRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Call a discovered tool on a tenant's registered MCP server."""
    assert auth.tenant is not None
    res = await db.execute(
        select(McpConnection).where(
            McpConnection.id == conn_id,
            McpConnection.tenant_id == auth.tenant.id,
        )
    )
    conn = res.scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="MCP connection not found")

    try:
        validate_outbound_url(conn.server_url, allow_private_network=conn.allow_private_network)
        result = await call_mcp_tool_http(
            conn.server_url, tool_name=body.tool_name, arguments=body.arguments
        )
    except SSRFBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"MCP tool execution failed: {exc}",
        ) from exc

    return {"connection_id": str(conn.id), "tool_name": body.tool_name, **result}
