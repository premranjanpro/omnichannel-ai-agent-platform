"""Phase 27 Dual-Scope Multi-Gateway Payments, Dynamic Wallets & Payment Links

Revision ID: 0016_dual_billing_wallets
Revises: 0015_customer_profiles_and_rpm
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_dual_billing_wallets"
down_revision: str | Sequence[str] | None = "0015_customer_profiles_and_rpm"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("secret_vault_entries", "tenant_id", existing_type=sa.Uuid(), nullable=True)
    op.create_table(
        "payment_gateway_configs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("scope", sa.String(16), nullable=False, server_default="tenant"),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False, server_default="test"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("vault_entry_id", sa.Uuid(), sa.ForeignKey("secret_vault_entries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_pgw_scope", "payment_gateway_configs", ["scope"])
    op.create_index("ix_pgw_tenant_id", "payment_gateway_configs", ["tenant_id"])

    op.create_table(
        "wallet_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True),
        sa.Column("owner_type", sa.String(32), nullable=False),
        sa.Column("owner_id", sa.String(255), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("balance_minor", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "owner_type", "owner_id", "currency", name="uq_wallet_owner"),
    )
    op.create_index("ix_wallet_tenant_id", "wallet_accounts", ["tenant_id"])
    op.create_index("ix_wallet_owner_id", "wallet_accounts", ["owner_id"])

    op.create_table(
        "wallet_ledger",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("wallet_id", sa.Uuid(), sa.ForeignKey("wallet_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entry_type", sa.String(16), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(64), nullable=False, server_default="wallet_recharge"),
        sa.Column("reference_id", sa.String(255), nullable=False, server_default=""),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_wledger_wallet_id", "wallet_ledger", ["wallet_id"])

    op.create_table(
        "payment_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("short_code", sa.String(32), unique=True, nullable=False),
        sa.Column("scope", sa.String(16), nullable=False, server_default="tenant"),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True),
        sa.Column("purpose", sa.String(64), nullable=False, server_default="custom"),
        sa.Column("entity_type", sa.String(32), nullable=False, server_default="customer"),
        sa.Column("entity_id", sa.String(255), nullable=False, server_default=""),
        sa.Column("payer_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("payer_email", sa.String(255), nullable=False, server_default=""),
        sa.Column("payer_phone", sa.String(64), nullable=False, server_default=""),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("default_gateway_id", sa.Uuid(), sa.ForeignKey("payment_gateway_configs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("selected_gateway_id", sa.Uuid(), sa.ForeignKey("payment_gateway_configs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("created_by", sa.String(32), nullable=False, server_default="admin"),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_plink_short_code", "payment_links", ["short_code"])
    op.create_index("ix_plink_tenant_id", "payment_links", ["tenant_id"])

    op.create_table(
        "payment_transactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("payment_link_id", sa.Uuid(), sa.ForeignKey("payment_links.id", ondelete="CASCADE"), nullable=False),
        sa.Column("gateway_config_id", sa.Uuid(), sa.ForeignKey("payment_gateway_configs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False, server_default="test"),
        sa.Column("provider_order_id", sa.String(255), nullable=False, server_default=""),
        sa.Column("provider_payment_id", sa.String(255), unique=True, nullable=True),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("status", sa.String(32), nullable=False, server_default="created"),
        sa.Column("raw_webhook_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ptx_link_id", "payment_transactions", ["payment_link_id"])
    op.create_index("ix_ptx_order_id", "payment_transactions", ["provider_order_id"])


def downgrade() -> None:
    op.drop_table("payment_transactions")
    op.drop_table("payment_links")
    op.drop_table("wallet_ledger")
    op.drop_table("wallet_accounts")
    op.drop_table("payment_gateway_configs")
    op.alter_column("secret_vault_entries", "tenant_id", existing_type=sa.Uuid(), nullable=False)
