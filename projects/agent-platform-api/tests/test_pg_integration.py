import asyncio
import os
import sys
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database.models import Document, IngestionJob, KnowledgeBase, Tenant
from app.rag.ingestion import run_ingestion_job
from app.rag.retriever import hybrid_search

if sys.platform == "win32":  # psycopg async cannot run on the default Proactor loop
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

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


class _FixedVectorEmbedder:
    """Controlled embedder: query and 'synonym' chunk share a vector but share no words."""

    async def embed_texts(self, texts, *, model, dimensions):
        out = []
        for t in texts:
            vec = [0.0] * dimensions
            vec[0 if ("fare" in t or "synonym_chunk" in t) else 1] = 1.0
            out.append(vec)
        return out


@pytest.mark.asyncio
@pytest.mark.skipif(not PG_URL, reason="PG_TEST_DATABASE_URL not set (runs in PostgreSQL CI job)")
async def test_postgresql_128dim_kb_keeps_semantic_only_matches(monkeypatch):
    """Regression: non-1536-dim KBs must not lose chunks that match semantically but not lexically."""
    from app.database.models import DocumentChunk

    assert PG_URL is not None
    monkeypatch.setattr("app.rag.retriever.get_embedding_provider", lambda *_a, **_k: _FixedVectorEmbedder())
    engine = create_async_engine(PG_URL)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as db:
        t = Tenant(name="PG128", slug=f"pg128-{uuid4().hex[:6]}", industry="cab", status="active")
        db.add(t)
        await db.flush()
        kb = KnowledgeBase(
            tenant_id=t.id,
            name="KB128",
            audience_role="all",
            embedding_provider="mock",
            embedding_model="m",
            embedding_dimensions=128,
        )
        db.add(kb)
        await db.flush()
        doc = Document(
            tenant_id=t.id, knowledge_base_id=kb.id, filename="d.txt", storage_path="x", status="completed"
        )
        db.add(doc)
        await db.flush()
        vec_a = [1.0] + [0.0] * 127
        vec_b = [0.0, 1.0] + [0.0] * 126
        db.add_all(
            [
                DocumentChunk(
                    tenant_id=t.id, knowledge_base_id=kb.id, document_id=doc.id, chunk_index=0,
                    page_number=1, content="synonym_chunk cost of travelling", token_count=4,
                    embedding_vector=vec_a, metadata_json={},
                ),
                DocumentChunk(
                    tenant_id=t.id, knowledge_base_id=kb.id, document_id=doc.id, chunk_index=1,
                    page_number=1, content="unrelated gardening notes", token_count=3,
                    embedding_vector=vec_b, metadata_json={},
                ),
                # keyword-only hit: makes the SQL lexical pre-filter non-empty (the regression trigger)
                DocumentChunk(
                    tenant_id=t.id, knowledge_base_id=kb.id, document_id=doc.id, chunk_index=2,
                    page_number=1, content="fare tables for gardening trucks", token_count=5,
                    embedding_vector=vec_b, metadata_json={},
                ),
            ]
        )
        await db.commit()

        hits = await hybrid_search(
            db, tenant_id=t.id, knowledge_base_ids=[kb.id], query="fare", top_k=3, min_score=0.0
        )
        assert any("synonym_chunk" in h.content for h in hits), "semantic-only match was dropped"
    await engine.dispose()
