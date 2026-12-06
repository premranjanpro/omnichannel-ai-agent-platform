import os
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database.models import Document, IngestionJob, KnowledgeBase, Tenant
from app.rag.ingestion import run_ingestion_job
from app.rag.retriever import hybrid_search

PG_URL = os.getenv("PG_TEST_DATABASE_URL")


@pytest.mark.asyncio
@pytest.mark.skipif(not PG_URL, reason="PG_TEST_DATABASE_URL not set (runs in PostgreSQL CI job)")
async def test_postgresql_pgvector_tsvector_ingestion_and_retrieval():
    assert PG_URL is not None
    engine = create_async_engine(PG_URL)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as db:
        t1 = Tenant(name="PG Tenant 1", slug=f"pg-t1-{uuid4().hex[:6]}", industry="cab", status="active")
        t2 = Tenant(name="PG Tenant 2", slug=f"pg-t2-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add_all([t1, t2])
        await db.flush()

        kb = KnowledgeBase(
            tenant_id=t1.id,
            name="PG Cab KB",
            audience_role="all",
            embedding_provider="mock",
            embedding_model="text-embedding-3-small",
            embedding_dimensions=1536,
        )
        db.add(kb)
        await db.flush()

        doc = Document(
            tenant_id=t1.id,
            knowledge_base_id=kb.id,
            filename="pg_fares.txt",
            storage_path="local://pg_fares.txt",
            status="queued",
        )
        db.add(doc)
        await db.flush()

        job = IngestionJob(
            tenant_id=t1.id,
            knowledge_base_id=kb.id,
            document_id=doc.id,
            status="queued",
        )
        db.add(job)
        await db.commit()

        done_job = await run_ingestion_job(
            db,
            job_id=job.id,
            file_bytes=b"Airport sedan pickup from Noida to IGI Airport costs 1100 INR.",
        )
        assert done_job.status == "completed"

        hits = await hybrid_search(
            db,
            tenant_id=t1.id,
            knowledge_base_ids=[kb.id],
            query="Noida IGI Airport sedan",
            top_k=3,
        )
        assert len(hits) >= 1
        assert "1100" in hits[0].content

        # Tenant isolation check
        other_hits = await hybrid_search(
            db,
            tenant_id=t2.id,
            knowledge_base_ids=[kb.id],
            query="Noida IGI Airport sedan",
            top_k=3,
        )
        assert other_hits == []

    await engine.dispose()
