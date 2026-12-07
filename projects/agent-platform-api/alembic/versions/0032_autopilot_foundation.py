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


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    """Idempotent add_column: tables created by 0022 from current models already have these columns."""
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def upgrade() -> None:
    _add_column_if_missing("tenants", sa.Column("automation_level", sa.String(24), nullable=False, server_default="copilot"))
    _add_column_if_missing("tenants", sa.Column("ui_mode", sa.String(24), nullable=False, server_default="simple"))
    _add_column_if_missing("tenants", sa.Column("autopilot_budget_inr", sa.Float(), nullable=False, server_default="50.0"))

    _add_column_if_missing("api_tools", sa.Column("capability_key", sa.String(120), nullable=False, server_default=""))
    _add_column_if_missing("api_tools", sa.Column("effect_class", sa.String(32), nullable=False, server_default="unknown"))

    _add_column_if_missing(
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
