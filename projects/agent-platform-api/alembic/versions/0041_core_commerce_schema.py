"""Add Phase 1 Core Commerce tables (catalog_items, business_rules, agent_versions, tenant_api_keys) and upgrade lead_records.

Revision ID: 0041_core_commerce_schema
Revises: 0040_dynamic_role_governance
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0041_core_commerce_schema"
down_revision = "0040_dynamic_role_governance"
branch_labels = None
depends_on = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # 1. Upgrade lead_records into the universal deal/order/booking spine
    _add_column_if_missing("lead_records", sa.Column("reference_code", sa.String(length=64), nullable=False, server_default=""))
    _add_column_if_missing("lead_records", sa.Column("workflow_stage", sa.String(length=32), nullable=False, server_default="new"))
    _add_column_if_missing("lead_records", sa.Column("domain_adapter", sa.String(length=32), nullable=False, server_default="general"))
    _add_column_if_missing("lead_records", sa.Column("amount_minor", sa.Integer(), nullable=False, server_default="0"))
    _add_column_if_missing("lead_records", sa.Column("paid_minor", sa.Integer(), nullable=False, server_default="0"))
    _add_column_if_missing("lead_records", sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"))
    _add_column_if_missing("lead_records", sa.Column("external_ref_id", sa.String(length=120), nullable=False, server_default=""))
    _add_column_if_missing("lead_records", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
    _add_column_if_missing("lead_records", sa.Column("domain_payload_json", sa.JSON(), nullable=False, server_default="{}"))

    lead_indexes = {idx["name"] for idx in inspector.get_indexes("lead_records")}
    for idx_name, cols in [
        ("ix_lead_records_reference_code", ["reference_code"]),
        ("ix_lead_records_workflow_stage", ["workflow_stage"]),
        ("ix_lead_records_domain_adapter", ["domain_adapter"]),
        ("ix_lead_records_external_ref_id", ["external_ref_id"]),
    ]:
        if idx_name not in lead_indexes:
            op.create_index(idx_name, "lead_records", cols)

    # 2. catalog_items
    if not inspector.has_table("catalog_items"):
        op.create_table(
            "catalog_items",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column("item_type", sa.String(length=32), nullable=False, server_default="product"),
            sa.Column("sku_code", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("category", sa.String(length=80), nullable=False, server_default="general"),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("unit", sa.String(length=32), nullable=False, server_default="unit"),
            sa.Column("base_price_minor", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"),
            sa.Column("tax_rate_bps", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("hsn_sac_code", sa.String(length=32), nullable=False, server_default=""),
            sa.Column("stock_qty", sa.Integer(), nullable=True),
            sa.Column("checkout_mode", sa.String(length=32), nullable=False, server_default="quote_first"),
            sa.Column("install_url_android", sa.String(length=500), nullable=False, server_default=""),
            sa.Column("install_url_ios", sa.String(length=500), nullable=False, server_default=""),
            sa.Column("attributes_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "sku_code", name="uq_catalog_tenant_sku"),
        )
        op.create_index("ix_catalog_items_tenant_id", "catalog_items", ["tenant_id"])
        op.create_index("ix_catalog_items_item_type", "catalog_items", ["item_type"])
        op.create_index("ix_catalog_items_sku_code", "catalog_items", ["sku_code"])
        op.create_index("ix_catalog_items_category", "catalog_items", ["category"])
        op.create_index("ix_catalog_items_is_active", "catalog_items", ["is_active"])

    # 3. business_rules
    if not inspector.has_table("business_rules"):
        op.create_table(
            "business_rules",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column("name", sa.String(length=160), nullable=False),
            sa.Column("rule_type", sa.String(length=48), nullable=False),
            sa.Column("applies_to_item_type", sa.String(length=32), nullable=False, server_default="all"),
            sa.Column("description", sa.String(length=500), nullable=False, server_default=""),
            sa.Column("condition_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("action_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_business_rules_tenant_id", "business_rules", ["tenant_id"])
        op.create_index("ix_business_rules_rule_type", "business_rules", ["rule_type"])
        op.create_index("ix_business_rules_is_active", "business_rules", ["is_active"])

    # 4. agent_versions
    if not inspector.has_table("agent_versions"):
        op.create_table(
            "agent_versions",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column("agent_id", sa.Uuid(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="draft"),
            sa.Column("domain_adapter", sa.String(length=32), nullable=False, server_default="general"),
            sa.Column("spec_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
            sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("agent_id", "version", name="uq_agent_version_num"),
        )
        op.create_index("ix_agent_versions_tenant_id", "agent_versions", ["tenant_id"])
        op.create_index("ix_agent_versions_agent_id", "agent_versions", ["agent_id"])
        op.create_index("ix_agent_versions_status", "agent_versions", ["status"])

    # 5. tenant_api_keys
    if not inspector.has_table("tenant_api_keys"):
        op.create_table(
            "tenant_api_keys",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("tenant_id", sa.Uuid(), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("key_prefix", sa.String(length=24), nullable=False),
            sa.Column("key_hash", sa.String(length=128), nullable=False),
            sa.Column("role_scope", sa.String(length=32), nullable=False, server_default="operator"),
            sa.Column("scopes_json", sa.JSON(), nullable=False, server_default='["mcp:read"]'),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("key_hash"),
        )
        op.create_index("ix_tenant_api_keys_tenant_id", "tenant_api_keys", ["tenant_id"])
        op.create_index("ix_tenant_api_keys_key_prefix", "tenant_api_keys", ["key_prefix"])
        op.create_index("ix_tenant_api_keys_key_hash", "tenant_api_keys", ["key_hash"])
        op.create_index("ix_tenant_api_keys_is_active", "tenant_api_keys", ["is_active"])

    # 6. PostgreSQL RLS enforcement on all 4 new tenant-scoped tables
    if bind.dialect.name == "postgresql":
        for tbl in ("catalog_items", "business_rules", "agent_versions", "tenant_api_keys"):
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
    for tbl in ("tenant_api_keys", "agent_versions", "business_rules", "catalog_items"):
        if bind.dialect.name == "postgresql":
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
        op.drop_table(tbl)
    for col in (
        "domain_payload_json",
        "closed_at",
        "external_ref_id",
        "currency",
        "paid_minor",
        "amount_minor",
        "domain_adapter",
        "workflow_stage",
        "reference_code",
    ):
        op.drop_column("lead_records", col)
