from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.vault import decrypt_secret_dict
from app.database.models import AIModelConfig, SecretVaultEntry
from app.llm.base import LLMProvider
from app.llm.mock_adapter import MockLLMProvider
from app.llm.openai_compatible_adapter import OpenAICompatibleProvider

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "anthropic": "https://api.anthropic.com/v1",
    "ollama": "http://localhost:11434/v1",
    "vllm": "http://localhost:8008/v1",
}


def get_llm_provider(
    provider_name: str | None = None,
    *,
    api_key_override: str | None = None,
    base_url_override: str | None = None,
) -> LLMProvider:
    """Resolve an LLMProvider instance from explicit config or environment settings."""
    settings = get_settings()
    selected = (provider_name or settings.llm_provider or "mock").strip().lower()

    if selected == "mock":
        return MockLLMProvider()

    base_url = (base_url_override or "").strip() or settings.llm_base_url or DEFAULT_BASE_URLS.get(selected, "")
    api_key = api_key_override if api_key_override is not None else settings.llm_api_key

    if not base_url:
        raise ValueError(f"Unsupported LLM provider '{selected}' without base_url")
    if selected not in {"ollama", "vllm", "local", "custom"} and not api_key:
        raise ValueError(f"API key is required for provider '{selected}'")

    return OpenAICompatibleProvider(
        provider_name=selected,
        api_key=api_key,
        base_url=base_url,
    )


async def resolve_llm_from_config(
    db: AsyncSession,
    *,
    model_config_id: UUID | None,
    fallback_provider: str,
    fallback_model: str,
) -> tuple[LLMProvider, str, str]:
    """Resolve (provider, model_id, model_scope) from AIModelConfig or agent fallback."""
    if model_config_id is not None:
        cfg = await db.get(AIModelConfig, model_config_id)
        if cfg is not None and cfg.is_active:
            api_key: str | None = None
            if cfg.vault_entry_id is not None:
                vault = await db.get(SecretVaultEntry, cfg.vault_entry_id)
                if vault is not None:
                    api_key = str(decrypt_secret_dict(vault.encrypted_blob).get("api_key") or "")

            is_local = cfg.provider.lower() in {"ollama", "vllm", "local"}
            scope = (
                "local_hosted"
                if is_local
                else ("global" if cfg.tenant_id is None else "tenant_byok")
            )
            provider = get_llm_provider(
                cfg.provider,
                api_key_override=api_key,
                base_url_override=cfg.base_url or None,
            )
            return provider, cfg.model_id, scope

    return get_llm_provider(fallback_provider), fallback_model, "default"


async def resolve_llm_with_failover(
    db: AsyncSession,
    *,
    primary_model_config_id: UUID | None,
    fallback_model_ids: list[str | UUID] | None = None,
    fallback_provider: str = "mock",
    fallback_model: str = "mock-gpt-4o",
    include_superadmin_default: bool = True,
) -> list[tuple[LLMProvider, str, str]]:
    """Build an ordered, deduplicated failover chain of (provider, model_id, scope)."""
    chain: list[tuple[LLMProvider, str, str]] = []
    seen_ids: set[UUID] = set()
    seen_pairs: set[tuple[str, str]] = set()

    async def _try_append_config(cid: UUID | None) -> None:
        if cid is None or cid in seen_ids:
            return
        seen_ids.add(cid)
        cfg = await db.get(AIModelConfig, cid)
        if cfg is None or not cfg.is_active:
            return
        try:
            prov, mid, scope = await resolve_llm_from_config(
                db,
                model_config_id=cid,
                fallback_provider=fallback_provider,
                fallback_model=fallback_model,
            )
        except Exception:
            return
        pair = (prov.provider_name, mid)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            chain.append((prov, mid, scope))

    await _try_append_config(primary_model_config_id)

    for raw_id in fallback_model_ids or []:
        try:
            fid = raw_id if isinstance(raw_id, UUID) else UUID(str(raw_id))
        except (ValueError, TypeError):
            continue
        await _try_append_config(fid)

    if include_superadmin_default:
        from app.models_registry.router import get_default_public_global_model

        default_global = await get_default_public_global_model(db)
        if default_global is not None:
            await _try_append_config(default_global.id)

    try:
        fb_prov = get_llm_provider(fallback_provider)
        pair = (fb_prov.provider_name, fallback_model)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            chain.append((fb_prov, fallback_model, "default"))
    except Exception:
        if not chain:
            chain.append((MockLLMProvider(), "mock-gpt-4o", "default"))

    return chain
