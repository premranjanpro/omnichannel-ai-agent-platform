"""Add capability_group and test health columns to api_tools.

Revision ID: 0027_api_capability_health
Revises: 0026_onboarding_publish
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_api_capability_health"
down_revision: str | Sequence[str] | None = "0026_onboarding_publish"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("api_tools", sa.Column("capability_group", sa.String(80), nullable=False, server_default="general"))
    op.add_column("api_tools", sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("api_tools", sa.Column("last_test_status", sa.String(32), nullable=False, server_default="untested"))


def downgrade() -> None:
    op.drop_column("api_tools", "last_test_status")
    op.drop_column("api_tools", "last_tested_at")
    op.drop_column("api_tools", "capability_group")
