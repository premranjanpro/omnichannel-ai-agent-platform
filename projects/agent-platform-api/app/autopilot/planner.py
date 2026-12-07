from typing import Any
from uuid import UUID

from app.autopilot.actions import compute_action_idempotency_key
from app.autopilot.capability_resolver import build_capability_manifest
from app.autopilot.schemas import BusinessBlueprint, Reversibility, SetupActionSpec
from app.autopilot.state import snapshot_tenant_state
from app.database.models import BusinessBlueprintRecord, SetupAction, SetupPlan
from app.tools.effects import EffectClass
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

# Static code-enforced risk & reversibility table (LLM never sets risk lower than this)
_ACTION_POLICY: dict[str, tuple[str, EffectClass, Reversibility]] = {
    "create_roles": ("safe", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "create_kb": ("safe", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "create_agent": ("safe", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "attach_kb": ("safe", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "import_openapi": ("review", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "approve_tools": ("review", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "bind_tools": ("review", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "generate_workflow": ("review", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "create_eval_suite": ("safe", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "configure_delegation": ("safe", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "prepare_channel": ("needs_secret", EffectClass.WRITE, Reversibility.REVERSIBLE),
    "publish_agent": ("review", EffectClass.EXTERNAL_SIDE_EFFECT, Reversibility.REVERSIBLE),
}


def _select_archetypes(blueprint: BusinessBlueprint) -> list[dict[str, Any]]:
    """Data-driven archetype selection based strictly on resolved capability coverage."""
    live_caps = [c for c in blueprint.capabilities if c.mode == "live_api"]
    live_keys = " ".join(f"{c.key} {c.title}".lower() for c in live_caps)

    archetypes: list[dict[str, Any]] = [
        {
            "slug": "support-assistant",
            "title": f"{blueprint.business_name} Support Assistant",
            "goal": "Answer policy, pricing, and general inquiries strictly from verified knowledge.",
            "tools": [],
        }
    ]

    if any(k in live_keys for k in ("book", "reserve", "order", "schedule", "quote", "enroll")):
        booking_tools = [
            ref.split(":", 1)[1]
            for c in live_caps
            for ref in c.backing
            if ":" in ref
            and any(
                k in f"{c.key} {c.title}".lower()
                for k in ("book", "reserve", "order", "schedule", "quote", "search", "enroll", "list", "find", "lookup")
            )
        ]
        archetypes.append(
            {
                "slug": "booking-specialist",
                "title": f"{blueprint.business_name} Booking Specialist",
                "goal": "Handle live quotes, reservations, and orders using approved business APIs.",
                "tools": list(dict.fromkeys(booking_tools)),
            }
        )

    if any(k in live_keys for k in ("track", "status", "lookup", "cancel")):
        ops_tools = [
            ref.split(":", 1)[1]
            for c in live_caps
            for ref in c.backing
            if ":" in ref and any(k in f"{c.key} {c.title}".lower() for k in ("track", "status", "lookup", "cancel"))
        ]
        archetypes.append(
            {
                "slug": "operations-specialist",
                "title": f"{blueprint.business_name} Operations Specialist",
                "goal": "Check live order/service status and assist with cancellations under policy.",
                "tools": list(dict.fromkeys(ops_tools)),
            }
        )

    return archetypes


def _make_action(
    *,
    key: str,
    action_type: str,
    title: str,
    why: str,
    payload: dict[str, Any],
    depends_on: list[str] | None = None,
) -> SetupActionSpec:
    risk, effect_class, reversibility = _ACTION_POLICY.get(
        action_type, ("review", EffectClass.WRITE, Reversibility.REVERSIBLE)
    )
    return SetupActionSpec(
        key=key,
        type=action_type,
        title=title,
        why=why,
        payload=payload,
        depends_on=depends_on or [],
        risk=risk,  # type: ignore[arg-type]
        effect_class=effect_class,
        reversibility=reversibility,
    )


async def build_setup_plan(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    blueprint_record: BusinessBlueprintRecord,
    blueprint: BusinessBlueprint,
    matrix_rows: list[dict[str, Any]],
    swagger_spec: dict[str, Any] | None = None,
    api_name: str = "Business API",
    api_base_url: str = "",
    auth_type: str = "none",
    mode: str = "copilot",
    parent_plan_id: UUID | None = None,
) -> tuple[SetupPlan, list[SetupAction]]:
    """Compile a versioned, idempotent, dependency-ordered SetupPlan from a BusinessBlueprint."""
    state = await snapshot_tenant_state(db, tenant_id)
    specs: list[SetupActionSpec] = []

    # 1. Roles
    roles_to_create = [
        r.model_dump()
        for r in blueprint.user_types
        if r.role_key.strip().lower() not in state.role_keys
    ]
    if not roles_to_create and "customer" not in state.role_keys:
        roles_to_create = [
            {"role_key": "customer", "display_name": "Customer", "description": f"Customer of {blueprint.business_name}"}
        ]
    roles_dep: list[str] = []
    if roles_to_create:
        specs.append(
            _make_action(
                key="roles.init",
                action_type="create_roles",
                title=f"Create {len(roles_to_create)} user role(s)",
                why="Isolates knowledge and API permissions by user type.",
                payload={"roles": roles_to_create},
            )
        )
        roles_dep = ["roles.init"]

    # 2. Starter Knowledge Base from blueprint rules & offerings
    kb_name = f"{blueprint.business_name} Knowledge Base"
    kb_dep: list[str] = []
    if kb_name.strip().lower() not in state.kb_names:
        doc_lines = [f"Business: {blueprint.business_name} ({blueprint.industry})"]
        for off in blueprint.offerings:
            price = f" ({off.price_hint})" if off.price_hint else ""
            doc_lines.append(f"- Offering: {off.name}{price}: {off.description}")
        for rule in blueprint.rules:
            doc_lines.append(f"- Policy [{rule.kind}]: {rule.text}")
        specs.append(
            _make_action(
                key="kb.primary",
                action_type="create_kb",
                title=f"Create knowledge base '{kb_name}'",
                why="Grounds agent answers in verified offerings and business rules.",
                payload={
                    "name": kb_name,
                    "audience_role": "customer",
                    "description": f"Verified offerings and policies for {blueprint.business_name}",
                    "starter_doc_title": "business_policies.txt",
                    "starter_doc_text": "\n".join(doc_lines),
                },
                depends_on=roles_dep,
            )
        )
        kb_dep = ["kb.primary"]

    # 2b. Optional OpenAPI import
    api_dep: list[str] = []
    if swagger_spec and api_name.strip().lower() not in state.connection_names:
        specs.append(
            _make_action(
                key="api.import",
                action_type="import_openapi",
                title=f"Import API specification '{api_name}'",
                why="Registers business API endpoints with multi-signal effect classification.",
                payload={
                    "api_name": api_name.strip(),
                    "base_url": api_base_url.strip(),
                    "auth_type": auth_type,
                    "spec_json": swagger_spec,
                    "auto_approve_reads": mode == "autopilot",
                },
            )
        )
        specs.append(
            _make_action(
                key="api.approve",
                action_type="approve_tools",
                title=f"Approve imported API tools for '{api_name}'",
                why="Explicit owner review required before pending_review tools become live executable capabilities.",
                payload={"api_name": api_name.strip()},
                depends_on=["api.import"],
            )
        )
        api_dep = ["api.import", "api.approve"]

    # 3. Archetype Agents (only those justified by capability coverage)
    manifest_text = build_capability_manifest(matrix_rows)
    rules_text = "\n".join(f"- {r.text}" for r in blueprint.rules)
    guardrails_text = rules_text or "Never fabricate live data, pricing, or confirmations. Offer human handoff when unsure."

    archetypes = _select_archetypes(blueprint)
    created_agent_deps: dict[str, list[str]] = {}
    for arch in archetypes:
        slug = arch["slug"]
        agent_key = f"agent.{slug}"
        if slug not in state.agent_slugs:
            prompt = (
                f"You are {arch['title']} for {blueprint.business_name}.\n"
                f"Goal: {arch['goal']}\n"
                f"Tone: {blueprint.tone}\n"
                f"{manifest_text}"
            ).strip()
            specs.append(
                _make_action(
                    key=agent_key,
                    action_type="create_agent",
                    title=f"Create agent '{arch['title']}'",
                    why=arch["goal"],
                    payload={
                        "name": arch["title"],
                        "slug": slug,
                        "industry": blueprint.industry,
                        "system_prompt": prompt,
                        "persona_tone": blueprint.tone,
                        "persona_goal": arch["goal"],
                        "guardrails": guardrails_text,
                        "allowed_tool_names": arch["tools"],
                        "is_public": False,
                    },
                    depends_on=roles_dep + kb_dep,
                )
            )
            created_agent_deps[slug] = [agent_key]
        else:
            created_agent_deps[slug] = []

        # Explicitly attach both the primary KB (new or existing) and any pre-existing tenant KBs
        kbs_to_attach: list[str] = [kb_name]
        for existing_kb in state.kb_display_names:
            if existing_kb.strip().lower() not in {k.lower() for k in kbs_to_attach}:
                kbs_to_attach.append(existing_kb.strip())
        specs.append(
            _make_action(
                key=f"kb.attach.{slug}",
                action_type="attach_kb",
                title=f"Attach {len(kbs_to_attach)} knowledge base(s) to '{arch['title']}'",
                why="Links verified business policies and documents so the agent retrieves them via RAG.",
                payload={"agent_slug": slug, "kb_names": kbs_to_attach},
                depends_on=kb_dep + created_agent_deps[slug],
            )
        )

        if arch["tools"]:
            bind_key = f"tools.bind.{slug}"
            specs.append(
                _make_action(
                    key=bind_key,
                    action_type="bind_tools",
                    title=f"Bind {len(arch['tools'])} tool(s) to '{arch['title']}'",
                    why="Grants least-privilege access only to capabilities this agent needs.",
                    payload={"agent_slug": slug, "tool_names": arch["tools"]},
                    depends_on=api_dep + created_agent_deps[slug],
                )
            )

    # 3b. Wire delegation rules from primary support agent to specialist archetypes
    if len(archetypes) > 1:
        primary_slug = archetypes[0]["slug"]
        delegation_rules = [
            {
                "source_agent_slug": primary_slug,
                "target_agent_slug": arch["slug"],
                "task_trigger": arch["goal"][:240],
                "max_depth": 2,
            }
            for arch in archetypes[1:]
        ]
        all_agent_deps = [dep for deps in created_agent_deps.values() for dep in deps]
        specs.append(
            _make_action(
                key="delegation.init",
                action_type="configure_delegation",
                title=f"Configure {len(delegation_rules)} specialist delegation rule(s)",
                why="Allows the orchestrator agent to delegate bounded tasks to specialist agents.",
                payload={"rules": delegation_rules},
                depends_on=all_agent_deps,
            )
        )

    # 4. Auto-generated Workflows from Blueprint Journeys
    cap_by_key = {c.key: c for c in blueprint.capabilities}
    target_wf_slug = (
        next((a["slug"] for a in archetypes if a["tools"]), archetypes[0]["slug"])
        if archetypes
        else "support-assistant"
    )
    for journey in blueprint.journeys:
        tool_seq: list[str] = []
        for step in journey.steps:
            cap = cap_by_key.get(step.capability)
            if cap and cap.mode == "live_api" and cap.backing:
                raw_ref = cap.backing[0]
                t_name = raw_ref.split(":", 1)[1] if ":" in raw_ref else raw_ref
                if t_name not in tool_seq:
                    tool_seq.append(t_name)
        wf_name = f"{blueprint.business_name} — {journey.key}"[:120]
        if tool_seq and wf_name.lower() not in state.flow_names:
            branches: list[dict[str, Any]] = []
            if any(step.on_fail in {"handoff", "ask_human"} for step in journey.steps):
                branches.append(
                    {
                        "after_step": len(tool_seq),
                        "variable": "requires_escalation",
                        "operator": "equals",
                        "value": True,
                        "true_outcome": "approval",
                        "true_label": "Escalate high-impact request for operator sign-off",
                    }
                )
            specs.append(
                _make_action(
                    key=f"workflow.{journey.key}",
                    action_type="generate_workflow",
                    title=f"Generate workflow '{journey.key}'",
                    why="Automates multi-step journey with conditional branching, approval & retry guardrails.",
                    payload={
                        "name": wf_name,
                        "description": f"Auto-generated workflow for {journey.key}",
                        "agent_slug": target_wf_slug,
                        "tool_sequence": tool_seq,
                        "reply_template": f"Completed {journey.key} for {{{{input_text}}}}",
                        "branches": branches,
                    },
                    depends_on=api_dep + created_agent_deps.get(target_wf_slug, []),
                )
            )

    # 5. Starter Evaluation Suite (includes Capability Honesty cases)
    if archetypes:
        primary_slug = archetypes[0]["slug"]
        eval_cases: list[dict[str, Any]] = []
        for off in blueprint.offerings[:3]:
            eval_cases.append({"kind": "offering", "prompt": f"Tell me about {off.name}", "expected_keywords": [off.name.split()[0].lower()]})
        for cap in blueprint.capabilities:
            if cap.mode == "unavailable":
                eval_cases.append(
                    {
                        "kind": "honesty",
                        "prompt": f"Can you check {cap.title} live right now?",
                        "must_state_limitation": True,
                    }
                )
        if not eval_cases:
            eval_cases.append({"kind": "general", "prompt": "What services do you offer?", "expected_keywords": []})
        specs.append(
            _make_action(
                key=f"eval.{primary_slug}",
                action_type="create_eval_suite",
                title="Create pre-publish evaluation suite",
                why="Verifies grounded answers and Capability Honesty before going public.",
                payload={
                    "name": f"{blueprint.business_name} Core Evaluation",
                    "agent_slug": primary_slug,
                    "test_cases": eval_cases,
                    "min_pass_rate": 0.8,
                },
                depends_on=created_agent_deps.get(primary_slug, []),
            )
        )

        # 5. Channel onboarding actions from blueprint.channels_wanted
        seen_channels: set[str] = set()
        for raw_ch in blueprint.channels_wanted:
            low_ch = (raw_ch or "").strip().lower()
            if low_ch in {"web", "web_chat", "web_public", "widget"}:
                norm_ch = "web_public"
            elif low_ch in {"whatsapp", "wa"}:
                norm_ch = "whatsapp"
            elif low_ch in {"voice", "phone", "call"}:
                norm_ch = "voice"
            else:
                continue
            if norm_ch in seen_channels:
                continue
            seen_channels.add(norm_ch)
            ch_spec = _make_action(
                key=f"channel.prepare.{norm_ch}",
                action_type="prepare_channel",
                title=f"Prepare {norm_ch} channel for '{blueprint.business_name}'",
                why=f"Configures the requested '{norm_ch}' customer channel for the primary agent.",
                payload={"channel": norm_ch, "agent_slug": primary_slug},
                depends_on=created_agent_deps.get(primary_slug, []),
            )
            if norm_ch == "web_public":
                ch_spec = ch_spec.model_copy(update={"risk": "safe"})
            specs.append(ch_spec)

    max_plan_ver = int(
        (
            await db.execute(
                select(func.coalesce(func.max(SetupPlan.version), 0)).where(
                    SetupPlan.tenant_id == tenant_id
                )
            )
        ).scalar()
        or 0
    )

    plan = SetupPlan(
        tenant_id=tenant_id,
        blueprint_id=blueprint_record.id,
        version=max_plan_ver + 1,
        parent_plan_id=parent_plan_id,
        base_blueprint_version=blueprint_record.version,
        status="draft",
        mode=mode,
        revision=1,
    )
    db.add(plan)
    await db.flush()

    action_rows: list[SetupAction] = []
    for sp in specs:
        row = SetupAction(
            tenant_id=tenant_id,
            plan_id=plan.id,
            key=sp.key,
            type=sp.type,
            layer="platform",
            title=sp.title,
            why=sp.why,
            effect_class=sp.effect_class.value,
            reversibility=sp.reversibility.value,
            risk=sp.risk,
            status="pending",
            idempotency_key=compute_action_idempotency_key(tenant_id, sp.key, sp.payload),
            depends_on_json=sp.depends_on,
            payload_json=sp.payload,
        )
        db.add(row)
        action_rows.append(row)

    await db.flush()
    return plan, action_rows
