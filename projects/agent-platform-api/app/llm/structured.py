import json
import re
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar
from uuid import UUID

from app.billing_cost.ledger import get_today_cost_inr, record_cost_entry
from app.database.models import Tenant
from app.llm.base import ChatMessage, LLMProvider
from app.llm.factory import resolve_llm_with_failover
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T", bound=BaseModel)

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


class BudgetExceededError(RuntimeError):
    """Raised when a tenant exceeds its daily autopilot LLM budget."""


class StructuredGenerationError(RuntimeError):
    """Raised when structured JSON generation fails after all repairs and failovers."""


@dataclass
class StructuredResult(Generic[T]):
    value: T
    model_used: str
    provider_used: str
    attempts: int
    cost_inr: float
    input_tokens: int
    output_tokens: int


def extract_json_payload(raw: str) -> str:
    """Strip markdown code fences and isolate the outermost JSON object or array."""
    text = (raw or "").strip()
    fence = _FENCE_RE.search(text)
    if fence:
        text = fence.group(1).strip()

    first_obj = text.find("{")
    first_arr = text.find("[")
    starts = [i for i in (first_obj, first_arr) if i != -1]
    if not starts:
        return text
    start = min(starts)
    open_ch = text[start]
    close_ch = "}" if open_ch == "{" else "]"
    end = text.rfind(close_ch)
    if end > start:
        return text[start : end + 1]
    return text[start:]


async def generate_structured(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    schema: type[T],
    system: str,
    user: str,
    tier: Literal["fast", "deep"] = "deep",
    max_repairs: int = 2,
    model_config_id: UUID | None = None,
    fallback_model_ids: list[str | UUID] | None = None,
    providers_override: list[tuple[LLMProvider, str, str]] | None = None,
) -> StructuredResult[T]:
    """Call LLM -> extract JSON -> validate with Pydantic -> repair loop -> failover chain."""
    tenant = await db.get(Tenant, tenant_id)
    if tenant is not None:
        budget_cap = float(getattr(tenant, "autopilot_budget_inr", 50.0) or 0.0)
        if budget_cap > 0:
            spent_today = await get_today_cost_inr(db, tenant_id=tenant_id)
            if spent_today >= budget_cap:
                raise BudgetExceededError(
                    f"Autopilot daily budget exceeded ({spent_today:.2f} / {budget_cap:.2f} INR)"
                )

    schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
    strict_system = (
        f"{system.strip()}\n\n"
        "You MUST respond with ONLY a single valid JSON object matching this exact JSON Schema "
        "(no prose, no markdown outside JSON):\n"
        f"{schema_json}"
    )

    resolved_model_config_id = model_config_id
    if resolved_model_config_id is None and providers_override is None:
        from app.models_registry.router import get_preferred_model_for_tenant

        preferred = await get_preferred_model_for_tenant(db, tenant_id=tenant_id)
        if preferred is not None:
            resolved_model_config_id = preferred.id

    from app.core.config import get_settings

    settings = get_settings()
    env_provider = (settings.llm_provider or "mock").strip() or "mock"
    env_model = (settings.llm_model or "").strip() or ("mock-gpt-4o" if tier == "deep" else "mock-fast")

    candidates = providers_override or await resolve_llm_with_failover(
        db,
        primary_model_config_id=resolved_model_config_id,
        fallback_model_ids=fallback_model_ids,
        fallback_provider=env_provider,
        fallback_model=env_model,
    )

    last_errors: list[str] = []
    total_attempts = 0
    total_in = 0
    total_out = 0

    for provider, model_id, _scope in candidates:
        messages = [
            ChatMessage(role="system", content=strict_system),
            ChatMessage(role="user", content=user),
        ]
        provider_failed = False

        for _attempt in range(max_repairs + 1):
            total_attempts += 1
            try:
                res = await provider.generate(messages, model=model_id, temperature=0.1)
            except Exception as exc:
                last_errors.append(f"{provider.provider_name}/{model_id}: {exc}")
                provider_failed = True
                break

            total_in += res.input_tokens
            total_out += res.output_tokens
            raw_json = extract_json_payload(res.content)
            try:
                parsed = schema.model_validate_json(raw_json)
            except (ValidationError, json.JSONDecodeError, ValueError) as val_exc:
                err_msg = str(val_exc)[:800]
                last_errors.append(f"{provider.provider_name}/{model_id} validation: {err_msg}")
                messages.append(ChatMessage(role="assistant", content=res.content))
                messages.append(
                    ChatMessage(
                        role="user",
                        content=(
                            "Your previous JSON failed schema validation with this error:\n"
                            f"{err_msg}\n"
                            "Return ONLY corrected valid JSON matching the schema."
                        ),
                    )
                )
                continue

            entry = await record_cost_entry(
                db,
                tenant_id=tenant_id,
                agent_id=None,
                model_tier=tier,
                model_id=res.model or model_id,
                input_tokens=total_in,
                output_tokens=total_out,
                provider=provider.provider_name,
                channel="autopilot",
                category="autopilot",
            )
            cost_inr = float(entry.actual_cost_inr) if entry is not None else 0.0
            return StructuredResult(
                value=parsed,
                model_used=res.model or model_id,
                provider_used=provider.provider_name,
                attempts=total_attempts,
                cost_inr=cost_inr,
                input_tokens=total_in,
                output_tokens=total_out,
            )

        if not provider_failed:
            # Validation exhausted on this provider; try next candidate if available
            continue

    raise StructuredGenerationError(
        f"Structured generation for {schema.__name__} failed after {total_attempts} attempt(s): "
        + " | ".join(last_errors[-3:])
    )
