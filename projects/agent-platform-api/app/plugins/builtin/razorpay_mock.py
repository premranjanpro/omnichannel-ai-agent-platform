from typing import Any

from app.plugins.base import BasePlugin, PluginManifest, PluginToolDef


class RazorpayPlugin(BasePlugin):
    """Payment link & status plugin (sandbox/live adapter interface)."""

    manifest = PluginManifest(
        plugin_id="razorpay-payments",
        name="Razorpay Payments",
        version="1.0.0",
        category="payments",
        description="Generate payment links and verify payment status for bookings/fees.",
        credential_fields=["key_id", "key_secret"],
        tools=[
            PluginToolDef(
                name="create_payment_link",
                description="Create a payment link for an invoice or booking.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "amount_inr": {"type": "number"},
                        "customer_name": {"type": "string"},
                        "description": {"type": "string"},
                    },
                    "required": ["amount_inr", "customer_name"],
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
        if tool_name != "create_payment_link":
            raise ValueError(f"Unknown tool '{tool_name}'")
        self.validate_credentials(credentials)
        amount = float(arguments["amount_inr"])
        customer = str(arguments["customer_name"])
        key_prefix = str(credentials["key_id"])[:8]
        return {
            "payment_link_id": f"plink_{key_prefix}_001",
            "short_url": f"https://rzp.io/i/{key_prefix}001",
            "amount_inr": amount,
            "customer_name": customer,
            "status": "created",
        }
