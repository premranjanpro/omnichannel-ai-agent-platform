import time
from datetime import UTC, datetime

from app.billing_cost.ledger import get_today_cost_inr, record_cost_entry
from app.database.models import (
    Agent,
    AgentRunLog,
    AgentScheduleConfig,
    ApprovalRequest,
    AuditLog,
    Conversation,
    LeadRecord,
    TenantControlConfig,
)
from app.incidents.service import report_incident, resolve_incident_by_key
from app.tools.unified_registry import collect_agent_tools
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def run_autonomous_with_tools(
    db: AsyncSession,
    *,
    agent: Agent,
    cfg: AgentScheduleConfig | None,
    trigger_type: str = "manual",
) -> AgentRunLog:
    """Execute autonomous background agent with daily INR budget cap, action limit, and tool hooks."""
    t0 = time.perf_counter()
    now = datetime.now(UTC)
    if cfg is None:
        cfg = AgentScheduleConfig(agent_id=agent.id, tenant_id=agent.tenant_id)
        db.add(cfg)
        await db.flush()

    cfg.is_running = True
    if cfg.started_at is None:
        cfg.started_at = now
    await db.flush()

    actions: list[str] = []
    status_val = "success"
    error_detail = ""
    summary = ""

    try:
        today_spent = await get_today_cost_inr(db, tenant_id=agent.tenant_id, agent_id=agent.id)
        if cfg.daily_cost_cap_inr > 0 and today_spent >= cfg.daily_cost_cap_inr:
            status_val = "skipped"
            summary = (
                f"Skipped {trigger_type} run: daily budget cap ₹{cfg.daily_cost_cap_inr:.2f} reached "
                f"(spent ₹{today_spent:.2f} today)."
            )
            actions.append("Budget guard prevented overspend")
        else:
            max_actions = max(1, cfg.max_actions_per_run or 5)
            actions_done = 0

            hot_leads = (
                await db.execute(
                    select(LeadRecord).where(
                        LeadRecord.tenant_id == agent.tenant_id,
                        LeadRecord.ai_score == "hot",
                        LeadRecord.status.in_(["new", "qualified"]),
                    ).limit(max_actions)
                )
            ).scalars().all()
            cold_leads = (
                await db.execute(
                    select(LeadRecord).where(
                        LeadRecord.tenant_id == agent.tenant_id,
                        LeadRecord.ai_score == "cold",
                        LeadRecord.status == "new",
                    ).limit(max_actions)
                )
            ).scalars().all()
            active_convs = int(
                (
                    await db.execute(
                        select(func.count(Conversation.id)).where(
                            Conversation.tenant_id == agent.tenant_id,
                            Conversation.status == "ai_active",
                        )
                    )
                ).scalar()
                or 0
            )
            pending_approvals = int(
                (
                    await db.execute(
                        select(func.count(ApprovalRequest.id)).where(
                            ApprovalRequest.tenant_id == agent.tenant_id,
                            ApprovalRequest.status == "pending",
                        )
                    )
                ).scalar()
                or 0
            )

            ctrl = (
                await db.execute(
                    select(TenantControlConfig).where(TenantControlConfig.tenant_id == agent.tenant_id)
                )
            ).scalar_one_or_none()
            require_approval = bool(
                ctrl and (ctrl.features_json or {}).get("require_human_approval_for_email", False)
            )

            directive = (cfg.bg_task_prompt or "").lower()
            actions.append(
                f"Inspected {len(hot_leads)} hot lead(s), {len(cold_leads)} cold lead(s), "
                f"{active_convs} active chat(s), {pending_approvals} pending approval(s)"
            )

            # Autonomous Follow-Up Email Hook (with approval gate if tenant requires it)
            if any(k in directive for k in ("follow", "email", "mail", "hot")) and hot_leads:
                for lead in hot_leads:
                    if actions_done >= max_actions:
                        break
                    if "@" in (lead.contact_info or ""):
                        if require_approval:
                            db.add(
                                ApprovalRequest(
                                    tenant_id=agent.tenant_id,
                                    agent_id=agent.id,
                                    action_type="send_email",
                                    payload_json={
                                        "to_email": lead.contact_info,
                                        "subject": f"Follow-up from {agent.name}",
                                        "body": f"Hi {lead.customer_name or 'there'}, following up on your inquiry.",
                                    },
                                    status="pending",
                                )
                            )
                            actions.append(f"Queued email approval for hot lead {lead.contact_info}")
                        else:
                            from app.email.dispatcher import dispatch_tenant_email

                            eres = await dispatch_tenant_email(
                                db,
                                tenant_id=agent.tenant_id,
                                to_email=lead.contact_info,
                                subject=f"Follow-up from {agent.name}",
                                text_body=f"Hi {lead.customer_name or 'there'}, following up on your inquiry.",
                                html_body=f"<p>Hi {lead.customer_name or 'there'}, following up on your inquiry.</p>",
                                event_type="lead.autonomous_followup",
                                recipient_role="lead",
                                idempotency_key=f"auto-lead:{agent.tenant_id}:{lead.id}",
                            )
                            if eres.get("sent"):
                                lead.status = "contacted"
                                actions.append(f"Sent autonomous follow-up email to {lead.contact_info}")
                            else:
                                actions.append(f"Follow-up email skipped for {lead.contact_info}: {eres.get('status')}")
                        actions_done += 1

            # Autonomous Skip Cold Leads Hook
            if "skip" in directive and cold_leads and actions_done < max_actions:
                skipped_cnt = 0
                for cl in cold_leads:
                    if actions_done >= max_actions:
                        break
                    cl.status = "skipped"
                    skipped_cnt += 1
                    actions_done += 1
                if skipped_cnt > 0:
                    actions.append(f"Marked {skipped_cnt} cold lead(s) as skipped")

            # Check approved Business APIs bound to agent
            bindings = await collect_agent_tools(
                db, tenant_id=agent.tenant_id, agent_id=agent.id, audience_role="all"
            )
            allowed_names = set(cfg.allowed_tool_names_json or [])
            matched_tool_names = [
                t_name for t_name in bindings.keys()
                if (not allowed_names or t_name in allowed_names)
            ]
            if matched_tool_names:
                actions.append(
                    f"Verified {len(matched_tool_names)} approved tool(s) ready: "
                    + ", ".join(matched_tool_names[:4])
                )

            # Record synthetic autonomous run cost entry (Fast tier)
            await record_cost_entry(
                db,
                tenant_id=agent.tenant_id,
                agent_id=agent.id,
                model_tier="fast",
                model_id=agent.llm_model,
                input_tokens=120,
                output_tokens=60,
            )
            db.add(
                AuditLog(
                    tenant_id=agent.tenant_id,
                    actor_user_id=None,
                    action="agent.autonomous_run",
                    target_type="agent",
                    target_id=str(agent.id),
                    details_json={"trigger": trigger_type, "actions": actions},
                )
            )
            summary = f"{agent.name} completed {trigger_type} autonomous run ({actions_done} tool action(s), budget cap ₹{cfg.daily_cost_cap_inr:.0f})."
            cfg.total_runs = (cfg.total_runs or 0) + 1
            await resolve_incident_by_key(
                db, tenant_id=agent.tenant_id, source="agent", fingerprint_key=f"agent:{agent.id}"
            )
    except Exception as exc:
        status_val = "error"
        error_detail = str(exc)
        summary = f"{agent.name} encountered an error during {trigger_type} autonomous run."
        cfg.total_errors = (cfg.total_errors or 0) + 1
        await report_incident(
            db,
            tenant_id=agent.tenant_id,
            source="agent",
            title=f"Agent Run Failed: {agent.name}",
            detail=error_detail,
            target_page="agents",
            severity="critical",
            fingerprint_key=f"agent:{agent.id}",
        )
    finally:
        cfg.last_run_at = datetime.now(UTC)
        cfg.is_running = bool(cfg.bg_enabled)

    duration_ms = int((time.perf_counter() - t0) * 1000)
    log = AgentRunLog(
        agent_id=agent.id,
        tenant_id=agent.tenant_id,
        trigger_type=trigger_type,
        status=status_val,
        duration_ms=duration_ms,
        actions_taken_json=actions,
        summary=summary,
        error_detail=error_detail,
    )
    db.add(log)
    await db.commit()
    await db.refresh(log)
    return log
