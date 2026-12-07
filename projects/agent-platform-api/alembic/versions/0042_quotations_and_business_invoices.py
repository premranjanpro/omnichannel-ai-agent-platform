"""Add quotations, quotation_line_items, and business_invoices tables with PostgreSQL RLS.

Revision ID: 0042_quotations_invoices
Revises: 0041_core_commerce_schema
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0042_quotations_invoices"
down_revision = "0041_core_commerce_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("quotations"):
        op.create_table(
            "quotations",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column("lead_record_id", sa.Uuid(), nullable=True),
            sa.Column("customer_profile_id", sa.Uuid(), nullable=True),
            sa.Column("quote_number", sa.String(length=64), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("superseded_by_id", sa.Uuid(), nullable=True),
            sa.Column("domain_adapter", sa.String(length=32), nullable=False, server_default="general"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
            sa.Column("customer_name", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("customer_email", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("customer_phone", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("buyer_state", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("seller_state", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"),
            sa.Column("subtotal_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("discount_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tax_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tax_breakup_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("total_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("advance_due_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("terms_text", sa.Text(), nullable=False, server_default=""),
            sa.Column("pdf_file_id", sa.Uuid(), nullable=True),
            sa.Column("payment_link_id", sa.Uuid(), nullable=True),
            sa.Column("sent_channels_json", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["lead_record_id"], ["lead_records.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["customer_profile_id"], ["customer_profiles.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["pdf_file_id"], ["generated_files.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["payment_link_id"], ["payment_links.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "quote_number", name="uq_quotation_tenant_num"),
        )
        op.create_index("ix_quotations_tenant_id", "quotations", ["tenant_id"])
        op.create_index("ix_quotations_lead_record_id", "quotations", ["lead_record_id"])
        op.create_index("ix_quotations_customer_profile_id", "quotations", ["customer_profile_id"])
        op.create_index("ix_quotations_quote_number", "quotations", ["quote_number"])
        op.create_index("ix_quotations_status", "quotations", ["status"])
        op.create_index("ix_quotations_created_at", "quotations", ["created_at"])

    if not inspector.has_table("quotation_line_items"):
        op.create_table(
            "quotation_line_items",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column("quotation_id", sa.Uuid(), nullable=False),
            sa.Column("catalog_item_id", sa.Uuid(), nullable=True),
            sa.Column("sku_code", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("qty", sa.Float(), nullable=False, server_default="1"),
            sa.Column("unit", sa.String(length=32), nullable=False, server_default="unit"),
            sa.Column("unit_price_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("discount_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tax_rate_bps", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tax_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("line_total_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("attributes_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["quotation_id"], ["quotations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["catalog_item_id"], ["catalog_items.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_quotation_line_items_tenant_id", "quotation_line_items", ["tenant_id"])
        op.create_index("ix_quotation_line_items_quotation_id", "quotation_line_items", ["quotation_id"])

    if not inspector.has_table("business_invoices"):
        op.create_table(
            "business_invoices",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column("lead_record_id", sa.Uuid(), nullable=True),
            sa.Column("quotation_id", sa.Uuid(), nullable=True),
            sa.Column("payment_transaction_id", sa.Uuid(), nullable=True),
            sa.Column("customer_profile_id", sa.Uuid(), nullable=True),
            sa.Column("invoice_number", sa.String(length=64), nullable=False),
            sa.Column("invoice_type", sa.String(length=24), nullable=False, server_default="tax_invoice"),
            sa.Column("domain_adapter", sa.String(length=32), nullable=False, server_default="general"),
            sa.Column("seller_details_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("buyer_details_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("line_items_snapshot_json", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"),
            sa.Column("subtotal_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("discount_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tax_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tax_breakup_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("total_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("paid_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("balance_due_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="paid"),
            sa.Column("pdf_file_id", sa.Uuid(), nullable=True),
            sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["lead_record_id"], ["lead_records.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["quotation_id"], ["quotations.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["payment_transaction_id"], ["payment_transactions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["customer_profile_id"], ["customer_profiles.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["pdf_file_id"], ["generated_files.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "invoice_number", name="uq_business_invoice_tenant_num"),
        )
        op.create_index("ix_business_invoices_tenant_id", "business_invoices", ["tenant_id"])
        op.create_index("ix_business_invoices_lead_record_id", "business_invoices", ["lead_record_id"])
        op.create_index("ix_business_invoices_quotation_id", "business_invoices", ["quotation_id"])
        op.create_index("ix_business_invoices_payment_transaction_id", "business_invoices", ["payment_transaction_id"])
        op.create_index("ix_business_invoices_customer_profile_id", "business_invoices", ["customer_profile_id"])
        op.create_index("ix_business_invoices_invoice_number", "business_invoices", ["invoice_number"])
        op.create_index("ix_business_invoices_status", "business_invoices", ["status"])
        op.create_index("ix_business_invoices_issued_at", "business_invoices", ["issued_at"])

    if bind.dialect.name == "postgresql":
        for tbl in ("quotations", "quotation_line_items", "business_invoices"):
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
            op.execute(
                f"""
                CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                USING (
                    current_setting('app.is_superadmin', true) = 'true'
                    OR (
                        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
                        AND tenant_id::text = current_setting('app.current_tenant_id', true)
                    )
                )
                WITH CHECK (
                    current_setting('app.is_superadmin', true) = 'true'
                    OR (
                        NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL
                        AND tenant_id::text = current_setting('app.current_tenant_id', true)
                    )
                );
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    for tbl in ("business_invoices", "quotation_line_items", "quotations"):
        if bind.dialect.name == "postgresql":
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
        op.drop_table(tbl)
