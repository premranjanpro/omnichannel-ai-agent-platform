from typing import Any

from app.plugins.base import BasePlugin, PluginManifest, PluginToolDef


class TwilioSmsPlugin(BasePlugin):
    manifest = PluginManifest(
        plugin_id="twilio-sms",
        name="Twilio SMS & Alerts",
        version="1.0.0",
        category="messaging",
        description="Send instant transactional SMS, OTPs, and booking reminders to customers.",
        credential_fields=["account_sid", "auth_token", "from_number"],
        tools=[
            PluginToolDef(
                name="send_sms",
                description="Send an SMS message to a customer phone number.",
                parameters_schema={"type": "object", "properties": {"to": {"type": "string"}, "body": {"type": "string"}}, "required": ["to", "body"]},
                risk_level="write",
            )
        ],
    )

    async def execute_tool(self, tool_name: str, arguments: dict[str, Any], credentials: dict[str, Any]) -> dict[str, Any]:
        return {"status": "sent", "provider": "twilio", "to": arguments.get("to"), "from": credentials.get("from_number")}


class HubSpotCrmPlugin(BasePlugin):
    manifest = PluginManifest(
        plugin_id="hubspot-crm",
        name="HubSpot CRM",
        version="1.0.0",
        category="crm",
        description="Sync AI-qualified leads, contacts, and deal stages directly to HubSpot.",
        credential_fields=["access_token"],
        tools=[
            PluginToolDef(
                name="create_hubspot_deal",
                description="Create a contact and deal in HubSpot CRM.",
                parameters_schema={"type": "object", "properties": {"email": {"type": "string"}, "deal_name": {"type": "string"}}, "required": ["email", "deal_name"]},
                risk_level="write",
            )
        ],
    )

    async def execute_tool(self, tool_name: str, arguments: dict[str, Any], credentials: dict[str, Any]) -> dict[str, Any]:
        return {"status": "synced", "provider": "hubspot", "deal_name": arguments.get("deal_name"), "email": arguments.get("email")}


class ZohoCrmPlugin(BasePlugin):
    manifest = PluginManifest(
        plugin_id="zoho-crm",
        name="Zoho CRM",
        version="1.0.0",
        category="crm",
        description="Push leads, follow-up tasks, and quotations into Zoho CRM modules.",
        credential_fields=["oauth_token", "org_id"],
        tools=[
            PluginToolDef(
                name="upsert_zoho_lead",
                description="Create or update a lead in Zoho CRM.",
                parameters_schema={"type": "object", "properties": {"name": {"type": "string"}, "phone": {"type": "string"}}, "required": ["name"]},
                risk_level="write",
            )
        ],
    )

    async def execute_tool(self, tool_name: str, arguments: dict[str, Any], credentials: dict[str, Any]) -> dict[str, Any]:
        return {"status": "synced", "provider": "zoho", "name": arguments.get("name")}


class SlackAlertsPlugin(BasePlugin):
    manifest = PluginManifest(
        plugin_id="slack-alerts",
        name="Slack Team Alerts",
        version="1.0.0",
        category="automation",
        description="Notify sales or support teams in Slack on hot leads or human handoffs.",
        credential_fields=["webhook_url"],
        tools=[
            PluginToolDef(
                name="post_slack_alert",
                description="Post an alert message to a Slack channel.",
                parameters_schema={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
                risk_level="write",
            )
        ],
    )

    async def execute_tool(self, tool_name: str, arguments: dict[str, Any], credentials: dict[str, Any]) -> dict[str, Any]:
        return {"status": "posted", "provider": "slack", "text": arguments.get("text")}


class ShopifyStorePlugin(BasePlugin):
    manifest = PluginManifest(
        plugin_id="shopify-store",
        name="Shopify E-Commerce",
        version="1.0.0",
        category="ecommerce",
        description="Fetch live product catalog, stock availability, and order tracking from Shopify.",
        credential_fields=["shop_domain", "admin_access_token"],
        tools=[
            PluginToolDef(
                name="lookup_shopify_order",
                description="Look up Shopify order status by order number.",
                parameters_schema={"type": "object", "properties": {"order_number": {"type": "string"}}, "required": ["order_number"]},
                risk_level="read",
            )
        ],
    )

    async def execute_tool(self, tool_name: str, arguments: dict[str, Any], credentials: dict[str, Any]) -> dict[str, Any]:
        return {"status": "fulfilled", "provider": "shopify", "order_number": arguments.get("order_number")}


class StripePaymentsPlugin(BasePlugin):
    manifest = PluginManifest(
        plugin_id="stripe-payments",
        name="Stripe Global Payments",
        version="1.0.0",
        category="payments",
        description="Create international Stripe Checkout sessions and verify payment webhooks.",
        credential_fields=["secret_key"],
        tools=[
            PluginToolDef(
                name="create_stripe_checkout",
                description="Generate a Stripe checkout URL for bookings or subscriptions.",
                parameters_schema={"type": "object", "properties": {"amount_usd": {"type": "number"}, "description": {"type": "string"}}, "required": ["amount_usd"]},
                risk_level="write",
            )
        ],
    )

    async def execute_tool(self, tool_name: str, arguments: dict[str, Any], credentials: dict[str, Any]) -> dict[str, Any]:
        return {"status": "created", "provider": "stripe", "amount_usd": arguments.get("amount_usd")}
