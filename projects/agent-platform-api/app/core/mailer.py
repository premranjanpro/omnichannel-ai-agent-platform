import smtplib
from email.message import EmailMessage

from app.core.config import get_settings

sent_outbox: list[dict[str, str]] = []


def build_verification_email(full_name: str, tenant_name: str, code: str) -> tuple[str, str, str]:
    subject = f"Verify your AgentOS workspace: {tenant_name}"
    text = (
        f"Hi {full_name},\n\n"
        f"Welcome to AgentOS! Your workspace '{tenant_name}' is created.\n"
        f"Enter this 6-digit verification code (valid for 15 minutes): {code}\n\n"
        "If you did not sign up, ignore this email."
    )
    html = (
        f"<p>Hi <strong>{full_name}</strong>,</p>"
        f"<p>Welcome to <strong>AgentOS</strong>! Your workspace <strong>{tenant_name}</strong> is ready.</p>"
        f"<p>Your 6-digit verification code (valid 15 min): "
        f"<code style='font-size:18px;font-weight:bold'>{code}</code></p>"
    )
    return subject, text, html


def build_password_reset_email(full_name: str, code: str) -> tuple[str, str, str]:
    subject = "AgentOS Password Reset Code"
    text = (
        f"Hi {full_name},\n\n"
        f"Use this 6-digit password reset code (valid for 15 minutes): {code}\n\n"
        "If you did not request a password reset, please ignore this message."
    )
    html = (
        f"<p>Hi <strong>{full_name}</strong>,</p>"
        f"<p>Your AgentOS password reset code (valid 15 min): "
        f"<code style='font-size:18px;font-weight:bold'>{code}</code></p>"
    )
    return subject, text, html


def send_email(*, to_email: str, subject: str, text_body: str, html_body: str = "") -> str:
    """Send transactional email via SMTP when configured; otherwise log to in-memory outbox."""
    settings = get_settings()
    record = {"to": to_email, "subject": subject, "text": text_body, "html": html_body}
    sent_outbox.append(record)

    if not settings.smtp_host:
        return "logged_local"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from
    msg["To"] = to_email
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        if settings.smtp_user and settings.smtp_password:
            server.starttls()
            server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(msg)
    return "sent_smtp"
