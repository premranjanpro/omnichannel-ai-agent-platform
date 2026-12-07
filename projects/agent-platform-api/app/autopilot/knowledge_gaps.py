import re
from typing import Any
from uuid import UUID

from app.database.models import (
    AgentKnowledgeBase,
    AuditLog,
    Document,
    DocumentChunk,
    EvalSuite,
    KnowledgeBase,
    KnowledgeGap,
)
from app.embeddings.factory import get_embedding_provider
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

_SENSITIVE_TOPIC_RE = re.compile(
    r"\b(price|pricing|fee|cost|refund|charge|medical|diagnosis|legal|tax|contract|dosage|liability)\b",
    re.IGNORECASE,
)


def _normalize_question(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", (text or "").lower())
    return " ".join(cleaned.split())[:170]


async def record_knowledge_gap(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    question_text: str,
    conversation_id: UUID | None = None,
    source_reason: str = "low_confidence",
    draft_answer: str = "",
) -> KnowledgeGap:
    """Capture or deduplicate an unanswered/low-confidence customer question."""
    norm = _normalize_question(question_text)
    existing = (
        await db.execute(
            select(KnowledgeGap).where(
                KnowledgeGap.tenant_id == tenant_id,
                KnowledgeGap.normalized_key == norm,
                KnowledgeGap.status.in_(["new", "drafted"]),
            )
        )
    ).scalar_one_or_none()

    if existing is not None:
        existing.occurrences = (existing.occurrences or 1) + 1
        samples = list(existing.sample_conversation_ids_json or [])
        if conversation_id is not None and str(conversation_id) not in samples:
            samples.append(str(conversation_id))
            existing.sample_conversation_ids_json = samples[:10]
        if draft_answer and not existing.draft_answer:
            existing.draft_answer = draft_answer
            existing.status = "drafted"
        await db.flush()
        return existing

    # Price, medical, legal, and refund topics ALWAYS require owner review (never auto-approved)
    needs_review = bool(_SENSITIVE_TOPIC_RE.search(question_text)) or not bool(draft_answer.strip())
    gap = KnowledgeGap(
        tenant_id=tenant_id,
        question_text=question_text.strip()[:1000],
        normalized_key=norm or "unknown",
        occurrences=1,
        sample_conversation_ids_json=[str(conversation_id)] if conversation_id else [],
        source_reason=source_reason,
        status="drafted" if draft_answer.strip() else "new",
        draft_answer=draft_answer.strip(),
        requires_owner_review=needs_review,
    )
    db.add(gap)
    await db.flush()
    return gap


async def _resolve_or_create_kb(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    knowledge_base_id: UUID | None = None,
    agent_id: UUID | None = None,
) -> KnowledgeBase:
    kb: KnowledgeBase | None = None
    if knowledge_base_id is not None:
        candidate = await db.get(KnowledgeBase, knowledge_base_id)
        if candidate is not None and candidate.tenant_id == tenant_id:
            kb = candidate
    if kb is None and agent_id is not None:
        linked = (
            await db.execute(
                select(KnowledgeBase)
                .join(AgentKnowledgeBase, AgentKnowledgeBase.knowledge_base_id == KnowledgeBase.id)
                .where(AgentKnowledgeBase.agent_id == agent_id, KnowledgeBase.tenant_id == tenant_id)
                .order_by(KnowledgeBase.created_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        kb = linked
    if kb is None:
        kb = (
            await db.execute(
                select(KnowledgeBase)
                .where(KnowledgeBase.tenant_id == tenant_id)
                .order_by(KnowledgeBase.created_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
    if kb is None:
        kb = KnowledgeBase(tenant_id=tenant_id, name="Approved FAQ Knowledge", audience_role="all")
        db.add(kb)
        await db.flush()
    if agent_id is not None:
        existing_link = (
            await db.execute(
                select(AgentKnowledgeBase).where(
                    AgentKnowledgeBase.agent_id == agent_id,
                    AgentKnowledgeBase.knowledge_base_id == kb.id,
                )
            )
        ).scalar_one_or_none()
        if existing_link is None:
            db.add(AgentKnowledgeBase(tenant_id=tenant_id, agent_id=agent_id, knowledge_base_id=kb.id))
            await db.flush()
    return kb


async def _ingest_qa_into_kb(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    kb: KnowledgeBase,
    question_text: str,
    answer_text: str,
    filename: str,
    storage_path: str,
    metadata: dict[str, Any],
) -> Document:
    content = f"Q: {question_text.strip()}\nA: {answer_text.strip()}"
    doc = Document(
        tenant_id=tenant_id,
        knowledge_base_id=kb.id,
        filename=filename,
        content_type="text/plain",
        storage_path=storage_path,
        status="completed",
    )
    db.add(doc)
    await db.flush()

    embedder = get_embedding_provider(kb.embedding_provider)
    vec = (
        await embedder.embed_texts(
            [content],
            model=kb.embedding_model,
            dimensions=kb.embedding_dimensions,
        )
    )[0]
    db.add(
        DocumentChunk(
            tenant_id=tenant_id,
            knowledge_base_id=kb.id,
            document_id=doc.id,
            chunk_index=0,
            page_number=1,
            content=content,
            token_count=len(content.split()),
            embedding_vector=vec,
            metadata_json={"filename": doc.filename, **metadata},
        )
    )
    return doc


async def approve_knowledge_gap(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    gap_id: UUID,
    answer_text: str,
    knowledge_base_id: UUID | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    """Approve an answer for a KnowledgeGap and ingest it directly into a tenant KnowledgeBase."""
    gap = await db.get(KnowledgeGap, gap_id)
    if gap is None or gap.tenant_id != tenant_id:
        raise ValueError("KnowledgeGap not found")

    final_answer = answer_text.strip() or gap.draft_answer.strip()
    if not final_answer:
        raise ValueError("Answer text is required to approve a KnowledgeGap")

    kb = await _resolve_or_create_kb(db, tenant_id=tenant_id, knowledge_base_id=knowledge_base_id)
    doc = await _ingest_qa_into_kb(
        db,
        tenant_id=tenant_id,
        kb=kb,
        question_text=gap.question_text,
        answer_text=final_answer,
        filename=f"learned_gap_{str(gap.id)[:8]}.txt",
        storage_path=f"knowledge_gap://{gap.id}",
        metadata={"source": "knowledge_gap", "gap_id": str(gap.id)},
    )

    gap.draft_answer = final_answer
    gap.status = "approved"
    gap.resolved_document_id = doc.id

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="autopilot.knowledge_gap_approved",
            target_type="knowledge_gap",
            target_id=str(gap.id),
            details_json={"knowledge_base_id": str(kb.id), "document_id": str(doc.id)},
        )
    )
    await db.commit()
    return {
        "gap_id": str(gap.id),
        "status": gap.status,
        "knowledge_base_id": str(kb.id),
        "document_id": str(doc.id),
    }


async def save_handoff_fix_to_kb_and_eval(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    conversation_id: UUID,
    question_text: str,
    answer_text: str,
    expected_keywords: list[str] | None = None,
    add_eval_case: bool = True,
    knowledge_base_id: UUID | None = None,
    actor_user_id: UUID | None = None,
) -> dict[str, Any]:
    """Turn a resolved human-handoff fix into an attached KB document + EvalSuite regression case."""
    clean_q = question_text.strip()
    clean_a = answer_text.strip()
    if not clean_q or not clean_a:
        raise ValueError("Both customer question and fix answer are required")

    kb = await _resolve_or_create_kb(
        db,
        tenant_id=tenant_id,
        knowledge_base_id=knowledge_base_id,
        agent_id=agent_id,
    )
    doc = await _ingest_qa_into_kb(
        db,
        tenant_id=tenant_id,
        kb=kb,
        question_text=clean_q,
        answer_text=clean_a,
        filename=f"handoff_fix_{str(conversation_id)[:8]}.txt",
        storage_path=f"handoff://{conversation_id}",
        metadata={"source": "human_handoff_fix", "conversation_id": str(conversation_id)},
    )

    gap = await record_knowledge_gap(
        db,
        tenant_id=tenant_id,
        question_text=clean_q,
        conversation_id=conversation_id,
        source_reason="human_handoff",
        draft_answer=clean_a,
    )
    gap.status = "approved"
    gap.resolved_document_id = doc.id

    eval_suite_id: UUID | None = None
    eval_case_added = False
    if add_eval_case:
        keywords = [k.strip().lower() for k in (expected_keywords or []) if k and k.strip()]
        if not keywords:
            # Derive concise meaningful tokens from the human fix automatically
            tokens = [w for w in re.findall(r"[a-zA-Z0-9]{4,}", clean_a.lower())]
            keywords = list(dict.fromkeys(tokens))[:3]

        suite = (
            await db.execute(
                select(EvalSuite)
                .where(EvalSuite.tenant_id == tenant_id, EvalSuite.agent_id == agent_id)
                .order_by(desc(EvalSuite.created_at))
                .limit(1)
            )
        ).scalar_one_or_none()
        new_case = {
            "kind": "handoff_fix",
            "prompt": clean_q[:500],
            "expected_keywords": keywords,
            "source_conversation_id": str(conversation_id),
        }
        if suite is None:
            suite = EvalSuite(
                tenant_id=tenant_id,
                agent_id=agent_id,
                name="Handoff & Quality Regression Suite",
                test_cases_json=[new_case],
                min_pass_rate=0.8,
            )
            db.add(suite)
            await db.flush()
            eval_case_added = True
        else:
            existing_cases = list(suite.test_cases_json or [])
            if not any(
                isinstance(c, dict) and str(c.get("prompt", "")).strip().lower() == clean_q.lower()
                for c in existing_cases
            ):
                existing_cases.append(new_case)
                suite.test_cases_json = existing_cases
                flag_modified(suite, "test_cases_json")
                eval_case_added = True
        eval_suite_id = suite.id

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="conversation.fix_saved_to_kb_eval",
            target_type="conversation",
            target_id=str(conversation_id),
            details_json={
                "knowledge_base_id": str(kb.id),
                "document_id": str(doc.id),
                "eval_suite_id": str(eval_suite_id) if eval_suite_id else None,
                "eval_case_added": eval_case_added,
            },
        )
    )
    return {
        "knowledge_base_id": str(kb.id),
        "document_id": str(doc.id),
        "gap_id": str(gap.id),
        "eval_suite_id": str(eval_suite_id) if eval_suite_id else None,
        "eval_case_added": eval_case_added,
        "question_text": clean_q,
        "answer_text": clean_a,
    }
