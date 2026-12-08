import math
import re
from uuid import UUID

from app.database.models import Document, DocumentChunk, KnowledgeBase
from app.embeddings.factory import get_embedding_provider
from app.rag.contracts import RetrievedChunk, VectorRetriever, register_vector_retriever
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

_WORD_RE = re.compile(r"[a-zA-Z0-9\u0900-\u097F]+", re.UNICODE)

_STOPWORDS = frozenset(
    {
        # English
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from",
        "how", "i", "in", "is", "it", "its", "me", "my", "of", "on", "or", "the", "there",
        "this", "to", "was", "what", "when", "where", "which", "who", "will", "with", "you", "your",
        # Hinglish
        "hai", "hain", "ho", "hota", "hoti", "ka", "ke", "ki", "ko", "kya", "kitna", "kitne",
        "kitni", "kab", "kaise", "liye", "mein", "par", "pe", "se", "tak", "ya",
        # Hindi (Devanagari)
        "का", "की", "के", "को", "क्या", "कितना", "कितने", "कितनी", "कब", "कैसे", "कौन", "किस",
        "में", "पर", "से", "तक", "या", "और", "है", "हैं", "हो", "होता", "था", "थी", "थे", "लिए",
    }
)


def _content_terms(tokens: list[str]) -> set[str]:
    meaningful = {t for t in tokens if t not in _STOPWORDS}
    return meaningful if meaningful else set(tokens)


# RetrievedChunk is imported from app.rag.contracts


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


async def _pg_lexical_scores(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    knowledge_base_ids: list[UUID],
    query: str,
    limit: int = 50,
    document_ids: list[UUID] | None = None,
    allowed_roles: list[str] | None = None,
) -> dict[UUID, float]:
    """Run PostgreSQL full-text lexical pre-filtering (tsvector + ts_rank_cd) to avoid full-KB memory scans."""
    if not query.strip() or not knowledge_base_ids:
        return {}
    filters = [
        "dc.tenant_id = :tenant_id",
        "dc.knowledge_base_id = ANY(:kb_ids)",
        "d.status = 'completed'",
        "d.deleted_at IS NULL",
        "to_tsvector('simple', dc.content) @@ plainto_tsquery('simple', :query)",
    ]
    params: dict[str, object] = {
        "tenant_id": str(tenant_id),
        "kb_ids": [str(k) for k in knowledge_base_ids],
        "query": query,
        "limit": limit,
    }
    if document_ids:
        filters.append("dc.document_id = ANY(:doc_ids)")
        params["doc_ids"] = [str(d) for d in document_ids]
    if allowed_roles:
        filters.append("kb.audience_role = ANY(:roles)")
        params["roles"] = list(allowed_roles)

    where_sql = " AND ".join(filters)
    sql = text(
        f"""
        SELECT dc.id, ts_rank_cd(to_tsvector('simple', dc.content), plainto_tsquery('simple', :query)) AS lex_score
        FROM document_chunks dc
        JOIN documents d ON d.id = dc.document_id
        JOIN knowledge_bases kb ON kb.id = dc.knowledge_base_id
        WHERE {where_sql}
        ORDER BY lex_score DESC
        LIMIT :limit
        """
    )
    res = await db.execute(sql, params)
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
    """Run tenant-scoped hybrid retrieval (BM25/tsvector + vector cosine + RRF) with optional document/role filters."""
    if not knowledge_base_ids:
        return []

    bind = db.get_bind()
    is_pg = bind is not None and bind.dialect.name == "postgresql"
    candidate_limit = max(top_k * 8, 40)

    pg_lex_scores: dict[UUID, float] = {}
    pg_scores_by_key: dict[tuple[str, str, int], dict[UUID, float]] = {}
    query_vecs: dict[tuple[str, str, int], list[float]] = {}

    if is_pg:
        kb_stmt = select(KnowledgeBase).where(
            KnowledgeBase.tenant_id == tenant_id,
            KnowledgeBase.id.in_(knowledge_base_ids),
        )
        if allowed_roles:
            kb_stmt = kb_stmt.where(KnowledgeBase.audience_role.in_(allowed_roles))
        kbs = (await db.execute(kb_stmt)).scalars().all()
        if not kbs:
            return []

        for kb in kbs:
            key = (kb.embedding_provider, kb.embedding_model, kb.embedding_dimensions)
            if key not in query_vecs:
                embedder = get_embedding_provider(kb.embedding_provider)
                vecs = await embedder.embed_texts(
                    [query], model=kb.embedding_model, dimensions=kb.embedding_dimensions
                )
                query_vecs[key] = vecs[0]

        pg_lex_scores = await _pg_lexical_scores(
            db,
            tenant_id=tenant_id,
            knowledge_base_ids=knowledge_base_ids,
            query=query,
            limit=candidate_limit,
            document_ids=document_ids,
            allowed_roles=allowed_roles,
        )
        for key, q_vec in query_vecs.items():
            if key[2] == 1536:
                pg_scores_by_key[key] = await _pgvector_semantic_scores(
                    db,
                    tenant_id=tenant_id,
                    knowledge_base_ids=knowledge_base_ids,
                    query_vec=q_vec,
                    limit=candidate_limit,
                )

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

    # Only pre-filter candidates in SQL when EVERY embedding space in play has a native pgvector
    # score map. KBs whose vectors are not in the pgvector column (e.g. 128-dim) would otherwise
    # lose all semantic-only matches, so for those we keep the full (tenant-scoped) candidate set.
    pg_semantic_covers_all = bool(query_vecs) and all(key in pg_scores_by_key for key in query_vecs)
    if is_pg and pg_semantic_covers_all and (pg_lex_scores or any(pg_scores_by_key.values())):
        candidate_ids = set(pg_lex_scores.keys())
        for sc_map in pg_scores_by_key.values():
            candidate_ids.update(sc_map.keys())
        stmt = stmt.where(DocumentChunk.id.in_(candidate_ids))

    rows = (await db.execute(stmt)).all()
    if not rows:
        return []

    query_tokens = _tokenize(query)
    q_content = _content_terms(query_tokens)
    if is_pg and pg_semantic_covers_all and pg_lex_scores:
        lex_scores = [pg_lex_scores.get(chunk.id, 0.0) for chunk, _, _ in rows]
    else:
        docs_tokens = [list(_content_terms(_tokenize(chunk.content))) for chunk, _, _ in rows]
        lex_scores = _bm25_scores(list(q_content), docs_tokens)

    # Embed query once per distinct (provider, model, dimensions) if not already embedded
    for _, _, kb in rows:
        key = (kb.embedding_provider, kb.embedding_model, kb.embedding_dimensions)
        if key not in query_vecs:
            embedder = get_embedding_provider(kb.embedding_provider)
            vecs = await embedder.embed_texts(
                [query], model=kb.embedding_model, dimensions=kb.embedding_dimensions
            )
            query_vecs[key] = vecs[0]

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
    max_rrf = 2.0 / (rrf_k + 1.0)
    candidates: list[RetrievedChunk] = []
    for i, (chunk, filename, _) in enumerate(rows):
        has_lex = lex_scores[i] > 0.0
        has_sem = sem_scores[i] > 0.15
        if not has_lex and not has_sem:
            continue
        rrf = (
            (1.0 / (rrf_k + lex_rank[i]) if has_lex else 0.0)
            + (1.0 / (rrf_k + sem_rank[i]) if has_sem else 0.0)
        )
        rrf_norm = min(1.0, rrf / max_rrf)
        c_terms = _content_terms(_tokenize(chunk.content))
        coverage = (len(q_content & c_terms) / max(1, len(q_content))) if q_content else 0.0
        sem_signal = max(0.0, min(1.0, sem_scores[i]))
        lex_signal = 1.0 - math.exp(-max(0.0, lex_scores[i]) / 2.5)
        calibrated_score = round(
            min(1.0, (0.45 * coverage) + (0.35 * max(sem_signal, lex_signal)) + (0.20 * rrf_norm)),
            6,
        )
        if calibrated_score >= min_score:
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
                    hybrid_score=calibrated_score,
                )
            )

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


class HybridPgVectorRetriever(VectorRetriever):
    """Default SQL/pgvector + BM25 hybrid retriever adapter."""

    retriever_name = "hybrid_pgvector"

    async def search(
        self,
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
        return await hybrid_search(
            db,
            tenant_id=tenant_id,
            knowledge_base_ids=knowledge_base_ids,
            query=query,
            top_k=top_k,
            min_score=min_score,
            document_ids=document_ids,
            allowed_roles=allowed_roles,
        )


register_vector_retriever("default", HybridPgVectorRetriever())
