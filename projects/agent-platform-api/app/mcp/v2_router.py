"""Universal Self-Describing MCP v2 JSON-RPC 2.0 Streamable HTTP Router (/mcp/v2)."""

from __future__ import annotations

import json
from typing import Any

from app.database.session import get_db
from app.mcp.universal_v2 import (
    MCP_V2_RESOURCES,
    MCP_V2_TOOLS,
    authenticate_tenant_api_key,
    call_mcp_tool,
    read_mcp_resource,
)
from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/mcp/v2", tags=["mcp-v2-universal"])


def _jsonrpc_ok(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_err(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


@router.post("")
async def mcp_v2_jsonrpc_endpoint(
    payload: dict[str, Any],
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Standard MCP JSON-RPC 2.0 endpoint authenticated via `Authorization: Bearer ag_mcp_live_...`."""
    req_id = payload.get("id")
    method = str(payload.get("method") or "")
    params = payload.get("params") or {}

    try:
        ctx = await authenticate_tenant_api_key(db, authorization or "")
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    if method == "initialize":
        return _jsonrpc_ok(
            req_id,
            {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "AgentOS-Universal-MCP-v2", "version": "2.0.0"},
                "capabilities": {"resources": {}, "tools": {}},
                "tenant": {"id": str(ctx.tenant.id), "slug": ctx.tenant.slug, "name": ctx.tenant.name},
            },
        )

    if method == "resources/list":
        return _jsonrpc_ok(req_id, {"resources": MCP_V2_RESOURCES})

    if method == "resources/read":
        uri = str(params.get("uri") or "")
        try:
            data = await read_mcp_resource(db, ctx, uri)
            await db.commit()
            return _jsonrpc_ok(
                req_id,
                {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "application/json",
                            "text": json.dumps(data, default=str),
                        }
                    ]
                },
            )
        except KeyError as exc:
            return _jsonrpc_err(req_id, -32602, str(exc))

    if method == "tools/list":
        return _jsonrpc_ok(req_id, {"tools": MCP_V2_TOOLS})

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        try:
            res = await call_mcp_tool(db, ctx, tool_name, arguments)
            await db.commit()
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps(res, default=str)}],
                    "structuredContent": res,
                    "isError": False,
                },
            )
        except PermissionError as exc:
            return _jsonrpc_err(req_id, -32003, str(exc))
        except (KeyError, LookupError, ValueError) as exc:
            return _jsonrpc_err(req_id, -32602, str(exc))

    return _jsonrpc_err(req_id, -32601, f"Method not found: {method}")
