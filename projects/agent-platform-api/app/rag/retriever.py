import math
import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Document, DocumentChunk, KnowledgeBase
from app.embeddings.factory import get_embedding_provider

_WORD_RE = re.compile(r"[a-zA-Z0-9\u0900-\u097F]+", re.UNICODE)


@dataclass
class RetrievedChunk:
    chunk_id: UUID
    document_id: UUID
    knowledge_base_id: UUID
    filename: str
    page_number: int
    chunk_index: int
    content: str
    lexical_score: float
    semantic_score: float
    hybrid_score: float


def _tokenize(text: str) -> list[str]:
    return _WORD_RE.findall(text.lower())


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _bm25_scores(query_tokens: list[str], docs_tokens: list[list[str]]) -> list[float]:
    """Compute lightweight BM25 lexical scores across candidate chunks."""
    n_docs = len(docs_tokens)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    avgdl = sum(len(d) for d in docs_tokens) / max(1, n_docs)
    k1 = 1.5
    b = 0.75

    df: dict[str, int] = {}
    for term in set(query_tokens):
        df[term] = sum(1 for d in docs_tokens if term in d)

    scores: list[float] = []
    for doc in docs_tokens:
        dl = len(doc)
        if dl == 0:
            scores.append(0.0)
            continue
        tf_map: dict[str, int] = {}
        for t in doc:
            tf_map[t] = tf_map.get(t, 0) + 1
        score = 0.0
        for term in query_tokens:
            tf = tf_map.get(term, 0)
            if tf == 0:
                continue
            idf = math.log(1.0 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
            denom = tf + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * ((tf * (k1 + 1.0)) / denom)
        scores.append(score)
    return scores


def format_pgvector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"


async def _pgvector_semantic_scores(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    knowledge_base_ids: list[UUID],
    query_vec: list[float],
    limit: int = 50,
) -> dict[UUID, float]:
    """Query native pgvector HNSW index using <=> cosine distance on PostgreSQL."""
    if len(query_vec) != 1536 or not knowledge_base_ids:
        return {}
    kb_ids_str = [str(k) for k in knowledge_base_ids]
    sql = text(
        """
        SELECT dc.id, (1.0 - (dc.embedding_vec <=> CAST(:qvec AS vector))) AS sem_score
        FROM document_chunks dc
        JOIN documents d ON d.id = dc.document_id
        WHERE dc.tenant_id = :tenant_id
          AND dc.knowledge_base_id = ANY(:kb_ids)
          AND d.status = 'completed'
          AND dc.embedding_vec IS NOT NULL
        ORDER BY dc.embedding_vec <=> CAST(:qvec AS vector)
        LIMIT :limit
        """
    )
    res = await db.execute(
        sql,
        {
            "qvec": format_pgvector_literal(query_vec),
            "tenant_id": str(tenant_id),
            "kb_ids": kb_ids_str,
            "limit": limit,
        },
    )
    return {UUID(str(row[0])): float(row[1]) for row in res.all()}


async def hybrid_search(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    knowledge_base_ids: list[UUID],
    query: str,
    top_k: int = 4,
    min_score: float = 0.01,
    document_ids: list[UUID] | None = None,
    allowed_roles: list[str] | None = None,
) -> list[RetrievedChunk]:
    """Run tenant-scoped hybrid retrieval (BM25 + vector cosine + RRF) with optional document/role filters."""
    if not knowledge_base_ids:
        return []

    stmt = (
        select(DocumentChunk, Document.filename, KnowledgeBase)
        .join(Document, Document.id == DocumentChunk.document_id)
        .join(KnowledgeBase, KnowledgeBase.id == DocumentChunk.knowledge_base_id)
        .where(
            DocumentChunk.tenant_id == tenant_id,
            DocumentChunk.knowledge_base_id.in_(knowledge_base_ids),
            Document.status == "completed",
            Document.deleted_at.is_(None),
        )
    )
    if document_ids:
        stmt = stmt.where(DocumentChunk.document_id.in_(document_ids))
    if allowed_roles:
        stmt = stmt.where(KnowledgeBase.audience_role.in_(allowed_roles))
    rows = (await db.execute(stmt)).all()
    if not rows:
        return []

    query_tokens = _tokenize(query)
    docs_tokens = [_tokenize(chunk.content) for chunk, _, _ in rows]
    lex_scores = _bm25_scores(query_tokens, docs_tokens)

    # Embed query once per distinct (provider, model, dimensions)
    query_vecs: dict[tuple[str, str, int], list[float]] = {}
    for _, _, kb in rows:
        key = (kb.embedding_provider, kb.embedding_model, kb.embedding_dimensions)
        if key not in query_vecs:
            embedder = get_embedding_provider(kb.embedding_provider)
            vecs = await embedder.embed_texts(
                [query], model=kb.embedding_model, dimensions=kb.embedding_dimensions
            )
            query_vecs[key] = vecs[0]

    # Use native pgvector HNSW <=> query on PostgreSQL when available, else Python cosine
    bind = db.get_bind()
    pg_scores_by_key: dict[tuple[str, str, int], dict[UUID, float]] = {}
    if bind is not None and bind.dialect.name == "postgresql":
        for key, q_vec in query_vecs.items():
            if key[2] == 1536:
                pg_scores_by_key[key] = await _pgvector_semantic_scores(
                    db,
                    tenant_id=tenant_id,
                    knowledge_base_ids=knowledge_base_ids,
                    query_vec=q_vec,
                    limit=max(top_k * 8, 40),
                )

    sem_scores: list[float] = []
    for chunk, _, kb in rows:
        key = (kb.embedding_provider, kb.embedding_model, kb.embedding_dimensions)
        if key in pg_scores_by_key and pg_scores_by_key[key]:
            sem_scores.append(pg_scores_by_key[key].get(chunk.id, 0.0))
        else:
            q_vec = query_vecs[key]
            c_vec = chunk.embedding_vector or []
            sem_scores.append(_cosine_similarity(q_vec, c_vec))

    # Reciprocal Rank Fusion (RRF)
    n = len(rows)
    lex_order = sorted(range(n), key=lambda i: lex_scores[i], reverse=True)
    sem_order = sorted(range(n), key=lambda i: sem_scores[i], reverse=True)
    lex_rank = {idx: r + 1 for r, idx in enumerate(lex_order)}
    sem_rank = {idx: r + 1 for r, idx in enumerate(sem_order)}

    rrf_k = 60.0
    candidates: list[RetrievedChunk] = []
    for i, (chunk, filename, _) in enumerate(rows):
        if lex_scores[i] <= 0.0 and sem_scores[i] <= 0.05:
            continue
        rrf = (1.0 / (rrf_k + lex_rank[i])) + (1.0 / (rrf_k + sem_rank[i]))
        if rrf >= min_score:
            candidates.append(
                RetrievedChunk(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    knowledge_base_id=chunk.knowledge_base_id,
                    filename=filename,
                    page_number=chunk.page_number,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    lexical_score=round(lex_scores[i], 4),
                    semantic_score=round(sem_scores[i], 4),
                    hybrid_score=round(rrf, 6),
                )
            )

    # Rerank by exact query term coverage + RRF score
    q_terms = set(query_tokens)
    for c in candidates:
        c_terms = set(_tokenize(c.content))
        coverage = (len(q_terms & c_terms) / max(1, len(q_terms))) if q_terms else 0.0
        c.hybrid_score = round(c.hybrid_score + (0.02 * coverage), 6)

    candidates.sort(key=lambda c: c.hybrid_score, reverse=True)
    return candidates[:top_k]


def rerank_chunks(query: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Deterministic lexical-phrase + hybrid-score reranker for retrieved RAG chunks."""
    q_low = (query or "").strip().lower()
    q_tokens = set(_tokenize(query))

    def _score(ch: RetrievedChunk) -> tuple[float, float]:
        c_low = (ch.content or "").lower()
        phrase_boost = 0.25 if q_low and q_low in c_low else 0.0
        c_tokens = set(_tokenize(ch.content))
        overlap = len(q_tokens & c_tokens) / max(1, len(q_tokens))
        return (round(ch.hybrid_score + phrase_boost + 0.15 * overlap, 6), ch.hybrid_score)

    return sorted(chunks, key=_score, reverse=True)
