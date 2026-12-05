"""Background transactional email delivery task."""

from app.core.mailer import send_email


async def process_transactional_email(
    _ctx: dict,
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str = "",
) -> dict[str, str]:
    """Send verification, password reset, or approved draft email asynchronously."""
    delivery_status = send_email(
        to_email=to_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )
    return {"to": to_email, "delivery_status": delivery_status}
