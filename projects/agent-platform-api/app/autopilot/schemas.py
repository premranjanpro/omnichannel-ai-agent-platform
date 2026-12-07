from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.tools.effects import EffectClass


class Reversibility(str, Enum):
    REVERSIBLE = "reversible"
    COMPENSATABLE = "compensatable"
    IRREVERSIBLE = "irreversible"


class ActionLayer(str, Enum):
    PLATFORM = "platform"
    BUSINESS_RUNTIME = "business_runtime"


@dataclass
class ActionContext:
    db: AsyncSession
    tenant_id: UUID
    actor_user_id: UUID | None = None
    actor_kind: Literal["user", "ai_autopilot"] = "ai_autopilot"
    dry_run: bool = False
    plan_id: UUID | None = None


class ActionResult(BaseModel):
    action_type: str
    status: Literal["applied", "dry_run", "skipped", "failed"] = "applied"
    reversibility: Reversibility
    effect_class: EffectClass
    dry_run: bool = False
    diff: dict[str, Any] = Field(default_factory=dict)
    applied: dict[str, Any] = Field(default_factory=dict)
    undo: dict[str, Any] | None = None
    compensation: dict[str, Any] | None = None
    error: str | None = None


class SetupActionSpec(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    type: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    why: str = Field(default="", max_length=500)
    payload: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    risk: Literal["safe", "review", "needs_secret", "blocked"] = "review"
    effect_class: EffectClass = EffectClass.WRITE
    reversibility: Reversibility = Reversibility.REVERSIBLE


class Evidence(BaseModel):
    kind: Literal["swagger", "document", "website", "owner_text", "owner_answer"]
    ref: str = Field(min_length=1, max_length=255)
    excerpt: str | None = Field(default=None, max_length=500)


class UserTypeSpec(BaseModel):
    role_key: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)


class OfferingSpec(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=400)
    price_hint: str | None = None
    requires_live_action: bool = False


class BusinessCapability(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=500)
    mode: Literal["live_api", "knowledge_only", "owner_manual", "unavailable"] = "unavailable"
    backing: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    evidence: list[Evidence] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


class BusinessEntity(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    fields: list[str] = Field(default_factory=list)
    source: Literal["api", "rag", "manual"] = "manual"
    id_field: str | None = None


class BusinessRule(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=3, max_length=1000)
    kind: Literal["policy", "limit", "hours", "escalation", "safety"] = "policy"
    evidence: list[Evidence] = Field(default_factory=list)
    enforceable_by: Literal["tool_schema", "guardrail", "prompt_only"] = "prompt_only"


class DataSource(BaseModel):
    field: str = Field(min_length=1, max_length=120)
    origin: Literal["api", "rag", "database", "manual_input"] = "rag"
    ref: str | None = None
    freshness: Literal["live", "static"] = "static"


class JourneyStep(BaseModel):
    capability: str = Field(min_length=1, max_length=120)
    on_fail: Literal["retry", "alternative", "handoff", "stop"] = "handoff"


class Journey(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    trigger_examples: list[str] = Field(default_factory=list)
    steps: list[JourneyStep] = Field(default_factory=list)


class BusinessBlueprint(BaseModel):
    business_name: str = Field(min_length=1, max_length=200)
    industry: str = Field(min_length=1, max_length=80)
    sub_industry: str | None = None
    languages: list[str] = Field(default_factory=lambda: ["en"])
    tone: str = Field(default="friendly_concierge", max_length=64)
    user_types: list[UserTypeSpec] = Field(default_factory=list)
    offerings: list[OfferingSpec] = Field(default_factory=list)
    capabilities: list[BusinessCapability] = Field(default_factory=list)
    entities: list[BusinessEntity] = Field(default_factory=list)
    rules: list[BusinessRule] = Field(default_factory=list)
    data_sources: list[DataSource] = Field(default_factory=list)
    journeys: list[Journey] = Field(default_factory=list)
    channels_wanted: list[str] = Field(default_factory=lambda: ["web_chat"])
    unknowns: list[str] = Field(default_factory=list)
    overall_confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class SetupQuestion(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=3, max_length=500)
    kind: Literal["choice", "text", "secret", "file", "confirm"] = "text"
    options: list[str] | None = None
    affects_actions: list[str] = Field(default_factory=list)
    priority: int = Field(default=50, ge=1, le=100)
