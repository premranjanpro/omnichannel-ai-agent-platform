"""Provider- and channel-agnostic Agent Runtime message/response contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID


@dataclass
class CanonicalMessage:
    tenant_id: UUID
    agent_id: UUID
    text: str
    channel: str = "api"
    external_user_id: str | None = None
    conversation_id: UUID | None = None
    reply_to_message_id: UUID | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class CanonicalResponse:
    conversation_id: UUID
    message_id: UUID
    reply: str
    channel: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    citations: list[dict[str, Any]] = field(default_factory=list)
    actions_performed: list[dict[str, Any]] = field(default_factory=list)
    paused_for_human: bool = False
    cache_hit: bool = False
    blocked_by_guardrail: bool = False
    rag_confidence: float = 0.0
    rag_low_confidence: bool = False
    flow_state: dict[str, Any] = field(default_factory=dict)


class QuotaExceededError(ValueError):
    """Raised when a tenant exceeds its configured token quota."""
