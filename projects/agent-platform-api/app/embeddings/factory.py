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


def get_embedding_provider(
    provider_name: str | None = None,
    *,
    api_key_override: str | None = None,
    base_url_override: str | None = None,
) -> EmbeddingProvider:
    settings = get_settings()
    selected = (provider_name or settings.embedding_provider or "mock").strip().lower()
    if selected == "mock":
        if getattr(settings, "app_env", "development").lower() == "production":
            raise ValueError(
                "Mock embedding provider is disallowed in production. Configure a real embedding provider."
            )
        return MockEmbeddingProvider()

    base_url = base_url_override or settings.llm_base_url or DEFAULT_EMBED_BASE_URLS.get(selected, "")
    api_key = api_key_override or settings.llm_api_key
    if not base_url:
        raise ValueError(f"Unsupported embedding provider '{selected}'")
    return OpenAICompatibleEmbeddingProvider(
        provider_name=selected,
        api_key=api_key,
        base_url=base_url,
    )


async def resolve_default_embedding_config(db, tenant_id) -> tuple[str, str, int]:
    """Pick a live embedding provider (Gemini/OpenAI) if configured for tenant or public global, else mock."""
    import uuid

    from app.database.models import AIModelConfig
    from sqlalchemy import desc, or_, select

    tid = uuid.UUID(str(tenant_id)) if tenant_id and not isinstance(tenant_id, uuid.UUID) else tenant_id
    res = await db.execute(
        select(AIModelConfig)
        .where(
            AIModelConfig.provider.in_(["gemini", "openai"]),
            AIModelConfig.is_active.is_(True),
            AIModelConfig.vault_entry_id.is_not(None),
            or_(
                AIModelConfig.tenant_id == tid,
                AIModelConfig.tenant_id.is_(None) & AIModelConfig.is_public.is_(True),
            ),
        )
        .order_by(desc(AIModelConfig.tenant_id.is_not(None)), desc(AIModelConfig.is_default))
        .limit(1)
    )
    cfg = res.scalar_one_or_none()
    if cfg is not None:
        if cfg.provider == "gemini":
            return "gemini", "gemini-embedding-001", 1536
        return "openai", "text-embedding-3-small", 1536
    return "mock", "text-embedding-3-small", 128
