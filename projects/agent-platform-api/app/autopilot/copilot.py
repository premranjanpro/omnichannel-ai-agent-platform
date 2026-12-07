from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing_cost.ledger import get_cost_summary
from app.core.mailer import send_email
from app.database.models import (
    AuditLog,
    CapabilityMatrixEntry,
    Conversation,
    KnowledgeGap,
    LeadRecord,
    PlatformIncident,
    WalletAccount,
)


async def run_admin_copilot_v2(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    message: str,
) -> dict[str, Any]:
    """Admin Copilot v2: unified workspace intelligence over capabilities, incidents, gaps, costs, and leads."""
    low = message.strip().lower()
    now = datetime.now(UTC)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    all_leads = (
        await db.execute(
            select(LeadRecord)
            .where(LeadRecord.tenant_id == tenant_id)
            .order_by(desc(LeadRecord.created_at))
            .limit(200)
        )
    ).scalars().all()
    hot_leads = [l for l in all_leads if l.ai_score == "hot" and l.status != "skipped"]
    warm_leads = [l for l in all_leads if l.ai_score == "warm" and l.status != "skipped"]
    cold_leads = [l for l in all_leads if l.ai_score == "cold" and l.status != "skipped"]
    today_leads = [
        l for l in all_leads
        if (l.created_at.replace(tzinfo=UTC) if l.created_at.tzinfo is None else l.created_at) >= today_start
    ]

    # Audited bulk outreach action
    if ("mail" in low or "email" in low) and ("lead" in low or "hot" in low or "warm" in low):
        targets = hot_leads if "hot" in low else warm_leads
        emailed_rows: list[list[str]] = []
        for l in targets[:20]:
            if "@" in (l.contact_info or ""):
                send_email(
                    to_email=l.contact_info,
                    subject="Following up on your inquiry",
                    text_body=f"Hi {l.customer_name or 'there'}, following up on: {l.ai_analysis_summary}",
                    html_body=f"<p>Hi {l.customer_name or 'there'}, following up on: {l.ai_analysis_summary}</p>",
                )
            l.status = "contacted"
            emailed_rows.append([l.customer_name or "Guest", l.contact_info or "-", l.ai_score.upper(), "contacted"])
        db.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_user_id=actor_user_id,
                action="autopilot.copilot_bulk_email_leads",
                target_type="lead_record",
                target_id=str(len(emailed_rows)),
                details_json={"count": len(emailed_rows), "query": message[:120]},
            )
        )
        await db.commit()
        return {
            "reply": f"Processed follow-up email outreach for {len(emailed_rows)} lead(s) and updated status to 'contacted'.",
            "actions_performed": [{"tool_name": "bulk_email_leads", "count": len(emailed_rows)}],
            "ui_blocks": [
                {
                    "type": "table",
                    "title": "Emailed Leads",
                    "columns": ["Lead", "Contact", "Score", "Status"],
                    "rows": emailed_rows or [["No matching leads", "-", "-", "-"]],
                }
            ],
        }

    # Audited bulk skip leads action
    if "skip" in low and ("lead" in low or "cold" in low):
        targets = cold_leads if "cold" in low else [l for l in all_leads if l.status == "new"]
        skipped_rows: list[list[str]] = []
        for l in targets[:25]:
            l.status = "skipped"
            skipped_rows.append([l.customer_name or "Guest", l.contact_info or "-", l.ai_score.upper(), "skipped"])
        db.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_user_id=actor_user_id,
                action="autopilot.copilot_skip_leads",
                target_type="lead_record",
                target_id=str(len(skipped_rows)),
                details_json={"count": len(skipped_rows), "query": message[:120]},
            )
        )
        await db.commit()
        return {
            "reply": f"Marked {len(skipped_rows)} lead(s) as 'skipped'.",
            "actions_performed": [{"tool_name": "skip_leads", "count": len(skipped_rows)}],
            "ui_blocks": [
                {
                    "type": "table",
                    "title": "Skipped Leads",
                    "columns": ["Lead", "Contact", "Score", "Status"],
                    "rows": skipped_rows or [["No matching leads", "-", "-", "-"]],
                }
            ],
        }

    # Unified Workspace Intelligence Summary (Capabilities + Incidents + Knowledge Gaps + Costs + Leads)
    open_incidents = (
        await db.execute(
            select(PlatformIncident)
            .where(PlatformIncident.tenant_id == tenant_id, PlatformIncident.status == "open")
            .order_by(desc(PlatformIncident.last_seen_at))
            .limit(10)
        )
    ).scalars().all()
    open_gaps = (
        await db.execute(
            select(KnowledgeGap)
            .where(KnowledgeGap.tenant_id == tenant_id, KnowledgeGap.status.in_(["new", "drafted"]))
            .order_by(desc(KnowledgeGap.occurrences))
            .limit(10)
        )
    ).scalars().all()
    matrix = (
        await db.execute(
            select(CapabilityMatrixEntry).where(CapabilityMatrixEntry.tenant_id == tenant_id)
        )
    ).scalars().all()
    total_convs = int(
        (await db.execute(select(func.count(Conversation.id)).where(Conversation.tenant_id == tenant_id))).scalar() or 0
    )
    total_wallet = int(
        (
            await db.execute(
                select(func.coalesce(func.sum(WalletAccount.balance_minor), 0)).where(
                    WalletAccount.tenant_id == tenant_id
                )
            )
        ).scalar()
        or 0
    )
    cost_summary = await get_cost_summary(db, tenant_id=tenant_id, days=7)

    live_caps = sum(1 for c in matrix if c.mode == "live_api")
    unavail_caps = sum(1 for c in matrix if c.mode == "unavailable")

    return {
        "reply": (
            f"Workspace Pulse: {len(today_leads)} lead(s) today ({len(hot_leads)} Hot), "
            f"{len(open_incidents)} open incident(s), {len(open_gaps)} knowledge gap(s), "
            f"{live_caps} live API capability(ies) ({unavail_caps} unavailable), "
            f"7d AI cost ₹{cost_summary.get('actual_cost_inr', 0.0):.2f}."
        ),
        "actions_performed": [{"tool_name": "workspace_intelligence_pulse"}],
        "metrics": {
            "leads_today": len(today_leads),
            "hot_leads": len(hot_leads),
            "cold_leads": len(cold_leads),
            "open_incidents": len(open_incidents),
            "open_knowledge_gaps": len(open_gaps),
            "live_capabilities": live_caps,
            "unavailable_capabilities": unavail_caps,
            "conversations": total_convs,
            "wallet_minor": total_wallet,
            "cost_7d_inr": cost_summary.get("actual_cost_inr", 0.0),
        },
        "ui_blocks": [
            {
                "type": "kpi_row",
                "items": [
                    {"label": "Leads Today", "value": str(len(today_leads))},
                    {"label": "Open Incidents", "value": str(len(open_incidents))},
                    {"label": "Knowledge Gaps", "value": str(len(open_gaps))},
                    {"label": "Live APIs", "value": str(live_caps)},
                ],
            },
            {
                "type": "chart",
                "chart_type": "bar",
                "title": "Lead Intent Distribution",
                "series": [
                    {"label": "Hot", "value": len(hot_leads), "color": "#ef4444"},
                    {"label": "Warm", "value": len(warm_leads), "color": "#f59e0b"},
                    {"label": "Cold", "value": len(cold_leads), "color": "#64748b"},
                ],
            },
            {
                "type": "table",
                "title": "Recent AI-Scored Leads",
                "columns": ["Customer", "Intent", "Score", "Status"],
                "rows": [
                    [l.customer_name or "Guest", l.intent_type, l.ai_score.upper(), l.status]
                    for l in all_leads[:10]
                ]
                or [["No leads yet", "-", "-", "-"]],
            },
        ],
    }
