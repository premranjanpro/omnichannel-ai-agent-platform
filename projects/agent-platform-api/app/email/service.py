import hashlib
import json
import smtplib
from collections.abc import Callable
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any
from uuid import UUID, uuid4

from app.database.models import ApprovalRequest, AuditLog, EmailDraft
from sqlalchemy.ext.asyncio import AsyncSession


def compute_payload_hash(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash binding approval to exact payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def default_smtp_sender(
    *,
    to_email: str,
    subject: str,
    body: str,
    smtp_host: str = "localhost",
    smtp_port: int = 1025,
    from_email: str = "noreply@local.test",
) -> dict[str, Any]:
    msg = EmailMessage()
    msg["From"] = from_email
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as client:
        client.send_message(msg)
    return {"transport": "smtp", "to": to_email, "subject": subject}


async def create_email_draft_with_approval(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    to_email: str,
    subject: str,
    body: str,
    agent_id: UUID | None = None,
    conversation_id: UUID | None = None,
    flow_run_id: UUID | None = None,
    idempotency_key: str | None = None,
) -> tuple[EmailDraft, ApprovalRequest]:
    """Create an email draft bound to a mandatory human approval request."""
    payload = {"to_email": to_email, "subject": subject, "body": body}
    payload_hash = compute_payload_hash(payload)
    idem_key = idempotency_key or f"email-{uuid4()}"

    approval = ApprovalRequest(
        tenant_id=tenant_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        flow_run_id=flow_run_id,
        action_type="email_send",
        payload_json=payload,
        payload_hash=payload_hash,
        idempotency_key=idem_key,
        status="pending",
    )
    db.add(approval)
    await db.flush()

    draft = EmailDraft(
        tenant_id=tenant_id,
        agent_id=agent_id,
        conversation_id=conversation_id,
        approval_request_id=approval.id,
        to_email=to_email,
        subject=subject,
        body=body,
        status="draft",
    )
    db.add(draft)
    db.add(
        AuditLog(
            tenant_id=tenant_id,
            action="email.draft_created",
            target_type="approval_request",
            target_id=str(approval.id),
            details_json={"to_email": to_email, "subject": subject, "payload_hash": payload_hash},
        )
    )
    await db.commit()
    await db.refresh(approval)
    await db.refresh(draft)
    return draft, approval


async def execute_approved_email(
    db: AsyncSession,
    *,
    approval: ApprovalRequest,
    draft: EmailDraft,
    reviewer_user_id: UUID,
    sender: Callable[..., dict[str, Any]] = default_smtp_sender,
) -> dict[str, Any]:
    """Execute an approved email send exactly once with payload-hash and idempotency checks."""
    if approval.status == "executed":
        return {"idempotent_replay": True, "result": approval.result_json}

    expected_hash = compute_payload_hash(
        {"to_email": draft.to_email, "subject": draft.subject, "body": draft.body}
    )
    if expected_hash != approval.payload_hash:
        raise ValueError("Payload hash mismatch: draft was altered after approval request creation")

    result = sender(to_email=draft.to_email, subject=draft.subject, body=draft.body)
    now = datetime.now(UTC)
    approval.status = "executed"
    approval.reviewed_by_user_id = reviewer_user_id
    approval.reviewed_at = now
    approval.result_json = result
    draft.status = "sent"
    draft.sent_at = now

    db.add(
        AuditLog(
            tenant_id=approval.tenant_id,
            actor_user_id=reviewer_user_id,
            action="email.sent_after_approval",
            target_type="email_draft",
            target_id=str(draft.id),
            details_json={"to_email": draft.to_email, "idempotency_key": approval.idempotency_key},
        )
    )
    await db.commit()
    return {"idempotent_replay": False, "result": result}
