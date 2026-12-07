import asyncio
import base64
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx
import jsonschema
from app.core.redaction import redact_summary, redact_text, redact_value
from app.core.vault import decrypt_secret_dict
from app.database.models import (
    ApiConnection,
    ApiTool,
    SecretVaultEntry,
    ToolExecution,
    ToolIdempotencyRecord,
)
from app.tools.oauth import get_valid_oauth2_token
from app.tools.policy import requires_tool_confirmation
from app.tools.ssrf import SSRFBlockedError, resolve_and_pin_url
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

MAX_RESPONSE_BYTES = 64 * 1024
_RETRYABLE_STATUSES = {429, 502, 503, 504}
_IDEMPOTENCY_TTL_SEC = 300.0


@dataclass
class ToolRunResult:
    status: str
    http_status: int | None
    data: Any
    latency_ms: int


def _validate_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> str | None:
    """Validate tool arguments against JSON Schema before making an external HTTP call."""
    if not schema or not isinstance(schema, dict):
        return None
    clean_schema: dict[str, Any] = {
        "type": "object",
        "properties": schema.get("properties") or {},
        "required": schema.get("required") or [],
    }
    if "additionalProperties" in schema:
        clean_schema["additionalProperties"] = schema["additionalProperties"]
    try:
        jsonschema.validate(instance=arguments, schema=clean_schema)
        return None
    except jsonschema.ValidationError as exc:
        path = ".".join(str(p) for p in exc.path) if exc.path else "arguments"
        return f"Invalid tool input at '{path}': {exc.message}"


def _shape_response(data: Any, mapping: dict[str, Any] | None) -> Any:
    """Apply AI-friendly field filtering, list truncation, and size limits."""
    if not mapping:
        if isinstance(data, list) and len(data) > 25:
            return {"items": data[:25], "total_count": len(data), "truncated": True}
        return data

    fields = mapping.get("fields") or []
    exclude = set(mapping.get("exclude") or [])
    max_items = int(mapping.get("max_items") or 25)

    def _filter_obj(obj: Any) -> Any:
        if not isinstance(obj, dict):
            return obj
        if fields:
            return {k: obj[k] for k in fields if k in obj and k not in exclude}
        if exclude:
            return {k: v for k, v in obj.items() if k not in exclude}
        return obj

    if isinstance(data, list):
        sliced = [_filter_obj(item) for item in data[:max_items]]
        if len(data) > max_items:
            return {"items": sliced, "total_count": len(data), "truncated": True}
        return sliced
    if isinstance(data, dict):
        if "items" in data and isinstance(data["items"], list):
            return {
                **{k: v for k, v in data.items() if k != "items" and k not in exclude},
                "items": [_filter_obj(item) for item in data["items"][:max_items]],
            }
        return _filter_obj(data)
    return data


def _build_request_parts(
    base_url: str,
    path: str,
    parameters_schema: dict[str, Any],
    arguments: dict[str, Any],
) -> tuple[str, dict[str, Any], dict[str, str], dict[str, str], str, dict[str, Any]]:
    resolved_path = path
    query_params: dict[str, Any] = {}
    header_params: dict[str, str] = {}
    cookie_params: dict[str, str] = {}
    body_payload: dict[str, Any] = {}
    props = parameters_schema.get("properties") or {}
    content_type = str(parameters_schema.get("x_content_type") or "application/json")
    body_mode = "multipart" if content_type == "multipart/form-data" else "json"

    for key, val in arguments.items():
        placeholder = f"{{{key}}}"
        loc = str((props.get(key) or {}).get("in") or "").lower()
        if placeholder in resolved_path or loc == "path":
            resolved_path = resolved_path.replace(placeholder, quote(str(val), safe=""))
        elif loc == "query":
            query_params[key] = val
        elif loc == "header":
            header_params[key] = str(val)
        elif loc == "cookie":
            cookie_params[key] = str(val)
        elif loc == "multipart":
            body_mode = "multipart"
            body_payload[key] = val
        else:
            body_payload[key] = val

    full_url = f"{base_url.rstrip('/')}/{resolved_path.lstrip('/')}"
    return full_url, query_params, header_params, cookie_params, body_mode, body_payload


class CredentialResolutionError(RuntimeError):
    """Raised when configured outbound credentials are missing, mismatched, or undecryptable."""


async def _resolve_connection_auth(
    db: AsyncSession,
    connection: ApiConnection,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[dict[str, str], dict[str, Any]]:
    """Decrypt per-tenant credentials into outbound headers/query params (fail-closed if configured auth is missing)."""
    headers: dict[str, str] = {}
    query_auth: dict[str, Any] = {}
    auth_type = (connection.auth_type or "none").lower()
    if auth_type == "none":
        return headers, query_auth

    if not connection.vault_entry_id:
        raise CredentialResolutionError(f"Connection '{connection.name}' requires '{auth_type}' auth but has no vault_entry_id")

    vault = await db.get(SecretVaultEntry, connection.vault_entry_id)
    if vault is None or vault.tenant_id != connection.tenant_id:
        raise CredentialResolutionError(f"Vault entry missing or tenant mismatch for connection '{connection.name}'")

    secrets = decrypt_secret_dict(vault.encrypted_blob)
    auth_type = (connection.auth_type or "none").lower()
    if auth_type == "oauth2":
        token = await get_valid_oauth2_token(db, connection, vault, transport=transport)
        if token:
            headers["Authorization"] = f"Bearer {token}"
    elif auth_type == "bearer":
        token = secrets.get("token") or secrets.get("api_key") or ""
        if token:
            headers["Authorization"] = f"Bearer {token}"
    elif auth_type == "api_key":
        key_val = secrets.get("api_key") or secrets.get("token") or ""
        key_name = connection.auth_header_name or "X-API-Key"
        if key_val:
            if (connection.auth_in or "header") == "query":
                query_auth[key_name] = key_val
            else:
                headers[key_name] = key_val
    elif auth_type == "basic":
        user = secrets.get("username") or ""
        pw = secrets.get("password") or ""
        encoded = base64.b64encode(f"{user}:{pw}".encode()).decode("ascii")
        headers["Authorization"] = f"Basic {encoded}"
    return headers, query_auth


async def _log_execution(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID | None,
    conversation_id: UUID | None,
    tool: ApiTool,
    arguments: dict[str, Any],
    status: str,
    summary: str,
    latency_ms: int,
) -> None:
    log_allowlist = (tool.response_mapping_json or {}).get("log_fields")
    allow_set = set(log_allowlist) if isinstance(log_allowlist, list) and log_allowlist else None
    safe_args = redact_value(arguments, allowlist=allow_set)
    safe_summary = redact_text(summary, max_len=500)
    db.add(
        ToolExecution(
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            tool_id=tool.id,
            tool_name=tool.name,
            arguments_json=safe_args if isinstance(safe_args, dict) else {},
            status=status,
            response_summary=safe_summary,
            latency_ms=latency_ms,
        )
    )
    await db.commit()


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
    confirmed: bool = False,
    idempotency_key: str | None = None,
    caller_role: str = "operator",
    approval_payload_hash: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ToolRunResult:
    """Execute a registered API tool with policy, schema validation, auth injection, SSRF check, retries, idempotency, and audit log."""
    from app.core.telemetry import trace_span

    with trace_span(
        "tool.http_execute",
        tenant_id=tenant_id,
        attributes={"tool_name": tool.name, "method": tool.http_method, "sandbox": sandbox_mode},
    ):
        return await _execute_api_tool_impl(
            db,
            tenant_id=tenant_id,
            tool=tool,
            connection=connection,
            arguments=arguments,
            agent_id=agent_id,
            conversation_id=conversation_id,
            sandbox_mode=sandbox_mode,
            confirmed=confirmed,
            idempotency_key=idempotency_key,
            caller_role=caller_role,
            approval_payload_hash=approval_payload_hash,
            transport=transport,
        )


async def _execute_api_tool_impl(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    tool: ApiTool,
    connection: ApiConnection,
    arguments: dict[str, Any],
    agent_id: UUID | None = None,
    conversation_id: UUID | None = None,
    sandbox_mode: bool = False,
    confirmed: bool = False,
    idempotency_key: str | None = None,
    caller_role: str = "operator",
    approval_payload_hash: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ToolRunResult:
    from app.tools.policy import compute_approval_payload_hash, evaluate_tool_policy

    if not sandbox_mode:
        policy_decision = evaluate_tool_policy(
            http_method=tool.http_method,
            tool_name=tool.name,
            risk_level=tool.risk_level,
            requires_confirmation=tool.requires_confirmation,
            user_role=caller_role,
            approved=confirmed,
        )
        if not policy_decision.allowed and policy_decision.category in {"restricted", "rbac_denied"}:
            await _log_execution(
                db,
                tenant_id=tenant_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                tool=tool,
                arguments=arguments,
                status="blocked",
                summary=policy_decision.reason,
                latency_ms=0,
            )
            return ToolRunResult(
                status="blocked",
                http_status=None,
                data={"error": policy_decision.reason},
                latency_ms=0,
            )
    if not sandbox_mode and tool.status != "approved":
        await _log_execution(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            tool=tool,
            arguments=arguments,
            status="blocked",
            summary="Tool is not approved for production execution",
            latency_ms=0,
        )
        return ToolRunResult(
            status="blocked",
            http_status=None,
            data={"error": "Tool is not approved"},
            latency_ms=0,
        )

    if not sandbox_mode and tool.risk_level == "restricted":
        await _log_execution(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            tool=tool,
            arguments=arguments,
            status="blocked",
            summary="Tool is marked restricted and cannot be executed by public AI",
            latency_ms=0,
        )
        return ToolRunResult(
            status="blocked",
            http_status=None,
            data={"error": "Tool is restricted"},
            latency_ms=0,
        )

    if not sandbox_mode and not confirmed and requires_tool_confirmation(tool):
        expected_hash = compute_approval_payload_hash(tool.name, arguments)
        if approval_payload_hash != expected_hash:
            await _log_execution(
                db,
                tenant_id=tenant_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                tool=tool,
                arguments=arguments,
                status="confirmation_required",
                summary="Write/sensitive operation requires explicit confirmation",
                latency_ms=0,
            )
            return ToolRunResult(
                status="confirmation_required",
                http_status=None,
                data={
                    "confirmation_required": True,
                    "tool_name": tool.name,
                    "payload_hash": expected_hash,
                    "error": "Explicit confirmation required before executing write/sensitive API tool",
                },
                latency_ms=0,
            )

    validation_err = _validate_arguments(tool.parameters_schema, arguments)
    if validation_err:
        await _log_execution(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            tool=tool,
            arguments=arguments,
            status="validation_error",
            summary=validation_err,
            latency_ms=0,
        )
        return ToolRunResult(
            status="validation_error",
            http_status=422,
            data={"error": validation_err, "retryable": True},
            latency_ms=0,
        )

    full_url, query_params, header_params, cookie_params, body_mode, body_payload = _build_request_parts(
        connection.base_url, tool.path, tool.parameters_schema, arguments
    )

    try:
        full_url, pinned_ip, orig_host = resolve_and_pin_url(
            full_url, allow_private_network=connection.allow_private_network
        )
    except SSRFBlockedError as exc:
        from app.core.correlation import log_structured_error

        log_structured_error("ssrf_blocked", exc, tenant_id=str(tenant_id), tool_name=tool.name)
        await _log_execution(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            tool=tool,
            arguments=arguments,
            status="blocked",
            summary=redact_text(str(exc)),
            latency_ms=0,
        )
        return ToolRunResult(
            status="blocked",
            http_status=None,
            data={"error": str(exc)},
            latency_ms=0,
        )

    is_mutating = tool.http_method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
    computed_idem_key: str | None = None
    idem_record: ToolIdempotencyRecord | None = None
    req_hash = hashlib.sha256(json.dumps(arguments, sort_keys=True, default=str).encode()).hexdigest()

    if is_mutating and not sandbox_mode:
        if idempotency_key:
            computed_idem_key = f"{tenant_id}:{tool.id}:{idempotency_key}"
        elif conversation_id is not None:
            computed_idem_key = f"{tenant_id}:{conversation_id}:{tool.id}:{req_hash[:16]}"

        if computed_idem_key:
            existing_idem = (
                await db.execute(
                    select(ToolIdempotencyRecord).where(
                        ToolIdempotencyRecord.tenant_id == tenant_id,
                        ToolIdempotencyRecord.tool_id == tool.id,
                        ToolIdempotencyRecord.idempotency_key == computed_idem_key,
                    )
                )
            ).scalar_one_or_none()
            if existing_idem is not None:
                if existing_idem.request_hash != req_hash:
                    return ToolRunResult(
                        status="idempotency_conflict",
                        http_status=409,
                        data={"error": "Idempotency-Key reused with different request arguments"},
                        latency_ms=0,
                    )
                if existing_idem.status == "SUCCEEDED":
                    return ToolRunResult(
                        status="success",
                        http_status=existing_idem.http_status,
                        data=existing_idem.response_json,
                        latency_ms=0,
                    )
                if existing_idem.status == "RUNNING":
                    ref_ts = existing_idem.updated_at or existing_idem.created_at
                    if ref_ts is not None:
                        if ref_ts.tzinfo is None:
                            ref_ts = ref_ts.replace(tzinfo=UTC)
                        if (datetime.now(UTC) - ref_ts).total_seconds() > 120:
                            existing_idem.status = "UNKNOWN"
                            await db.commit()
                            return ToolRunResult(
                                status="unknown_timeout",
                                http_status=409,
                                data={"error": "Previous execution timed out or crashed (status=UNKNOWN); verify external state or use a new Idempotency-Key"},
                                latency_ms=0,
                            )
                    return ToolRunResult(
                        status="in_progress",
                        http_status=409,
                        data={"error": "Mutating request with this Idempotency-Key is already running"},
                        latency_ms=0,
                    )
                idem_record = existing_idem
                idem_record.status = "RUNNING"
                await db.commit()
            else:
                idem_record = ToolIdempotencyRecord(
                    tenant_id=tenant_id,
                    tool_id=tool.id,
                    idempotency_key=computed_idem_key,
                    request_hash=req_hash,
                    status="RUNNING",
                    expires_at=datetime.now(UTC) + timedelta(seconds=_IDEMPOTENCY_TTL_SEC),
                )
                db.add(idem_record)
                try:
                    await db.commit()
                except IntegrityError:
                    await db.rollback()
                    return ToolRunResult(
                        status="in_progress",
                        http_status=409,
                        data={"error": "Concurrent duplicate Idempotency-Key"},
                        latency_ms=0,
                    )

    try:
        auth_headers, auth_query = await _resolve_connection_auth(db, connection, transport=transport)
    except CredentialResolutionError as cred_exc:
        await _log_execution(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            tool=tool,
            arguments=arguments,
            status="error",
            summary=str(cred_exc),
            latency_ms=0,
        )
        return ToolRunResult(
            status="error",
            http_status=401,
            data={"error": str(cred_exc)},
            latency_ms=0,
        )
    if header_params:
        auth_headers = {**header_params, **auth_headers}
    if auth_query:
        query_params.update(auth_query)
    if computed_idem_key:
        auth_headers["Idempotency-Key"] = computed_idem_key

    started = time.perf_counter()
    last_exc: Exception | None = None
    resp: httpx.Response | None = None
    max_attempts = 3

    req_kwargs: dict[str, Any] = {
        "method": tool.http_method,
        "url": full_url,
        "headers": auth_headers or None,
        "params": query_params or None,
    }
    if tool.http_method.upper() != "GET" and body_payload:
        if body_mode == "multipart":
            files_part: dict[str, Any] = {}
            data_part: dict[str, Any] = {}
            props = (tool.parameters_schema or {}).get("properties") or {}
            for k, v in body_payload.items():
                if (props.get(k) or {}).get("format") == "binary":
                    raw_b = v.encode("utf-8") if isinstance(v, str) else v
                    files_part[k] = (f"{k}.bin", raw_b, "application/octet-stream")
                else:
                    data_part[k] = str(v)
            if files_part:
                req_kwargs["files"] = files_part
            if data_part:
                req_kwargs["data"] = data_part
        else:
            req_kwargs["json"] = body_payload

    # Pin resolved IP on both HTTP and HTTPS requests when no custom test transport is injected (prevents DNS rebinding/TOCTOU)
    if transport is None and pinned_ip and orig_host:
        from urllib.parse import urlparse, urlunparse

        p = urlparse(full_url)
        ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
        netloc = f"{ip_host}:{p.port}" if p.port else ip_host
        req_kwargs["url"] = urlunparse((p.scheme, netloc, p.path, p.params, p.query, p.fragment))
        auth_headers["Host"] = orig_host
        req_kwargs["headers"] = auth_headers
        if p.scheme == "https":
            req_kwargs["extensions"] = {"sni_hostname": orig_host}

    _HTTP_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=10.0, pool=5.0)
    for attempt in range(max_attempts):
        try:
            async with httpx.AsyncClient(
                timeout=_HTTP_TIMEOUT,
                follow_redirects=False,
                cookies=cookie_params or None,
                transport=transport,
            ) as client:
                resp = await client.request(**req_kwargs)
            if (not is_mutating or bool(computed_idem_key)) and resp.status_code in _RETRYABLE_STATUSES and attempt < max_attempts - 1:
                await asyncio.sleep(0.2 * (attempt + 1))
                continue
            break
        except httpx.RequestError as exc:
            last_exc = exc
            if is_mutating:
                # Never blindly retry a mutating call when the response may have been lost after execution
                break
            if attempt < max_attempts - 1:
                await asyncio.sleep(0.2 * (attempt + 1))
                continue

    latency_ms = int((time.perf_counter() - started) * 1000)

    if resp is None:
        err_msg = f"Outbound request failed: {redact_text(str(last_exc))}"
        if idem_record is not None:
            idem_record.status = "UNKNOWN"
            await db.commit()
        await _log_execution(
            db,
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            tool=tool,
            arguments=arguments,
            status="error",
            summary=err_msg,
            latency_ms=latency_ms,
        )
        return ToolRunResult(
            status="error",
            http_status=None,
            data={"error": err_msg, "retryable": True},
            latency_ms=latency_ms,
        )

    raw_text = resp.text[:MAX_RESPONSE_BYTES]
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        parsed = {"text": raw_text}

    exec_status = "success" if 200 <= resp.status_code < 400 else "error"
    if exec_status == "success":
        shaped = _shape_response(parsed, tool.response_mapping_json)
    else:
        shaped = {
            "error": parsed.get("detail") or parsed.get("error") or parsed.get("message") or raw_text[:300],
            "http_status": resp.status_code,
            "retryable": resp.status_code in _RETRYABLE_STATUSES,
        }

    await _log_execution(
        db,
        tenant_id=tenant_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        tool=tool,
        arguments=arguments,
        status=exec_status,
        summary=redact_summary(shaped, max_len=500),
        latency_ms=latency_ms,
    )
    result = ToolRunResult(
        status=exec_status,
        http_status=resp.status_code,
        data=shaped,
        latency_ms=latency_ms,
    )
    if idem_record is not None:
        idem_record.status = "SUCCEEDED" if exec_status == "success" else "FAILED"
        idem_record.http_status = resp.status_code
        idem_record.response_json = shaped if isinstance(shaped, (dict, list)) else {"value": shaped}
        await db.commit()
    return result


_HTTP_CIRCUIT_FAILS: dict[str, int] = {}


def is_http_circuit_open(connection_id: str, *, threshold: int = 5) -> bool:
    """Return True if an external API connection has exceeded consecutive failure threshold (Redis-backed when available)."""
    from app.core.redis_client import get_sync_redis

    sr = get_sync_redis()
    if sr is not None:
        try:
            val = sr.get(f"api:cb:{connection_id}")
            return int(val or 0) >= threshold
        except Exception:
            pass
    return _HTTP_CIRCUIT_FAILS.get(connection_id, 0) >= threshold


def record_http_circuit_outcome(connection_id: str, *, success: bool) -> int:
    """Reset failure counter on success or increment on failure (Redis-backed with in-process fallback)."""
    from app.core.redis_client import get_sync_redis

    sr = get_sync_redis()
    if sr is not None:
        try:
            key = f"api:cb:{connection_id}"
            if success:
                sr.delete(key)
                return 0
            count = int(sr.incr(key))
            sr.expire(key, 300)
            return count
        except Exception:
            pass
    if success:
        _HTTP_CIRCUIT_FAILS.pop(connection_id, None)
        return 0
    _HTTP_CIRCUIT_FAILS[connection_id] = _HTTP_CIRCUIT_FAILS.get(connection_id, 0) + 1
    return _HTTP_CIRCUIT_FAILS[connection_id]
