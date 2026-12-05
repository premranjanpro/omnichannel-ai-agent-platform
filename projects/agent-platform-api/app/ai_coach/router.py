from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_coach.diagnostics import run_workspace_diagnostics
from app.ai_coach.persona_analyzer import analyze_agent_persona
from app.auth.deps import AuthContext, require_tenant
from app.database.session import get_db

router = APIRouter(prefix="/api/v1/coach", tags=["ai-setup-coach"])


class AnalyzePersonaRequest(BaseModel):
    name: str = Field(default="Puruva", max_length=120)
    industry: str = Field(default="general", max_length=64)
    persona_tone: str = Field(default="problem_solver", max_length=64)
    persona_goal: str = Field(default="", max_length=2000)
    guardrails: str = Field(default="", max_length=2000)
    system_prompt: str = Field(default="", max_length=8000)


@router.get("/diagnostics")
async def get_workspace_diagnostics(
    auth: AuthContext = Depends(require_tenant),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """1-click workspace health & setup coach in English."""
    assert auth.tenant is not None
    return await run_workspace_diagnostics(db, tenant_id=auth.tenant.id)


@router.post("/analyze-persona")
async def analyze_persona_endpoint(
    body: AnalyzePersonaRequest,
    _auth: AuthContext = Depends(require_tenant),
) -> dict[str, Any]:
    """Analyze an agent's persona & prompt against its industry and return Pros, Cons, and Improved Draft."""
    return analyze_agent_persona(
        name=body.name,
        industry=body.industry,
        persona_tone=body.persona_tone,
        persona_goal=body.persona_goal,
        guardrails=body.guardrails,
        system_prompt=body.system_prompt,
    )
