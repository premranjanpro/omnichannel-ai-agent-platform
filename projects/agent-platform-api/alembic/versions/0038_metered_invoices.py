"""Add metered_invoices table with PostgreSQL RLS for subscription & overage invoicing.

Revision ID: 0038_metered_invoices
Revises: 0037_reconcile_schema_drift
Create Date: 2026-12-07
"""

from alembic import op
import sqlalchemy as sa

revision = "0038_metered_invoices"
down_revision = "0037_reconcile_schema_drift"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "metered_invoices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_number", sa.String(length=48), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("plan_name", sa.String(length=32), nullable=False, server_default="starter"),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"),
        sa.Column("included_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("overage_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("base_amount_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("overage_amount_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("tax_amount_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("total_amount_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("line_items_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="issued"),
        sa.Column("payment_ref", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_number"),
    )
    op.create_index("ix_metered_invoices_tenant_id", "metered_invoices", ["tenant_id"])
    op.create_index("ix_metered_invoices_status", "metered_invoices", ["status"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE metered_invoices ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE metered_invoices FORCE ROW LEVEL SECURITY;")
        op.execute(
            """
            CREATE POLICY metered_invoices_tenant_isolation ON metered_invoices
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
        op.execute("DROP POLICY IF EXISTS metered_invoices_tenant_isolation ON metered_invoices;")
    op.drop_index("ix_metered_invoices_status", table_name="metered_invoices")
    op.drop_index("ix_metered_invoices_tenant_id", table_name="metered_invoices")
    op.drop_table("metered_invoices")

