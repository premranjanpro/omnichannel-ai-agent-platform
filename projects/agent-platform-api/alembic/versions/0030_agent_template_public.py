"""Add template_public and template_meta_json to agents for superadmin global templates.

Revision ID: 0030_agent_template_public
Revises: 0029_model_is_public
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_agent_template_public"
down_revision: str | Sequence[str] | None = "0029_model_is_public"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("agents", "tenant_id", existing_type=sa.Uuid(), nullable=True)
    op.add_column("agents", sa.Column("template_public", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("agents", sa.Column("template_meta_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("agents", "template_meta_json")
    op.drop_column("agents", "template_public")
    op.alter_column("agents", "tenant_id", existing_type=sa.Uuid(), nullable=False)
