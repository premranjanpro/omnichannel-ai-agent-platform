"""Add is_public flag to ai_model_configs for superadmin model visibility control.

Revision ID: 0029_model_is_public
Revises: 0028_global_model_vault
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029_model_is_public"
down_revision: str | Sequence[str] | None = "0028_global_model_vault"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ai_model_configs", sa.Column("is_public", sa.Boolean(), nullable=False, server_default="false"))


def downgrade() -> None:
    op.drop_column("ai_model_configs", "is_public")
