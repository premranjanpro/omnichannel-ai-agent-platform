"""Background Eval Suite execution task."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from app.database.models import Agent, AuditLog, EvalSuite
from app.database.session import AsyncSessionLocal, set_tenant_rls_context
from app.orchestration.runtime import CanonicalMessage, run_agent_turn


async def process_eval_suite_run(
    ctx: dict, tenant_id_str: str, eval_suite_id_str: str
) -> dict[str, float | str]:
    """Run all test cases in a tenant EvalSuite against the active agent (dry_run playground mode)."""
    session_factory = ctx.get("session_factory") or AsyncSessionLocal
    tenant_id = UUID(tenant_id_str)
    suite_id = UUID(eval_suite_id_str)

    async with session_factory() as db:
        await set_tenant_rls_context(db, tenant_id=tenant_id)
        res = await db.execute(
            select(EvalSuite).where(EvalSuite.id == suite_id, EvalSuite.tenant_id == tenant_id)
        )
        suite = res.scalar_one_or_none()
        if suite is None:
            raise ValueError(f"EvalSuite {suite_id} not found")

        ag_res = await db.execute(
            select(Agent).where(Agent.tenant_id == tenant_id, Agent.status == "active").limit(1)
        )
        agent = ag_res.scalar_one_or_none()
        if agent is None:
            raise ValueError("No active agent found for eval run")

        cases = suite.test_cases_json or []
        passed = 0
        for case in cases:
            query = str(case.get("prompt") or case.get("query") or "")
            expected = [str(k).lower() for k in (case.get("expected_keywords") or [])]
            turn = await run_agent_turn(
                db,
                CanonicalMessage(
                    tenant_id=tenant_id,
                    agent_id=suite.agent_id or agent.id,
                    text=query,
                    channel="playground",
                    external_user_id=f"eval-{suite.id}",
                ),
            )
            low = (turn.reply or "").lower()
            if turn.reply and (not expected or all(kw in low for kw in expected)):
                passed += 1

        score = round(passed / max(1, len(cases)), 4)
        suite.last_pass_rate = score
        suite.last_passed = score >= suite.min_pass_rate
        db.add(
            AuditLog(
                tenant_id=tenant_id,
                action="worker.eval_suite_completed",
                target_type="eval_suite",
                target_id=str(suite.id),
                details_json={"score": score, "cases": len(cases), "passed": passed},
            )
        )
        await db.commit()
        return {"eval_suite_id": str(suite.id), "score": score, "passed": passed}
