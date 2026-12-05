"""Phase 22 Enterprise features: white-label branding, generated_files, broadcast_campaigns

Revision ID: 0013_enterprise_features
Revises: 0012_models_contacts_realtime
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_enterprise_features"
down_revision: str | Sequence[str] | None = "0012_models_contacts_realtime"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("brand_color", sa.String(length=32), nullable=False, server_default="#4f46e5"),
    )
    op.add_column(
        "tenants",
        sa.Column("brand_logo_url", sa.String(length=500), nullable=False, server_default=""),
    )
    op.add_column(
        "tenants",
        sa.Column("custom_domain", sa.String(length=255), nullable=False, server_default=""),
    )

    op.create_table(
        "generated_files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("storage_path", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_generated_files_tenant_id", "generated_files", ["tenant_id"])

    op.create_table(
        "broadcast_campaigns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("template_id", sa.Uuid(), nullable=True),
        sa.Column("recipients_json", sa.JSON(), nullable=False),
        sa.Column("sent_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["template_id"], ["whatsapp_templates.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_broadcast_campaigns_tenant_id", "broadcast_campaigns", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("broadcast_campaigns")
    op.drop_table("generated_files")
    op.drop_column("tenants", "custom_domain")
    op.drop_column("tenants", "brand_logo_url")
    op.drop_column("tenants", "brand_color")
