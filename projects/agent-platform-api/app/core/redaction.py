import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

REDACTED_MASK = "***REDACTED***"

SENSITIVE_KEY_NAMES = {
    "authorization",
    "proxy-authorization",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "api_key",
    "apikey",
    "x-api-key",
    "secret",
    "client_secret",
    "app_secret",
    "webhook_secret",
    "password",
    "passwd",
    "pwd",
    "otp",
    "pin",
    "cvv",
    "cvc",
    "card_number",
    "pan",
    "aadhaar",
    "ssn",
    "bearer",
    "cookie",
    "set-cookie",
    "private_key",
}

_SENSITIVE_SUBSTRINGS = ("token", "secret", "password", "passwd", "api_key", "apikey", "cvv", "cookie")

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", re.IGNORECASE)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_API_KEY_RE = re.compile(r"\b(?:sk|gsk|pk|rk|xoxb|xoxp)-[A-Za-z0-9_\-]{10,}\b")
_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,16}\b")


def _is_sensitive_key(key: str) -> bool:
    low = key.strip().lower()
    if low in SENSITIVE_KEY_NAMES:
        return True
    return any(sub in low for sub in _SENSITIVE_SUBSTRINGS)


def redact_text(text: str, *, max_len: int = 500) -> str:
    """Mask inline Bearer tokens, JWTs, API keys, and card numbers in raw text."""
    if not text:
        return ""
    masked = _BEARER_RE.sub(rf"\1{REDACTED_MASK}", text)
    masked = _JWT_RE.sub(REDACTED_MASK, masked)
    masked = _API_KEY_RE.sub(REDACTED_MASK, masked)
    masked = _CARD_RE.sub(REDACTED_MASK, masked)
    return masked[:max_len]


def redact_value(val: Any, *, allowlist: set[str] | None = None, depth: int = 0) -> Any:
    """Recursively redact sensitive keys, PII, and inline secrets in nested dicts/lists."""
    if depth > 12:
        return REDACTED_MASK
    if isinstance(val, dict):
        out: dict[str, Any] = {}
        for k, v in val.items():
            k_str = str(k)
            if k_str.startswith("_"):
                continue
            if allowlist is not None and depth == 0 and k_str not in allowlist:
                continue
            if _is_sensitive_key(k_str):
                out[k_str] = REDACTED_MASK
            else:
                out[k_str] = redact_value(v, allowlist=None, depth=depth + 1)
        return out
    if isinstance(val, list):
        return [redact_value(item, allowlist=None, depth=depth + 1) for item in val[:50]]
    if isinstance(val, str):
        return redact_text(val, max_len=2000)
    return val


def redact_summary(obj: Any, *, max_len: int = 500) -> str:
    """Produce a redacted JSON/text summary safe for database logs and Run Replay."""
    cleaned = redact_value(obj)
    if isinstance(cleaned, (dict, list)):
        return json.dumps(cleaned, default=str)[:max_len]
    return redact_text(str(cleaned), max_len=max_len)


async def prune_old_execution_logs(
    db: AsyncSession,
    *,
    retention_days: int = 30,
) -> dict[str, int]:
    """Delete ToolExecution, McpExecutionLog, ApiRequestLog, and VoiceCallEvent older than retention_days."""
    from app.database.models import ApiRequestLog, McpExecutionLog, ToolExecution, VoiceCallEvent

    cutoff = datetime.now(UTC) - timedelta(days=max(1, retention_days))
    t_res = await db.execute(delete(ToolExecution).where(ToolExecution.created_at < cutoff))
    m_res = await db.execute(delete(McpExecutionLog).where(McpExecutionLog.created_at < cutoff))
    a_res = await db.execute(delete(ApiRequestLog).where(ApiRequestLog.created_at < cutoff))
    v_res = await db.execute(delete(VoiceCallEvent).where(VoiceCallEvent.created_at < cutoff))
    await db.commit()
    return {
        "tool_executions_deleted": t_res.rowcount or 0,
        "mcp_logs_deleted": m_res.rowcount or 0,
        "api_request_logs_deleted": a_res.rowcount or 0,
        "voice_call_events_deleted": v_res.rowcount or 0,
    }
