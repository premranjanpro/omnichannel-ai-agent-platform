import hashlib
import math
import re

from app.embeddings.base import EmbeddingProvider

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class MockEmbeddingProvider(EmbeddingProvider):
    """Deterministic unit-normalized feature-hashing embeddings for offline tests."""

    provider_name = "mock"

    def _embed_single(self, text: str, dimensions: int) -> list[float]:
        vec = [0.0] * dimensions
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec

        # Unigrams + bigrams hashed into fixed dimensions
        features = list(tokens) + [
            f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)
        ]
        for feat in features:
            digest = hashlib.sha256(feat.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % dimensions
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [round(v / norm, 6) for v in vec]
        return vec

    async def embed_texts(
        self,
        texts: list[str],
        *,
        model: str,
        dimensions: int,
    ) -> list[list[float]]:
        return [self._embed_single(t, dimensions) for t in texts]
