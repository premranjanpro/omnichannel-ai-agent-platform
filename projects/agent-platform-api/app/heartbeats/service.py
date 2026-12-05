from datetime import UTC, datetime
import hashlib
import hmac
import json
import time
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.autonomous.executor import run_autonomous_with_tools
from app.database.models import Agent, AgentRunLog, AgentScheduleConfig
from app.incidents.service import report_incident, resolve_incident_by_key


async def wake_agent(
    db: AsyncSession,
    *,
    agent: Agent,
    trigger_type: str,
    task_text: str = "",
    is_mention_only: bool = False,
) -> dict[str, Any]:
    """
    Wake an agent ONLY for assigned work, follow-up messages, timer heartbeats, or routines.
    A mention alone does NOT assign work or wake another agent.
    """
    if is_mention_only or trigger_type == "mention_only":
        return {
            "woken": False,
            "reason": "A mention alone does not assign work or wake another agent.",
        }

    cfg = (
        await db.execute(select(AgentScheduleConfig).where(AgentScheduleConfig.agent_id == agent.id))
    ).scalar_one_or_none()
    if cfg is None:
        cfg = AgentScheduleConfig(agent_id=agent.id, tenant_id=agent.tenant_id)
        db.add(cfg)
        await db.flush()

    if task_text.strip():
        cfg.bg_task_prompt = task_text.strip()

    # External runner (e.g. OpenClaw /hooks/agent)
    if cfg.runner_type == "external_webhook" and cfg.external_webhook_url:
        t0 = time.perf_counter()
        payload = {
            "event": trigger_type,
            "agent_id": str(agent.id),
            "agent_slug": agent.slug,
            "tenant_id": str(agent.tenant_id),
            "task": task_text or cfg.bg_task_prompt,
            "budget_cap_inr": cfg.daily_cost_cap_inr,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        raw = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if cfg.external_secret:
            sig = hmac.new(cfg.external_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
            headers["X-AgentOS-Signature"] = f"sha256={sig}"

        status_val = "success"
        err_msg = ""
        summary = f"Dispatched {trigger_type} wakeup to external runner ({cfg.external_webhook_url})."
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(cfg.external_webhook_url, content=raw, headers=headers)
                resp.raise_for_status()
            cfg.total_runs = (cfg.total_runs or 0) + 1
            await resolve_incident_by_key(
                db, tenant_id=agent.tenant_id, source="agent", fingerprint_key=f"ext:{agent.id}"
            )
        except Exception as exc:
            status_val = "error"
            err_msg = str(exc)
            summary = f"External runner dispatch failed for {agent.name}."
            cfg.total_errors = (cfg.total_errors or 0) + 1
            await report_incident(
                db,
                tenant_id=agent.tenant_id,
                source="agent",
                title=f"External Agent Runner Unreachable: {agent.name}",
                detail=err_msg,
                target_page="agents",
                severity="critical",
                fingerprint_key=f"ext:{agent.id}",
            )
        cfg.last_run_at = datetime.now(UTC)
        log = AgentRunLog(
            agent_id=agent.id,
            tenant_id=agent.tenant_id,
            trigger_type=trigger_type,
            status=status_val,
            duration_ms=int((time.perf_counter() - t0) * 1000),
            actions_taken_json=[summary],
            summary=summary,
            error_detail=err_msg,
        )
        db.add(log)
        await db.commit()
        return {"woken": True, "runner": "external_webhook", "status": status_val, "summary": summary}

    # Internal autonomous runner
    log = await run_autonomous_with_tools(db, agent=agent, cfg=cfg, trigger_type=trigger_type)
    return {"woken": True, "runner": "internal", "status": log.status, "summary": log.summary}
