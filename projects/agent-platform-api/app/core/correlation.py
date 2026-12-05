from contextvars import ContextVar, Token
from uuid import uuid4

_correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="")


def get_correlation_id() -> str:
    """Return the active request/workflow correlation ID (or empty string)."""
    return _correlation_id_var.get()


def set_correlation_id(correlation_id: str) -> Token[str]:
    """Bind a correlation ID into the current async context."""
    return _correlation_id_var.set(correlation_id)


def reset_correlation_id(token: Token[str]) -> None:
    """Restore the previous correlation ID context."""
    _correlation_id_var.reset(token)


def ensure_correlation_id(incoming: str | None = None) -> str:
    """Return `incoming` if non-empty, else the active correlation ID, else a new ID."""
    cid = (incoming or "").strip() or _correlation_id_var.get()
    if not cid:
        cid = f"cid_{uuid4().hex[:16]}"
        _correlation_id_var.set(cid)
    return cid


def log_structured_error(component: str, error: Exception | str, **context: object) -> dict[str, object]:
    """Emit redacted structured JSON error log entry with active correlation ID."""
    import json
    import logging

    from app.core.redaction import redact_text, redact_value

    safe_context = redact_value(dict(context))
    payload: dict[str, object] = {
        "level": "ERROR",
        "component": component,
        "correlation_id": get_correlation_id(),
        "error": redact_text(str(error)),
        **(safe_context if isinstance(safe_context, dict) else {}),
    }
    logging.getLogger("agentos").error(json.dumps(payload, default=str))
    return payload
