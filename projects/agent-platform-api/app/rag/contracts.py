"""Common RAG & Vector Retrieval Contracts and Registry.

Allows swapping pgvector/BM25 hybrid retrieval with an in-memory mock,
Qdrant, Pinecone, or any external vector store without modifying Agent Runtime
or RAG Pipeline orchestration.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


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


class VectorRetriever(ABC):
    """Provider-neutral contract for tenant-scoped knowledge retrieval."""

    retriever_name: str

    @abstractmethod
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
        """Search knowledge bases and return ranked RetrievedChunk results."""


_RETRIEVERS: dict[str, VectorRetriever] = {}


def register_vector_retriever(name: str, retriever: VectorRetriever) -> None:
    """Register or replace a named VectorRetriever implementation."""
    _RETRIEVERS[name.strip().lower()] = retriever


def get_vector_retriever(name: str | None = None) -> VectorRetriever | None:
    """Resolve a registered VectorRetriever (defaults to 'default')."""
    key = (name or "default").strip().lower()
    return _RETRIEVERS.get(key) or _RETRIEVERS.get("default")


def list_vector_retrievers() -> list[str]:
    return sorted(_RETRIEVERS.keys())


def reset_vector_retrievers() -> None:
    _RETRIEVERS.clear()
