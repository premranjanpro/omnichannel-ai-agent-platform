from app.core.config import get_settings
from app.embeddings.base import EmbeddingProvider
from app.embeddings.mock_adapter import MockEmbeddingProvider
from app.embeddings.openai_compatible_adapter import OpenAICompatibleEmbeddingProvider

DEFAULT_EMBED_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "ollama": "http://localhost:11434/v1",
}


def get_embedding_provider(provider_name: str | None = None) -> EmbeddingProvider:
    settings = get_settings()
    selected = (provider_name or settings.embedding_provider or "mock").strip().lower()
    if selected == "mock":
        if getattr(settings, "app_env", "development").lower() == "production":
            raise ValueError(
                "Mock embedding provider is disallowed in production. Configure a real embedding provider."
            )
        return MockEmbeddingProvider()

    base_url = settings.llm_base_url or DEFAULT_EMBED_BASE_URLS.get(selected, "")
    api_key = settings.llm_api_key
    if not base_url:
        raise ValueError(f"Unsupported embedding provider '{selected}'")
    return OpenAICompatibleEmbeddingProvider(
        provider_name=selected,
        api_key=api_key,
        base_url=base_url,
    )
