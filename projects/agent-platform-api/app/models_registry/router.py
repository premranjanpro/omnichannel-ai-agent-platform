from datetime import datetime
from typing import Any
from uuid import UUID

from app.auth.deps import AuthContext, require_permission, require_superadmin, require_tenant
from app.core.vault import encrypt_secret_dict
from app.database.models import Agent, AIModelConfig, AuditLog, SecretVaultEntry
from app.database.session import get_db
from app.llm.base import ChatMessage
from app.llm.factory import resolve_llm_from_config
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", tags=["ai-models-registry"])

ALLOWED_PROVIDERS = (
    r"^(openai|gemini|groq|anthropic|openrouter|ollama|vllm|custom|mock)$"
)


class CreateModelConfigRequest(BaseModel):
    display_name: str = Field(min_length=2, max_length=120)
    provider: str = Field(pattern=ALLOWED_PROVIDERS)
    model_id: str = Field(min_length=1, max_length=160)
    base_url: str = Field(default="", max_length=500)
    api_key: str = Field(default="", max_length=1024)
    is_default: bool = False
    is_public: bool = False


class UpdateGlobalModelRequest(BaseModel):
    is_active: bool | None = None
    is_public: bool | None = None
    is_default: bool | None = None


class UpdateTenantModelRequest(BaseModel):
    is_active: bool | None = None
    is_default: bool | None = None


class ModelConfigOut(BaseModel):
    id: UUID
    scope: str
    display_name: str
    provider: str
    model_id: str
    base_url: str
    has_api_key: bool
    is_default: bool
    is_active: bool
    is_public: bool = False
    created_at: datetime


async def get_default_public_global_model(db: AsyncSession) -> AIModelConfig | None:
    """Return the Superadmin's default active+public global model (or latest active+public)."""
    res = await db.execute(
        select(AIModelConfig)
        .where(
            AIModelConfig.tenant_id.is_(None),
            AIModelConfig.is_active.is_(True),
            AIModelConfig.is_public.is_(True),
        )
        .order_by(desc(AIModelConfig.is_default), desc(AIModelConfig.created_at))
        .limit(1)
    )
    return res.scalar_one_or_none()


async def get_preferred_model_for_tenant(
    db: AsyncSession,
    *,
    tenant_id: UUID | None,
) -> AIModelConfig | None:
    """Prefer the tenant's active BYOK default model, falling back to the global public default."""
    if tenant_id is not None:
        tenant_res = await db.execute(
            select(AIModelConfig)
            .where(
                AIModelConfig.tenant_id == tenant_id,
                AIModelConfig.is_active.is_(True),
            )
            .order_by(desc(AIModelConfig.is_default), desc(AIModelConfig.created_at))
            .limit(1)
        )
        tenant_model = tenant_res.scalar_one_or_none()
        if tenant_model is not None:
            return tenant_model
    return await get_default_public_global_model(db)


def _to_out(m: AIModelConfig) -> ModelConfigOut:
    scope = (
        "local_hosted"
        if m.provider in {"ollama", "vllm"}
        else ("global" if m.tenant_id is None else "tenant_byok")
    )
    return ModelConfigOut(
        id=m.id,
        scope=scope,
        display_name=m.display_name,
        provider=m.provider,
        model_id=m.model_id,
        base_url=m.base_url,
        has_api_key=m.vault_entry_id is not None,
        is_default=m.is_default,
        is_active=m.is_active,
        is_public=bool(getattr(m, "is_public", False)),
        created_at=m.created_at,
    )


async def _create_model_entry(
    db: AsyncSession,
    *,
    tenant_id: UUID | None,
    actor_user_id: UUID,
    body: CreateModelConfigRequest,
) -> AIModelConfig:
    if body.provider in {"ollama", "vllm", "custom"} and not body.base_url and body.provider != "ollama":
        pass
    vault_id: UUID | None = None
    if body.api_key:
        from uuid import uuid4

        vault = SecretVaultEntry(
            tenant_id=tenant_id,
            scope="model",
            name=f"{body.provider}-{body.model_id}-{uuid4().hex[:6]}"[:120],
            encrypted_blob=encrypt_secret_dict({"api_key": body.api_key}),
        )
        db.add(vault)
        await db.flush()
        vault_id = vault.id

    if body.is_default and tenant_id is None:
        prev_globals = (
            await db.execute(select(AIModelConfig).where(AIModelConfig.tenant_id.is_(None)))
        ).scalars().all()
        for pm in prev_globals:
            pm.is_default = False

    cfg = AIModelConfig(
        tenant_id=tenant_id,
        display_name=body.display_name.strip(),
        provider=body.provider,
        model_id=body.model_id.strip(),
        base_url=body.base_url.strip(),
        vault_entry_id=vault_id,
        is_default=body.is_default,
        is_active=True,
        is_public=(body.is_public if tenant_id is None else False),
    )
    db.add(cfg)
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="model_config.created",
            target_type="ai_model_config",
            target_id=body.model_id,
            details_json={"provider": body.provider, "global": tenant_id is None},
        )
    )
    await db.commit()
    await db.refresh(cfg)
    return cfg


@router.post("/admin/models", response_model=ModelConfigOut, status_code=status.HTTP_201_CREATED)
async def create_global_model(
    body: CreateModelConfigRequest,
    auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ModelConfigOut:
    """Superuser (premranjan.pro@gmail.com) adds a Global Cloud or Local/Hosted AI model."""
    cfg = await _create_model_entry(
        db, tenant_id=None, actor_user_id=auth.user.id, body=body
    )
    return _to_out(cfg)


@router.get("/admin/models", response_model=list[ModelConfigOut])
async def list_global_models(
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[ModelConfigOut]:
    res = await db.execute(
        select(AIModelConfig)
        .where(AIModelConfig.tenant_id.is_(None))
        .order_by(desc(AIModelConfig.created_at))
    )
    return [_to_out(m) for m in res.scalars().all()]


@router.patch("/admin/models/{model_config_id}", response_model=ModelConfigOut)
async def update_global_model(
    model_config_id: UUID,
    body: UpdateGlobalModelRequest,
    _auth: AuthContext = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
) -> ModelConfigOut:
    """Superadmin toggles Active/Deactive or Public/Private visibility on a Global model."""
    cfg = (
        await db.execute(
            select(AIModelConfig).where(
                AIModelConfig.id == model_config_id,
                AIModelConfig.tenant_id.is_(None),
            )
        )
    ).scalar_one_or_none()
    if cfg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Global model config not found")
    if body.is_active is not None:
        cfg.is_active = body.is_active
    if body.is_public is not None:
        cfg.is_public = body.is_public
    if body.is_default is not None:
        if body.is_default:
            prev_globals = (
                await db.execute(select(AIModelConfig).where(AIModelConfig.tenant_id.is_(None), AIModelConfig.id != cfg.id))
            ).scalars().all()
            for pm in prev_globals:
                pm.is_default = False
        cfg.is_default = body.is_default
    await db.commit()
    await db.refresh(cfg)
    return _to_out(cfg)


@router.post("/models", response_model=ModelConfigOut, status_code=status.HTTP_201_CREATED)
async def create_tenant_model(
    body: CreateModelConfigRequest,
    auth: AuthContext = Depends(require_permission("models", "add")),
    db: AsyncSession = Depends(get_db),
) -> ModelConfigOut:
    """Tenant adds their own AI model (OpenAI, Gemini, Groq, OpenRouter, or Local Ollama/vLLM)."""
    assert auth.tenant is not None
    cfg = await _create_model_entry(
        db, tenant_id=auth.tenant.id, actor_user_id=auth.user.id, body=body
    )
    return _to_out(cfg)


@router.patch("/models/{model_config_id}", response_model=ModelConfigOut)
async def update_tenant_model(
    model_config_id: UUID,
    body: UpdateTenantModelRequest,
    auth: AuthContext = Depends(require_permission("models", "edit")),
    db: AsyncSession = Depends(get_db),
) -> ModelConfigOut:
    """Tenant toggles Active/Deactive on their own BYOK model (cannot set public)."""
    assert auth.tenant is not None
    cfg = (
        await db.execute(
            select(AIModelConfig).where(
                AIModelConfig.id == model_config_id,
                AIModelConfig.tenant_id == auth.tenant.id,
            )
        )
    ).scalar_one_or_none()
    if cfg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant model config not found")
    if body.is_active is not None:
        cfg.is_active = body.is_active
    if body.is_default is not None:
        if body.is_default:
            prev_globals = (
                await db.execute(select(AIModelConfig).where(AIModelConfig.tenant_id.is_(None), AIModelConfig.id != cfg.id))
            ).scalars().all()
            for pm in prev_globals:
                pm.is_default = False
        cfg.is_default = body.is_default
    await db.commit()
    await db.refresh(cfg)
    return _to_out(cfg)


@router.get("/models", response_model=list[ModelConfigOut])
async def list_available_models(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> list[ModelConfigOut]:
    """List Public+Active Global platform models + this tenant's own configured models."""
    from sqlalchemy import and_

    assert auth.tenant is not None
    res = await db.execute(
        select(AIModelConfig)
        .where(
            or_(
                AIModelConfig.tenant_id == auth.tenant.id,
                and_(
                    AIModelConfig.tenant_id.is_(None),
                    AIModelConfig.is_active.is_(True),
                    AIModelConfig.is_public.is_(True),
                ),
            ),
        )
        .order_by(desc(AIModelConfig.created_at))
    )
    return [_to_out(m) for m in res.scalars().all()]


@router.post("/models/{model_config_id}/test")
async def test_model_config(
    model_config_id: UUID,
    auth: AuthContext = Depends(require_permission("models", "read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Smoke-test a configured Global or Tenant AI model."""
    assert auth.tenant is not None
    res = await db.execute(
        select(AIModelConfig).where(
            AIModelConfig.id == model_config_id,
            or_(
                AIModelConfig.tenant_id.is_(None),
                AIModelConfig.tenant_id == auth.tenant.id,
            ),
        )
    )
    cfg = res.scalar_one_or_none()
    if cfg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model config not found")

    provider, model_id, scope = await resolve_llm_from_config(
        db,
        model_config_id=cfg.id,
        fallback_provider=cfg.provider,
        fallback_model=cfg.model_id,
    )
    reply = await provider.generate([ChatMessage(role="user", content="Say OK")], model=model_id)
    return {"status": "ok", "scope": scope, "model": reply.model, "reply": reply.content[:120]}


@router.post("/models/{model_config_id}/set-default")
async def set_default_model_config(
    model_config_id: UUID,
    auth: AuthContext = Depends(require_permission("models", "edit")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Bind this AI Model as active default across all agents in the current tenant."""
    assert auth.tenant is not None
    res = await db.execute(
        select(AIModelConfig).where(
            AIModelConfig.id == model_config_id,
            or_(
                AIModelConfig.tenant_id.is_(None),
                AIModelConfig.tenant_id == auth.tenant.id,
            ),
        )
    )
    cfg = res.scalar_one_or_none()
    if cfg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model config not found")

    # Clear previous tenant defaults
    prev_res = await db.execute(
        select(AIModelConfig).where(AIModelConfig.tenant_id == auth.tenant.id)
    )
    for m in prev_res.scalars().all():
        m.is_default = m.id == cfg.id

    ag_res = await db.execute(select(Agent).where(Agent.tenant_id == auth.tenant.id))
    updated_agents = 0
    for ag in ag_res.scalars().all():
        ag.model_config_id = cfg.id
        ag.llm_provider = cfg.provider
        ag.llm_model = cfg.model_id
        updated_agents += 1

    db.add(
        AuditLog(
            tenant_id=auth.tenant.id,
            actor_user_id=auth.user.id,
            action="model_config.set_default",
            target_type="ai_model_config",
            target_id=cfg.model_id,
            details_json={"provider": cfg.provider, "updated_agents": updated_agents},
        )
    )
    await db.commit()
    return {
        "status": "activated",
        "model_config_id": str(cfg.id),
        "provider": cfg.provider,
        "model_id": cfg.model_id,
        "updated_agents": updated_agents,
    }
