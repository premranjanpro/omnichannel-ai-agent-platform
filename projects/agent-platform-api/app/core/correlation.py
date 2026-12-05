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
