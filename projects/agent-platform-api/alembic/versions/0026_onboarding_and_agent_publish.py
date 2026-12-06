"""Add tenant onboarding profile columns and agent publish/rollback snapshots.

Revision ID: 0026_onboarding_publish
Revises: 0025_p1_core_channels_billing
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_onboarding_publish"
down_revision: str | Sequence[str] | None = "0025_p1_core_channels_billing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("industry", sa.String(64), nullable=False, server_default="general"))
    op.add_column("tenants", sa.Column("timezone", sa.String(64), nullable=False, server_default="Asia/Kolkata"))
    op.add_column("tenants", sa.Column("language", sa.String(32), nullable=False, server_default="en"))
    op.add_column("tenants", sa.Column("description", sa.Text(), nullable=False, server_default=""))
    op.add_column("tenants", sa.Column("onboarding_completed", sa.Boolean(), nullable=False, server_default="false"))

    op.add_column("agents", sa.Column("published_version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("agents", sa.Column("published_snapshot_json", sa.JSON(), nullable=True))
    op.add_column("agents", sa.Column("previous_snapshot_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("agents", "previous_snapshot_json")
    op.drop_column("agents", "published_snapshot_json")
    op.drop_column("agents", "published_version")

    op.drop_column("tenants", "onboarding_completed")
    op.drop_column("tenants", "description")
    op.drop_column("tenants", "language")
    op.drop_column("tenants", "timezone")
    op.drop_column("tenants", "industry")
