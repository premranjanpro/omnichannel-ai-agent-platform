import json
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.vault import decrypt_secret_dict
from app.database.models import McpConnection, McpExecutionLog, SecretVaultEntry
from app.incidents.service import report_incident, resolve_incident_by_key
from app.mcp.client import (
    call_mcp_tool_http,
    discover_mcp_bundle,
    read_mcp_resource,
    render_mcp_prompt,
)

_SENSITIVE_KEYS = {"token", "password", "secret", "api_key", "authorization", "otp", "cvv"}


def redact_sensitive(obj: Any) -> str:
    """Serialize input/output summaries while redacting secrets/tokens/passwords."""
    if isinstance(obj, dict):
        clean = {
            k: ("***REDACTED***" if str(k).lower() in _SENSITIVE_KEYS else v)
            for k, v in obj.items()
        }
        return json.dumps(clean, default=str)[:500]
    return str(obj)[:500]


async def _resolve_mcp_headers(db: AsyncSession, conn: McpConnection) -> dict[str, str]:
    if not conn.vault_entry_id:
        return {}
    vault = await db.get(SecretVaultEntry, conn.vault_entry_id)
    if vault is None or vault.tenant_id != conn.tenant_id:
        return {}
    secrets = decrypt_secret_dict(vault.encrypted_blob)
    headers: dict[str, str] = {}
    if secrets.get("bearer_token"):
        headers["Authorization"] = f"Bearer {secrets['bearer_token']}"
    if secrets.get("api_key"):
        headers[secrets.get("header_name") or "X-API-Key"] = secrets["api_key"]
    return headers


def diff_mcp_tools(
    old_tools: list[dict[str, Any]],
    new_tools: list[dict[str, Any]],
) -> dict[str, Any]:
    """Detect added, removed, and schema-changed MCP tools for compatibility checks."""
    old_map = {str(t.get("name")): t for t in (old_tools or []) if t.get("name")}
    new_map = {str(t.get("name")): t for t in (new_tools or []) if t.get("name")}

    added = [n for n in new_map if n not in old_map]
    removed = [n for n in old_map if n not in new_map]
    changed: list[dict[str, Any]] = []
    for name, nt in new_map.items():
        if name not in old_map:
            continue
        ot = old_map[name]
        old_req = set(((ot.get("input_schema") or {}).get("required") or []))
        new_req = set(((nt.get("input_schema") or {}).get("required") or []))
        if old_req != new_req or (ot.get("input_schema") or {}) != (nt.get("input_schema") or {}):
            changed.append(
                {
                    "name": name,
                    "newly_required": sorted(new_req - old_req),
                    "removed_required": sorted(old_req - new_req),
                }
            )
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "has_breaking_changes": bool(removed or any(c["newly_required"] for c in changed)),
    }


async def refresh_mcp_connection(
    db: AsyncSession,
    conn: McpConnection,
) -> dict[str, Any]:
    """Re-discover Tools, Resources & Prompts on an MCP server, check version diff, and update health."""
    headers = await _resolve_mcp_headers(db, conn)
    started = time.perf_counter()
    try:
        bundle = await discover_mcp_bundle(
            conn.server_url,
            transport_type=conn.transport_type,
            headers=headers,
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        diff = diff_mcp_tools(conn.discovered_tools_json or [], bundle["tools"])

        conn.discovered_tools_json = bundle["tools"]
        conn.discovered_resources_json = bundle["resources"]
        conn.discovered_prompts_json = bundle["prompts"]
        conn.consecutive_failures = 0
        conn.circuit_state = "closed"
        conn.health_status = "healthy"
        conn.avg_latency_ms = latency_ms
        conn.last_health_check_at = datetime.now(UTC)
        if diff["added"] or diff["removed"] or diff["changed"]:
            try:
                conn.schema_version = str(int(conn.schema_version or "1") + 1)
            except ValueError:
                conn.schema_version = "2"

        if conn.tenant_id is not None:
            await resolve_incident_by_key(
                db,
                tenant_id=conn.tenant_id,
                source="mcp_server",
                fingerprint_key=f"mcp:{conn.id}",
            )
        await db.commit()
        return {
            "status": "healthy",
            "latency_ms": latency_ms,
            "tools_count": len(bundle["tools"]),
            "resources_count": len(bundle["resources"]),
            "prompts_count": len(bundle["prompts"]),
            "diff": diff,
            "schema_version": conn.schema_version,
        }
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        conn.consecutive_failures = (conn.consecutive_failures or 0) + 1
        conn.last_health_check_at = datetime.now(UTC)
        conn.avg_latency_ms = latency_ms
        if conn.consecutive_failures >= 3:
            conn.circuit_state = "open"
            conn.health_status = "open_circuit"
        else:
            conn.health_status = "degraded"
        if conn.tenant_id is not None:
            await report_incident(
                db,
                tenant_id=conn.tenant_id,
                source="mcp_server",
                title=f"MCP Server Unreachable: {conn.name}",
                detail=str(exc)[:600],
                target_page="plugins",
                severity="critical" if conn.circuit_state == "open" else "warning",
                fingerprint_key=f"mcp:{conn.id}",
            )
        await db.commit()
        return {"status": conn.health_status, "error": str(exc), "circuit_state": conn.circuit_state}


async def invoke_mcp_with_governance(
    db: AsyncSession,
    *,
    conn: McpConnection,
    kind: str,  # "tool" | "resource" | "prompt"
    target_name: str,
    arguments: dict[str, Any] | None = None,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Execute an MCP tool, resource read, or prompt render with circuit breaker, policy gate, and observability."""
    if conn.circuit_state == "open":
        return {
            "is_error": True,
            "error": f"Circuit breaker OPEN for MCP server '{conn.name}'. Run health check to reconnect.",
        }

    if kind == "tool":
        policy = (conn.tool_policies_json or {}).get(target_name) or {}
        if policy.get("enabled") is False or policy.get("permission") == "restricted":
            return {"is_error": True, "error": f"MCP tool '{target_name}' is restricted by policy."}
        if policy.get("requires_confirmation") and not confirmed:
            return {
                "confirmation_required": True,
                "tool_name": target_name,
                "server_name": conn.name,
                "instruction": f"MCP tool '{target_name}' requires human/customer confirmation before execution.",
            }

    headers = await _resolve_mcp_headers(db, conn)
    started = time.perf_counter()
    try:
        if kind == "tool":
            res = await call_mcp_tool_http(
                conn.server_url,
                tool_name=target_name,
                arguments=arguments or {},
                transport_type=conn.transport_type,
                headers=headers,
            )
        elif kind == "resource":
            res = await read_mcp_resource(
                conn.server_url,
                uri=target_name,
                transport_type=conn.transport_type,
                headers=headers,
            )
        elif kind == "prompt":
            str_args = {k: str(v) for k, v in (arguments or {}).items()}
            res = await render_mcp_prompt(
                conn.server_url,
                prompt_name=target_name,
                arguments=str_args,
                transport_type=conn.transport_type,
                headers=headers,
            )
        else:
            return {"is_error": True, "error": f"Unsupported MCP primitive kind '{kind}'"}

        latency_ms = int((time.perf_counter() - started) * 1000)
        conn.consecutive_failures = 0
        conn.circuit_state = "closed"
        conn.health_status = "healthy"
        conn.avg_latency_ms = latency_ms

        if conn.tenant_id is not None:
            db.add(
                McpExecutionLog(
                    tenant_id=conn.tenant_id,
                    connection_id=conn.id,
                    kind=kind,
                    target_name=target_name,
                    input_summary=redact_sensitive(arguments or {}),
                    output_summary=redact_sensitive(res),
                    status="error" if res.get("is_error") else "success",
                    latency_ms=latency_ms,
                )
            )
            await resolve_incident_by_key(
                db,
                tenant_id=conn.tenant_id,
                source="mcp_server",
                fingerprint_key=f"mcp:{conn.id}",
            )
        await db.commit()
        return res
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        conn.consecutive_failures = (conn.consecutive_failures or 0) + 1
        if conn.consecutive_failures >= 3:
            conn.circuit_state = "open"
            conn.health_status = "open_circuit"
        else:
            conn.health_status = "degraded"
        if conn.tenant_id is not None:
            db.add(
                McpExecutionLog(
                    tenant_id=conn.tenant_id,
                    connection_id=conn.id,
                    kind=kind,
                    target_name=target_name,
                    input_summary=redact_sensitive(arguments or {}),
                    output_summary="",
                    status="error",
                    latency_ms=latency_ms,
                    error_message=str(exc)[:500],
                )
            )
            await report_incident(
                db,
                tenant_id=conn.tenant_id,
                source="mcp_server",
                title=f"MCP Execution Failed: {conn.name}/{target_name}",
                detail=str(exc)[:600],
                target_page="plugins",
                severity="critical" if conn.circuit_state == "open" else "warning",
                fingerprint_key=f"mcp:{conn.id}",
            )
        await db.commit()
        return {"is_error": True, "error": str(exc)}


async def get_federated_mcp_catalog(db: AsyncSession, *, tenant_id: UUID) -> dict[str, Any]:
    """Return a unified federated catalog of Tools, Resources, and Prompts across all tenant MCP servers."""
    res = await db.execute(
        select(McpConnection).where(
            McpConnection.tenant_id == tenant_id,
            McpConnection.status == "active",
        )
    )
    conns = list(res.scalars().all())
    tools: list[dict[str, Any]] = []
    resources: list[dict[str, Any]] = []
    prompts: list[dict[str, Any]] = []
    for c in conns:
        policies = c.tool_policies_json or {}
        for t in c.discovered_tools_json or []:
            t_name = str(t.get("name", ""))
            pol = policies.get(t_name) or {}
            tools.append(
                {
                    "server_id": str(c.id),
                    "server_name": c.name,
                    "fq_name": f"mcp__{t_name}",
                    "name": t_name,
                    "description": t.get("description", ""),
                    "input_schema": t.get("input_schema") or {},
                    "permission": pol.get("permission", "read"),
                    "requires_confirmation": bool(pol.get("requires_confirmation", False)),
                    "enabled": pol.get("enabled", True),
                }
            )
        for r in c.discovered_resources_json or []:
            resources.append({"server_id": str(c.id), "server_name": c.name, **r})
        for p in c.discovered_prompts_json or []:
            prompts.append({"server_id": str(c.id), "server_name": c.name, **p})
    return {
        "servers_count": len(conns),
        "tools": tools,
        "resources": resources,
        "prompts": prompts,
    }
