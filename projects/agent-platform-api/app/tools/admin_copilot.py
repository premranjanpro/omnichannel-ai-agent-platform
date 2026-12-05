from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.mailer import send_email
from app.database.models import (
    Agent,
    AuditLog,
    Conversation,
    LeadRecord,
    WalletAccount,
)


async def run_admin_copilot_turn(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    message: str,
) -> dict[str, Any]:
    """Execute natural-language Admin AI Copilot commands with live DB data & generative UI blocks."""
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

    today_leads = [
        l for l in all_leads
        if (l.created_at.replace(tzinfo=UTC) if l.created_at.tzinfo is None else l.created_at) >= today_start
    ]
    hot_leads = [l for l in all_leads if l.ai_score == "hot" and l.status != "skipped"]
    warm_leads = [l for l in all_leads if l.ai_score == "warm" and l.status != "skipped"]
    cold_leads = [l for l in all_leads if l.ai_score == "cold" and l.status != "skipped"]
    followup_leads = [
        l for l in all_leads
        if (l.follow_up_at is not None or l.status in {"new", "qualified", "scheduled"})
        and l.status not in {"skipped", "closed", "won"}
    ]

    # 1. Bulk Email Action ("hot leads ko mail kar do", "email leads")
    if ("mail" in low or "email" in low) and ("lead" in low or "hot" in low or "warm" in low or "follow" in low):
        targets = hot_leads if "hot" in low else (warm_leads if "warm" in low else followup_leads)
        emailed_rows: list[list[str]] = []
        for l in targets[:20]:
            to_addr = l.contact_info if "@" in l.contact_info else ""
            if to_addr:
                send_email(
                    to_email=to_addr,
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
                action="admin_copilot.bulk_email_leads",
                target_type="lead_record",
                target_id=str(len(emailed_rows)),
                details_json={"count": len(emailed_rows), "query": message[:120]},
            )
        )
        await db.commit()
        return {
            "reply": f"Done! Processed follow-up email outreach for {len(emailed_rows)} lead(s) and updated their status to 'contacted'.",
            "actions_performed": [{"tool_name": "bulk_email_leads", "count": len(emailed_rows)}],
            "ui_blocks": [
                {
                    "type": "kpi_row",
                    "items": [
                        {"label": "Leads Contacted", "value": str(len(emailed_rows))},
                        {"label": "Remaining Follow-Ups", "value": str(max(0, len(followup_leads) - len(emailed_rows)))},
                    ],
                },
                {
                    "type": "table",
                    "title": "Emailed Leads",
                    "columns": ["Lead", "Contact", "Score", "New Status"],
                    "rows": emailed_rows or [["No matching leads", "-", "-", "-"]],
                },
            ],
        }

    # 2. Skip / Close Leads ("cold leads ko skip kar do")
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
                action="admin_copilot.skip_leads",
                target_type="lead_record",
                target_id=str(len(skipped_rows)),
                details_json={"count": len(skipped_rows), "query": message[:120]},
            )
        )
        await db.commit()
        return {
            "reply": f"Marked {len(skipped_rows)} lead(s) as 'skipped' so your team and agents can focus on high-intent leads.",
            "actions_performed": [{"tool_name": "skip_leads", "count": len(skipped_rows)}],
            "ui_blocks": [
                {
                    "type": "table",
                    "title": "Skipped Leads",
                    "columns": ["Lead", "Contact", "Score", "Status"],
                    "rows": skipped_rows or [["No matching leads to skip", "-", "-", "-"]],
                },
                {
                    "type": "action_chips",
                    "chips": [
                        {"label": "Show Remaining Hot Leads", "message": "How many leads came in today?"},
                        {"label": "Email Hot Leads", "message": "Send follow-up email to hot leads"},
                    ],
                },
            ],
        }

    # 3. Specialist Agents & Task Routing ("agent", "task")
    if "agent" in low or "task" in low or "assign" in low:
        agents = (
            await db.execute(select(Agent).where(Agent.tenant_id == tenant_id).order_by(Agent.created_at))
        ).scalars().all()
        return {
            "reply": f"Your workspace has {len(agents)} connected specialist agent(s). You can review their assigned tasks or update an agent's task below.",
            "actions_performed": [{"tool_name": "list_specialist_agents", "count": len(agents)}],
            "ui_blocks": [
                {
                    "type": "table",
                    "title": "Connected Specialist Agents",
                    "columns": ["Agent Name", "Slug", "Industry", "Assigned Task Scope"],
                    "rows": [[a.name, a.public_slug, a.industry, a.system_prompt[:90] + "..."] for a in agents],
                },
                {
                    "type": "action_chips",
                    "chips": [
                        {"label": "Show Today's Leads", "message": "How many leads came in today?"},
                        {"label": "Pending Follow-Ups", "message": "Which leads are pending follow-up?"},
                    ],
                },
            ],
        }

    # 4. Follow-Up Queue ("follow up", "followup")
    if "follow" in low:
        rows = [
            [
                l.customer_name or "Guest",
                l.contact_info or l.source_channel,
                l.ai_score.upper(),
                l.follow_up_channel,
                l.status,
            ]
            for l in followup_leads[:12]
        ]
        return {
            "reply": f"There are {len(followup_leads)} lead(s) queued for follow-up. You can trigger bulk email outreach or skip cold leads in one click.",
            "actions_performed": [{"tool_name": "query_followup_leads", "count": len(followup_leads)}],
            "ui_blocks": [
                {
                    "type": "kpi_row",
                    "items": [
                        {"label": "Pending Follow-Ups", "value": str(len(followup_leads))},
                        {"label": "Hot Leads", "value": str(len(hot_leads))},
                        {"label": "Warm Leads", "value": str(len(warm_leads))},
                    ],
                },
                {
                    "type": "table",
                    "title": "Leads Pending Follow-Up",
                    "columns": ["Name", "Contact", "Score", "Channel", "Status"],
                    "rows": rows or [["No pending follow-ups", "-", "-", "-", "-"]],
                },
                {
                    "type": "action_chips",
                    "chips": [
                        {"label": "Email Hot Leads", "message": "Send follow-up email to hot leads"},
                        {"label": "Skip Cold Leads", "message": "Skip all cold leads"},
                    ],
                },
            ],
        }

    # 5. Default / Today's Leads & Executive Analytics ("lead", "aaj", "report", etc.)
    total_convs = int(
        (await db.execute(select(func.count(Conversation.id)).where(Conversation.tenant_id == tenant_id))).scalar() or 0
    )
    total_wallet = int(
        (await db.execute(select(func.coalesce(func.sum(WalletAccount.balance_minor), 0)).where(WalletAccount.tenant_id == tenant_id))).scalar() or 0
    )
    lead_rows = [
        [l.customer_name or "Guest", l.intent_type, l.ai_score.upper(), l.status, l.ai_analysis_summary[:60]]
        for l in all_leads[:10]
    ]
    return {
        "reply": (
            f"Today's Live Summary: {len(today_leads)} new lead(s) today ({len(all_leads)} total), "
            f"{len(hot_leads)} Hot, {len(warm_leads)} Warm, {len(cold_leads)} Cold, and {len(followup_leads)} pending follow-up."
        ),
        "actions_performed": [{"tool_name": "analyze_tenant_leads", "total": len(all_leads)}],
        "ui_blocks": [
            {
                "type": "kpi_row",
                "items": [
                    {"label": "Today's Leads", "value": str(len(today_leads))},
                    {"label": "Total Leads", "value": str(len(all_leads))},
                    {"label": "Conversations", "value": str(total_convs)},
                    {"label": "Wallet Pool", "value": f"₹{(total_wallet / 100):.0f}"},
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
                    {"label": "Follow-Up", "value": len(followup_leads), "color": "#4f46e5"},
                ],
            },
            {
                "type": "table",
                "title": "Recent AI-Scored Leads",
                "columns": ["Customer", "Intent", "Score", "Status", "AI Summary"],
                "rows": lead_rows or [["No leads yet", "-", "-", "-", "Start a chat to capture leads"]],
            },
            {
                "type": "action_chips",
                "chips": [
                    {"label": "Pending Follow-Ups", "message": "Which leads are pending follow-up?"},
                    {"label": "Email Hot Leads", "message": "Send follow-up email to hot leads"},
                    {"label": "Skip Cold Leads", "message": "Skip all cold leads"},
                    {"label": "Show Specialist Agents", "message": "Show tasks for every agent"},
                ],
            },
        ],
    }
