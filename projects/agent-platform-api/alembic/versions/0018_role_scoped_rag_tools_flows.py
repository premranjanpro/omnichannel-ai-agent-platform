"""Phase 29 Multi-Industry Roles & Role-Scoped RAG / Tools / Flows

Revision ID: 0018_role_scoped_rag_tools_flows
Revises: 0017_customer_password_field
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_role_scoped_rag_tools_flows"
down_revision: str | Sequence[str] | None = "0017_customer_password_field"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tenant_roles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_key", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("industry", sa.String(64), nullable=False, server_default="general"),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "role_key", name="uq_tenant_role_key"),
    )
    op.create_index("ix_tenant_roles_tenant_id", "tenant_roles", ["tenant_id"])

    op.add_column("knowledge_bases", sa.Column("audience_role", sa.String(64), nullable=False, server_default="all"))
    op.add_column("api_tools", sa.Column("audience_role", sa.String(64), nullable=False, server_default="all"))
    op.add_column("flows", sa.Column("audience_role", sa.String(64), nullable=False, server_default="all"))
    op.add_column("customer_profiles", sa.Column("audience_role", sa.String(64), nullable=False, server_default="customer"))


def downgrade() -> None:
    op.drop_column("customer_profiles", "audience_role")
    op.drop_column("flows", "audience_role")
    op.drop_column("api_tools", "audience_role")
    op.drop_column("knowledge_bases", "audience_role")
    op.drop_table("tenant_roles")
