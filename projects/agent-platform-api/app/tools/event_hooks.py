import re
from typing import Any
from uuid import UUID

from app.database.models import ApiTool, AuditLog
from app.email.dispatcher import (
    dispatch_tenant_email,
    record_skipped_api_native_email,
    resolve_customer_contact_for_conversation,
)
from sqlalchemy.ext.asyncio import AsyncSession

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


def _api_indicated_unsent_email(result: Any) -> bool:
    """Check if the external Business API explicitly reported it did NOT send email."""
    if not isinstance(result, dict):
        return False
    if result.get("email_sent") is False:
        return True
    notifs = result.get("notifications")
    if isinstance(notifs, dict) and notifs.get("email") is False:
        return True
    return False


async def dispatch_api_event_hooks(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    tool: ApiTool,
    outcome_key: str,  # "on_success" | "on_failure"
    context: dict[str, Any],
) -> dict[str, Any]:
    """Execute configured Email, SMS, WhatsApp notifications & return AI reaction instruction."""
    raw_hooks = tool.event_hooks_json or {}
    hooks = raw_hooks.get(outcome_key) or {}
    notification_owner = str(raw_hooks.get("notification_owner") or "platform_on_success").lower()
    conv_id = context.get("conversation_id")

    # Hydrate verified customer contact from Conversation -> CustomerProfile if missing in tool args
    enriched = dict(context)
    if not enriched.get("customer_email") or not enriched.get("customer_phone"):
        prof_contact = await resolve_customer_contact_for_conversation(
            db, tenant_id=tenant_id, conversation_id=conv_id if isinstance(conv_id, UUID) else None
        )
        if not enriched.get("customer_email"):
            enriched["customer_email"] = enriched.get("email") or prof_contact.get("email") or ""
        if not enriched.get("customer_phone"):
            enriched["customer_phone"] = enriched.get("phone") or prof_contact.get("phone") or ""
        if not enriched.get("customer_name"):
            enriched["customer_name"] = (
                enriched.get("passenger_name")
                or enriched.get("patient_name")
                or enriched.get("name")
                or prof_contact.get("name")
                or ""
            )

    if not hooks and notification_owner != "api_native":
        return {"dispatched": [], "ai_reaction": ""}

    dispatched: list[dict[str, Any]] = []
    api_result = enriched.get("result")
    ref_id = ""
    if isinstance(api_result, dict):
        ref_id = str(
            api_result.get("booking_id")
            or api_result.get("appointment_id")
            or api_result.get("order_id")
            or api_result.get("id")
            or ""
        )

    email_cfg = hooks.get("email") or {}
    to_email = str(enriched.get("customer_email") or "").strip()

    if outcome_key == "on_success" and notification_owner == "api_native" and not _api_indicated_unsent_email(api_result):
        await record_skipped_api_native_email(
            db,
            tenant_id=tenant_id,
            conversation_id=conv_id if isinstance(conv_id, UUID) else None,
            event_type=str(raw_hooks.get("emits_event") or f"api.{tool.name}"),
            recipient_email=to_email,
            subject=f"{tool.name} confirmation",
            idempotency_key=f"api-native:{tenant_id}:{tool.name}:{ref_id}" if ref_id else "",
        )
        dispatched.append({"channel": "email", "status": "skipped_api_native", "to": to_email or "api_managed"})
    elif email_cfg.get("enabled") or (notification_owner == "platform_on_success" and _api_indicated_unsent_email(api_result)):
        subj = render_hook_template(str(email_cfg.get("subject") or f"{tool.name.replace('_', ' ').title()} Update"), enriched)
        body = render_hook_template(
            str(email_cfg.get("template") or f"Hi {{customer_name}}, your request ({ref_id or tool.name}) status: {{status}}."),
            enriched,
        )
        if to_email and body:
            send_res = await dispatch_tenant_email(
                db,
                tenant_id=tenant_id,
                to_email=to_email,
                subject=subj,
                text_body=body,
                html_body=f"<p>{body}</p>",
                event_type=str(raw_hooks.get("emits_event") or f"api.{tool.name}"),
                recipient_role="customer",
                conversation_id=conv_id if isinstance(conv_id, UUID) else None,
                idempotency_key=f"api-hook:{tenant_id}:{tool.name}:{ref_id}:{to_email}" if ref_id else "",
            )
            dispatched.append({"channel": "email", "subject": subj, "to": to_email, **send_res})
        else:
            db.add(
                AuditLog(
                    tenant_id=tenant_id,
                    action="api_event.email_skipped_no_recipient",
                    target_type="api_tool",
                    target_id=tool.name,
                    details_json={"subject": subj, "reason": "no_customer_email"},
                )
            )
            dispatched.append({"channel": "email", "subject": subj, "status": "no_customer_email"})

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
