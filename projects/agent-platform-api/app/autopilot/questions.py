from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.autopilot.schemas import BusinessBlueprint, SetupQuestion
from app.database.models import SetupAction, SetupQuestionRecord


async def generate_setup_questions(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    plan_id: UUID,
    blueprint: BusinessBlueprint,
    actions: list[SetupAction],
    max_questions: int = 5,
) -> list[SetupQuestionRecord]:
    """Generate at most max_questions high-priority questions from unknowns, missing APIs, and secrets."""
    candidates: list[SetupQuestion] = []

    # 1. Secret / credential questions for needs_secret actions (highest priority)
    for act in actions:
        if act.risk == "needs_secret":
            candidates.append(
                SetupQuestion(
                    key=f"secret.{act.key}",
                    text=f"Provide credentials/API key needed for '{act.title}'.",
                    kind="secret",
                    affects_actions=[act.key],
                    priority=100,
                )
            )

    # 2. Unavailable capabilities that lack an API integration
    for cap in blueprint.capabilities:
        if cap.mode == "unavailable":
            candidates.append(
                SetupQuestion(
                    key=f"capability.{cap.key}",
                    text=(
                        f"Do you have an API or document for '{cap.title}'? "
                        "If not, the agent will clearly inform users that live checks are unavailable."
                    ),
                    kind="choice",
                    options=["Connect API / Swagger", "Upload Policy Document", "Keep Unavailable (Honest Fallback)"],
                    affects_actions=[a.key for a in actions if a.type == "create_agent"],
                    priority=80,
                )
            )

    # 3. Explicit blueprint unknowns
    for idx, unk in enumerate(blueprint.unknowns):
        cleaned = unk.strip()
        if not cleaned:
            continue
        candidates.append(
            SetupQuestion(
                key=f"unknown.{idx + 1}",
                text=cleaned if cleaned.endswith("?") else f"Please clarify: {cleaned}",
                kind="text",
                affects_actions=[a.key for a in actions if a.type in {"create_kb", "create_agent"}],
                priority=60 - idx,
            )
        )

    # Sort by priority descending and cap to max_questions
    candidates.sort(key=lambda q: q.priority, reverse=True)
    selected = candidates[:max_questions]

    rows: list[SetupQuestionRecord] = []
    for q in selected:
        row = SetupQuestionRecord(
            tenant_id=tenant_id,
            plan_id=plan_id,
            key=q.key,
            kind=q.kind,
            text=q.text,
            options_json=q.options,
            affects_actions_json=q.affects_actions,
            priority=q.priority,
            status="open",
        )
        db.add(row)
        rows.append(row)

    await db.flush()
    return rows
