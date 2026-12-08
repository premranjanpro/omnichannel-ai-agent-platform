import json
import time
from collections.abc import AsyncIterator
from datetime import datetime
from uuid import UUID

from app.auth.deps import AuthContext, require_tenant
from app.database.models import (
    Agent,
    AgentKnowledgeBase,
    AgentTool,
    ApiConnection,
    ApiTool,
    Conversation,
    Message,
)
from app.database.session import get_db
from app.llm.base import ChatMessage
from app.llm.factory import get_llm_provider
from app.rag.retriever import hybrid_search
from app.realtime.ws_manager import realtime_hub
from app.tools.executor import execute_api_tool
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", tags=["chat-and-logs"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=16000)
    conversation_id: UUID | None = None
    channel: str = Field(default="api", max_length=32)
    external_user_id: str | None = Field(default=None, max_length=255)
    stream: bool = False
    tool_call: dict | None = None


class CitationOut(BaseModel):
    filename: str
    page_number: int
    score: float
    excerpt: str


class ToolCallOut(BaseModel):
    tool_name: str
    status: str
    data: dict | list | str | None = None


class ChatResponse(BaseModel):
    conversation_id: UUID
    message_id: UUID
    reply: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    citations: list[CitationOut] = []
    tool_calls: list[ToolCallOut] = []


class FeedbackBadgeOut(BaseModel):
    rating: int | None = None
    dismissed: bool = False
    prompt_question: str = ""
    selected_tags: list[str] = []
    comment: str = ""
    topic_label: str = "general"
    sentiment: str = "neutral"


class ConversationOut(BaseModel):
    id: UUID
    agent_id: UUID
    agent_name: str = ""
    channel: str
    external_user_id: str | None
    customer_name: str = ""
    title: str | None
    status: str
    session_number: int = 1
    session_summary: str = ""
    customer_session_count: int = 1
    feedback_state: str = "none"
    feedback: FeedbackBadgeOut | None = None
    created_at: datetime


class MessageOut(BaseModel):
    id: UUID
    role: str
    content: str
    provider: str | None
    model: str | None
    input_tokens: int
    output_tokens: int
    latency_ms: int
    reply_to_message_id: UUID | None = None
    metadata_json: dict | None = None
    created_at: datetime


async def _load_agent_and_conversation(
    *,
    db: AsyncSession,
    tenant_id: UUID,
    agent_id: UUID,
    body: ChatRequest,
) -> tuple[Agent, Conversation, list[ChatMessage], list[CitationOut], list[ToolCallOut]]:
    agent_res = await db.execute(
        select(Agent).where(Agent.id == agent_id, Agent.tenant_id == tenant_id)
    )
    agent = agent_res.scalar_one_or_none()
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    if agent.status != "active":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Agent is paused")

    if body.conversation_id is not None:
        conv_res = await db.execute(
            select(Conversation).where(
                Conversation.id == body.conversation_id,
                Conversation.tenant_id == tenant_id,
                Conversation.agent_id == agent.id,
            )
        )
        conversation = conv_res.scalar_one_or_none()
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found"
            )
    else:
        conversation = Conversation(
            tenant_id=tenant_id,
            agent_id=agent.id,
            channel=body.channel,
            external_user_id=body.external_user_id,
            title=body.message[:80],
            status="ai_active",
        )
        db.add(conversation)
        await db.flush()

    history_res = await db.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.tenant_id == tenant_id,
            Message.content != "__working_memory__",
        )
        .order_by(Message.created_at)
    )
    history = history_res.scalars().all()

    llm_messages = [ChatMessage(role="system", content=agent.system_prompt)]

    # Attach hybrid RAG context if agent has linked knowledge bases
    kb_res = await db.execute(
        select(AgentKnowledgeBase.knowledge_base_id).where(
            AgentKnowledgeBase.agent_id == agent.id,
            AgentKnowledgeBase.tenant_id == tenant_id,
        )
    )
    kb_ids = list(kb_res.scalars().all())
    citations: list[CitationOut] = []
    if kb_ids:
        hits = await hybrid_search(
            db,
            tenant_id=tenant_id,
            knowledge_base_ids=kb_ids,
            query=body.message,
            top_k=4,
        )
        if hits:
            context_blocks = [
                f"[Source: {h.filename}, Page {h.page_number}] {h.content}" for h in hits
            ]
            llm_messages.append(
                ChatMessage(
                    role="system",
                    content=(
                        "Use the following retrieved knowledge base excerpts to answer accurately. "
                        "If the answer is not in the excerpts, clearly say you do not have that "
                        "information.\n\n" + "\n\n".join(context_blocks)
                    ),
                )
            )
            citations = [
                CitationOut(
                    filename=h.filename,
                    page_number=h.page_number,
                    score=h.hybrid_score,
                    excerpt=h.content[:220],
                )
                for h in hits
            ]

    for msg in history:
        llm_messages.append(ChatMessage(role=msg.role, content=msg.content))
    llm_messages.append(ChatMessage(role="user", content=body.message))

    user_msg = Message(
        tenant_id=tenant_id,
        conversation_id=conversation.id,
        role="user",
        content=body.message,
    )
    db.add(user_msg)
    await db.commit()
    await db.refresh(conversation)

    # Execute approved attached tool if requested
    tool_calls_out: list[ToolCallOut] = []
    if body.tool_call and body.tool_call.get("name"):
        requested_name = str(body.tool_call["name"])
        requested_args = body.tool_call.get("arguments") or {}
        t_res = await db.execute(
            select(ApiTool, ApiConnection)
            .join(AgentTool, AgentTool.tool_id == ApiTool.id)
            .join(ApiConnection, ApiConnection.id == ApiTool.connection_id)
            .where(
                AgentTool.agent_id == agent.id,
                ApiTool.tenant_id == tenant_id,
                ApiTool.name == requested_name,
                ApiTool.status == "approved",
            )
        )
        t_row = t_res.first()
        if t_row is not None:
            api_tool, api_conn = t_row
            run = await execute_api_tool(
                db,
                tenant_id=tenant_id,
                tool=api_tool,
                connection=api_conn,
                arguments=requested_args,
                agent_id=agent.id,
                conversation_id=conversation.id,
            )
            tool_calls_out.append(
                ToolCallOut(tool_name=api_tool.name, status=run.status, data=run.data)
            )
            llm_messages.append(
                ChatMessage(
                    role="system",
                    content=f"Tool '{api_tool.name}' returned: {json.dumps(run.data)}",
                )
            )

    return agent, conversation, llm_messages, citations, tool_calls_out


@router.post("/agents/{agent_id}/chat", response_model=ChatResponse)
async def chat_with_agent(
    agent_id: UUID,
    body: ChatRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
):
    """Send a message to a tenant agent (supports REST JSON and SSE streaming)."""
    assert auth.tenant is not None
    tenant_id = auth.tenant.id
    agent, conversation, llm_messages, citations, tool_calls_out = await _load_agent_and_conversation(
        db=db,
        tenant_id=tenant_id,
        agent_id=agent_id,
        body=body,
    )

    try:
        provider = get_llm_provider(agent.llm_provider)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if not body.stream:
        started = time.perf_counter()
        llm_res = await provider.generate(
            llm_messages,
            model=agent.llm_model,
            temperature=agent.temperature,
        )
        latency_ms = int((time.perf_counter() - started) * 1000)

        assistant_msg = Message(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            role="assistant",
            content=llm_res.content,
            provider=llm_res.provider,
            model=llm_res.model,
            input_tokens=llm_res.input_tokens,
            output_tokens=llm_res.output_tokens,
            latency_ms=latency_ms,
            metadata_json={"citations": [c.model_dump() for c in citations]} if citations else None,
        )
        db.add(assistant_msg)
        await db.commit()
        await db.refresh(assistant_msg)

        return ChatResponse(
            conversation_id=conversation.id,
            message_id=assistant_msg.id,
            reply=llm_res.content,
            provider=llm_res.provider,
            model=llm_res.model,
            input_tokens=llm_res.input_tokens,
            output_tokens=llm_res.output_tokens,
            latency_ms=latency_ms,
            citations=citations,
            tool_calls=tool_calls_out,
        )

    async def event_stream() -> AsyncIterator[str]:
        started = time.perf_counter()
        yield (
            "event: meta\n"
            f"data: {json.dumps({'conversation_id': str(conversation.id), 'model': agent.llm_model})}\n\n"
        )
        full_parts: list[str] = []
        in_tokens = 0
        out_tokens = 0
        async for chunk in provider.stream(
            llm_messages,
            model=agent.llm_model,
            temperature=agent.temperature,
        ):
            if chunk.delta:
                full_parts.append(chunk.delta)
                yield f"event: token\ndata: {json.dumps({'delta': chunk.delta})}\n\n"
            if chunk.done:
                in_tokens = chunk.input_tokens
                out_tokens = chunk.output_tokens

        latency_ms = int((time.perf_counter() - started) * 1000)
        full_text = "".join(full_parts)
        assistant_msg = Message(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            role="assistant",
            content=full_text,
            provider=provider.provider_name,
            model=agent.llm_model,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            latency_ms=latency_ms,
        )
        db.add(assistant_msg)
        await db.commit()
        await db.refresh(assistant_msg)

        done_payload = {
            "conversation_id": str(conversation.id),
            "message_id": str(assistant_msg.id),
            "latency_ms": latency_ms,
            "input_tokens": in_tokens,
            "output_tokens": out_tokens,
        }
        yield f"event: done\ndata: {json.dumps(done_payload)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    rating_filter: str = "all",
    returning_only: bool = False,
    status_filter: str = "all",
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[ConversationOut]:
    """List conversations strictly scoped to the active tenant with session & feedback metadata."""
    assert auth.tenant is not None
    from app.database.models import ConversationFeedback, CustomerProfile

    convs = list(
        (
            await db.execute(
                select(Conversation)
                .where(Conversation.tenant_id == auth.tenant.id)
                .order_by(desc(Conversation.created_at))
            )
        ).scalars().all()
    )
    if not convs:
        return []

    conv_ids = [c.id for c in convs]
    agent_ids = list({c.agent_id for c in convs})
    ext_ids = list({c.external_user_id for c in convs if c.external_user_id})

    agents_map = {
        a.id: a.name
        for a in (await db.execute(select(Agent).where(Agent.id.in_(agent_ids)))).scalars().all()
    }
    fb_map = {
        f.conversation_id: f
        for f in (
            await db.execute(
                select(ConversationFeedback).where(
                    ConversationFeedback.tenant_id == auth.tenant.id,
                    ConversationFeedback.conversation_id.in_(conv_ids),
                )
            )
        ).scalars().all()
    }
    profiles_map = (
        {
            p.external_user_id: (p.display_name or p.external_user_id)
            for p in (
                await db.execute(
                    select(CustomerProfile).where(
                        CustomerProfile.tenant_id == auth.tenant.id,
                        CustomerProfile.external_user_id.in_(ext_ids),
                    )
                )
            ).scalars().all()
        }
        if ext_ids
        else {}
    )

    session_counts: dict[str, int] = {}
    for c in convs:
        if c.external_user_id:
            session_counts[c.external_user_id] = session_counts.get(c.external_user_id, 0) + 1

    out: list[ConversationOut] = []
    for c in convs:
        fb = fb_map.get(c.id)
        cust_count = session_counts.get(c.external_user_id or "", 1)
        if returning_only and cust_count < 2:
            continue
        if rating_filter == "rated" and (fb is None or fb.rating is None or fb.dismissed):
            continue
        if rating_filter == "low" and (fb is None or fb.rating is None or fb.rating > 2):
            continue
        if rating_filter == "high" and (fb is None or fb.rating is None or fb.rating < 4):
            continue
        if status_filter == "human_assigned" and c.status != "human_assigned":
            continue
        if status_filter == "needs_attention":
            is_low_rated = fb is not None and not fb.dismissed and ((fb.rating is not None and fb.rating <= 2) or fb.sentiment == "negative")
            if c.status != "human_assigned" and not is_low_rated:
                continue

        out.append(
            ConversationOut(
                id=c.id,
                agent_id=c.agent_id,
                agent_name=agents_map.get(c.agent_id, "Agent"),
                channel=c.channel,
                external_user_id=c.external_user_id,
                customer_name=profiles_map.get(c.external_user_id or "", c.external_user_id or "Guest"),
                title=c.title,
                status=c.status,
                session_number=c.session_number or 1,
                session_summary=c.session_summary or (fb.conversation_summary if fb else "") or c.title or "",
                customer_session_count=cust_count,
                feedback_state=c.feedback_state or "none",
                feedback=(
                    FeedbackBadgeOut(
                        rating=fb.rating,
                        dismissed=fb.dismissed,
                        prompt_question=fb.prompt_question,
                        selected_tags=fb.selected_tags_json or [],
                        comment=fb.comment,
                        topic_label=fb.topic_label,
                        sentiment=fb.sentiment,
                    )
                    if fb
                    else None
                ),
                created_at=c.created_at,
            )
        )
    return out


class OperatorReplyRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    reply_to_message_id: UUID | None = None


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
async def list_conversation_messages(
    conversation_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[MessageOut]:
    """Return full Q&A message log for a tenant-owned conversation."""
    assert auth.tenant is not None
    conv_res = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == auth.tenant.id,
        )
    )
    if conv_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    msg_res = await db.execute(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.tenant_id == auth.tenant.id,
            Message.content != "__working_memory__",
        )
        .order_by(Message.created_at)
    )
    return [
        MessageOut(
            id=m.id,
            role=m.role,
            content=m.content,
            provider=m.provider,
            model=m.model,
            input_tokens=m.input_tokens,
            output_tokens=m.output_tokens,
            latency_ms=m.latency_ms,
            reply_to_message_id=m.reply_to_message_id,
            metadata_json=m.metadata_json,
            created_at=m.created_at,
        )
        for m in msg_res.scalars().all()
    ]


@router.post("/conversations/{conversation_id}/takeover")
async def takeover_conversation(
    conversation_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Pause AI replies so a human operator can handle the conversation."""
    assert auth.tenant is not None
    res = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == auth.tenant.id,
        )
    )
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    conv.status = "human_assigned"
    await db.commit()
    await realtime_hub.broadcast_to_tenant(
        auth.tenant.id,
        {"event": "conversation_status", "conversation_id": str(conv.id), "status": conv.status},
    )
    return {"conversation_id": str(conv.id), "status": conv.status}


@router.post("/conversations/{conversation_id}/handback")
async def handback_conversation(
    conversation_id: UUID,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Hand conversation back to AI agent."""
    assert auth.tenant is not None
    res = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == auth.tenant.id,
        )
    )
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    conv.status = "ai_active"
    await db.commit()
    await realtime_hub.broadcast_to_tenant(
        auth.tenant.id,
        {"event": "conversation_status", "conversation_id": str(conv.id), "status": conv.status},
    )
    return {"conversation_id": str(conv.id), "status": conv.status}


class SaveFixToKbRequest(BaseModel):
    question_text: str | None = Field(default=None, max_length=2000)
    answer_text: str | None = Field(default=None, max_length=8000)
    expected_keywords: list[str] = Field(default_factory=list)
    add_eval_case: bool = True
    handback_to_ai: bool = True
    knowledge_base_id: UUID | None = None


@router.post("/conversations/{conversation_id}/save-fix-to-kb")
async def save_conversation_fix_to_kb(
    conversation_id: UUID,
    body: SaveFixToKbRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """1-click learn from a human takeover reply: ingest into agent's KB + add EvalSuite regression case."""
    from app.autopilot.knowledge_gaps import save_handoff_fix_to_kb_and_eval

    assert auth.tenant is not None
    conv = (
        await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    q_text = (body.question_text or "").strip()
    a_text = (body.answer_text or "").strip()
    if not q_text or not a_text:
        msgs = list(
            (
                await db.execute(
                    select(Message)
                    .where(Message.conversation_id == conv.id, Message.tenant_id == auth.tenant.id)
                    .order_by(desc(Message.created_at))
                )
            ).scalars().all()
        )
        if not q_text:
            q_text = next((m.content for m in msgs if m.role == "user" and m.content.strip()), "")
        if not a_text:
            a_text = next(
                (m.content for m in msgs if m.provider == "human_operator" and m.content.strip()),
                next((m.content for m in msgs if m.role == "assistant" and m.content.strip()), ""),
            )

    try:
        learned = await save_handoff_fix_to_kb_and_eval(
            db,
            tenant_id=auth.tenant.id,
            agent_id=conv.agent_id,
            conversation_id=conv.id,
            question_text=q_text,
            answer_text=a_text,
            expected_keywords=body.expected_keywords,
            add_eval_case=body.add_eval_case,
            knowledge_base_id=body.knowledge_base_id,
            actor_user_id=auth.user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if body.handback_to_ai:
        conv.status = "ai_active"
    await db.commit()

    await realtime_hub.broadcast_to_tenant(
        auth.tenant.id,
        {"event": "conversation_status", "conversation_id": str(conv.id), "status": conv.status},
    )
    return {
        "conversation_id": str(conv.id),
        "status": conv.status,
        **learned,
    }


@router.post("/conversations/{conversation_id}/operator-reply")
async def operator_reply(
    conversation_id: UUID,
    body: OperatorReplyRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Send a manual human operator reply inside a taken-over conversation."""
    assert auth.tenant is not None
    res = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == auth.tenant.id,
        )
    )
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    conv.status = "human_assigned"
    msg = Message(
        tenant_id=auth.tenant.id,
        conversation_id=conv.id,
        role="assistant",
        content=body.message,
        provider="human_operator",
        model=auth.user.email,
        reply_to_message_id=body.reply_to_message_id,
    )
    db.add(msg)
    await db.commit()
    await db.refresh(msg)

    event_payload = {
        "event": "new_message",
        "conversation_id": str(conv.id),
        "message": {
            "id": str(msg.id),
            "role": "assistant",
            "content": msg.content,
            "provider": "human_operator",
            "model": auth.user.email,
            "reply_to_message_id": str(body.reply_to_message_id) if body.reply_to_message_id else None,
        },
    }
    await realtime_hub.broadcast_to_tenant(auth.tenant.id, event_payload)
    if conv.channel == "web_public" and conv.external_user_id:
        agent = await db.get(Agent, conv.agent_id)
        if agent is not None:
            await realtime_hub.broadcast_to_public(
                agent.public_slug, conv.external_user_id, event_payload
            )

    return {"conversation_id": str(conv.id), "message_id": str(msg.id), "status": conv.status}


class ResolveHandoffRequest(BaseModel):
    resolution_note: str = Field(min_length=2, max_length=2000)
    resume_ai: bool = True
    approved_overrides: dict = Field(default_factory=dict)


@router.post("/conversations/{conversation_id}/resolve-handoff")
async def resolve_conversation_handoff(
    conversation_id: UUID,
    body: ResolveHandoffRequest,
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Resolve a human handoff with a persisted checkpoint and safely resume AI autonomy."""
    from app.orchestration.handoff import resolve_human_handoff

    assert auth.tenant is not None
    conv = (
        await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    res = await resolve_human_handoff(
        db,
        tenant_id=auth.tenant.id,
        conversation=conv,
        actor_user_id=auth.user.id,
        resolution_note=body.resolution_note,
        resume_ai=body.resume_ai,
        approved_overrides=body.approved_overrides,
    )
    await db.commit()
    return res
