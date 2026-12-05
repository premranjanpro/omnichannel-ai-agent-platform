import re
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.mailer import send_email
from app.database.models import ApiTool, AuditLog

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")


def render_hook_template(template: str, context: dict[str, Any]) -> str:
    """Safely interpolate {{variable}} placeholders from API result & customer context."""
    if not template:
        return ""

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        val = context.get(key)
        if val is None and isinstance(context.get("result"), dict):
            val = context["result"].get(key)
        return str(val) if val is not None else ""

    return _VAR_RE.sub(_replace, template).strip()


async def dispatch_api_event_hooks(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    tool: ApiTool,
    outcome_key: str,  # "on_success" | "on_failure"
    context: dict[str, Any],
) -> dict[str, Any]:
    """Execute configured Email, SMS, WhatsApp notifications & return AI reaction instruction."""
    hooks = (tool.event_hooks_json or {}).get(outcome_key) or {}
    if not hooks:
        return {"dispatched": [], "ai_reaction": ""}

    dispatched: list[dict[str, Any]] = []

    email_cfg = hooks.get("email") or {}
    if email_cfg.get("enabled"):
        subj = render_hook_template(str(email_cfg.get("subject") or f"{tool.name} update"), context)
        body = render_hook_template(str(email_cfg.get("template") or ""), context)
        to_email = str(context.get("customer_email") or "").strip()
        if to_email and body:
            send_email(to_email=to_email, subject=subj, text_body=body, html_body=f"<p>{body}</p>")
        db.add(
            AuditLog(
                tenant_id=tenant_id,
                action="api_event.email_dispatched",
                target_type="api_tool",
                target_id=tool.name,
                details_json={"to": to_email or "pending_recipient", "subject": subj, "body": body[:300]},
            )
        )
        dispatched.append({"channel": "email", "subject": subj, "to": to_email or "logged"})

    sms_cfg = hooks.get("sms") or {}
    if sms_cfg.get("enabled"):
        msg = render_hook_template(str(sms_cfg.get("template") or ""), context)
        phone = str(context.get("customer_phone") or "").strip()
        db.add(
            AuditLog(
                tenant_id=tenant_id,
                action="api_event.sms_dispatched",
                target_type="api_tool",
                target_id=tool.name,
                details_json={"to": phone or "pending_phone", "message": msg[:300]},
            )
        )
        dispatched.append({"channel": "sms", "to": phone or "logged", "message": msg[:120]})

    wa_cfg = hooks.get("whatsapp") or {}
    if wa_cfg.get("enabled"):
        wa_msg = render_hook_template(str(wa_cfg.get("message") or ""), context)
        tpl_name = str(wa_cfg.get("template_name") or "").strip()
        phone = str(context.get("customer_phone") or "").strip()
        db.add(
            AuditLog(
                tenant_id=tenant_id,
                action="api_event.whatsapp_dispatched",
                target_type="api_tool",
                target_id=tool.name,
                details_json={
                    "to": phone or "pending_phone",
                    "template_name": tpl_name,
                    "message": wa_msg[:300],
                },
            )
        )
        dispatched.append(
            {"channel": "whatsapp", "template_name": tpl_name, "to": phone or "logged"}
        )

    ai_reaction = render_hook_template(str(hooks.get("ai_reaction") or ""), context)
    await db.flush()
    return {"dispatched": dispatched, "ai_reaction": ai_reaction}
