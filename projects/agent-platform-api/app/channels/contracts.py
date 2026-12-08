"""Common Channel Layer Contracts and Adapter Registry.

Normalizes inbound/outbound channel messages and routes execution through the
platform's Agent Runtime contract (`dispatch_agent_turn`), keeping channels
independent of Agent reasoning, Workflow execution, and Tool implementations.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.orchestration.contracts import CanonicalMessage, CanonicalResponse
from app.orchestration.interfaces import dispatch_agent_turn
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class ChannelInboundEvent:
    """Normalized inbound event produced by any channel adapter."""

    tenant_id: UUID
    agent_id: UUID
    channel: str
    text: str
    external_user_id: str | None = None
    conversation_id: UUID | None = None
    reply_to_message_id: UUID | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class ChannelAdapter(ABC):
    """Contract implemented by each communication channel (Web Chat, WhatsApp, Voice, Email, etc.)."""

    channel_name: str

    def to_canonical_message(self, event: ChannelInboundEvent) -> CanonicalMessage:
        """Convert a normalized inbound event into the Agent Runtime's CanonicalMessage."""
        return CanonicalMessage(
            tenant_id=event.tenant_id,
            agent_id=event.agent_id,
            text=event.text,
            channel=self.channel_name,
            external_user_id=event.external_user_id,
            conversation_id=event.conversation_id,
            reply_to_message_id=event.reply_to_message_id,
            metadata=dict(event.metadata or {}),
        )

    @abstractmethod
    def format_outbound(self, response: CanonicalResponse) -> dict[str, Any]:
        """Convert a CanonicalResponse into the channel-specific outbound payload."""

    async def handle_turn(
        self,
        db: AsyncSession,
        event: ChannelInboundEvent,
        *,
        engine_name: str | None = None,
    ) -> tuple[CanonicalResponse, dict[str, Any]]:
        """Execute a channel turn via the registered Agent Runtime contract."""
        msg = self.to_canonical_message(event)
        res = await dispatch_agent_turn(db, msg, engine_name=engine_name)
        return res, self.format_outbound(res)


class DefaultChannelAdapter(ChannelAdapter):
    """Generic channel adapter suitable for Web Chat, WhatsApp, API, or custom channels."""

    def __init__(self, channel_name: str) -> None:
        self.channel_name = channel_name

    def format_outbound(self, response: CanonicalResponse) -> dict[str, Any]:
        return {
            "channel": self.channel_name,
            "conversation_id": str(response.conversation_id),
            "message_id": str(response.message_id),
            "reply": response.reply,
            "provider": response.provider,
            "model": response.model,
            "paused_for_human": response.paused_for_human,
            "citations": response.citations,
            "actions_performed": response.actions_performed,
            "flow_state": response.flow_state,
        }


_CHANNEL_ADAPTERS: dict[str, ChannelAdapter] = {
    "web_public": DefaultChannelAdapter("web_public"),
    "whatsapp": DefaultChannelAdapter("whatsapp"),
    "voice": DefaultChannelAdapter("voice"),
    "api": DefaultChannelAdapter("api"),
}


def register_channel_adapter(adapter: ChannelAdapter) -> None:
    _CHANNEL_ADAPTERS[adapter.channel_name.strip().lower()] = adapter


def get_channel_adapter(channel_name: str) -> ChannelAdapter | None:
    return _CHANNEL_ADAPTERS.get(channel_name.strip().lower())


def list_channel_adapters() -> list[str]:
    return sorted(_CHANNEL_ADAPTERS.keys())


# ---------------------------------------------------------------------------
# Pluggable Channel UI Card Builders (avoids hardcoding plugin IDs in routers)
# ---------------------------------------------------------------------------
UICardBuilder = Callable[[dict[str, Any]], dict[str, Any] | None]
_UI_CARD_BUILDERS: list[UICardBuilder] = []


def register_ui_card_builder(builder: UICardBuilder) -> None:
    if builder not in _UI_CARD_BUILDERS:
        _UI_CARD_BUILDERS.append(builder)


def build_ui_cards(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for act in actions:
        for builder in _UI_CARD_BUILDERS:
            card = builder(act)
            if card is not None:
                cards.append(card)
                break
    return cards


def _calendar_card_builder(act: dict[str, Any]) -> dict[str, Any] | None:
    res = act.get("result") or {}
    if act.get("plugin_id") == "google-calendar" and isinstance(res, dict) and res.get("event_id"):
        return {
            "type": "calendar_event",
            "title": res.get("summary") or f"Calendar ({act.get('tool_name')})",
            "status": res.get("status", "confirmed"),
            "event_id": res.get("event_id"),
            "link": res.get("html_link"),
        }
    return None


def _payment_card_builder(act: dict[str, Any]) -> dict[str, Any] | None:
    res = act.get("result") or {}
    if act.get("plugin_id") == "razorpay-payments" and isinstance(res, dict) and res.get("short_url"):
        return {
            "type": "payment_link",
            "title": f"Pay INR {res.get('amount_inr')}",
            "status": res.get("status", "created"),
            "link": res.get("short_url"),
        }
    return None


def _quotation_card_builder(act: dict[str, Any]) -> dict[str, Any] | None:
    res = act.get("result") or {}
    if isinstance(res, dict) and res.get("quote_number"):
        return {
            "type": "quotation",
            "title": f"Quote {res.get('quote_number')} (INR {int(res.get('total_minor', 0)) / 100.0:,.2f})",
            "status": str(res.get("status", "quoted")),
            "link": res.get("payment_url") or "",
            "pdf_url": res.get("pdf_url") or "",
        }
    return None


def _invoice_card_builder(act: dict[str, Any]) -> dict[str, Any] | None:
    res = act.get("result") or {}
    if isinstance(res, dict) and res.get("invoice_number"):
        return {
            "type": "invoice",
            "title": f"Invoice {res.get('invoice_number')}",
            "status": str(res.get("status", "paid")),
            "pdf_url": res.get("pdf_url") or "",
        }
    return None


for _b in (_calendar_card_builder, _payment_card_builder, _quotation_card_builder, _invoice_card_builder):
    register_ui_card_builder(_b)
