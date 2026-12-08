import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from app.core.redaction import redact_summary
from app.database.models import Agent, AgentExecutionRun, AgentExecutionStep
from app.database.session import AsyncSessionLocal
from app.llm.base import ChatMessage
from app.llm.factory import resolve_llm_from_config
from app.tools.discovery import discover_relevant_tools
from app.tools.unified_registry import collect_agent_tools, execute_unified_tool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.attributes import flag_modified

_JSONPATH_RE = re.compile(r"^\$\.([a-zA-Z0-9_.]+)$")
logger = logging.getLogger(__name__)

_FROM_TO_RE = re.compile(
    r"\bfrom\s+([A-Za-z0-9][A-Za-z0-9\s\-]{1,40}?)\s+to\s+([A-Za-z0-9][A-Za-z0-9\s\-]{1,40}?)(?=\s+(?:on|for|with|at|by|in|and|tomorrow|today|\d)|[,.!?]|$)",
    re.IGNORECASE,
)
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|today|tomorrow)\b", re.IGNORECASE)
_PASSENGERS_RE = re.compile(r"\b(\d{1,2})\s*(?:passengers?|pax|people|persons?|guests?|seats?|units?|qty|items?)\b", re.IGNORECASE)
_VEHICLE_TYPE_RE = re.compile(r"\b(sedan|suv|hatchback|innova|tempo|mini|prime|luxury)\b", re.IGNORECASE)
_PHONE_RE = re.compile(r"(?:\+?\d[\d\-\s]{8,14}\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _extract_domain_adapter_slots(raw: str, domain_adapter: str | None = None) -> dict[str, Any]:
    """Extract key:value or known option slots dynamically from app/domains/registry.py (zero hardcoded industry locks)."""
    from app.domains.registry import DOMAIN_ADAPTERS

    found: dict[str, Any] = {}
    adapters = (
        [DOMAIN_ADAPTERS[domain_adapter]]
        if domain_adapter and domain_adapter in DOMAIN_ADAPTERS
        else list(DOMAIN_ADAPTERS.values())
    )
    for adapter in adapters:
        req = list(getattr(adapter, "required_slots", ()) or ())
        opt = list(getattr(adapter, "optional_slots", ()) or ())
        for slot in req + opt:
            slot_name = str(slot)
            m = re.search(rf"\b{re.escape(slot_name)}\s*[:=]\s*([^\n,;]+)", raw, re.IGNORECASE)
            if m:
                found.setdefault(slot_name, m.group(1).strip())
    return found


def extract_entities_from_text(
    text: str,
    initial_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract structured booking/appointment/payment entities from user text and context."""
    entities: dict[str, Any] = {}
    for k, v in (initial_context or {}).items():
        if v is not None and v != "":
            entities[k] = v

    raw = (text or "").strip()
    if not raw:
        return entities

    m_route = _FROM_TO_RE.search(raw)
    if m_route:
        pickup = m_route.group(1).strip(" ,.")
        drop = m_route.group(2).strip(" ,.")
        entities.setdefault("pickup", pickup)
        entities.setdefault("origin", pickup)
        entities.setdefault("from", pickup)
        entities.setdefault("from_location", pickup)
        entities.setdefault("drop", drop)
        entities.setdefault("destination", drop)
        entities.setdefault("to", drop)
        entities.setdefault("to_location", drop)

    m_date = _DATE_RE.search(raw)
    if m_date:
        dt = m_date.group(1).lower()
        entities.setdefault("date", dt)
        entities.setdefault("travel_date", dt)
        entities.setdefault("appointment_date", dt)

    m_pax = _PASSENGERS_RE.search(raw)
    if m_pax:
        pax = int(m_pax.group(1))
        entities.setdefault("passengers", pax)
        entities.setdefault("guests", pax)
        entities.setdefault("seats", pax)

    m_veh = _VEHICLE_TYPE_RE.search(raw)
    if m_veh:
        veh = m_veh.group(1).lower()
        entities.setdefault("vehicle_type", veh)
        entities.setdefault("cab_type", veh)
        entities.setdefault("car_type", veh)

    for k, v in _extract_domain_adapter_slots(raw, entities.get("domain_adapter")).items():
        entities.setdefault(k, v)

    m_email = _EMAIL_RE.search(raw)
    if m_email:
        entities.setdefault("email", m_email.group(0))
        entities.setdefault("customer_email", m_email.group(0))

    m_phone = _PHONE_RE.search(raw)
    if m_phone:
        phone = re.sub(r"[\s\-]", "", m_phone.group(0))
        entities.setdefault("phone", phone)
        entities.setdefault("customer_phone", phone)

    return entities


_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "pickup": ("pickup", "pickup_location", "origin", "from", "from_location", "source"),
    "drop": ("drop", "drop_location", "destination", "to", "to_location"),
    "date": ("date", "travel_date", "appointment_date", "booking_date", "pickup_date"),
    "passengers": ("passengers", "passenger_count", "guests", "seats"),
    "vehicle_type": ("vehicle_type", "cab_type", "car_type", "vehicle"),
    "phone": ("phone", "customer_phone", "mobile", "contact_number"),
    "email": ("email", "customer_email"),
    "name": ("name", "customer_name", "passenger_name"),
    "amount": ("amount", "fare", "total_amount", "price"),
}


async def extract_entities_with_llm_fallback(
    db: AsyncSession,
    *,
    agent: Agent | None,
    user_request: str,
    tool_schemas: dict[str, dict[str, Any]] | None = None,
    initial_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Use the configured LLM for schema-aligned entity extraction (supporting Hinglish/relative dates), with regex fallback."""
    base = extract_entities_from_text(user_request, initial_context)
    if agent is None:
        return base
    try:
        provider, model_id, _ = await resolve_llm_from_config(
            db,
            model_config_id=agent.model_config_id,
            fallback_provider=agent.llm_provider,
            fallback_model=agent.llm_model,
        )
        if provider.provider_name == "mock":
            return base
        all_fields: set[str] = set()
        for sch in (tool_schemas or {}).values():
            all_fields.update((sch.get("properties") or {}).keys())
        if not all_fields:
            return base
        prompt = (
            "Extract any matching fields from the user message (may be English, Hindi, or Hinglish) as a flat JSON object. "
            f"Allowed keys: {sorted(all_fields)}. Omit unknown fields. Return ONLY JSON.\n"
            f"Message: {user_request}"
        )
        res = await provider.generate_with_tools(
            [ChatMessage(role="user", content=prompt)],
            tools=[],
            model=model_id,
            temperature=0.0,
        )
        raw_json = (res.content or "").strip()
        if raw_json.startswith("```"):
            raw_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_json, flags=re.DOTALL).strip()
        parsed = json.loads(raw_json)
        if isinstance(parsed, dict):
            for k, v in parsed.items():
                if k in all_fields and v not in (None, ""):
                    base[k] = v
    except Exception as exc:
        logger.debug("LLM entity extraction fallback to regex: %s", exc)
    return base


def _populate_step_arguments(
    schema: dict[str, Any] | None,
    entities: dict[str, Any],
    upstream_mappings: dict[str, str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Populate tool arguments from extracted entities + upstream step mappings and report missing required fields."""
    if not isinstance(schema, dict):
        return {}, []
    props = schema.get("properties") or {}
    required = list(schema.get("required") or [])
    args: dict[str, Any] = {}
    missing: list[str] = []

    for prop_name in props:
        low = prop_name.lower()
        if prop_name in entities:
            args[prop_name] = entities[prop_name]
            continue
        if low in entities:
            args[prop_name] = entities[low]
            continue
        matched = False
        for canonical, aliases in _FIELD_ALIASES.items():
            if low in aliases and canonical in entities:
                args[prop_name] = entities[canonical]
                matched = True
                break
        if not matched and upstream_mappings and low in upstream_mappings:
            args[prop_name] = upstream_mappings[low]

    for req_field in required:
        if req_field not in args or args[req_field] in (None, ""):
            missing.append(req_field)
    return args, missing


class PlanStepSchema(BaseModel):
    step_key: str = Field(min_length=1, max_length=64)
    step_order: int = Field(default=1, ge=1)
    title: str = Field(min_length=1, max_length=255)
    assigned_agent_slug: str = Field(default="default", max_length=120)
    tool_name: str = Field(default="", max_length=160)
    arguments: dict[str, Any] = Field(default_factory=dict)
    parallel_group: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    condition: dict[str, Any] | None = None
    requires_confirmation: bool = False
    verify_tool_name: str = ""
    verify_arguments: dict[str, Any] = Field(default_factory=dict)
    compensation_tool_name: str = ""
    compensation_policy: str = "pending_payment"


class ExecutionPlanSchema(BaseModel):
    intent: str = Field(default="orchestrated_task", max_length=120)
    steps: list[PlanStepSchema] = Field(min_length=1)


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
    compensation_tool_name: str = ""
    compensation_policy: str = "pending_payment"


MAX_PLAN_STEPS = 20
MAX_PARALLEL_GROUP_SIZE = 8


def classify_intent_route(message: str, *, has_rag: bool, tool_count: int) -> str:
    """Classify an incoming user request into direct_answer, rag_answer, single_tool, or multi_step_workflow."""
    low = (message or "").lower()
    multi_step_markers = (" and then ", " after that ", " book ", " reserve ", " schedule ", " compare ", " verify ", " aur ")
    if tool_count >= 2 and any(m in low for m in multi_step_markers) and len(low.split()) >= 6:
        return "multi_step_workflow"
    if tool_count > 0 and any(w in low for w in ("status", "check", "find", "list", "get", "cancel", "create", "update")):
        return "single_tool"
    if has_rag and len(low.split()) >= 3:
        return "rag_answer"
    return "direct_answer"


def validate_execution_plan(
    steps: list[PlannedStep],
    *,
    allowed_tool_names: set[str] | None = None,
    max_wall_clock_sec: int = 300,
    max_tokens: int = 100_000,
    max_cost_inr: float = 500.0,
    estimated_wall_clock_sec: int = 0,
    estimated_tokens: int = 0,
    estimated_cost_inr: float = 0.0,
) -> None:
    """Validate DAG dependencies, budget caps, cycle freedom, and tool names before execution."""
    if len(steps) > MAX_PLAN_STEPS:
        raise ValueError(f"Execution plan exceeds maximum step limit ({len(steps)} > {MAX_PLAN_STEPS})")
    if estimated_wall_clock_sec > max_wall_clock_sec:
        raise ValueError(f"Plan estimated wall-clock ({estimated_wall_clock_sec}s) exceeds limit ({max_wall_clock_sec}s)")
    if estimated_tokens > max_tokens:
        raise ValueError(f"Plan estimated tokens ({estimated_tokens}) exceeds limit ({max_tokens})")
    if estimated_cost_inr > max_cost_inr:
        raise ValueError(f"Plan estimated cost ({estimated_cost_inr} INR) exceeds limit ({max_cost_inr} INR)")

    group_counts: dict[str, int] = {}
    for s in steps:
        if s.parallel_group:
            group_counts[s.parallel_group] = group_counts.get(s.parallel_group, 0) + 1
            if group_counts[s.parallel_group] > MAX_PARALLEL_GROUP_SIZE:
                raise ValueError(
                    f"Parallel group '{s.parallel_group}' exceeds max concurrency ({MAX_PARALLEL_GROUP_SIZE})"
                )

    by_key = {s.step_key: s for s in steps}
    if len(by_key) != len(steps):
        raise ValueError("Duplicate step_key in execution plan")

    for s in steps:
        for dep in s.depends_on:
            if dep not in by_key:
                raise ValueError(f"Step '{s.step_key}' depends on unknown step '{dep}'")
        for t_field, t_val in (
            ("tool_name", s.tool_name),
            ("verify_tool_name", s.verify_tool_name),
            ("compensation_tool_name", s.compensation_tool_name),
        ):
            if allowed_tool_names is not None and t_val and t_val not in allowed_tool_names:
                raise ValueError(
                    f"Step '{s.step_key}' {t_field} references unknown/unauthorized tool '{t_val}'"
                )

    # Kahn's / DFS cycle detection
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done

    def _visit(key: str) -> None:
        st = state.get(key, 0)
        if st == 1:
            raise ValueError(f"Cycle detected in execution plan involving '{key}'")
        if st == 2:
            return
        state[key] = 1
        for dep in by_key[key].depends_on:
            _visit(dep)
        state[key] = 2

    for k in by_key:
        _visit(k)


class UnresolvedWorkflowVariable(ValueError):
    """Raised when a required $.step.field reference cannot be resolved from workflow context."""


_MISSING = object()


def _lookup_jsonpath(ctx: dict[str, Any], path: str) -> Any:
    cur: Any = ctx
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return _MISSING
    return cur


def resolve_step_inputs(raw_inputs: Any, ctx: dict[str, Any], *, strict: bool = False) -> Any:
    """Resolve JSONPath expressions like '$.s1_search.cab_id' from prior step outputs."""
    if isinstance(raw_inputs, str):
        m = _JSONPATH_RE.match(raw_inputs.strip())
        if m:
            found = _lookup_jsonpath(ctx, m.group(1))
            if found is _MISSING:
                if strict:
                    raise UnresolvedWorkflowVariable(f"Unresolved workflow variable '{raw_inputs.strip()}'")
                return raw_inputs
            return found
        return raw_inputs
    if isinstance(raw_inputs, dict):
        return {k: resolve_step_inputs(v, ctx, strict=strict) for k, v in raw_inputs.items()}
    if isinstance(raw_inputs, list):
        return [resolve_step_inputs(i, ctx, strict=strict) for i in raw_inputs]
    return raw_inputs


def _evaluate_step_condition(cond: dict[str, Any] | None, context: dict[str, Any]) -> bool:
    if not cond:
        return True
    var = str(cond.get("variable", ""))
    op = str(cond.get("operator", "exists"))
    expected = cond.get("value")
    actual = _lookup_jsonpath(context, var[2:]) if var.startswith("$.") else _lookup_jsonpath(context, var)
    if actual is _MISSING:
        actual = None
    if op == "gt":
        try:
            return float(actual) > float(expected)
        except (TypeError, ValueError):
            return False
    if op == "lt":
        try:
            return float(actual) < float(expected)
        except (TypeError, ValueError):
            return False
    if op == "equals":
        return str(actual).lower() == str(expected).lower()
    if op == "not_equals":
        return str(actual).lower() != str(expected).lower()
    return bool(actual)


def create_dynamic_plan_from_tools(
    *,
    user_request: str,
    available_tool_names: list[str],
    specialist_slugs: list[str] | None = None,
    tool_schemas: dict[str, dict[str, Any]] | None = None,
    initial_context: dict[str, Any] | None = None,
    missing_fields_out: dict[str, list[str]] | None = None,
) -> tuple[str, list[PlannedStep]]:
    """Build a structured multi-step ExecutionPlan from intent + available tools/specialists with schema-aware args."""
    q = user_request.lower()
    steps: list[PlannedStep] = []
    specs = specialist_slugs or []
    entities = extract_entities_from_text(user_request, initial_context)
    schemas = tool_schemas or {}
    booking_agent = next((s for s in specs if "book" in s or "sales" in s), "default")
    payment_agent = next((s for s in specs if "pay" in s or "bill" in s), "default")
    ops_agent = next((s for s in specs if "ops" in s or "dispatch" in s or "follow" in s), "default")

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

    is_booking = any(
        k in q for k in ("book", "order", "quote", "quotation", "buy", "install", "appointment", "reserve", "schedule")
    )
    intent = "booking_workflow" if is_booking else "general_assistance"

    order = 1
    search_tool = _find_tool("search") or _find_tool("available") or _find_tool("doctor")
    fare_tool = _find_tool("fare") or _find_tool("quote") or _find_tool("calculate")
    book_tool = _find_tool("create", "book") or _find_tool("book")
    pay_tool = _find_tool("payment")
    verify_tool = _find_tool("status") or _find_tool("get_booking")
    cancel_tool = _find_tool("cancel")

    parallel_deps: list[str] = []
    if search_tool:
        s_args, s_missing = _populate_step_arguments(schemas.get(search_tool), entities)
        if s_missing and missing_fields_out is not None:
            missing_fields_out["s1_search"] = s_missing
        steps.append(
            PlannedStep(
                step_key="s1_search",
                step_order=order,
                title=f"Search availability ({search_tool})",
                assigned_agent_slug=booking_agent,
                tool_name=search_tool,
                arguments=s_args,
                parallel_group="pg_discover",
            )
        )
        parallel_deps.append("s1_search")
        order += 1

    if fare_tool:
        f_args, f_missing = _populate_step_arguments(schemas.get(fare_tool), entities)
        if f_missing and missing_fields_out is not None:
            missing_fields_out["s2_fare"] = f_missing
        steps.append(
            PlannedStep(
                step_key="s2_fare",
                step_order=order,
                title=f"Calculate fare / quotation ({fare_tool})",
                assigned_agent_slug=booking_agent,
                tool_name=fare_tool,
                arguments=f_args,
                parallel_group="pg_discover",
            )
        )
        parallel_deps.append("s2_fare")
        order += 1

    if book_tool:
        book_mappings: dict[str, str] = {}
        if fare_tool:
            book_mappings.update(
                {
                    "fare": "$.steps.s2_fare.output.fare",
                    "amount": "$.steps.s2_fare.output.fare",
                    "quote_id": "$.steps.s2_fare.output.quote_id",
                }
            )
        b_args, b_missing = _populate_step_arguments(schemas.get(book_tool), entities, book_mappings)
        if b_missing and missing_fields_out is not None:
            missing_fields_out["s3_book"] = b_missing
        steps.append(
            PlannedStep(
                step_key="s3_book",
                step_order=order,
                title=f"Create booking ({book_tool})",
                assigned_agent_slug=booking_agent,
                tool_name=book_tool,
                arguments=b_args,
                depends_on=list(parallel_deps),
                requires_confirmation=True,
                verify_tool_name=verify_tool,
                compensation_tool_name=cancel_tool,
                compensation_policy="pending_payment",
            )
        )
        order += 1

    if pay_tool:
        pay_mappings: dict[str, str] = {}
        if book_tool:
            pay_mappings.update(
                {
                    "booking_id": "$.steps.s3_book.output.booking_id",
                    "reference_id": "$.steps.s3_book.output.booking_id",
                    "amount": "$.steps.s3_book.output.amount",
                }
            )
        elif fare_tool:
            pay_mappings.update({"amount": "$.steps.s2_fare.output.fare", "fare": "$.steps.s2_fare.output.fare"})
        p_args, p_missing = _populate_step_arguments(schemas.get(pay_tool), entities, pay_mappings)
        if p_missing and missing_fields_out is not None:
            missing_fields_out["s4_payment"] = p_missing
        steps.append(
            PlannedStep(
                step_key="s4_payment",
                step_order=order,
                title=f"Generate payment link ({pay_tool})",
                assigned_agent_slug=payment_agent,
                tool_name=pay_tool,
                arguments=p_args,
                depends_on=["s3_book"] if book_tool else list(parallel_deps),
                compensation_tool_name=cancel_tool,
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


async def build_structured_llm_plan(
    db: AsyncSession,
    *,
    agent: Agent,
    user_request: str,
    available_tool_names: list[str],
    specialist_slugs: list[str],
    tool_schemas: dict[str, dict[str, Any]] | None = None,
    initial_context: dict[str, Any] | None = None,
    missing_fields_out: dict[str, list[str]] | None = None,
    diagnostics: dict[str, Any] | None = None,
) -> tuple[str, list[PlannedStep]]:
    """Ask the configured LLM for a structured JSON ExecutionPlan; validate with Pydantic + DAG checker."""
    try:
        provider, model_id, _ = await resolve_llm_from_config(
            db,
            model_config_id=agent.model_config_id,
            fallback_provider=agent.llm_provider,
            fallback_model=agent.llm_model,
        )
        if provider.provider_name == "mock":
            if diagnostics is not None:
                diagnostics["planner_mode"] = "deterministic_mock"
            return create_dynamic_plan_from_tools(
                user_request=user_request,
                available_tool_names=available_tool_names,
                specialist_slugs=specialist_slugs,
                tool_schemas=tool_schemas,
                initial_context=initial_context,
                missing_fields_out=missing_fields_out,
            )

        prompt = (
            "Return ONLY valid JSON matching {\"intent\": str, \"steps\": [{\"step_key\": str, \"step_order\": int, "
            "\"title\": str, \"assigned_agent_slug\": str, \"tool_name\": str, \"arguments\": {}, "
            "\"parallel_group\": str|null, \"depends_on\": [str], \"requires_confirmation\": bool, "
            "\"verify_tool_name\": str, \"compensation_tool_name\": str}]}.\n"
            f"Available tools: {available_tool_names}\n"
            f"Available specialist slugs: {specialist_slugs}\n"
            f"User request: {user_request}"
        )
        res = await provider.generate_with_tools(
            [ChatMessage(role="user", content=prompt)],
            tools=[],
            model=model_id,
            temperature=0.1,
        )
        raw_json = (res.content or "").strip()
        if raw_json.startswith("```"):
            raw_json = raw_json.strip("`").lstrip()
            if raw_json.lower().startswith("json"):
                raw_json = raw_json[4:].lstrip()
        parsed = ExecutionPlanSchema.model_validate_json(raw_json)
        steps = [
            PlannedStep(
                step_key=s.step_key,
                step_order=s.step_order,
                title=s.title,
                assigned_agent_slug=s.assigned_agent_slug,
                tool_name=s.tool_name,
                arguments=s.arguments,
                parallel_group=s.parallel_group,
                depends_on=s.depends_on,
                condition=s.condition,
                requires_confirmation=s.requires_confirmation,
                verify_tool_name=s.verify_tool_name,
                compensation_tool_name=s.compensation_tool_name,
                compensation_policy=s.compensation_policy,
            )
            for s in parsed.steps
        ]
        validate_execution_plan(steps, allowed_tool_names=set(available_tool_names))
        if diagnostics is not None:
            diagnostics["planner_mode"] = "llm_structured"
        return parsed.intent, steps
    except Exception as exc:
        logger.warning("Structured LLM plan failed; falling back to deterministic planner: %s", exc)
        if diagnostics is not None:
            diagnostics["planner_mode"] = "deterministic_fallback"
            diagnostics["planner_fallback_reason"] = str(exc)
        return create_dynamic_plan_from_tools(
            user_request=user_request,
            available_tool_names=available_tool_names,
            specialist_slugs=specialist_slugs,
            tool_schemas=tool_schemas,
            initial_context=initial_context,
            missing_fields_out=missing_fields_out,
        )


async def _run_step_executor(
    db: AsyncSession,
    *,
    run: AgentExecutionRun,
    step: AgentExecutionStep,
    bindings: dict[str, Any],
    resolved_args: dict[str, Any],
    custom_executor: Callable[[AgentExecutionStep, dict[str, Any]], Awaitable[dict[str, Any]]] | None,
) -> dict[str, Any]:
    if custom_executor is not None:
        return await custom_executor(step, dict(run.context_json or {}))
    if not step.tool_name:
        return {"status": "ok", "note": "Reasoning step completed"}
    binding = bindings.get(step.tool_name)
    if binding is None:
        return {"error": f"Tool '{step.tool_name}' not available for agent"}
    step_meta = next((p for p in (run.plan_json or []) if p.get("step_key") == step.step_key), {})
    needs_confirm = bool(step_meta.get("requires_confirmation") or binding.requires_confirmation)
    is_approved_in_ctx = bool((run.context_json or {}).get(f"{step.step_key}_approved"))
    is_server_approved = bool((not needs_confirm) or is_approved_in_ctx)
    return await execute_unified_tool(
        db,
        tenant_id=run.tenant_id,
        agent_id=run.agent_id or run.tenant_id,
        conversation_id=run.conversation_id or run.id,
        binding=binding,
        arguments=dict(resolved_args),
        server_approved=is_server_approved,
        idempotency_key=f"{run.id}:{step.step_key}",
        dry_run=bool((run.context_json or {}).get("dry_run")),
    )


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
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    custom_executor: Callable[[AgentExecutionStep, dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
) -> AgentExecutionRun:
    """Create a validated durable AgentExecutionRun with PostgreSQL step checkpoints and execute ready/parallel steps."""
    bindings = await collect_agent_tools(db, tenant_id=tenant_id, agent_id=agent_id, audience_role="all")
    relevant_specs = discover_relevant_tools(user_request, bindings, top_k=12)
    tool_schemas = {
        name: (b.spec.parameters_schema if (getattr(b, "spec", None) and isinstance(b.spec.parameters_schema, dict)) else {})
        for name, b in bindings.items()
    }
    missing_fields: dict[str, list[str]] = {}
    diagnostics: dict[str, Any] = {}

    if planned_steps is None:
        agent_obj = await db.get(Agent, agent_id)
        specialists = list(
            (
                await db.execute(
                    select(Agent.slug).where(
                        Agent.tenant_id == tenant_id,
                        Agent.is_public.is_(False),
                        Agent.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )
        if agent_obj is not None:
            enriched_context = await extract_entities_with_llm_fallback(
                db,
                agent=agent_obj,
                user_request=user_request,
                tool_schemas=tool_schemas,
                initial_context=initial_context,
            )
            detected_intent, planned_steps = await build_structured_llm_plan(
                db,
                agent=agent_obj,
                user_request=user_request,
                available_tool_names=[s.name for s in relevant_specs],
                specialist_slugs=specialists,
                tool_schemas=tool_schemas,
                initial_context=enriched_context,
                missing_fields_out=missing_fields,
                diagnostics=diagnostics,
            )
        else:
            detected_intent, planned_steps = create_dynamic_plan_from_tools(
                user_request=user_request,
                available_tool_names=[s.name for s in relevant_specs],
                specialist_slugs=specialists,
                tool_schemas=tool_schemas,
                initial_context=initial_context,
                missing_fields_out=missing_fields,
            )
        intent = intent or detected_intent

    validate_execution_plan(
        planned_steps,
        allowed_tool_names=None if custom_executor is not None else set(bindings.keys()),
    )

    merged_ctx = dict(initial_context or {})
    merged_ctx.update(diagnostics)
    if missing_fields:
        merged_ctx["missing_arguments"] = missing_fields
        merged_ctx["needs_clarification"] = True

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
                "condition": s.condition,
                "requires_confirmation": s.requires_confirmation,
                "verify_tool_name": s.verify_tool_name,
                "compensation_tool_name": s.compensation_tool_name,
                "compensation_policy": s.compensation_policy,
            }
            for s in planned_steps
        ],
        context_json=merged_ctx,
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
    if missing_fields and custom_executor is None:
        all_missing: list[str] = []
        for fields in missing_fields.values():
            for f in fields:
                if f not in all_missing:
                    all_missing.append(f)
        ctx_upd = dict(run.context_json or {})
        ctx_upd["clarification_requested_at"] = int(time.time())
        ctx_upd.setdefault("clarification_ttl_sec", 1800)
        run.context_json = ctx_upd
        flag_modified(run, "context_json")
        run.status = "WAITING_INPUT"
        run.final_response = (
            f"Before I proceed with this workflow, could you please provide: {', '.join(all_missing)}?"
        )
        await db.commit()
        await db.refresh(run)
        return run
    return await resume_orchestration_run(
        db,
        run=run,
        session_factory=session_factory,
        custom_executor=custom_executor,
    )


async def resume_orchestration_run(
    db: AsyncSession,
    *,
    run: AgentExecutionRun,
    approve_waiting: bool = False,
    reject_waiting: bool = False,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    custom_executor: Callable[[AgentExecutionStep, dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
) -> AgentExecutionRun:
    """Resume a durable AgentExecutionRun with isolated per-task DB sessions, JSONPath mapping, verification, and real compensation."""
    if run.status == "CANCELLED":
        return run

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

    if reject_waiting:
        for st in steps:
            if st.status == "WAITING_APPROVAL":
                st.status = "CANCELLED"
                st.error_message = "Rejected by human/customer"
        run.status = "CANCELLED"
        run.final_response = "Workflow cancelled because confirmation was rejected."
        run.context_json = ctx
        flag_modified(run, "context_json")
        await db.commit()
        await db.refresh(run)
        return run

    run.status = "RUNNING"
    if approve_waiting:
        now_ts = int(time.time())
        approval_ttl = int(ctx.get("approval_ttl_sec") or 86400)
        for st in steps:
            if st.status == "WAITING_APPROVAL":
                req_ts = ctx.get(f"{st.step_key}_approval_requested_at")
                if isinstance(req_ts, (int, float)) and (now_ts - int(req_ts)) > approval_ttl:
                    st.status = "CANCELLED"
                    st.error_message = "Approval expired"
                    run.status = "CANCELLED"
                    run.final_response = f"Workflow cancelled because approval for '{st.step_key}' expired."
                    run.context_json = ctx
                    flag_modified(run, "context_json")
                    await db.commit()
                    await db.refresh(run)
                    return run
                st.status = "PENDING"
                ctx[f"{st.step_key}_approved"] = True

    while True:
        completed_keys = {st.step_key for st in steps if st.status in {"COMPLETED", "SKIPPED"}}
        pending = [st for st in steps if st.status in {"PENDING", "FAILED"}]
        if not pending:
            if any(st.status == "WAITING_APPROVAL" for st in steps):
                run.status = "WAITING_APPROVAL"
            else:
                run.status = "COMPLETED"
            break

        failed_keys = {s.step_key for s in steps if s.status == "FAILED"}
        for st in pending:
            if any(dep in failed_keys for dep in (st.depends_on_json or [])):
                st.status = "SKIPPED"
                st.error_message = "Skipped due to upstream dependency failure"

        ready = [
            st
            for st in pending
            if st.status in {"PENDING", "FAILED"} and all(dep in completed_keys for dep in (st.depends_on_json or []))
        ]
        if not ready:
            if any(st.status == "WAITING_APPROVAL" for st in steps):
                run.status = "WAITING_APPROVAL"
            else:
                run.status = "FAILED"
            break

        # Evaluate conditions first
        active_ready: list[AgentExecutionStep] = []
        skipped_any = False
        for st in ready:
            cond = (plan_meta.get(st.step_key) or {}).get("condition")
            if not _evaluate_step_condition(cond, ctx):
                st.status = "SKIPPED"
                st.verification_status = "not_required"
                skipped_any = True
            else:
                active_ready.append(st)
        if skipped_any and not active_ready:
            await db.commit()
            continue

        batch: list[AgentExecutionStep] = []
        for st in active_ready:
            meta = plan_meta.get(st.step_key) or {}
            binding = bindings.get(st.tool_name) if st.tool_name else None
            needs_confirm = bool(
                meta.get("requires_confirmation")
                or (binding is not None and getattr(binding, "requires_confirmation", False))
            )
            if needs_confirm and not ctx.get(f"{st.step_key}_approved"):
                continue
            batch.append(st)

        if not batch:
            active_ready[0].status = "WAITING_APPROVAL"
            run.status = "WAITING_APPROVAL"
            ctx.setdefault(f"{active_ready[0].step_key}_approval_requested_at", int(time.time()))
            run.context_json = dict(ctx)
            flag_modified(run, "context_json")
            await db.commit()
            await db.refresh(run)
            return run

        for st in batch:
            st.status = "RUNNING"
        await db.flush()

        # Isolated AsyncSession per parallel task (never share one AsyncSession across concurrent coroutines)
        async def _exec_one(st: AgentExecutionStep, _batch_len: int = len(batch)) -> tuple[AgentExecutionStep, dict[str, Any], int]:
            t0 = time.perf_counter()
            try:
                resolved_args = resolve_step_inputs(st.input_json or {}, ctx, strict=True)
            except UnresolvedWorkflowVariable as u_exc:
                return st, {"error": str(u_exc)}, int((time.perf_counter() - t0) * 1000)
            out: dict[str, Any] = {"error": "Step failed"}
            for attempt in range(2):  # bounded 1 retry on transient error/timeout
                try:
                    if _batch_len > 1 and custom_executor is None:
                        sf = session_factory or AsyncSessionLocal
                        async with sf() as task_db:
                            task_bindings = (
                                await collect_agent_tools(
                                    task_db,
                                    tenant_id=run.tenant_id,
                                    agent_id=run.agent_id,
                                    audience_role="all",
                                )
                                if run.agent_id
                                else {}
                            )
                            out = await asyncio.wait_for(
                                _run_step_executor(
                                    task_db,
                                    run=run,
                                    step=st,
                                    bindings=task_bindings,
                                    resolved_args=resolved_args,
                                    custom_executor=None,
                                ),
                                timeout=30.0,
                            )
                    else:
                        out = await asyncio.wait_for(
                            _run_step_executor(
                                db,
                                run=run,
                                step=st,
                                bindings=bindings,
                                resolved_args=resolved_args,
                                custom_executor=custom_executor,
                            ),
                            timeout=30.0,
                        )
                    break
                except TimeoutError:
                    out = {"error": f"Step '{st.step_key}' timed out after 30s"}
                except Exception as exc:
                    out = {"error": str(exc)}
                    if attempt == 0:
                        await asyncio.sleep(0.1)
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
                comp_tool = str(meta.get("compensation_tool_name") or "")
                policy = meta.get("compensation_policy", "pending_payment")
                if comp_tool:
                    comp_step = AgentExecutionStep(
                        run_id=run.id,
                        tenant_id=run.tenant_id,
                        step_key=f"{st.step_key}_compensate",
                        step_order=st.step_order,
                        title=f"Compensate {st.step_key} ({comp_tool})",
                        assigned_agent_slug="compensator",
                        tool_name=comp_tool,
                        status="RUNNING",
                        input_json=resolve_step_inputs(st.input_json or {}, ctx),
                    )
                    comp_out = await _run_step_executor(
                        db,
                        run=run,
                        step=comp_step,
                        bindings=bindings,
                        resolved_args=comp_step.input_json,
                        custom_executor=custom_executor,
                    )
                    comp_step.output_json = comp_out if isinstance(comp_out, dict) else {"value": comp_out}
                    comp_step.status = "COMPENSATED"
                    db.add(comp_step)
                    ctx["compensation_result"] = comp_out
                    ctx["compensation_applied"] = f"executed:{comp_tool}"
                    run.status = "COMPENSATED"
                elif policy == "pending_payment" and any(s.status == "COMPLETED" for s in steps):
                    ctx["compensation_applied"] = "booking_kept_pending_payment"
                    run.status = "COMPENSATED"
                else:
                    ctx["compensation_applied"] = "none_available"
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
                        input_json=resolve_step_inputs(st.input_json or {}, ctx),
                    )
                    v_out = await _run_step_executor(
                        db,
                        run=run,
                        step=v_step,
                        bindings=bindings,
                        resolved_args=v_step.input_json,
                        custom_executor=custom_executor,
                    )
                    v_ok = not bool(isinstance(v_out, dict) and v_out.get("error"))
                    st.verification_status = "verified" if v_ok else "verification_failed"
                    ctx[f"{st.step_key}_verified"] = v_out
                    if not v_ok:
                        st.status = "FAILED"
                        st.error_message = "Verification step failed"
                        failed_any = True
                        run.status = "FAILED"
                else:
                    st.verification_status = "not_required"

        run.context_json = dict(ctx)
        flag_modified(run, "context_json")
        await db.commit()
        if failed_any:
            failed_keys_now = {s.step_key for s in steps if s.status == "FAILED"}
            changed_skip = True
            while changed_skip:
                changed_skip = False
                for st_rem in steps:
                    if st_rem.status == "PENDING" and any(
                        dep in failed_keys_now for dep in (st_rem.depends_on_json or [])
                    ):
                        st_rem.status = "SKIPPED"
                        st_rem.error_message = "Skipped due to upstream dependency failure"
                        failed_keys_now.add(st_rem.step_key)
                        changed_skip = True
            await db.commit()
            await db.refresh(run)
            return run

    run.context_json = dict(ctx)
    flag_modified(run, "context_json")
    if run.status == "COMPLETED":
        completed_steps = [s for s in steps if s.status == "COMPLETED"]
        ctx["executed_actions"] = [
            {"step_key": s.step_key, "tool_name": s.tool_name or "reasoning", "status": s.status}
            for s in completed_steps
        ]
        run.context_json = dict(ctx)
        flag_modified(run, "context_json")
        refs = ", ".join(f"{s.step_key}({s.tool_name or 'reasoning'})" for s in completed_steps)
        run.final_response = f"Completed {len(completed_steps)} orchestrated step(s): [{refs}]."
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
                "input_summary": redact_summary(s.input_json),
                "output_summary": redact_summary(s.output_json),
                "error": s.error_message,
            }
            for s in steps
        ],
    }


_UNSAFE_EXPR_RE = re.compile(r"(__import__|eval\(|exec\(|os\.|subprocess\.|open\()")


def validate_plan_schema(raw_plan: dict[str, Any], *, allowed_tool_names: set[str] | None = None) -> ExecutionPlanSchema:
    """Strictly validate planner JSON via Pydantic, reject unsafe expressions, and check DAG/budget limits."""
    raw_str = json.dumps(raw_plan, default=str)
    if _UNSAFE_EXPR_RE.search(raw_str):
        raise ValueError("Unsafe expression detected in planner output")
    schema = ExecutionPlanSchema.model_validate(raw_plan)
    planned = [
        PlannedStep(
            step_key=s.step_key,
            step_order=s.step_order,
            title=s.title,
            assigned_agent_slug=s.assigned_agent_slug,
            tool_name=s.tool_name,
            arguments=s.arguments,
            parallel_group=s.parallel_group,
            depends_on=s.depends_on,
            condition=s.condition,
            requires_confirmation=s.requires_confirmation,
            verify_tool_name=s.verify_tool_name,
            verify_arguments=s.verify_arguments,
            compensation_tool_name=s.compensation_tool_name,
            compensation_policy=s.compensation_policy,
        )
        for s in schema.steps
    ]
    validate_execution_plan(planned, allowed_tool_names=allowed_tool_names)
    return schema


async def cancel_orchestration_run(db: AsyncSession, *, run: AgentExecutionRun, reason: str = "Cancelled") -> AgentExecutionRun:
    """Cancel all pending/waiting steps in a durable run while preserving completed checkpoints."""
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
    for st in steps:
        if st.status in {"PENDING", "WAITING_APPROVAL"}:
            st.status = "CANCELLED"
            st.error_message = reason
    run.status = "CANCELLED"
    run.final_response = reason
    await db.commit()
    await db.refresh(run)
    return run
