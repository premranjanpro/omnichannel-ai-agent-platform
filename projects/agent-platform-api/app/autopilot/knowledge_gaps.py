import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AuditLog, Document, DocumentChunk, KnowledgeBase, KnowledgeGap
from app.embeddings.factory import get_embedding_provider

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

    kb: KnowledgeBase | None = None
    if knowledge_base_id is not None:
        kb = await db.get(KnowledgeBase, knowledge_base_id)
        if kb is not None and kb.tenant_id != tenant_id:
            kb = None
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
        kb = KnowledgeBase(tenant_id=tenant_id, name="Approved FAQ Knowledge", audience_role="customer")
        db.add(kb)
        await db.flush()

    content = f"Q: {gap.question_text}\nA: {final_answer}"
    doc = Document(
        tenant_id=tenant_id,
        knowledge_base_id=kb.id,
        filename=f"learned_gap_{str(gap.id)[:8]}.txt",
        content_type="text/plain",
        storage_path=f"knowledge_gap://{gap.id}",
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
            metadata_json={"filename": doc.filename, "source": "knowledge_gap", "gap_id": str(gap.id)},
        )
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
