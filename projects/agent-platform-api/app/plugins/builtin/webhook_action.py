from typing import Any

import httpx

from app.plugins.base import BasePlugin, PluginManifest, PluginToolDef
from app.tools.ssrf import validate_outbound_url


class WebhookActionPlugin(BasePlugin):
    """SSRF-safe outbound webhook trigger plugin."""

    manifest = PluginManifest(
        plugin_id="webhook-action",
        name="Outbound Webhook Action",
        version="1.0.0",
        category="automation",
        description="Send signed JSON payloads to external workflows (n8n, Zapier, Make, ERP).",
        credential_fields=["webhook_url"],
        tools=[
            PluginToolDef(
                name="send_webhook",
                description="POST a JSON event payload to the configured webhook URL.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "event": {"type": "string"},
                        "payload": {"type": "object"},
                    },
                    "required": ["event"],
                },
                risk_level="write_confirm",
            )
        ],
    )

    async def execute_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        credentials: dict[str, Any],
    ) -> dict[str, Any]:
        if tool_name != "send_webhook":
            raise ValueError(f"Unknown tool '{tool_name}'")
        url = str(credentials["webhook_url"])
        validate_outbound_url(url, allow_private_network=bool(credentials.get("allow_private")))
        headers = {"Content-Type": "application/json"}
        if credentials.get("bearer_token"):
            headers["Authorization"] = f"Bearer {credentials['bearer_token']}"

        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            resp = await client.post(url, headers=headers, json=arguments)
            return {"status_code": resp.status_code, "ok": resp.is_success}
