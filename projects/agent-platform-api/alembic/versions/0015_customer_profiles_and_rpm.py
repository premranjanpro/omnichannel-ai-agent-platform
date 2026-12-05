"""Phase 26 CustomerProfile (Short & Long Memory) + Tenant API RPM Limit

Revision ID: 0015_customer_profiles_and_rpm
Revises: 0014_user_email_verified
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_customer_profiles_and_rpm"
down_revision: str | Sequence[str] | None = "0014_user_email_verified"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenant_usage_quotas",
        sa.Column("api_rpm_limit", sa.Integer(), nullable=False, server_default="120"),
    )
    op.create_table(
        "customer_profiles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_user_id", sa.String(255), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False, server_default="web_public"),
        sa.Column("display_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("email", sa.String(255), nullable=False, server_default=""),
        sa.Column("phone", sa.String(64), nullable=False, server_default=""),
        sa.Column("tags_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("preferences_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("short_memory_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("long_memory_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "external_user_id", name="uq_customer_tenant_ext"),
    )
    op.create_index("ix_customer_profiles_tenant_id", "customer_profiles", ["tenant_id"])
    op.create_index("ix_customer_profiles_external_user_id", "customer_profiles", ["external_user_id"])


def downgrade() -> None:
    op.drop_table("customer_profiles")
    op.drop_column("tenant_usage_quotas", "api_rpm_limit")
