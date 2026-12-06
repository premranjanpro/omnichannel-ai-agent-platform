from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Document, DocumentChunk, IngestionJob, KnowledgeBase
from app.embeddings.factory import get_embedding_provider
from app.incidents.service import report_incident, resolve_incident_by_key
from app.rag.chunker import chunk_pages
from app.rag.extractor import extract_pages


async def run_ingestion_job(
    db: AsyncSession,
    *,
    job_id: UUID,
    file_bytes: bytes,
) -> IngestionJob:
    """Execute document extraction, chunking, and embedding generation for a job."""
    job = await db.get(IngestionJob, job_id)
    if job is None:
        raise ValueError(f"IngestionJob {job_id} not found")

    doc = await db.get(Document, job.document_id)
    kb = await db.get(KnowledgeBase, job.knowledge_base_id)
    if doc is None or kb is None:
        job.status = "failed"
        job.error_message = "Document or KnowledgeBase missing"
        await db.commit()
        return job

    job.status = "processing"
    doc.status = "processing"
    await db.commit()

    try:
        pages = extract_pages(doc.filename, file_bytes)
        chunks = chunk_pages(pages)
        if not chunks:
            raise ValueError("No readable text extracted from document")

        embedder = get_embedding_provider(kb.embedding_provider)
        vectors = await embedder.embed_texts(
            [c.content for c in chunks],
            model=kb.embedding_model,
            dimensions=kb.embedding_dimensions,
        )

        # Idempotency: remove any prior chunks for this document before inserting new ones
        await db.execute(
            delete(DocumentChunk).where(
                DocumentChunk.tenant_id == job.tenant_id,
                DocumentChunk.document_id == doc.id,
            )
        )

        for chunk, vec in zip(chunks, vectors, strict=True):
            db.add(
                DocumentChunk(
                    tenant_id=job.tenant_id,
                    knowledge_base_id=kb.id,
                    document_id=doc.id,
                    chunk_index=chunk.chunk_index,
                    page_number=chunk.page_number,
                    section_title=chunk.section_title,
                    paragraph_index=chunk.paragraph_index,
                    content=chunk.content,
                    token_count=chunk.token_count,
                    embedding_vector=vec,
                    metadata_json={
                        "filename": doc.filename,
                        "page": chunk.page_number,
                        "section_title": chunk.section_title,
                        "paragraph_index": chunk.paragraph_index,
                    },
                )
            )

        await db.flush()

        # Sync native pgvector HNSW column atomically in the same transaction on PostgreSQL
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            for chunk, vec in zip(chunks, vectors, strict=True):
                if len(vec) == 1536:
                    vec_literal = "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"
                    await db.execute(
                        text(
                            "UPDATE document_chunks "
                            "SET embedding_vec = CAST(:vec AS vector) "
                            "WHERE document_id = :doc_id AND chunk_index = :idx"
                        ),
                        {"vec": vec_literal, "doc_id": str(doc.id), "idx": chunk.chunk_index},
                    )

        doc.status = "completed"
        job.status = "completed"
        await resolve_incident_by_key(
            db, tenant_id=job.tenant_id, source="rag", fingerprint_key=f"kb:{kb.id}"
        )
        job.chunks_created = len(chunks)
        job.completed_at = datetime.now(UTC)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        job = await db.get(IngestionJob, job_id) or job
        doc = await db.get(Document, job.document_id) or doc
        doc.status = "failed"
        doc.error_message = str(exc)
        job.status = "failed"
        job.error_message = str(exc)
        job.completed_at = datetime.now(UTC)
        await db.commit()

    await db.refresh(job)
    return job


async def run_ingestion_with_retry(
    db: AsyncSession,
    *,
    job_id: UUID,
    file_bytes: bytes,
    max_retries: int = 3,
) -> IngestionJob:
    """Retry transient ingestion failures and transition to dead_letter when retries exhaust."""
    import hashlib

    checksum = hashlib.sha256(file_bytes).hexdigest()
    last_job: IngestionJob | None = None
    for attempt in range(1, max_retries + 1):
        last_job = await run_ingestion_job(db, job_id=job_id, file_bytes=file_bytes)
        if last_job.status == "completed":
            return last_job
        last_job.error_message = f"[attempt {attempt}/{max_retries} checksum={checksum[:12]}] {last_job.error_message}"
        await db.commit()
    assert last_job is not None
    last_job.status = "dead_letter"
    await db.commit()
    return last_job


async def delete_document_vectors(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    document_id: UUID,
) -> int:
    """Delete all DocumentChunk vectors/rows for a document within a tenant."""
    from sqlalchemy import delete

    res = await db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.tenant_id == tenant_id,
            DocumentChunk.document_id == document_id,
        )
    )
    await db.commit()
    return int(res.rowcount or 0)
