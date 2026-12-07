"""Admin Copilot v2: timezone-aware federated lead intelligence, admin digest vs lead outreach disambiguation, and workspace pulse."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from app.billing_cost.ledger import get_cost_summary
from app.database.models import (
    ApiConnection,
    ApiTool,
    AuditLog,
    CapabilityMatrixEntry,
    Conversation,
    KnowledgeGap,
    LeadRecord,
    PlatformIncident,
    User,
    WalletAccount,
)
from app.email.dispatcher import dispatch_tenant_email
from app.tools.executor import execute_api_tool
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def _tenant_today_bounds(tz_name: str) -> tuple[datetime, datetime]:
    """Compute local calendar day start/end converted to UTC."""
    try:
        tz = ZoneInfo((tz_name or "Asia/Kolkata").strip())
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    local_now = datetime.now(tz)
    local_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return local_start.astimezone(UTC), local_now.astimezone(UTC)


def _extract_crm_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("leads", "items", "data", "results", "records"):
            val = payload.get(key)
            if isinstance(val, list):
                return [r for r in val if isinstance(r, dict)]
    return []


async def _fetch_tenant_leads_unified(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    today_start_utc: datetime,
    score_filter: str | None = None,
    today_only: bool = False,
) -> tuple[list[dict[str, Any]], str]:
    """Fetch leads from connected External CRM API (if available) merged with Platform LeadRecord DB."""
    # 1. Look for approved GET CRM / Leads Business API tool
    crm_tool_row = (
        await db.execute(
            select(ApiTool, ApiConnection)
            .join(ApiConnection, ApiConnection.id == ApiTool.connection_id)
            .where(
                ApiTool.tenant_id == tenant_id,
                ApiTool.status == "approved",
                ApiTool.http_method == "GET",
                ApiConnection.status == "active",
            )
        )
    ).all()

    crm_candidate = next(
        (
            (t, c)
            for t, c in crm_tool_row
            if (t.capability_group or "").lower() == "crm_leads"
            or "lead" in (t.name or "").lower()
            or "/lead" in (t.path or "").lower()
        ),
        None,
    )

    external_leads: list[dict[str, Any]] = []
    used_external = False
    if crm_candidate is not None:
        crm_tool, crm_conn = crm_candidate
        params: dict[str, Any] = {}
        props = (crm_tool.parameters_schema or {}).get("properties") or {}
        if score_filter and "score" in props:
            params["score"] = score_filter
        if today_only and "date" in props:
            params["date"] = today_start_utc.date().isoformat()
        res = await execute_api_tool(
            db,
            tenant_id=tenant_id,
            tool=crm_tool,
            connection=crm_conn,
            arguments=params,
            confirmed=True,
        )
        if res.status == "success":
            used_external = True
            for raw in _extract_crm_rows(res.data):
                sc = str(raw.get("ai_score") or raw.get("score") or "warm").lower()
                st = str(raw.get("status") or "new").lower()
                if st == "skipped":
                    continue
                if score_filter and sc != score_filter:
                    continue
                external_leads.append(
                    {
                        "id": str(raw.get("id") or raw.get("lead_id") or ""),
                        "name": str(raw.get("customer_name") or raw.get("name") or "Guest"),
                        "contact": str(raw.get("contact_info") or raw.get("email") or raw.get("phone") or ""),
                        "score": sc,
                        "intent": str(raw.get("intent_type") or raw.get("intent") or "lead"),
                        "status": st,
                        "summary": str(raw.get("ai_analysis_summary") or raw.get("summary") or raw.get("notes") or ""),
                        "source": f"CRM API ({crm_tool.name})",
                        "is_today": True,
                        "db_obj": None,
                    }
                )

    # 2. Fetch Platform LeadRecord DB rows
    db_leads = (
        await db.execute(
            select(LeadRecord)
            .where(LeadRecord.tenant_id == tenant_id)
            .order_by(desc(LeadRecord.created_at))
            .limit(200)
        )
    ).scalars().all()

    seen_contacts = {x["contact"].strip().lower() for x in external_leads if x["contact"].strip()}
    unified = list(external_leads)
    for row in db_leads:
        created_utc = row.created_at.replace(tzinfo=UTC) if row.created_at.tzinfo is None else row.created_at.astimezone(UTC)
        is_today = created_utc >= today_start_utc
        contact_key = (row.contact_info or "").strip().lower()
        if contact_key and contact_key in seen_contacts:
            continue
        if row.status == "skipped":
            continue
        if score_filter and (row.ai_score or "").lower() != score_filter:
            continue
        if today_only and not is_today:
            continue
        unified.append(
            {
                "id": str(row.id),
                "name": row.customer_name or "Guest",
                "contact": row.contact_info or "",
                "score": (row.ai_score or "warm").lower(),
                "intent": row.intent_type or "lead",
                "status": row.status or "new",
                "summary": row.ai_analysis_summary or "",
                "source": "Platform Chat DB",
                "is_today": is_today,
                "db_obj": row,
            }
        )

    source_mode = "hybrid" if (used_external and any(u["db_obj"] is not None for u in unified)) else (
        "external_api" if used_external else "platform_db"
    )
    return unified, source_mode


async def run_admin_copilot_v2(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    message: str,
    actor_email: str = "",
    tenant_timezone: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Admin Copilot v2: federated CRM/DB leads, admin email digest vs lead outreach, and workspace pulse."""
    low = message.strip().lower()
    today_start_utc, _ = _tenant_today_bounds(tenant_timezone)

    resolved_admin_email = (actor_email or "").strip()
    if not resolved_admin_email:
        actor_u = await db.get(User, actor_user_id)
        if actor_u is not None:
            resolved_admin_email = (actor_u.email or "").strip()

    all_leads, source_mode = await _fetch_tenant_leads_unified(
        db, tenant_id=tenant_id, today_start_utc=today_start_utc
    )
    hot_leads = [l for l in all_leads if l["score"] == "hot"]
    warm_leads = [l for l in all_leads if l["score"] == "warm"]
    today_leads = [l for l in all_leads if l["is_today"]]

    db_all_raw = (
        await db.execute(
            select(LeadRecord)
            .where(LeadRecord.tenant_id == tenant_id)
            .order_by(desc(LeadRecord.created_at))
            .limit(200)
        )
    ).scalars().all()
    cold_leads_raw = [l for l in db_all_raw if l.ai_score == "cold" and l.status != "skipped"]

    wants_email = any(k in low for k in ("mail", "email", "bhej", "send"))
    wants_admin_self = any(
        k in low for k in ("mujhe", "mujhko", "mere", "email me", "mail me", "to me", "my email", "khud", "admin", "digest", "report")
    )
    wants_lead_query = any(k in low for k in ("lead", "hot", "warm", "cold", "aaj", "today"))

    # 1. ADMIN SELF-DIGEST ("aaj ka sara hot lead dikhao aur mujhe mail krdo")
    if wants_email and wants_admin_self and wants_lead_query:
        today_only = any(k in low for k in ("aaj", "today"))
        score_f = "hot" if "hot" in low else ("warm" if "warm" in low else ("cold" if "cold" in low else None))
        filtered, used_src = await _fetch_tenant_leads_unified(
            db,
            tenant_id=tenant_id,
            today_start_utc=today_start_utc,
            score_filter=score_f,
            today_only=today_only,
        )
        # Allow explicit email in prompt if provided, else signed-in Admin's own verified email
        explicit_m = _EMAIL_RE.search(message)
        to_admin = explicit_m.group(0) if explicit_m else resolved_admin_email

        rows_table = [
            [
                l["name"],
                l["contact"] or "-",
                l["score"].upper(),
                l["status"],
                l["source"],
                (l["summary"] or "-")[:60],
            ]
            for l in filtered[:50]
        ]

        label = f"{'Today ' if today_only else ''}{(score_f or 'All').title()} Leads"
        text_lines = [f"{label} ({len(filtered)} found, source={used_src}):"]
        for i, l in enumerate(filtered[:30], 1):
            text_lines.append(
                f"{i}. {l['name']} | {l['contact'] or '-'} | {l['score'].upper()} | {l['source']} | {l['summary']}"
            )
        html_rows = "".join(
            f"<tr><td>{r[0]}</td><td>{r[1]}</td><td>{r[2]}</td><td>{r[3]}</td><td>{r[4]}</td><td>{r[5]}</td></tr>"
            for r in rows_table
        ) or "<tr><td colspan='6'>No matching leads found.</td></tr>"
        html_body = (
            f"<h3>{label} ({len(filtered)})</h3>"
            "<table border='1' cellpadding='6' cellspacing='0' style='border-collapse:collapse'>"
            "<thead><tr><th>Name</th><th>Contact</th><th>Score</th><th>Status</th><th>Source</th><th>Summary</th></tr></thead>"
            f"<tbody>{html_rows}</tbody></table>"
        )

        email_res = await dispatch_tenant_email(
            db,
            tenant_id=tenant_id,
            to_email=to_admin,
            subject=f"{label} Report ({len(filtered)})",
            text_body="\n".join(text_lines),
            html_body=html_body,
            event_type="admin.lead_digest",
            recipient_role="admin",
        )
        await db.commit()

        if email_res.get("sent"):
            reply_msg = (
                f"Found {len(filtered)} {label.lower()} (source: {used_src}) and emailed the report "
                f"to your admin email `{to_admin}` via `{email_res.get('provider')}`."
            )
        elif email_res.get("setup_required"):
            reply_msg = (
                f"Found {len(filtered)} {label.lower()} (source: {used_src}), lekin workspace me abhi koi active Default Business Email configure nahi hai. "
                "Settings -> Email Channels me SMTP/Resend/Gmail set karke default active karein."
            )
        else:
            reply_msg = f"Found {len(filtered)} {label.lower()} (source: {used_src}), par email nahi gaya: {email_res.get('message')}"

        return {
            "reply": reply_msg,
            "actions_performed": [
                {"tool_name": "query_tenant_leads", "count": len(filtered), "source": used_src},
                {"tool_name": "email_admin_lead_digest", "to": to_admin, **email_res},
            ],
            "ui_blocks": [
                {
                    "type": "kpi_row",
                    "items": [
                        {"label": label, "value": str(len(filtered))},
                        {"label": "Lead Source", "value": used_src},
                        {"label": "Admin Recipient", "value": to_admin or "Not set"},
                        {"label": "Email Status", "value": str(email_res.get("status"))},
                    ],
                },
                {
                    "type": "table",
                    "title": f"{label} ({used_src})",
                    "columns": ["Lead", "Contact", "Score", "Status", "Source", "Summary"],
                    "rows": rows_table or [["No matching leads", "-", "-", "-", used_src, "-"]],
                },
            ],
        }

    # 2. AUDITED LEAD OUTREACH ("Hot leads ko mail kar do" — explicitly emailing customers/leads)
    if wants_email and ("lead" in low or "hot" in low or "warm" in low):
        today_only = any(k in low for k in ("aaj", "today"))
        score_f = "hot" if "hot" in low else ("warm" if "warm" in low else None)
        targets, used_src = await _fetch_tenant_leads_unified(
            db,
            tenant_id=tenant_id,
            today_start_utc=today_start_utc,
            score_filter=score_f,
            today_only=today_only,
        )
        emailed_rows: list[list[str]] = []
        setup_blocked = False
        contacted_count = 0
        for item in targets[:20]:
            to_addr = item["contact"] if "@" in (item["contact"] or "") else ""
            row_status = item["status"]
            if to_addr:
                eres = await dispatch_tenant_email(
                    db,
                    tenant_id=tenant_id,
                    to_email=to_addr,
                    subject="Following up on your inquiry",
                    text_body=f"Hi {item['name']}, following up on: {item['summary']}",
                    html_body=f"<p>Hi {item['name']}, following up on: {item['summary']}</p>",
                    event_type="lead.outreach",
                    recipient_role="lead",
                    idempotency_key=f"copilot-outreach:{tenant_id}:{item['id']}:{to_addr}",
                )
                if eres.get("setup_required"):
                    setup_blocked = True
                    row_status = "setup_required"
                    emailed_rows.append([item["name"], item["contact"] or "-", item["score"].upper(), row_status])
                    break
                if eres.get("sent"):
                    row_status = "contacted"
                    contacted_count += 1
                    if item["db_obj"] is not None:
                        item["db_obj"].status = "contacted"
            emailed_rows.append([item["name"], item["contact"] or "-", item["score"].upper(), row_status])

        if setup_blocked:
            await db.commit()
            return {
                "reply": (
                    "Workspace me abhi koi active Default Business Email configure nahi hai. "
                    "Settings -> Email Channels me SMTP, Resend, SendGrid, ya Mailpit add karke default active karein."
                ),
                "actions_performed": [{"tool_name": "bulk_email_leads", "status": "setup_required", "source": used_src}],
                "ui_blocks": [
                    {
                        "type": "table",
                        "title": "Outreach Blocked — Email Setup Required",
                        "columns": ["Lead", "Contact", "Score", "Status"],
                        "rows": emailed_rows or [["No targets", "-", "-", "setup_required"]],
                    }
                ],
            }

        db.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_user_id=actor_user_id,
                action="autopilot.copilot_bulk_email_leads",
                target_type="lead_record",
                target_id=str(len(emailed_rows)),
                details_json={"count": len(emailed_rows), "contacted": contacted_count, "query": message[:120]},
            )
        )
        await db.commit()
        return {
            "reply": f"Done! Processed follow-up email outreach for {len(emailed_rows)} lead(s) ({contacted_count} emailed, status updated to 'contacted').",
            "actions_performed": [{"tool_name": "bulk_email_leads", "count": len(emailed_rows), "source": used_src}],
            "ui_blocks": [
                {
                    "type": "table",
                    "title": f"Emailed Leads ({used_src})",
                    "columns": ["Lead", "Contact", "Score", "Status"],
                    "rows": emailed_rows or [["No matching leads", "-", "-", "-"]],
                }
            ],
        }

    # 3. AUDITED BULK SKIP COLD LEADS
    if "skip" in low and ("lead" in low or "cold" in low):
        targets = cold_leads_raw if "cold" in low else [l for l in db_all_raw if l.status == "new"]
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

    # 4. READ-ONLY LEAD SHOW ("aaj ke hot leads dikhao" / default pulse)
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
            f"Workspace Pulse ({tenant_timezone}): {len(today_leads)} lead(s) today ({len(hot_leads)} Hot, source={source_mode}), "
            f"{len(open_incidents)} open incident(s), {len(open_gaps)} knowledge gap(s), "
            f"{live_caps} live API capability(ies) ({unavail_caps} unavailable), "
            f"7d AI cost ₹{cost_summary.get('actual_cost_inr', 0.0):.2f}."
        ),
        "actions_performed": [{"tool_name": "workspace_intelligence_pulse", "source": source_mode}],
        "metrics": {
            "leads_today": len(today_leads),
            "hot_leads": len(hot_leads),
            "cold_leads": len(cold_leads_raw),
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
                    {"label": "Hot Leads", "value": str(len(hot_leads))},
                    {"label": "Open Incidents", "value": str(len(open_incidents))},
                    {"label": "Source", "value": source_mode},
                ],
            },
            {
                "type": "chart",
                "chart_type": "bar",
                "title": "Lead Intent Distribution",
                "series": [
                    {"label": "Hot", "value": len(hot_leads), "color": "#ef4444"},
                    {"label": "Warm", "value": len(warm_leads), "color": "#f59e0b"},
                    {"label": "Cold", "value": len(cold_leads_raw), "color": "#64748b"},
                ],
            },
            {
                "type": "table",
                "title": f"Recent AI-Scored Leads ({source_mode})",
                "columns": ["Customer", "Intent", "Score", "Status"],
                "rows": [
                    [l["name"], l["intent"], l["score"].upper(), l["status"]]
                    for l in all_leads[:10]
                ]
                or [["No leads yet", "-", "-", "-"]],
            },
        ],
    }
