import json
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def discover_mcp_tools_http(server_url: str) -> list[dict[str, Any]]:
    """Connect to a Streamable-HTTP MCP server and discover its tools."""
    async with streamable_http_client(server_url) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools_res = await session.list_tools()
            return [
                {
                    "name": t.name,
                    "description": t.description or "",
                    "input_schema": t.inputSchema,
                }
                for t in tools_res.tools
            ]


async def call_mcp_tool_http(
    server_url: str,
    *,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Invoke a tool on a Streamable-HTTP MCP server."""
    async with streamable_http_client(server_url) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments=arguments)
            texts = [getattr(c, "text", str(c)) for c in result.content]
            if len(texts) == 1:
                try:
                    return {"is_error": result.isError, "data": json.loads(texts[0])}
                except json.JSONDecodeError:
                    return {"is_error": result.isError, "data": texts[0]}
            return {"is_error": result.isError, "data": texts}
