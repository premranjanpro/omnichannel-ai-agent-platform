import re
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.core.redaction import redact_value

_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$", re.IGNORECASE)

_trace_id_var: ContextVar[str] = ContextVar("otel_trace_id", default="")
_span_id_var: ContextVar[str] = ContextVar("otel_span_id", default="")
_tenant_id_var: ContextVar[str] = ContextVar("otel_tenant_id", default="")

_SPAN_BUFFER: deque[dict[str, Any]] = deque(maxlen=1000)


def parse_traceparent(header_val: str | None) -> tuple[str, str | None]:
    """Parse W3C `traceparent` header or return a freshly generated 128-bit trace_id."""
    if header_val:
        m = _TRACEPARENT_RE.match(header_val.strip())
        if m and m.group(1) != ("0" * 32) and m.group(2) != ("0" * 16):
            return m.group(1).lower(), m.group(2).lower()
    return uuid4().hex, None


def format_traceparent(trace_id: str, span_id: str) -> str:
    return f"00-{trace_id}-{span_id}-01"


def current_trace_ids() -> tuple[str, str]:
    return _trace_id_var.get(), _span_id_var.get()


def bind_trace_tenant(tenant_id: UUID | str | None) -> None:
    if tenant_id:
        _tenant_id_var.set(str(tenant_id))


@contextmanager
def trace_span(
    name: str,
    *,
    incoming_traceparent: str | None = None,
    tenant_id: UUID | str | None = None,
    attributes: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """Record a W3C TraceContext / OpenTelemetry-compatible span across async execution."""
    active_trace_id = _trace_id_var.get()
    parent_span_id: str | None = _span_id_var.get() or None

    if incoming_traceparent or not active_trace_id:
        parsed_trace, parsed_parent = parse_traceparent(incoming_traceparent)
        trace_id = active_trace_id or parsed_trace
        if parsed_parent and not parent_span_id:
            parent_span_id = parsed_parent
    else:
        trace_id = active_trace_id

    span_id = uuid4().hex[:16]
    effective_tenant = str(tenant_id) if tenant_id else _tenant_id_var.get()

    tok_trace = _trace_id_var.set(trace_id)
    tok_span = _span_id_var.set(span_id)
    tok_tenant = _tenant_id_var.set(effective_tenant) if tenant_id else None

    safe_attrs = redact_value(dict(attributes or {}))
    span_info: dict[str, Any] = {
        "trace_id": trace_id,
        "span_id": span_id,
        "parent_span_id": parent_span_id,
        "traceparent": format_traceparent(trace_id, span_id),
        "name": name,
        "tenant_id": effective_tenant or None,
        "status": "ok",
        "started_at": datetime.now(UTC).isoformat(),
        "duration_ms": 0,
        "attributes": safe_attrs if isinstance(safe_attrs, dict) else {},
    }

    otel_cm = None
    try:
        from opentelemetry import trace as otel_trace  # type: ignore[import-not-found]

        tracer = otel_trace.get_tracer("agentos.platform")
        otel_cm = tracer.start_as_current_span(name)
        otel_span = otel_cm.__enter__()
        for k, v in (span_info["attributes"] or {}).items():
            otel_span.set_attribute(str(k), str(v))
    except Exception:
        otel_cm = None

    t0 = time.perf_counter()
    try:
        yield span_info
    except Exception as exc:
        span_info["status"] = "error"
        span_info["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        raise
    finally:
        span_info["duration_ms"] = max(0, int((time.perf_counter() - t0) * 1000))
        if otel_cm is not None:
            try:
                otel_cm.__exit__(None, None, None)
            except Exception:
                pass
        _SPAN_BUFFER.append(span_info)
        _trace_id_var.reset(tok_trace)
        _span_id_var.reset(tok_span)
        if tok_tenant is not None:
            _tenant_id_var.reset(tok_tenant)


def get_recent_traces(
    *,
    tenant_id: UUID | str,
    trace_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Return recent distributed trace groups and child spans strictly scoped to `tenant_id`."""
    tid_str = str(tenant_id)
    spans = [
        s
        for s in reversed(_SPAN_BUFFER)
        if s.get("tenant_id") == tid_str and (not trace_id or s.get("trace_id") == trace_id)
    ]
    return spans[: max(1, min(limit, 200))]
