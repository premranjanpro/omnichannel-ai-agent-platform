"""Built-in Dynamic Payment Link ToolProvider adapter."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.core.config import get_settings
from app.database.models import CustomerProfile, PaymentGatewayConfig, PaymentLink
from app.llm.base import ToolSpec
from app.payments.service import create_dynamic_payment_link
from app.tools.contracts import RegisteredToolBinding, ToolExecutionContext, ToolProvider
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class BuiltinPaymentToolProvider(ToolProvider):
    provider_kind = "builtin_payment"

    async def discover_tools(
        self,
        db: AsyncSession,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        audience_role: str = "all",
        allowed_set: set[str] | None = None,
        respect_agent_allowlist: bool = True,
        existing_bindings: dict[str, RegisteredToolBinding] | None = None,
    ) -> dict[str, RegisteredToolBinding]:
        pg_res = await db.execute(
            select(PaymentGatewayConfig.id)
            .where(
                PaymentGatewayConfig.scope == "tenant",
                PaymentGatewayConfig.tenant_id == tenant_id,
                PaymentGatewayConfig.is_active.is_(True),
            )
            .limit(1)
        )
        if pg_res.scalar_one_or_none() is None:
            return {}
        return {
            "create_dynamic_payment_link": RegisteredToolBinding(
                spec=ToolSpec(
                    name="create_dynamic_payment_link",
                    description="Generate a dynamic payment link for wallet recharge, booking, driver, or custom payment.",
                    parameters_schema={
                        "type": "object",
                        "properties": {
                            "amount_inr": {"type": "number"},
                            "purpose": {"type": "string", "enum": ["wallet_recharge", "booking", "driver", "custom"]},
                            "entity_type": {"type": "string", "enum": ["customer", "driver", "booking"]},
                            "entity_id": {"type": "string"},
                            "description": {"type": "string"},
                        },
                        "required": ["amount_inr", "purpose"],
                    },
                ),
                kind="builtin_payment",
                raw_tool_name="create_dynamic_payment_link",
            )
        }

    async def execute_tool(
        self,
        db: AsyncSession,
        *,
        ctx: ToolExecutionContext,
        binding: RegisteredToolBinding,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        raw_amount = arguments.get("amount_inr")
        if raw_amount is None or raw_amount == "":
            return {"error": "Payment amount_inr is required and must be greater than 0."}
        try:
            amount_inr = float(raw_amount)
        except (TypeError, ValueError):
            return {"error": "Payment amount_inr must be a valid positive number."}
        if amount_inr <= 0:
            return {"error": "Payment amount_inr must be greater than 0."}

        max_amount = float(getattr(get_settings(), "max_payment_amount_inr", 500000.0))
        if amount_inr > max_amount:
            return {"error": f"Payment amount_inr exceeds configured maximum ({max_amount})."}

        currency = str(arguments.get("currency") or "INR").strip().upper()
        if currency not in {"INR", "USD", "EUR", "GBP"}:
            return {"error": f"Unsupported payment currency '{currency}'."}

        purpose = str(arguments.get("purpose") or "custom").strip()
        entity_type = str(arguments.get("entity_type") or ("booking" if purpose == "booking" else "customer")).strip()
        entity_id = str(arguments.get("entity_id") or "").strip()

        if (purpose == "booking" or entity_type == "booking") and not entity_id:
            return {"error": "entity_id is required for booking payments."}
        if entity_type == "customer" and entity_id:
            cust: CustomerProfile | None = None
            try:
                cust_uuid = UUID(entity_id)
                cust = await db.get(CustomerProfile, cust_uuid)
                if cust is not None and cust.tenant_id != ctx.tenant_id:
                    cust = None
            except ValueError:
                cust = None
            if cust is None:
                cust = (
                    await db.execute(
                        select(CustomerProfile).where(
                            CustomerProfile.tenant_id == ctx.tenant_id,
                            CustomerProfile.external_user_id == entity_id,
                        )
                    )
                ).scalar_one_or_none()
            if cust is None:
                return {"error": f"Customer entity '{entity_id}' not found for tenant."}

        final_entity_id = entity_id or str(ctx.conversation_id)
        amount_minor = int(round(amount_inr * 100))

        existing_link = (
            await db.execute(
                select(PaymentLink).where(
                    PaymentLink.tenant_id == ctx.tenant_id,
                    PaymentLink.purpose == purpose,
                    PaymentLink.entity_type == entity_type,
                    PaymentLink.entity_id == final_entity_id,
                    PaymentLink.amount_minor == amount_minor,
                    PaymentLink.currency == currency,
                    PaymentLink.status.in_(["active", "pending"]),
                ).limit(1)
            )
        ).scalar_one_or_none()
        if existing_link is not None:
            return {
                "plugin_id": "payments",
                "tool_name": "create_payment_link",
                "deduplicated": True,
                "result": {
                    "short_code": existing_link.short_code,
                    "payment_link": f"/pay/{existing_link.short_code}",
                    "amount_inr": amount_inr,
                    "currency": currency,
                    "status": existing_link.status,
                },
            }

        link = await create_dynamic_payment_link(
            db,
            scope="tenant",
            tenant_id=ctx.tenant_id,
            purpose=purpose,
            entity_type=entity_type,
            entity_id=final_entity_id,
            amount_minor=amount_minor,
            currency=currency,
            description=str(arguments.get("description") or "AI Generated Payment Link"),
            created_by="ai_agent",
        )
        return {
            "plugin_id": "payments",
            "tool_name": "create_payment_link",
            "deduplicated": False,
            "result": {
                "short_code": link.short_code,
                "payment_link": f"/pay/{link.short_code}",
                "amount_inr": amount_inr,
                "currency": currency,
                "status": link.status,
            },
        }
