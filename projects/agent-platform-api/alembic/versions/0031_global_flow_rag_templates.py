"""Add industry and template_public to knowledge_bases and flows for global templates.

Revision ID: 0031_global_flow_rag_templates
Revises: 0030_agent_template_public
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_global_flow_rag_templates"
down_revision: str | Sequence[str] | None = "0030_agent_template_public"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("knowledge_bases", "tenant_id", existing_type=sa.Uuid(), nullable=True)
    op.add_column("knowledge_bases", sa.Column("industry", sa.String(64), nullable=False, server_default="general"))
    op.add_column("knowledge_bases", sa.Column("template_public", sa.Boolean(), nullable=False, server_default="false"))

    op.alter_column("flows", "tenant_id", existing_type=sa.Uuid(), nullable=True)
    op.add_column("flows", sa.Column("industry", sa.String(64), nullable=False, server_default="general"))
    op.add_column("flows", sa.Column("template_public", sa.Boolean(), nullable=False, server_default="false"))


def downgrade() -> None:
    op.drop_column("flows", "template_public")
    op.drop_column("flows", "industry")
    op.alter_column("flows", "tenant_id", existing_type=sa.Uuid(), nullable=False)

    op.drop_column("knowledge_bases", "template_public")
    op.drop_column("knowledge_bases", "industry")
    op.alter_column("knowledge_bases", "tenant_id", existing_type=sa.Uuid(), nullable=False)
