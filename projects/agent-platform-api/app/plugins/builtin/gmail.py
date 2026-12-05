import base64
from email.message import EmailMessage
from typing import Any
from uuid import uuid4

import httpx

from app.plugins.base import BasePlugin, PluginManifest, PluginToolDef

GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"


class GmailPlugin(BasePlugin):
    """Dynamic Gmail OAuth plugin: search, read, draft, and send emails per tenant."""

    manifest = PluginManifest(
        plugin_id="gmail",
        name="Gmail (Google Workspace)",
        version="1.1.0",
        category="email",
        description="Search inbox, read threads, create drafts, and send emails via tenant's Gmail.",
        credential_fields=["access_token", "sender_email"],
        tools=[
            PluginToolDef(
                name="search_emails",
                description="Search emails in the tenant's Gmail inbox using a query string.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "max_results": {"type": "integer"},
                    },
                },
                risk_level="read",
            ),
            PluginToolDef(
                name="read_email",
                description="Read a specific Gmail message by message_id.",
                parameters_schema={
                    "type": "object",
                    "properties": {"message_id": {"type": "string"}},
                    "required": ["message_id"],
                },
                risk_level="read",
            ),
            PluginToolDef(
                name="create_gmail_draft",
                description="Create an email draft in the tenant's Gmail without sending yet.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "to_email": {"type": "string"},
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                    },
                    "required": ["to_email", "subject", "body"],
                },
                risk_level="write_confirm",
            ),
            PluginToolDef(
                name="send_gmail",
                description="Send an email directly through the tenant's Gmail account.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "to_email": {"type": "string"},
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                    },
                    "required": ["to_email", "subject", "body"],
                },
                risk_level="high_risk_approval",
            ),
        ],
    )

    def _build_raw_mime(self, sender: str, to_email: str, subject: str, body: str) -> str:
        mime_msg = EmailMessage()
        mime_msg["From"] = sender
        mime_msg["To"] = to_email
        mime_msg["Subject"] = subject
        mime_msg.set_content(body)
        return base64.urlsafe_b64encode(mime_msg.as_bytes()).decode("ascii")

    async def execute_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        credentials: dict[str, Any],
    ) -> dict[str, Any]:
        self.validate_credentials(credentials)
        access_token = str(credentials["access_token"])
        sender_email = str(credentials["sender_email"])
        is_mock = access_token.startswith("mock_")
        headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}

        if tool_name in {"search_emails", "list_recent_emails"}:
            query = str(arguments.get("query") or "")
            if is_mock:
                return {
                    "query": query,
                    "messages": [
                        {"id": "msg_101", "subject": f"Re: {query or 'General Inquiry'}", "from": sender_email}
                    ],
                }
            params: dict[str, Any] = {"maxResults": int(arguments.get("max_results", 5))}
            if query:
                params["q"] = query
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"{GMAIL_BASE}/messages", headers=headers, params=params)
                resp.raise_for_status()
                return resp.json()

        if tool_name == "read_email":
            msg_id = str(arguments["message_id"])
            if is_mock:
                return {"id": msg_id, "snippet": "Sample email content from tenant inbox."}
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"{GMAIL_BASE}/messages/{msg_id}", headers=headers)
                resp.raise_for_status()
                return resp.json()

        if tool_name == "create_gmail_draft":
            to_email = str(arguments["to_email"])
            subject = str(arguments["subject"])
            body = str(arguments["body"])
            if is_mock:
                return {
                    "draft_id": f"draft_{uuid4().hex[:10]}",
                    "from": sender_email,
                    "to": to_email,
                    "subject": subject,
                    "status": "draft_created",
                }
            raw_b64 = self._build_raw_mime(sender_email, to_email, subject, body)
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{GMAIL_BASE}/drafts",
                    headers=headers,
                    json={"message": {"raw": raw_b64}},
                )
                resp.raise_for_status()
                return resp.json()

        if tool_name == "send_gmail":
            to_email = str(arguments["to_email"])
            subject = str(arguments["subject"])
            body = str(arguments["body"])
            if is_mock:
                return {
                    "message_id": f"gmail_{uuid4().hex[:10]}",
                    "from": sender_email,
                    "to": to_email,
                    "subject": subject,
                    "status": "sent",
                }
            raw_b64 = self._build_raw_mime(sender_email, to_email, subject, body)
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{GMAIL_BASE}/messages/send",
                    headers=headers,
                    json={"raw": raw_b64},
                )
                resp.raise_for_status()
                return resp.json()

        raise ValueError(f"Unknown tool '{tool_name}'")
