"""Autopilot foundation columns on tenants, api_tools, and agent_schedule_configs.

Revision ID: 0032_autopilot_foundation
Revises: 0031_global_flow_rag_templates
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032_autopilot_foundation"
down_revision: str | Sequence[str] | None = "0031_global_flow_rag_templates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("automation_level", sa.String(24), nullable=False, server_default="copilot"))
    op.add_column("tenants", sa.Column("ui_mode", sa.String(24), nullable=False, server_default="simple"))
    op.add_column("tenants", sa.Column("autopilot_budget_inr", sa.Float(), nullable=False, server_default="50.0"))

    op.add_column("api_tools", sa.Column("capability_key", sa.String(120), nullable=False, server_default=""))
    op.add_column("api_tools", sa.Column("effect_class", sa.String(32), nullable=False, server_default="unknown"))

    op.add_column(
        "agent_schedule_configs",
        sa.Column("fallback_model_ids_json", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("agent_schedule_configs", "fallback_model_ids_json")
    op.drop_column("api_tools", "effect_class")
    op.drop_column("api_tools", "capability_key")
    op.drop_column("tenants", "autopilot_budget_inr")
    op.drop_column("tenants", "ui_mode")
    op.drop_column("tenants", "automation_level")
