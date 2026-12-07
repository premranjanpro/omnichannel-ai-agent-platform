"""Upgrade tenant_roles for unified staff/audience roles, limits, and Superadmin public/private global templates.

Revision ID: 0040_dynamic_role_governance
Revises: 0039_tenant_email_configs
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision = "0040_dynamic_role_governance"
down_revision = "0039_tenant_email_configs"
branch_labels = None
depends_on = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def upgrade() -> None:
    bind = op.get_bind()
    op.alter_column("tenant_roles", "tenant_id", existing_type=sa.Uuid(), nullable=True)

    _add_column_if_missing(
        "tenant_roles",
        sa.Column("role_scope", sa.String(length=24), nullable=False, server_default="audience"),
    )
    _add_column_if_missing(
        "tenant_roles",
        sa.Column("is_default_public", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    _add_column_if_missing(
        "tenant_roles",
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    _add_column_if_missing(
        "tenant_roles",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    _add_column_if_missing(
        "tenant_roles",
        sa.Column("template_public", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    _add_column_if_missing(
        "tenant_roles",
        sa.Column("menu_permissions_json", sa.JSON(), nullable=False, server_default="{}"),
    )
    _add_column_if_missing(
        "tenant_roles",
        sa.Column("limits_json", sa.JSON(), nullable=False, server_default="{}"),
    )
    _add_column_if_missing(
        "tenant_roles",
        sa.Column("source_template_id", sa.Uuid(), nullable=True),
    )

    existing_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("tenant_roles")}
    if "ix_tenant_roles_role_scope" not in existing_indexes:
        op.create_index("ix_tenant_roles_role_scope", "tenant_roles", ["role_scope"])

    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_global_role_template_key_ind
            ON tenant_roles (role_key, industry)
            WHERE tenant_id IS NULL;
            """
        )
        op.execute("ALTER TABLE tenant_roles ENABLE ROW LEVEL SECURITY;")
        op.execute("ALTER TABLE tenant_roles FORCE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS tenant_roles_tenant_isolation ON tenant_roles;")
        op.execute(
            """
            CREATE POLICY tenant_roles_tenant_isolation ON tenant_roles
            USING (
                current_setting('app.is_superadmin', true) = 'true'
                OR (tenant_id IS NULL AND template_public = true AND is_active = true)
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
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS uq_global_role_template_key_ind;")
        op.execute("DROP POLICY IF EXISTS tenant_roles_tenant_isolation ON tenant_roles;")
    op.drop_index("ix_tenant_roles_role_scope", table_name="tenant_roles")
    for col in (
        "source_template_id",
        "limits_json",
        "menu_permissions_json",
        "template_public",
        "is_active",
        "is_system",
        "is_default_public",
        "role_scope",
    ):
        op.drop_column("tenant_roles", col)
    op.alter_column("tenant_roles", "tenant_id", existing_type=sa.Uuid(), nullable=False)
