"""Phase 6 WhatsApp Cloud API channels and 24h session window

Revision ID: 0006_phase6_whatsapp
Revises: 0005_phase5_plugins_mcp
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_phase6_whatsapp"
down_revision: str | Sequence[str] | None = "0005_phase5_plugins_mcp"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "whatsapp_channels",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("waba_id", sa.String(length=120), nullable=False),
        sa.Column("phone_number_id", sa.String(length=120), nullable=False),
        sa.Column("display_phone_number", sa.String(length=64), nullable=False),
        sa.Column("verify_token", sa.String(length=120), nullable=False),
        sa.Column("vault_entry_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vault_entry_id"], ["secret_vault_entries.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_whatsapp_channels_tenant_id", "whatsapp_channels", ["tenant_id"])
    op.create_index("ix_whatsapp_channels_agent_id", "whatsapp_channels", ["agent_id"])
    op.create_index(
        "ix_whatsapp_channels_phone_number_id", "whatsapp_channels", ["phone_number_id"], unique=True
    )

    op.create_table(
        "whatsapp_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), nullable=False),
        sa.Column("customer_wa_id", sa.String(length=64), nullable=False),
        sa.Column("last_inbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_outbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["channel_id"], ["whatsapp_channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("channel_id", "customer_wa_id", name="uq_wa_channel_customer"),
    )
    op.create_index("ix_whatsapp_sessions_tenant_id", "whatsapp_sessions", ["tenant_id"])
    op.create_index("ix_whatsapp_sessions_channel_id", "whatsapp_sessions", ["channel_id"])


def downgrade() -> None:
    op.drop_table("whatsapp_sessions")
    op.drop_table("whatsapp_channels")
