"""Phase 18 ai_model_configs, contacts, agents.model_config_id, messages.reply_to_message_id

Revision ID: 0012_models_contacts_realtime
Revises: 0011_pgvector_hnsw
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_models_contacts_realtime"
down_revision: str | Sequence[str] | None = "0011_pgvector_hnsw"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_model_configs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=True),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model_id", sa.String(length=160), nullable=False),
        sa.Column("base_url", sa.String(length=500), nullable=False),
        sa.Column("vault_entry_id", sa.Uuid(), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vault_entry_id"], ["secret_vault_entries.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_model_configs_tenant_id", "ai_model_configs", ["tenant_id"])

    op.create_table(
        "contacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("phone_e164", sa.String(length=64), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("tags_json", sa.JSON(), nullable=False),
        sa.Column("last_message_preview", sa.String(length=300), nullable=False),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unread_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "channel", "external_id", name="uq_contact_tenant_ch_ext"),
    )
    op.create_index("ix_contacts_tenant_id", "contacts", ["tenant_id"])
    op.create_index("ix_contacts_phone_e164", "contacts", ["phone_e164"])

    op.add_column("agents", sa.Column("model_config_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_agents_model_config_id",
        "agents",
        "ai_model_configs",
        ["model_config_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column("messages", sa.Column("reply_to_message_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_messages_reply_to_message_id",
        "messages",
        "messages",
        ["reply_to_message_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_messages_reply_to_message_id", "messages", type_="foreignkey")
    op.drop_column("messages", "reply_to_message_id")
    op.drop_constraint("fk_agents_model_config_id", "agents", type_="foreignkey")
    op.drop_column("agents", "model_config_id")
    op.drop_table("contacts")
    op.drop_table("ai_model_configs")
