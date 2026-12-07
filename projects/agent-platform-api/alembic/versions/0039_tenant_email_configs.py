"""Add tenant_email_configs and email_delivery_logs tables with PostgreSQL RLS.

Revision ID: 0039_tenant_email_configs
Revises: 0038_metered_invoices
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0039_tenant_email_configs"
down_revision = "0038_metered_invoices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("tenant_email_configs"):
        op.create_table(
            "tenant_email_configs",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column("label", sa.String(length=120), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False, server_default="custom_smtp"),
            sa.Column("from_name", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("from_email", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("reply_to_email", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("smtp_host", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("smtp_port", sa.Integer(), nullable=False, server_default="587"),
            sa.Column("smtp_username", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("use_tls", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("vault_entry_id", sa.Uuid(), nullable=True),
            sa.Column("admin_alert_emails_json", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("verification_status", sa.String(length=24), nullable=False, server_default="unverified"),
            sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
            sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["vault_entry_id"], ["secret_vault_entries.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_tenant_email_configs_tenant_id", "tenant_email_configs", ["tenant_id"])
        op.create_index("ix_tenant_email_configs_is_active", "tenant_email_configs", ["is_active"])
        op.create_index("ix_tenant_email_configs_is_default", "tenant_email_configs", ["is_default"])

    if not inspector.has_table("email_delivery_logs"):
        op.create_table(
            "email_delivery_logs",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column("email_config_id", sa.Uuid(), nullable=True),
            sa.Column("conversation_id", sa.Uuid(), nullable=True),
            sa.Column("event_type", sa.String(length=64), nullable=False, server_default="general"),
            sa.Column("recipient_email", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("recipient_role", sa.String(length=32), nullable=False, server_default="customer"),
            sa.Column("subject", sa.String(length=300), nullable=False, server_default=""),
            sa.Column("provider_used", sa.String(length=32), nullable=False, server_default=""),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="sent"),
            sa.Column("idempotency_key", sa.String(length=160), nullable=False, server_default=""),
            sa.Column("error_detail", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["email_config_id"], ["tenant_email_configs.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_email_delivery_logs_tenant_id", "email_delivery_logs", ["tenant_id"])
        op.create_index("ix_email_delivery_logs_conversation_id", "email_delivery_logs", ["conversation_id"])
        op.create_index("ix_email_delivery_logs_event_type", "email_delivery_logs", ["event_type"])
        op.create_index("ix_email_delivery_logs_status", "email_delivery_logs", ["status"])
        op.create_index("ix_email_delivery_logs_idempotency_key", "email_delivery_logs", ["idempotency_key"])

    if bind.dialect.name == "postgresql":
        for tbl in ("tenant_email_configs", "email_delivery_logs"):
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
            op.execute(
                f"""
                CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                USING (
                    current_setting('app.is_superadmin', true) = 'true'
                    OR tenant_id::text = current_setting('app.current_tenant_id', true)
                )
                WITH CHECK (
                    current_setting('app.is_superadmin', true) = 'true'
                    OR tenant_id::text = current_setting('app.current_tenant_id', true)
                );
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in ("email_delivery_logs", "tenant_email_configs"):
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
    for idx, tbl in (
        ("ix_email_delivery_logs_idempotency_key", "email_delivery_logs"),
        ("ix_email_delivery_logs_status", "email_delivery_logs"),
        ("ix_email_delivery_logs_event_type", "email_delivery_logs"),
        ("ix_email_delivery_logs_conversation_id", "email_delivery_logs"),
        ("ix_email_delivery_logs_tenant_id", "email_delivery_logs"),
    ):
        op.drop_index(idx, table_name=tbl)
    op.drop_table("email_delivery_logs")
    for idx, tbl in (
        ("ix_tenant_email_configs_is_default", "tenant_email_configs"),
        ("ix_tenant_email_configs_is_active", "tenant_email_configs"),
        ("ix_tenant_email_configs_tenant_id", "tenant_email_configs"),
    ):
        op.drop_index(idx, table_name=tbl)
    op.drop_table("tenant_email_configs")
