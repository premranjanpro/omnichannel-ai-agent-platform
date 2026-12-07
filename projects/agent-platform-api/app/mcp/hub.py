import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.redaction import redact_summary
from app.core.vault import decrypt_secret_dict, encrypt_secret_dict
from app.database.models import McpConnection, McpExecutionLog, SecretVaultEntry
from app.incidents.service import report_incident, resolve_incident_by_key
from app.mcp.client import (
    call_mcp_tool_http,
    discover_mcp_bundle,
    read_mcp_resource,
    render_mcp_prompt,
)
from app.tools.ssrf import validate_outbound_url
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_mcp_tenant_limiter = SlidingWindowRateLimiter(max_requests=120, window_seconds=60)


def mcp_fq_tool_name(server_id: UUID | str, tool_name: str) -> str:
    """Collision-free federated MCP tool identifier: mcp__<8-char-server-id>__<tool_name>."""
    short_id = str(server_id).replace("-", "")[:8]
    return f"mcp__{short_id}__{tool_name}"


def redact_sensitive(obj: Any) -> str:
    """Serialize input/output summaries while recursively redacting secrets/tokens/PII."""
    return redact_summary(obj, max_len=500)


async def _resolve_mcp_headers(db: AsyncSession, conn: McpConnection) -> dict[str, str]:
    if not conn.vault_entry_id:
        return {}
    vault = await db.get(SecretVaultEntry, conn.vault_entry_id)
    if vault is None or vault.tenant_id != conn.tenant_id:
        return {}
    secrets = decrypt_secret_dict(vault.encrypted_blob)
    headers: dict[str, str] = {}

    token = (secrets.get("bearer_token") or secrets.get("access_token") or "").strip()
    expires_at = float(secrets.get("expires_at") or 0)
    token_url = (secrets.get("token_url") or "").strip()
    if token_url and (not token or (expires_at > 0 and time.time() >= expires_at - 60)):
        import httpx

        validate_outbound_url(token_url, allow_private_network=conn.allow_private_network)
        form_data: dict[str, Any] = {}
        if secrets.get("refresh_token"):
            form_data = {"grant_type": "refresh_token", "refresh_token": secrets["refresh_token"]}
        elif secrets.get("client_id") and secrets.get("client_secret"):
            form_data = {
                "grant_type": "client_credentials",
                "client_id": secrets["client_id"],
                "client_secret": secrets["client_secret"],
            }
        if form_data:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
                resp = await client.post(token_url, data=form_data)
                resp.raise_for_status()
                payload = resp.json()
            if payload.get("access_token"):
                token = str(payload["access_token"])
                secrets["bearer_token"] = token
                secrets["access_token"] = token
                secrets["expires_at"] = str(int(time.time()) + int(payload.get("expires_in") or 3600))
                vault.encrypted_blob = encrypt_secret_dict(secrets)
                await db.commit()

    if token:
        headers["Authorization"] = f"Bearer {token}"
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
        old_req = set((ot.get("input_schema") or {}).get("required") or [])
        new_req = set((nt.get("input_schema") or {}).get("required") or [])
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
        if bundle.get("server_version"):
            conn.server_version = str(bundle["server_version"])[:64]
        elif not conn.server_version:
            conn.server_version = "1.0"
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
        if conn.consecutive_failures >= 5:
            conn.status = "quarantined"
            conn.circuit_state = "open"
            conn.health_status = "quarantined"
        elif conn.consecutive_failures >= 3:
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
    caller_role: str | None = None,
    caller_tenant_id: Any = None,
) -> dict[str, Any]:
    """Execute an MCP tool, resource read, or prompt render with circuit breaker, policy gate, and observability."""
    if caller_tenant_id is not None and conn.tenant_id is not None and str(caller_tenant_id) != str(conn.tenant_id):
        return {"is_error": True, "error": "Cross-tenant MCP invocation denied."}
    if conn.status == "quarantined" or conn.health_status == "quarantined":
        return {
            "is_error": True,
            "error": f"MCP server '{conn.name}' is quarantined/disabled after repeated failures.",
        }
    if conn.circuit_state == "open":
        return {
            "is_error": True,
            "error": f"Circuit breaker OPEN for MCP server '{conn.name}'. Run health check to reconnect.",
        }

    if conn.tenant_id is not None and not _mcp_tenant_limiter.allow_with_limit(f"mcp:{conn.tenant_id}", 120):
        return {"is_error": True, "error": "Tenant MCP execution rate limit exceeded (120/min)."}

    policy_key = target_name if kind == "tool" else f"{kind}:{target_name}"
    policy = (conn.tool_policies_json or {}).get(policy_key) or (conn.tool_policies_json or {}).get(target_name) or {}
    if policy.get("enabled") is False or policy.get("permission") == "restricted" or policy.get("status") == "disabled":
        return {"is_error": True, "error": f"MCP {kind} '{target_name}' is restricted or disabled by policy."}
    if policy.get("status") == "pending_review":
        return {"is_error": True, "error": f"MCP {kind} '{target_name}' is pending approval and cannot be executed yet."}
    allowed_roles = policy.get("allowed_roles")
    if allowed_roles and caller_role and caller_role.lower() not in {str(r).lower() for r in allowed_roles}:
        return {"is_error": True, "error": f"Role '{caller_role}' is not permitted to access MCP {kind} '{target_name}'."}
    tool_rpm = int(policy.get("rate_limit_rpm") or 60)
    if not _mcp_tenant_limiter.allow_with_limit(f"mcp_tool:{conn.id}:{policy_key}", tool_rpm):
        return {"is_error": True, "error": f"MCP {kind} '{target_name}' rate limit exceeded ({tool_rpm}/min)."}
    if kind == "tool" and policy.get("requires_confirmation") and not confirmed:
        return {
            "confirmation_required": True,
            "tool_name": target_name,
            "server_name": conn.name,
            "instruction": f"MCP tool '{target_name}' requires human/customer confirmation before execution.",
        }

    headers = await _resolve_mcp_headers(db, conn)
    started = time.perf_counter()
    is_stdio = (conn.transport_type or "").lower() == "stdio"
    stdio_tenant_key = str(conn.tenant_id or "global")
    if is_stdio:
        from app.mcp.client import acquire_stdio_slot, release_stdio_slot

        try:
            acquire_stdio_slot(stdio_tenant_key)
        except ValueError as quota_exc:
            return {"is_error": True, "error": str(quota_exc)}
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
        is_err = bool(res.get("is_error"))
        err_text = str(res.get("error") or "").lower()
        is_infra_err = is_err and (
            res.get("error_category") == "infra_error"
            or any(
                tok in err_text
                for tok in (
                    "timeout", "timed out", "connection", "unreachable", "502", "503",
                    "504", "500", "internal server", "transport", "eof", "broken pipe", "refused",
                )
            )
        )

        if is_infra_err:
            conn.consecutive_failures = (conn.consecutive_failures or 0) + 1
            conn.avg_latency_ms = latency_ms
            if conn.consecutive_failures >= 3:
                conn.circuit_state = "open"
                conn.health_status = "quarantined"
            res = {**res, "error_category": "infra_error"}
        else:
            conn.consecutive_failures = 0
            conn.circuit_state = "closed"
            conn.health_status = "healthy"
            conn.avg_latency_ms = latency_ms
            if is_err:
                res = {**res, "error_category": "tool_error"}

        if conn.tenant_id is not None:
            db.add(
                McpExecutionLog(
                    tenant_id=conn.tenant_id,
                    connection_id=conn.id,
                    kind=kind,
                    target_name=target_name,
                    input_summary=redact_sensitive(arguments or {}),
                    output_summary=redact_sensitive(
                        {
                            "server_id": str(conn.id),
                            "transport": conn.transport_type,
                            "server_version": conn.server_version or "1.0",
                            "exit_status": 1 if is_err else 0,
                            "error_category": res.get("error_category"),
                            "result": res,
                        }
                    ),
                    status="error" if is_err else "success",
                    latency_ms=latency_ms,
                    cost_inr=round(0.01 + (latency_ms / 10000.0), 4),
                )
            )
            if not is_infra_err:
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
        if conn.consecutive_failures >= 5:
            conn.status = "quarantined"
            conn.circuit_state = "open"
            conn.health_status = "quarantined"
        elif conn.consecutive_failures >= 3:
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
    finally:
        if is_stdio:
            from app.mcp.client import release_stdio_slot

            release_stdio_slot(stdio_tenant_key)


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
            is_disabled = pol.get("enabled") is False or pol.get("permission") == "restricted" or pol.get("status") == "disabled"
            tool_status = "disabled" if is_disabled else str(pol.get("status") or "approved")
            tools.append(
                {
                    "server_id": str(c.id),
                    "server_name": c.name,
                    "fq_name": mcp_fq_tool_name(c.id, t_name),
                    "name": t_name,
                    "description": t.get("description", ""),
                    "input_schema": t.get("input_schema") or {},
                    "permission": pol.get("permission", "read"),
                    "requires_confirmation": bool(pol.get("requires_confirmation", False)),
                    "enabled": pol.get("enabled", True),
                    "status": tool_status,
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


async def probe_mcp_servers_health(db: AsyncSession, *, max_servers: int = 20) -> dict[str, int]:
    """Periodic MCP heartbeat & half-open circuit-breaker recovery with bounded exponential backoff."""
    from datetime import timedelta

    now = datetime.now(UTC)
    res = await db.execute(
        select(McpConnection)
        .where(McpConnection.status.in_(["active", "quarantined"]))
        .limit(max_servers)
    )
    conns = list(res.scalars().all())
    checked = 0
    recovered = 0
    for conn in conns:
        # Bounded exponential backoff: min(300s, 15s * 2**failures)
        backoff_sec = min(300, 15 * (2 ** min(conn.consecutive_failures or 0, 5)))
        if conn.last_health_check_at is not None:
            last = (
                conn.last_health_check_at
                if conn.last_health_check_at.tzinfo
                else conn.last_health_check_at.replace(tzinfo=UTC)
            )
            if (now - last) < timedelta(seconds=backoff_sec):
                continue
        checked += 1
        was_open = conn.circuit_state == "open"
        if was_open:
            conn.circuit_state = "half_open"
        await refresh_mcp_connection(db, conn)
        if was_open and conn.circuit_state == "closed":
            recovered += 1
    return {"checked": checked, "recovered": recovered}
