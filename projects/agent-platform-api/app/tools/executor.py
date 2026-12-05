import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ApiConnection, ApiTool, ToolExecution
from app.tools.ssrf import SSRFBlockedError, validate_outbound_url

MAX_RESPONSE_BYTES = 64 * 1024


@dataclass
class ToolRunResult:
    status: str
    http_status: int | None
    data: Any
    latency_ms: int


def _build_request_parts(
    base_url: str,
    path: str,
    parameters_schema: dict[str, Any],
    arguments: dict[str, Any],
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    resolved_path = path
    query_params: dict[str, Any] = {}
    json_body: dict[str, Any] = {}
    props = parameters_schema.get("properties") or {}

    for key, val in arguments.items():
        placeholder = f"{{{key}}}"
        if placeholder in resolved_path:
            resolved_path = resolved_path.replace(placeholder, quote(str(val), safe=""))
        elif props.get(key, {}).get("in") == "query":
            query_params[key] = val
        else:
            json_body[key] = val

    full_url = f"{base_url.rstrip('/')}/{resolved_path.lstrip('/')}"
    return full_url, query_params, json_body


async def execute_api_tool(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    tool: ApiTool,
    connection: ApiConnection,
    arguments: dict[str, Any],
    agent_id: UUID | None = None,
    conversation_id: UUID | None = None,
    sandbox_mode: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ToolRunResult:
    """Execute a registered API tool with approval gate, SSRF check, timeout, and audit log."""
    if not sandbox_mode and tool.status != "approved":
        db.add(
            ToolExecution(
                tenant_id=tenant_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                tool_id=tool.id,
                tool_name=tool.name,
                arguments_json=arguments,
                status="blocked",
                response_summary="Tool is not approved for production execution",
                latency_ms=0,
            )
        )
        await db.commit()
        return ToolRunResult(
            status="blocked",
            http_status=None,
            data={"error": "Tool is not approved"},
            latency_ms=0,
        )

    full_url, query_params, json_body = _build_request_parts(
        connection.base_url, tool.path, tool.parameters_schema, arguments
    )

    try:
        validate_outbound_url(
            full_url, allow_private_network=connection.allow_private_network
        )
    except SSRFBlockedError as exc:
        db.add(
            ToolExecution(
                tenant_id=tenant_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                tool_id=tool.id,
                tool_name=tool.name,
                arguments_json=arguments,
                status="blocked",
                response_summary=str(exc),
                latency_ms=0,
            )
        )
        await db.commit()
        return ToolRunResult(
            status="blocked",
            http_status=None,
            data={"error": str(exc)},
            latency_ms=0,
        )

    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=False,
            transport=transport,
        ) as client:
            resp = await client.request(
                method=tool.http_method,
                url=full_url,
                params=query_params or None,
                json=json_body if tool.http_method != "GET" and json_body else None,
            )
        latency_ms = int((time.perf_counter() - started) * 1000)
        raw_text = resp.text[:MAX_RESPONSE_BYTES]
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            parsed = {"text": raw_text}

        exec_status = "success" if 200 <= resp.status_code < 400 else "error"
        db.add(
            ToolExecution(
                tenant_id=tenant_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                tool_id=tool.id,
                tool_name=tool.name,
                arguments_json=arguments,
                status=exec_status,
                response_summary=raw_text[:500],
                latency_ms=latency_ms,
            )
        )
        await db.commit()
        return ToolRunResult(
            status=exec_status,
            http_status=resp.status_code,
            data=parsed,
            latency_ms=latency_ms,
        )
    except Exception as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        db.add(
            ToolExecution(
                tenant_id=tenant_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                tool_id=tool.id,
                tool_name=tool.name,
                arguments_json=arguments,
                status="error",
                response_summary=str(exc)[:500],
                latency_ms=latency_ms,
            )
        )
        await db.commit()
        return ToolRunResult(
            status="error",
            http_status=None,
            data={"error": str(exc)},
            latency_ms=latency_ms,
        )
