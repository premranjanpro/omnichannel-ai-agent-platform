import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.database.models import Agent, AgentExecutionRun, AgentExecutionStep
from app.mcp.hub import redact_sensitive
from app.tools.discovery import discover_relevant_tools
from app.tools.unified_registry import collect_agent_tools, execute_unified_tool


@dataclass
class PlannedStep:
    step_key: str
    step_order: int
    title: str
    assigned_agent_slug: str = "default"
    tool_name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    parallel_group: str | None = None
    depends_on: list[str] = field(default_factory=list)
    condition: dict[str, Any] | None = None
    requires_confirmation: bool = False
    verify_tool_name: str = ""
    verify_arguments: dict[str, Any] = field(default_factory=dict)
    compensation_policy: str = "pending_payment"  # pending_payment | none | rollback


def _evaluate_step_condition(cond: dict[str, Any] | None, context: dict[str, Any]) -> bool:
    if not cond:
        return True
    var = str(cond.get("variable", ""))
    op = str(cond.get("operator", "exists"))
    expected = cond.get("value")
    actual = context.get(var)
    if op == "gt":
        try:
            return float(actual) > float(expected)
        except (TypeError, ValueError):
            return False
    if op == "equals":
        return str(actual).lower() == str(expected).lower()
    return bool(actual)


def create_dynamic_plan_from_tools(
    *,
    user_request: str,
    available_tool_names: list[str],
    specialist_slugs: list[str] | None = None,
) -> tuple[str, list[PlannedStep]]:
    """Build a structured multi-step ExecutionPlan from intent + available tools/specialists."""
    q = user_request.lower()
    steps: list[PlannedStep] = []
    specs = specialist_slugs or []
    booking_agent = next((s for s in specs if "book" in s or "sales" in s), "default")
    payment_agent = next((s for s in specs if "pay" in s or "bill" in s), "default")
    ops_agent = next((s for s in specs if "ops" in s or "driver" in s or "follow" in s), "default")

    def _find_tool(*keywords: str) -> str:
        for name in available_tool_names:
            low = name.lower()
            if all(k in low for k in keywords):
                return name
        for name in available_tool_names:
            low = name.lower()
            if any(k in low for k in keywords):
                return name
        return ""

    is_booking = any(k in q for k in ("book", "cab", "appointment", "tour", "ertiga", "sedan", "reserve"))
    intent = "booking_workflow" if is_booking else "general_assistance"

    order = 1
    search_tool = _find_tool("search") or _find_tool("available") or _find_tool("doctor")
    fare_tool = _find_tool("fare") or _find_tool("quote") or _find_tool("calculate")
    book_tool = _find_tool("create", "book") or _find_tool("book")
    pay_tool = _find_tool("payment")
    verify_tool = _find_tool("status") or _find_tool("get_booking")

    parallel_deps: list[str] = []
    if search_tool:
        steps.append(
            PlannedStep(
                step_key="s1_search",
                step_order=order,
                title=f"Search availability ({search_tool})",
                assigned_agent_slug=booking_agent,
                tool_name=search_tool,
                parallel_group="pg_discover",
            )
        )
        parallel_deps.append("s1_search")
        order += 1

    if fare_tool:
        steps.append(
            PlannedStep(
                step_key="s2_fare",
                step_order=order,
                title=f"Calculate fare / quotation ({fare_tool})",
                assigned_agent_slug=booking_agent,
                tool_name=fare_tool,
                parallel_group="pg_discover",
            )
        )
        parallel_deps.append("s2_fare")
        order += 1

    if book_tool:
        steps.append(
            PlannedStep(
                step_key="s3_book",
                step_order=order,
                title=f"Create booking ({book_tool})",
                assigned_agent_slug=booking_agent,
                tool_name=book_tool,
                depends_on=list(parallel_deps),
                requires_confirmation=True,
                verify_tool_name=verify_tool,
                compensation_policy="pending_payment",
            )
        )
        order += 1

    if pay_tool:
        steps.append(
            PlannedStep(
                step_key="s4_payment",
                step_order=order,
                title=f"Generate payment link ({pay_tool})",
                assigned_agent_slug=payment_agent,
                tool_name=pay_tool,
                depends_on=["s3_book"] if book_tool else list(parallel_deps),
                compensation_policy="pending_payment",
            )
        )
        order += 1

    if not steps:
        steps.append(
            PlannedStep(
                step_key="s1_assist",
                step_order=1,
                title="Analyze request & respond",
                assigned_agent_slug=ops_agent,
                tool_name="",
            )
        )
    return intent, steps


async def _run_step_executor(
    db: AsyncSession,
    *,
    run: AgentExecutionRun,
    step: AgentExecutionStep,
    bindings: dict[str, Any],
    custom_executor: Callable[[AgentExecutionStep, dict[str, Any]], Awaitable[dict[str, Any]]] | None,
) -> dict[str, Any]:
    if custom_executor is not None:
        return await custom_executor(step, dict(run.context_json or {}))
    if not step.tool_name:
        return {"status": "ok", "note": "Reasoning step completed"}
    binding = bindings.get(step.tool_name)
    if binding is None:
        return {"error": f"Tool '{step.tool_name}' not available for agent"}
    res = await execute_unified_tool(
        db,
        tenant_id=run.tenant_id,
        agent_id=run.agent_id or run.tenant_id,
        conversation_id=run.conversation_id or run.id,
        binding=binding,
        arguments={**(step.input_json or {}), "_confirmed": True},
    )
    return res


async def create_and_run_orchestration(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    user_request: str,
    channel: str = "api",
    conversation_id: UUID | None = None,
    planned_steps: list[PlannedStep] | None = None,
    intent: str | None = None,
    initial_context: dict[str, Any] | None = None,
    custom_executor: Callable[[AgentExecutionStep, dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
) -> AgentExecutionRun:
    """Create a durable AgentExecutionRun with PostgreSQL step checkpoints and execute ready/parallel steps."""
    bindings = await collect_agent_tools(db, tenant_id=tenant_id, agent_id=agent_id, audience_role="all")
    relevant_specs = discover_relevant_tools(user_request, bindings, top_k=12)

    if planned_steps is None:
        specialists = (
            await db.execute(
                select(Agent.slug).where(Agent.tenant_id == tenant_id, Agent.is_public.is_(False), Agent.status == "active")
            )
        ).scalars().all()
        detected_intent, planned_steps = create_dynamic_plan_from_tools(
            user_request=user_request,
            available_tool_names=[s.name for s in relevant_specs],
            specialist_slugs=list(specialists),
        )
        intent = intent or detected_intent

    run = AgentExecutionRun(
        tenant_id=tenant_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        channel=channel,
        user_request=user_request,
        intent=intent or "orchestrated_task",
        status="PENDING",
        plan_json=[
            {
                "step_key": s.step_key,
                "title": s.title,
                "agent": s.assigned_agent_slug,
                "tool": s.tool_name,
                "parallel_group": s.parallel_group,
                "depends_on": s.depends_on,
                "requires_confirmation": s.requires_confirmation,
                "verify_tool_name": s.verify_tool_name,
                "compensation_policy": s.compensation_policy,
            }
            for s in planned_steps
        ],
        context_json=dict(initial_context or {}),
    )
    db.add(run)
    await db.flush()

    for s in planned_steps:
        db.add(
            AgentExecutionStep(
                run_id=run.id,
                tenant_id=tenant_id,
                step_key=s.step_key,
                step_order=s.step_order,
                title=s.title,
                assigned_agent_slug=s.assigned_agent_slug,
                tool_name=s.tool_name,
                parallel_group=s.parallel_group,
                depends_on_json=s.depends_on,
                status="PENDING",
                input_json=s.arguments,
            )
        )
    await db.commit()
    await db.refresh(run)
    return await resume_orchestration_run(db, run=run, custom_executor=custom_executor)


async def resume_orchestration_run(
    db: AsyncSession,
    *,
    run: AgentExecutionRun,
    approve_waiting: bool = False,
    custom_executor: Callable[[AgentExecutionStep, dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
) -> AgentExecutionRun:
    """Resume a durable AgentExecutionRun from its PostgreSQL step checkpoints (parallel + verify + compensate)."""
    run.status = "RUNNING"
    bindings = (
        await collect_agent_tools(db, tenant_id=run.tenant_id, agent_id=run.agent_id, audience_role="all")
        if run.agent_id
        else {}
    )
    plan_meta = {p["step_key"]: p for p in (run.plan_json or []) if "step_key" in p}

    steps = list(
        (
            await db.execute(
                select(AgentExecutionStep)
                .where(AgentExecutionStep.run_id == run.id)
                .order_by(AgentExecutionStep.step_order)
            )
        )
        .scalars()
        .all()
    )
    ctx = dict(run.context_json or {})

    if approve_waiting:
        for st in steps:
            if st.status == "WAITING_APPROVAL":
                st.status = "PENDING"
                ctx[f"{st.step_key}_approved"] = True

    while True:
        completed_keys = {st.step_key for st in steps if st.status == "COMPLETED"}
        pending = [st for st in steps if st.status in {"PENDING", "FAILED"}]
        if not pending:
            if any(st.status == "WAITING_APPROVAL" for st in steps):
                run.status = "WAITING_APPROVAL"
            else:
                run.status = "COMPLETED"
            break

        ready = [
            st
            for st in pending
            if all(dep in completed_keys for dep in (st.depends_on_json or []))
        ]
        if not ready:
            if any(st.status == "WAITING_APPROVAL" for st in steps):
                run.status = "WAITING_APPROVAL"
            else:
                run.status = "FAILED"
            break

        # Pause at confirmation gate if required & not yet approved
        first_waiting = next(
            (
                st
                for st in ready
                if (plan_meta.get(st.step_key) or {}).get("requires_confirmation")
                and not ctx.get(f"{st.step_key}_approved")
            ),
            None,
        )
        if first_waiting is not None and len(ready) == 1:
            first_waiting.status = "WAITING_APPROVAL"
            run.status = "WAITING_APPROVAL"
            run.context_json = ctx
            await db.commit()
            await db.refresh(run)
            return run

        # Group ready steps: exclude unapproved confirmation steps from parallel batch
        batch: list[AgentExecutionStep] = []
        for st in ready:
            meta = plan_meta.get(st.step_key) or {}
            if meta.get("requires_confirmation") and not ctx.get(f"{st.step_key}_approved"):
                continue
            batch.append(st)

        if not batch:
            ready[0].status = "WAITING_APPROVAL"
            run.status = "WAITING_APPROVAL"
            run.context_json = ctx
            await db.commit()
            await db.refresh(run)
            return run

        for st in batch:
            st.status = "RUNNING"
        await db.flush()

        async def _exec_one(st: AgentExecutionStep) -> tuple[AgentExecutionStep, dict[str, Any], int]:
            t0 = time.perf_counter()
            try:
                out = await _run_step_executor(
                    db, run=run, step=st, bindings=bindings, custom_executor=custom_executor
                )
            except Exception as exc:
                out = {"error": str(exc)}
            lat = int((time.perf_counter() - t0) * 1000)
            return st, out, lat

        results = await asyncio.gather(*(_exec_one(st) for st in batch))

        failed_any = False
        for st, out, lat in results:
            st.latency_ms = lat
            st.output_json = out if isinstance(out, dict) else {"value": out}
            has_err = bool(isinstance(out, dict) and (out.get("error") or out.get("is_error") or out.get("status") == "error"))
            if has_err:
                st.status = "FAILED"
                st.error_message = str(out.get("error") or out.get("message") or "Step failed")
                failed_any = True
                meta = plan_meta.get(st.step_key) or {}
                policy = meta.get("compensation_policy", "pending_payment")
                if policy == "pending_payment" and any(s.status == "COMPLETED" for s in steps):
                    ctx["compensation_applied"] = "booking_kept_pending_payment"
                    run.status = "COMPENSATED"
                else:
                    run.status = "FAILED"
            else:
                st.status = "COMPLETED"
                st.error_message = ""
                ctx[st.step_key] = out
                meta = plan_meta.get(st.step_key) or {}
                v_tool = meta.get("verify_tool_name")
                if v_tool:
                    v_step = AgentExecutionStep(
                        run_id=run.id,
                        tenant_id=run.tenant_id,
                        step_key=f"{st.step_key}_verify",
                        step_order=st.step_order,
                        title=f"Verify {st.step_key}",
                        assigned_agent_slug="verifier",
                        tool_name=v_tool,
                        status="RUNNING",
                        input_json=st.input_json,
                    )
                    v_out = await _run_step_executor(
                        db, run=run, step=v_step, bindings=bindings, custom_executor=custom_executor
                    )
                    v_ok = not bool(isinstance(v_out, dict) and v_out.get("error"))
                    st.verification_status = "verified" if v_ok else "verification_failed"
                    ctx[f"{st.step_key}_verified"] = v_out
                else:
                    st.verification_status = "not_required"

        run.context_json = dict(ctx)
        flag_modified(run, "context_json")
        await db.commit()
        if failed_any:
            await db.refresh(run)
            return run

    run.context_json = dict(ctx)
    flag_modified(run, "context_json")
    if run.status == "COMPLETED":
        run.final_response = f"Completed {len([s for s in steps if s.status == 'COMPLETED'])} orchestrated step(s)."
    await db.commit()
    await db.refresh(run)
    return run


async def build_run_replay(db: AsyncSession, *, run: AgentExecutionRun) -> dict[str, Any]:
    """Build a sanitized chronological Agent Run Replay timeline with sensitive values redacted."""
    steps = list(
        (
            await db.execute(
                select(AgentExecutionStep)
                .where(AgentExecutionStep.run_id == run.id)
                .order_by(AgentExecutionStep.step_order, AgentExecutionStep.created_at)
            )
        )
        .scalars()
        .all()
    )
    return {
        "run_id": str(run.id),
        "short_code": f"RUN-{str(run.id)[:6].upper()}",
        "intent": run.intent,
        "channel": run.channel,
        "status": run.status,
        "user_request": run.user_request,
        "total_cost_inr": run.total_cost_inr,
        "created_at": run.created_at.isoformat(),
        "timeline": [
            {
                "step_key": s.step_key,
                "order": s.step_order,
                "title": s.title,
                "agent": s.assigned_agent_slug,
                "tool": s.tool_name,
                "parallel_group": s.parallel_group,
                "status": s.status,
                "verification_status": s.verification_status,
                "latency_ms": s.latency_ms,
                "input_summary": redact_sensitive(s.input_json),
                "output_summary": redact_sensitive(s.output_json),
                "error": s.error_message,
            }
            for s in steps
        ],
    }
