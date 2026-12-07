"""Smart, non-irritating post-chat rating & contextual feedback engine.

Zero hardcoded industry locks: prompts and quick-chips adapt dynamically to the
business name, agent role, customer's actual question, and conversation outcome.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.database.models import (
    Agent,
    AgentExecutionRun,
    Conversation,
    ConversationFeedback,
    CustomerProfile,
    Message,
    Tenant,
)
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_CLOSING_PATTERNS = (
    r"\b(thanks|thank you|thx|ty|tysm|appreciate it|got it|all set|that's all|thats all|done|bye|goodbye|see ya|great help|helpful|perfect|awesome|ok thanks|okay thanks)\b",
    r"\b(dhanyawad|dhanyavaad|shukriya|bahut accha|theek hai|thik hai|ho gaya|samajh gaya|samajh gayi|mil gaya|ok ji|bye ji)\b",
)

_MAJOR_ACTION_HINTS = (
    "book",
    "order",
    "pay",
    "confirm",
    "reserve",
    "schedule",
    "capture_lead",
    "lead",
    "ticket",
    "refund",
    "resolve",
    "quote",
    "demo",
)

_HINGLISH_HINTS = (
    "kya",
    "hai",
    "hain",
    "chahiye",
    "kitna",
    "kaise",
    "mera",
    "meri",
    "karna",
    "karo",
    "batao",
    "shukriya",
    "dhanyawad",
    "theek",
    "nahi",
    "haan",
)


class FeedbackPromptOut(BaseModel):
    conversation_id: str
    question: str
    chips: list[str] = Field(default_factory=list)
    topic_label: str = "general"
    language: str = "en"
    trigger_reason: str = "resolution"


def _detect_language(texts: list[str]) -> str:
    joined = " ".join(texts).lower()
    if re.search(r"[\u0900-\u097F]", joined):
        return "hi"
    tokens = set(re.findall(r"[a-z]+", joined))
    if len(tokens.intersection(_HINGLISH_HINTS)) >= 2:
        return "hinglish"
    return "en"


def _is_closing_message(text: str) -> bool:
    low = (text or "").strip().lower()
    if not low or "?" in low:
        return False
    return any(re.search(pat, low) for pat in _CLOSING_PATTERNS)


def _has_major_completed_action(actions_performed: list[dict[str, Any]] | None) -> bool:
    for act in actions_performed or []:
        name = str(act.get("tool") or act.get("name") or act.get("action") or "").lower()
        status = str(act.get("status") or "success").lower()
        if status in {"error", "failed", "blocked", "waiting_approval"}:
            continue
        if any(h in name for h in _MAJOR_ACTION_HINTS):
            return True
    return False


def build_session_summary(messages: list[Message], max_len: int = 180) -> str:
    """Create a concise 1-line summary of the customer's main question and outcome."""
    user_msgs = [m.content.strip() for m in messages if m.role == "user" and (m.content or "").strip()]
    if not user_msgs:
        return "New conversation"
    # Pick the most informative user turn (prefer first substantive question > 12 chars)
    primary = next((u for u in user_msgs if len(u) >= 12), user_msgs[0])
    primary = re.sub(r"\s+", " ", primary).strip()
    if len(primary) > max_len:
        primary = primary[: max_len - 1].rstrip() + "…"
    return primary


def _build_contextual_prompt_heuristic(
    *,
    business_name: str,
    agent_name: str,
    user_texts: list[str],
    assistant_texts: list[str],
    actions_performed: list[dict[str, Any]] | None,
) -> tuple[str, list[str], str, str]:
    """Generate a tailored feedback question & quick-chips from actual conversation context."""
    lang = _detect_language(user_texts)
    combined = " ".join(user_texts + assistant_texts).lower()
    action_names = " ".join(
        str(a.get("tool") or a.get("name") or "") for a in (actions_performed or [])
    ).lower()
    all_ctx = f"{combined} {action_names}"

    # Classify conversation intent dynamically (business-agnostic)
    if any(k in all_ctx for k in ("price", "pricing", "plan", "quote", "cost", "budget", "demo", "discount", "sales", "buy", "package", "kitna", "rate")):
        topic = "sales_pricing"
        if lang == "hinglish":
            question = f"{business_name} ki pricing aur options kya aapko clearly samajh aaye?"
            chips = ["Pricing clear thi", "Helpful guidance", "Custom quote chahiye", "Callback chahiye"]
        else:
            question = f"Was the pricing & options info from {business_name} clear for your needs?"
            chips = ["Clear pricing", "Helpful advisor", "Need custom quote", "Want a callback"]
    elif any(k in all_ctx for k in ("issue", "problem", "error", "broken", "refund", "cancel", "complaint", "not working", "failed", "delay", "dikkat", "help")):
        topic = "support_issue"
        if lang == "hinglish":
            question = f"Kya {agent_name} ne aapki problem solve kar di?"
            chips = ["Problem solve ho gayi", "Fast response", "Abhi bhi issue hai", "Human agent chahiye"]
        else:
            question = f"Did {agent_name} resolve your issue today?"
            chips = ["Issue solved fast", "Clear steps", "Still unresolved", "Need human agent"]
    elif any(k in all_ctx for k in ("book", "booking", "appointment", "reserve", "schedule", "order", "confirm", "payment", "slot", "ride", "table")):
        topic = "booking_order"
        if lang == "hinglish":
            question = f"{business_name} ke saath aapka booking/order experience kaisa raha?"
            chips = ["Quick & smooth", "Clear confirmation", "Confusing steps", "Details mismatch"]
        else:
            question = f"How smooth was your booking/request experience with {business_name}?"
            chips = ["Quick & easy", "Clear details", "Confusing steps", "Missing info"]
    else:
        topic = "general_help"
        if lang == "hinglish":
            question = f"Kya {business_name} ke assistant se aapko sahi jawab mila?"
            chips = ["Sahi jawab mila", "Fast & polite", "Thoda aur detail chahiye", "Jawab clear nahi tha"]
        else:
            question = f"Did {business_name}'s assistant answer your question clearly?"
            chips = ["Clear & accurate", "Fast & friendly", "Need more details", "Didn't answer fully"]

    return question, chips, topic, lang


async def evaluate_feedback_prompt(
    db: AsyncSession,
    *,
    tenant: Tenant,
    agent: Agent,
    conversation: Conversation,
    actions_performed: list[dict[str, Any]] | None = None,
    paused_for_human: bool = False,
    idle_trigger: bool = False,
) -> FeedbackPromptOut | None:
    """Decide whether to show a non-irritating contextual feedback card right now."""
    if paused_for_human:
        return None
    if conversation.feedback_state in {"submitted", "dismissed"}:
        return None
    if not idle_trigger and conversation.feedback_state == "prompted":
        return None

    # Never duplicate if a feedback record already exists for this session
    existing_fb = (
        await db.execute(
            select(ConversationFeedback.id).where(
                ConversationFeedback.conversation_id == conversation.id
            )
        )
    ).scalar_one_or_none()
    if existing_fb is not None:
        return None

    # Never interrupt an active paused workflow / clarification
    paused_dag = (
        await db.execute(
            select(AgentExecutionRun.id)
            .where(
                AgentExecutionRun.tenant_id == tenant.id,
                AgentExecutionRun.conversation_id == conversation.id,
                AgentExecutionRun.status.in_(["WAITING_INPUT", "WAITING_APPROVAL"]),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if paused_dag is not None:
        return None

    msgs = list(
        (
            await db.execute(
                select(Message)
                .where(Message.conversation_id == conversation.id, Message.tenant_id == tenant.id)
                .order_by(Message.created_at)
            )
        ).scalars().all()
    )
    user_msgs = [m for m in msgs if m.role == "user"]
    assistant_msgs = [m for m in msgs if m.role != "user"]
    if not user_msgs or not assistant_msgs:
        return None

    major_action = _has_major_completed_action(actions_performed)
    last_user_text = (user_msgs[-1].content or "").strip()
    last_assistant_text = (assistant_msgs[-1].content or "").strip()
    closing_cue = _is_closing_message(last_user_text)

    # Anti-fatigue: enforce 24-hour customer cooldown unless a major new transaction just completed
    if conversation.external_user_id and not major_action:
        cutoff = datetime.now(UTC) - timedelta(hours=24)
        recent_fb = (
            await db.execute(
                select(ConversationFeedback.id)
                .where(
                    ConversationFeedback.tenant_id == tenant.id,
                    ConversationFeedback.external_user_id == conversation.external_user_id,
                    ConversationFeedback.created_at >= cutoff,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if recent_fb is not None:
            return None

    # Completion signal check
    trigger_reason = ""
    if major_action:
        trigger_reason = "action_completed"
    elif closing_cue and len(user_msgs) >= 2:
        trigger_reason = "closing_cue"
    elif idle_trigger and len(user_msgs) >= 2 and not last_assistant_text.endswith("?"):
        trigger_reason = "idle_after_resolution"
    else:
        return None

    # Suppress if assistant just asked a clarifying question (except explicit closing cue)
    if last_assistant_text.endswith("?") and trigger_reason != "closing_cue":
        return None

    user_texts = [m.content or "" for m in user_msgs[-4:]]
    assistant_texts = [m.content or "" for m in assistant_msgs[-3:]]
    question, chips, topic_label, lang = _build_contextual_prompt_heuristic(
        business_name=tenant.name,
        agent_name=agent.name,
        user_texts=user_texts,
        assistant_texts=assistant_texts,
        actions_performed=actions_performed,
    )

    # Mark conversation as prompted once + refresh summary
    conversation.feedback_state = "prompted"
    if not conversation.session_summary:
        conversation.session_summary = build_session_summary(msgs)
    await db.commit()

    return FeedbackPromptOut(
        conversation_id=str(conversation.id),
        question=question,
        chips=chips,
        topic_label=topic_label,
        language=lang,
        trigger_reason=trigger_reason,
    )


async def submit_conversation_feedback(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    conversation: Conversation,
    rating: int | None = None,
    selected_tags: list[str] | None = None,
    comment: str = "",
    dismissed: bool = False,
    prompt_question: str = "",
    topic_label: str = "general",
) -> ConversationFeedback:
    """Save or update a customer's contextual post-chat feedback for a session."""
    msgs = list(
        (
            await db.execute(
                select(Message)
                .where(Message.conversation_id == conversation.id, Message.tenant_id == tenant_id)
                .order_by(Message.created_at)
            )
        ).scalars().all()
    )
    summary = conversation.session_summary or build_session_summary(msgs)

    profile_id: UUID | None = None
    if conversation.external_user_id:
        profile_id = (
            await db.execute(
                select(CustomerProfile.id).where(
                    CustomerProfile.tenant_id == tenant_id,
                    CustomerProfile.external_user_id == conversation.external_user_id,
                )
            )
        ).scalar_one_or_none()

    if dismissed or rating is None:
        sentiment = "neutral"
    elif rating >= 4:
        sentiment = "positive"
    elif rating == 3:
        sentiment = "neutral"
    else:
        sentiment = "negative"

    existing = (
        await db.execute(
            select(ConversationFeedback).where(
                ConversationFeedback.conversation_id == conversation.id,
                ConversationFeedback.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()

    clean_tags = [str(t).strip()[:80] for t in (selected_tags or []) if str(t).strip()][:6]
    clean_comment = (comment or "").strip()[:1000]

    if existing is not None:
        existing.rating = None if dismissed else rating
        existing.dismissed = bool(dismissed)
        existing.selected_tags_json = clean_tags
        existing.comment = clean_comment
        existing.sentiment = sentiment
        if prompt_question:
            existing.prompt_question = prompt_question[:300]
        if topic_label:
            existing.topic_label = topic_label[:64]
        existing.conversation_summary = summary
        fb = existing
    else:
        fb = ConversationFeedback(
            tenant_id=tenant_id,
            agent_id=agent_id,
            conversation_id=conversation.id,
            customer_profile_id=profile_id,
            external_user_id=conversation.external_user_id,
            rating=None if dismissed else rating,
            dismissed=bool(dismissed),
            prompt_question=(prompt_question or "")[:300],
            selected_tags_json=clean_tags,
            comment=clean_comment,
            topic_label=(topic_label or "general")[:64],
            sentiment=sentiment,
            conversation_summary=summary,
        )
        db.add(fb)

    conversation.feedback_state = "dismissed" if dismissed else "submitted"
    conversation.session_summary = summary
    if conversation.ended_at is None:
        conversation.ended_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(fb)
    return fb


async def get_customer_session_journey(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    external_user_id: str,
) -> dict[str, Any]:
    """Return every session (oldest->newest numbered, returned newest-first) for a returning customer."""
    convs = list(
        (
            await db.execute(
                select(Conversation)
                .where(
                    Conversation.tenant_id == tenant_id,
                    Conversation.external_user_id == external_user_id,
                )
                .order_by(desc(Conversation.created_at))
            )
        ).scalars().all()
    )
    if not convs:
        return {
            "external_user_id": external_user_id,
            "customer_name": external_user_id,
            "total_sessions": 0,
            "average_rating": None,
            "sessions": [],
        }

    conv_ids = [c.id for c in convs]
    agent_ids = list({c.agent_id for c in convs})

    agents_map = {
        a.id: a
        for a in (await db.execute(select(Agent).where(Agent.id.in_(agent_ids)))).scalars().all()
    }
    fb_map = {
        f.conversation_id: f
        for f in (
            await db.execute(
                select(ConversationFeedback).where(
                    ConversationFeedback.tenant_id == tenant_id,
                    ConversationFeedback.conversation_id.in_(conv_ids),
                )
            )
        ).scalars().all()
    }
    msg_counts = dict(
        (
            await db.execute(
                select(Message.conversation_id, func.count(Message.id))
                .where(Message.tenant_id == tenant_id, Message.conversation_id.in_(conv_ids))
                .group_by(Message.conversation_id)
            )
        ).all()
    )
    profile = (
        await db.execute(
            select(CustomerProfile).where(
                CustomerProfile.tenant_id == tenant_id,
                CustomerProfile.external_user_id == external_user_id,
            )
        )
    ).scalar_one_or_none()

    ratings = [f.rating for f in fb_map.values() if f.rating is not None]
    avg_rating = round(sum(ratings) / len(ratings), 2) if ratings else None

    sessions_out = []
    total = len(convs)
    for idx, c in enumerate(convs):
        fb = fb_map.get(c.id)
        ag = agents_map.get(c.agent_id)
        sess_num = c.session_number if c.session_number and c.session_number > 1 else (total - idx)
        sessions_out.append(
            {
                "conversation_id": str(c.id),
                "session_number": sess_num,
                "agent_id": str(c.agent_id),
                "agent_name": ag.name if ag else "Agent",
                "channel": c.channel,
                "status": c.status,
                "session_summary": c.session_summary or (fb.conversation_summary if fb else "") or c.title or "Chat session",
                "message_count": int(msg_counts.get(c.id, 0)),
                "feedback_state": c.feedback_state,
                "feedback": (
                    {
                        "rating": fb.rating,
                        "dismissed": fb.dismissed,
                        "prompt_question": fb.prompt_question,
                        "selected_tags": fb.selected_tags_json or [],
                        "comment": fb.comment,
                        "topic_label": fb.topic_label,
                        "sentiment": fb.sentiment,
                        "created_at": fb.created_at.isoformat(),
                    }
                    if fb
                    else None
                ),
                "created_at": c.created_at.isoformat(),
                "updated_at": c.updated_at.isoformat(),
            }
        )

    return {
        "external_user_id": external_user_id,
        "customer_name": (profile.display_name if profile and profile.display_name else external_user_id),
        "phone": profile.phone if profile else None,
        "email": profile.email if profile else None,
        "total_sessions": total,
        "average_rating": avg_rating,
        "sessions": sessions_out,
    }


async def get_feedback_analytics(db: AsyncSession, *, tenant_id: UUID) -> dict[str, Any]:
    """Compute tenant-wide CSAT, rating distribution, contextual feedback themes, and per-agent scores."""
    rows = list(
        (
            await db.execute(
                select(ConversationFeedback)
                .where(ConversationFeedback.tenant_id == tenant_id)
                .order_by(desc(ConversationFeedback.created_at))
            )
        ).scalars().all()
    )
    rated = [r for r in rows if r.rating is not None and not r.dismissed]
    dismissed_count = sum(1 for r in rows if r.dismissed)
    total_responses = len(rated)
    avg_rating = round(sum(r.rating or 0 for r in rated) / total_responses, 2) if total_responses else None

    dist = {str(i): 0 for i in range(1, 6)}
    sentiment = {"positive": 0, "neutral": 0, "negative": 0}
    tag_counts: dict[str, int] = {}
    agent_buckets: dict[UUID, list[int]] = {}

    for r in rated:
        dist[str(r.rating)] = dist.get(str(r.rating), 0) + 1
        sentiment[r.sentiment] = sentiment.get(r.sentiment, 0) + 1
        for t in r.selected_tags_json or []:
            tag_counts[t] = tag_counts.get(t, 0) + 1
        agent_buckets.setdefault(r.agent_id, []).append(r.rating or 0)

    top_tags = [
        {"tag": tag, "count": cnt}
        for tag, cnt in sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)[:8]
    ]

    agent_ids = list(agent_buckets.keys())
    agents_map = (
        {
            a.id: a.name
            for a in (await db.execute(select(Agent).where(Agent.id.in_(agent_ids)))).scalars().all()
        }
        if agent_ids
        else {}
    )
    per_agent = [
        {
            "agent_id": str(aid),
            "agent_name": agents_map.get(aid, "Agent"),
            "responses": len(scores),
            "average_rating": round(sum(scores) / len(scores), 2),
        }
        for aid, scores in agent_buckets.items()
    ]
    per_agent.sort(key=lambda x: x["responses"], reverse=True)

    low_ratings = [
        {
            "conversation_id": str(r.conversation_id),
            "external_user_id": r.external_user_id,
            "rating": r.rating,
            "selected_tags": r.selected_tags_json or [],
            "comment": r.comment,
            "topic_label": r.topic_label,
            "summary": r.conversation_summary,
            "created_at": r.created_at.isoformat(),
        }
        for r in rated
        if (r.rating or 0) <= 2
    ][:10]

    return {
        "total_responses": total_responses,
        "dismissed_count": dismissed_count,
        "average_rating": avg_rating,
        "distribution": dist,
        "sentiment": sentiment,
        "top_tags": top_tags,
        "per_agent": per_agent,
        "recent_low_ratings": low_ratings,
    }
