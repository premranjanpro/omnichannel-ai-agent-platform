from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.database.models import (
    Agent,
    AgentScheduleConfig,
    AIModelConfig,
    ApiTool,
    Document,
    Flow,
    KnowledgeBase,
    TenantControlConfig,
    TenantRole,
    WhatsAppChannel,
)


async def run_workspace_diagnostics(db: AsyncSession, *, tenant_id: UUID) -> dict[str, Any]:
    """1-click workspace setup coach returning English checklist, issues, and jump-to-fix targets."""
    agents = (await db.execute(select(Agent).where(Agent.tenant_id == tenant_id))).scalars().all()
    cfgs = {
        c.agent_id: c
        for c in (
            await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.tenant_id == tenant_id))
        ).scalars().all()
    }
    models_count = int(
        (await db.execute(select(func.count(AIModelConfig.id)))).scalar() or 0
    )
    kbs = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.tenant_id == tenant_id))).scalars().all()
    docs_count = int(
        (await db.execute(select(func.count(Document.id)).where(Document.tenant_id == tenant_id))).scalar() or 0
    )
    tools = (await db.execute(select(ApiTool).where(ApiTool.tenant_id == tenant_id))).scalars().all()
    roles_count = int(
        (await db.execute(select(func.count(TenantRole.id)).where(TenantRole.tenant_id == tenant_id))).scalar() or 0
    )
    flows = (await db.execute(select(Flow).where(Flow.tenant_id == tenant_id))).scalars().all()
    wa_count = int(
        (await db.execute(select(func.count(WhatsAppChannel.id)).where(WhatsAppChannel.tenant_id == tenant_id))).scalar() or 0
    )
    ctrl = (
        await db.execute(select(TenantControlConfig).where(TenantControlConfig.tenant_id == tenant_id))
    ).scalar_one_or_none()

    checks: list[dict[str, Any]] = []
    passed = 0
    total = 7

    # 1. Public Customer Agent
    public_agents = [a for a in agents if a.is_public]
    if len(public_agents) == 1:
        passed += 1
        checks.append({
            "id": "public_agent",
            "status": "ok",
            "title": "Single Public Customer Agent Configured",
            "message": f'"{public_agents[0].name}" handles all public customer replies.',
            "target_page": "agents",
            "cta_label": "Manage Agents",
        })
    elif len(public_agents) == 0:
        checks.append({
            "id": "public_agent",
            "status": "error",
            "title": "No Public Customer Agent Found",
            "message": "You have not created a public customer-facing agent yet. Create one so visitors can chat.",
            "target_page": "agents",
            "cta_label": "Create Public Agent",
            "fix_code": "config.no_public_agent",
        })
    else:
        checks.append({
            "id": "public_agent",
            "status": "warning",
            "title": f"{len(public_agents)} Public Agents Active",
            "message": "Recommended: keep 1 Public Customer Agent and set specialist agents to Internal Autonomous Task mode.",
            "target_page": "agents",
            "cta_label": "Review Agents",
        })

    # 2. Cost-Saving Dual-Model Routing
    has_dual = any(
        cfgs.get(a.id) and (cfgs[a.id].fast_model_id is not None or cfgs[a.id].deep_model_id is not None)
        for a in agents
    )
    if has_dual:
        passed += 1
        checks.append({
            "id": "dual_models",
            "status": "ok",
            "title": "Dual-Model Cost Routing Enabled",
            "message": "Short queries route to your Fast/Cheap model while complex queries use your Deep model.",
            "target_page": "agents",
            "cta_label": "Adjust Models",
        })
    else:
        checks.append({
            "id": "dual_models",
            "status": "warning",
            "title": "Cost-Saving Dual Models Not Configured",
            "message": f"You have {models_count} model(s) available, but Fast vs Deep routing is not assigned on your agents yet.",
            "target_page": "agents",
            "cta_label": "Assign Fast & Deep Models",
            "fix_code": "config.mock_model",
        })

    # 3. RAG Knowledge & Embeddings
    if kbs and docs_count > 0:
        mock_kbs = [k for k in kbs if k.embedding_provider == "mock"]
        settings = get_settings()
        if mock_kbs and settings.llm_api_key:
            checks.append({
                "id": "rag_kb",
                "status": "warning",
                "title": f"{len(mock_kbs)} RAG Group(s) Using Mock Embeddings",
                "message": "An API key is available. Click Re-Index All in RAG Studio to upgrade to live semantic embeddings.",
                "target_page": "rag",
                "cta_label": "Upgrade RAG Embeddings",
                "fix_code": "rag.mock_embeddings",
            })
        else:
            passed += 1
            checks.append({
                "id": "rag_kb",
                "status": "ok",
                "title": f"{len(kbs)} Role-Scoped RAG Group(s) Active",
                "message": f"{docs_count} document(s) indexed across your user roles.",
                "target_page": "rag",
                "cta_label": "Open RAG Studio",
            })
    else:
        checks.append({
            "id": "rag_kb",
            "status": "error",
            "title": "No RAG Documents Indexed",
            "message": "Upload a PDF/TXT or paste FAQs in RAG Studio so your AI never guesses prices or policies.",
            "target_page": "rag",
            "cta_label": "Add RAG Knowledge",
        })

    # 4. User Types & Default Public Role
    if roles_count >= 1:
        passed += 1
        def_role = ctrl.default_public_role if ctrl else "customer"
        checks.append({
            "id": "user_types",
            "status": "ok",
            "title": f"{roles_count} User Type(s) Configured",
            "message": f'Public registrations automatically receive "{def_role}" role permissions.',
            "target_page": "roles",
            "cta_label": "Manage User Types",
        })
    else:
        checks.append({
            "id": "user_types",
            "status": "warning",
            "title": "No Custom User Types Configured",
            "message": "Define your industry User Types (e.g. Customer, Driver, Patient, Vendor) to isolate RAG & APIs.",
            "target_page": "roles",
            "cta_label": "Add User Types",
        })

    # 5. Business APIs
    approved_tools = [t for t in tools if t.status == "approved"]
    pending_tools = [t for t in tools if t.status != "approved"]
    if approved_tools and not pending_tools:
        passed += 1
        checks.append({
            "id": "business_apis",
            "status": "ok",
            "title": f"{len(approved_tools)} Approved Business API(s) Connected",
            "message": "Your agent can execute live bookings, lookups, and CRM actions.",
            "target_page": "apis",
            "cta_label": "View APIs",
        })
    elif pending_tools:
        checks.append({
            "id": "business_apis",
            "status": "warning",
            "title": f"{len(pending_tools)} Business API(s) Pending Approval",
            "message": "Imported APIs stay inactive until approved. Approve them so your AI agent can call them.",
            "target_page": "apis",
            "cta_label": "Approve APIs",
            "fix_code": "config.unapproved_tools",
        })
    else:
        checks.append({
            "id": "business_apis",
            "status": "warning",
            "title": "No Business APIs Connected Yet",
            "message": "Paste a Swagger/OpenAPI URL in Business APIs to connect your backend endpoints in 1 click.",
            "target_page": "apis",
            "cta_label": "Import Swagger URL",
        })

    # 6. Flow Studio Health
    if flows:
        passed += 1
        checks.append({
            "id": "flows",
            "status": "ok",
            "title": f"{len(flows)} Conversation Flow(s) Ready",
            "message": "Stateful multi-step flows are configured for deterministic lead & booking handling.",
            "target_page": "flows",
            "cta_label": "Open Flow Studio",
        })
    else:
        checks.append({
            "id": "flows",
            "status": "warning",
            "title": "No Flows Created Yet",
            "message": "Load a 1-click AI template in Flow Studio for Lead Qualification or Booking + Payment Link.",
            "target_page": "flows",
            "cta_label": "Create Flow",
        })

    # 7. Omnichannel (WhatsApp)
    if wa_count > 0:
        passed += 1
        checks.append({
            "id": "whatsapp",
            "status": "ok",
            "title": "WhatsApp Cloud API Connected",
            "message": "Inbound WhatsApp messages and broadcast templates are active.",
            "target_page": "wa",
            "cta_label": "WhatsApp Settings",
        })
    else:
        checks.append({
            "id": "whatsapp",
            "status": "tip",
            "title": "WhatsApp Channel Not Connected (Optional)",
            "message": "Connect Meta WhatsApp Cloud API to reply to customers and send follow-ups on WhatsApp.",
            "target_page": "wa",
            "cta_label": "Connect WhatsApp",
        })

    score = round((passed / total) * 100)
    next_action = next((c for c in checks if c["status"] in {"error", "warning"}), checks[0] if checks else None)

    return {
        "readiness_score": score,
        "passed_count": passed,
        "total_checks": total,
        "next_recommended_step": next_action,
        "checks": checks,
    }
