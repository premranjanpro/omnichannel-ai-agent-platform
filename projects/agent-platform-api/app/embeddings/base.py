from abc import ABC, abstractmethod


class EmbeddingProvider(ABC):
    """Provider-neutral interface for generating text embeddings."""

    provider_name: str

    @abstractmethod
    async def embed_texts(
        self,
        texts: list[str],
        *,
        model: str,
        dimensions: int,
    ) -> list[list[float]]:
        """Return one embedding vector per input text."""
