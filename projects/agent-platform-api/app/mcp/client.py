import asyncio
import json
import os
import shlex
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

ALLOWED_STDIO_BINARIES = {"mcp-server", "npx", "uvx"}
APPROVED_STDIO_PACKAGES = {
    "@modelcontextprotocol/server-filesystem",
    "@modelcontextprotocol/server-postgres",
    "@modelcontextprotocol/server-github",
    "@modelcontextprotocol/server-everything",
    "mcp-server-fetch",
    "mcp-server-git",
}
_DISALLOWED_SHELL_TOKENS = {";", "&&", "||", "|", "`", "$(", ">", "<"}
MAX_STDIO_PER_TENANT = 2
_TENANT_STDIO_ACTIVE: dict[str, int] = {}
_STDIO_LOCK = threading.Lock()


def acquire_stdio_slot(tenant_id: str) -> None:
    """Enforce per-tenant concurrent STDIO process quota atomically (Redis lease with locked fallback)."""
    from app.core.redis_client import get_sync_redis

    r = get_sync_redis()
    if r is not None:
        key = f"agentos:mcp:stdio:{tenant_id}"
        try:
            count = int(r.incr(key))
            r.expire(key, 120)
            if count > MAX_STDIO_PER_TENANT:
                r.decr(key)
                raise ValueError(f"Tenant STDIO concurrency quota exceeded ({MAX_STDIO_PER_TENANT})")
            return
        except ValueError:
            raise
        except Exception:
            pass

    with _STDIO_LOCK:
        cur = _TENANT_STDIO_ACTIVE.get(tenant_id, 0)
        if cur >= MAX_STDIO_PER_TENANT:
            raise ValueError(f"Tenant STDIO concurrency quota exceeded ({MAX_STDIO_PER_TENANT})")
        _TENANT_STDIO_ACTIVE[tenant_id] = cur + 1


def release_stdio_slot(tenant_id: str) -> None:
    """Release a tenant STDIO concurrency slot atomically."""
    from app.core.redis_client import get_sync_redis

    r = get_sync_redis()
    if r is not None:
        key = f"agentos:mcp:stdio:{tenant_id}"
        try:
            val = int(r.decr(key))
            if val <= 0:
                r.delete(key)
            return
        except Exception:
            pass

    with _STDIO_LOCK:
        cur = _TENANT_STDIO_ACTIVE.get(tenant_id, 0)
        if cur <= 1:
            _TENANT_STDIO_ACTIVE.pop(tenant_id, None)
        else:
            _TENANT_STDIO_ACTIVE[tenant_id] = cur - 1


def validate_stdio_command(command_str: str) -> tuple[str, list[str]]:
    """Validate and parse an allowlisted STDIO MCP command without shell execution."""
    if any(tok in command_str for tok in _DISALLOWED_SHELL_TOKENS):
        raise ValueError("Disallowed shell metacharacter in STDIO command")
    parts = shlex.split(command_str)
    if not parts:
        raise ValueError("STDIO transport requires a command string")
    binary = os.path.basename(parts[0])
    if binary not in ALLOWED_STDIO_BINARIES:
        raise ValueError(
            f"STDIO binary '{binary}' is not in the allowlist ({sorted(ALLOWED_STDIO_BINARIES)})"
        )
    # Require pinned package specifiers and approved packages when enabled
    if binary in {"npx", "uvx"}:
        from app.core.config import get_settings

        settings = get_settings()
        is_prod = (settings.app_env or "development").strip().lower() == "production"
        if is_prod and getattr(settings, "mcp_stdio_strict_binary_only", False):
            raise ValueError(f"STDIO runner '{binary}' is disabled under strict binary-only policy")
        pkg_args = [a for a in parts[1:] if not a.startswith("-")]
        if not pkg_args:
            raise ValueError(f"{binary} STDIO command must specify an explicit package")
        pkg = pkg_args[0]
        if is_prod and getattr(settings, "mcp_stdio_require_pinned", False):
            # Must be pinned to an exact version (e.g. pkg@1.2.3 or pkg==1.2.3) and never @latest
            has_pin = ("@" in pkg[1:] and not pkg.endswith("@latest")) or ("==" in pkg)
            if not has_pin:
                raise ValueError(f"Production {binary} package '{pkg}' must be pinned to an exact version")
            base_pkg = pkg.split("==")[0] if "==" in pkg else (pkg.rsplit("@", 1)[0] if "@" in pkg[1:] else pkg)
            if base_pkg not in APPROVED_STDIO_PACKAGES:
                raise ValueError(f"Package '{base_pkg}' is not in APPROVED_STDIO_PACKAGES")
    return parts[0], parts[1:]


def build_sandboxed_stdio_params(
    command_str: str,
    *,
    approved_env: dict[str, str] | None = None,
) -> StdioServerParameters:
    """Build STDIO parameters, wrapping execution in an isolated read-only container when enabled."""
    from app.core.config import get_settings

    settings = get_settings()
    cmd, args = validate_stdio_command(command_str)
    scrubbed_env: dict[str, str] = {"PATH": "/usr/local/bin:/usr/bin:/bin"}
    if approved_env:
        for k, v in approved_env.items():
            if isinstance(k, str) and isinstance(v, str) and k.isidentifier():
                scrubbed_env[k] = v
    if settings.mcp_stdio_sandbox_enabled:
        docker_args = [
            "run",
            "--rm",
            "-i",
            "--read-only",
            "--network=none",
            "--user=65534:65534",
            "--cpus=0.5",
            "--memory=256m",
            "--pids-limit=64",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
        ]
        for k, v in scrubbed_env.items():
            if k != "PATH":
                docker_args.extend(["-e", f"{k}={v}"])
        docker_args.extend([settings.mcp_stdio_docker_image, cmd, *args])
        return StdioServerParameters(
            command="docker",
            args=docker_args,
            env={"PATH": "/usr/local/bin:/usr/bin:/bin"},
        )
    if (settings.app_env or "development").strip().lower() == "production":
        raise ValueError("STDIO MCP is disabled in production unless mcp_stdio_sandbox_enabled=true")
    # Scrub environment so backend secrets (JWT, DB, Fernet keys) are never inherited
    return StdioServerParameters(command=cmd, args=args, env=scrubbed_env)


@asynccontextmanager
async def _open_mcp_session(
    server_url: str,
    *,
    transport_type: str = "streamable_http",
    headers: dict[str, str] | None = None,
    timeout_sec: float = 15.0,
) -> AsyncIterator[ClientSession]:
    """Open an MCP ClientSession over streamable_http, legacy sse, or strictly allowlisted stdio."""
    t_type = (transport_type or "streamable_http").lower()
    if t_type == "stdio":
        params = build_sandboxed_stdio_params(server_url)
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await asyncio.wait_for(session.initialize(), timeout=timeout_sec)
                yield session
        return

    if t_type == "sse":
        async with sse_client(server_url, headers=headers or None, timeout=timeout_sec) as (
            read_stream,
            write_stream,
        ):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session
        return

    # Default: Streamable HTTP
    http_client = httpx.AsyncClient(headers=headers or None, timeout=timeout_sec) if headers else None
    try:
        kwargs: dict[str, Any] = {}
        if http_client is not None:
            kwargs["http_client"] = http_client
        async with streamable_http_client(server_url, **kwargs) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session
    finally:
        if http_client is not None:
            await http_client.aclose()


async def discover_mcp_bundle(
    server_url: str,
    *,
    transport_type: str = "streamable_http",
    headers: dict[str, str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Discover MCP tools, resources, and prompts as distinct protocol primitives."""
    async with _open_mcp_session(
        server_url, transport_type=transport_type, headers=headers
    ) as session:
        tools_res = await session.list_tools()
        tools = [
            {
                "name": t.name,
                "description": t.description or "",
                "input_schema": t.inputSchema,
            }
            for t in tools_res.tools
        ]

        resources: list[dict[str, Any]] = []
        try:
            res_list = await session.list_resources()
            resources = [
                {
                    "uri": str(r.uri),
                    "name": r.name or str(r.uri),
                    "description": r.description or "",
                    "mime_type": r.mimeType or "text/plain",
                }
                for r in res_list.resources
            ]
        except Exception:
            resources = []

        prompts: list[dict[str, Any]] = []
        try:
            prm_list = await session.list_prompts()
            prompts = [
                {
                    "name": p.name,
                    "description": p.description or "",
                    "arguments": [
                        {
                            "name": a.name,
                            "description": a.description or "",
                            "required": bool(a.required),
                        }
                        for a in (p.arguments or [])
                    ],
                }
                for p in prm_list.prompts
            ]
        except Exception:
            prompts = []

        return {"tools": tools, "resources": resources, "prompts": prompts}


async def discover_mcp_tools_http(server_url: str) -> list[dict[str, Any]]:
    """Backwards-compatible helper returning discovered MCP tools."""
    bundle = await discover_mcp_bundle(server_url, transport_type="streamable_http")
    return bundle["tools"]


async def call_mcp_tool_http(
    server_url: str,
    *,
    tool_name: str,
    arguments: dict[str, Any],
    transport_type: str = "streamable_http",
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Invoke a tool on an MCP server (Streamable HTTP, SSE, or STDIO)."""
    async with _open_mcp_session(
        server_url, transport_type=transport_type, headers=headers
    ) as session:
        result = await session.call_tool(tool_name, arguments=arguments)
        texts = [getattr(c, "text", str(c)) for c in result.content]
        if len(texts) == 1:
            try:
                return {"is_error": result.isError, "data": json.loads(texts[0])}
            except json.JSONDecodeError:
                return {"is_error": result.isError, "data": texts[0]}
        return {"is_error": result.isError, "data": texts}


async def read_mcp_resource(
    server_url: str,
    *,
    uri: str,
    transport_type: str = "streamable_http",
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Read a contextual MCP Resource by URI."""
    async with _open_mcp_session(
        server_url, transport_type=transport_type, headers=headers
    ) as session:
        res = await session.read_resource(uri)  # type: ignore[arg-type]
        contents = [
            {
                "uri": str(getattr(c, "uri", uri)),
                "mime_type": getattr(c, "mimeType", "text/plain"),
                "text": getattr(c, "text", ""),
            }
            for c in (res.contents or [])
        ]
        return {"uri": uri, "contents": contents}


async def render_mcp_prompt(
    server_url: str,
    *,
    prompt_name: str,
    arguments: dict[str, str] | None = None,
    transport_type: str = "streamable_http",
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Render a reusable MCP Prompt template."""
    async with _open_mcp_session(
        server_url, transport_type=transport_type, headers=headers
    ) as session:
        res = await session.get_prompt(prompt_name, arguments=arguments or {})
        messages = [
            {
                "role": str(m.role),
                "content": getattr(m.content, "text", str(m.content)),
            }
            for m in (res.messages or [])
        ]
        return {"prompt_name": prompt_name, "description": res.description or "", "messages": messages}


async def refresh_mcp_oauth_token(
    token_url: str,
    *,
    client_id: str,
    client_secret: str,
    refresh_token: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Refresh an expired tenant MCP OAuth2 access token using refresh_token grant."""
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=False, transport=transport) as client:
        resp = await client.post(
            token_url,
            data={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
            },
        )
        resp.raise_for_status()
        return resp.json()
