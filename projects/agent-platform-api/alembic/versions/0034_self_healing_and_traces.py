"""Verified self-healing incident columns and execution intelligence trace columns.

Revision ID: 0034_self_healing_and_traces
Revises: 0033_autopilot_brain_and_plans
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034_self_healing_and_traces"
down_revision: str | Sequence[str] | None = "0033_autopilot_brain_and_plans"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    """Idempotent add_column: tables created by 0022 from current models already have these columns."""
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def upgrade() -> None:
    _add_column_if_missing("platform_incidents", sa.Column("error_code", sa.String(64), nullable=False, server_default=""))
    _add_column_if_missing("platform_incidents", sa.Column("repro_json", sa.JSON(), nullable=True))
    _add_column_if_missing("platform_incidents", sa.Column("diagnosis_json", sa.JSON(), nullable=True))
    _add_column_if_missing("platform_incidents", sa.Column("fix_options_json", sa.JSON(), nullable=True))
    _add_column_if_missing("platform_incidents", sa.Column("fix_state", sa.String(32), nullable=False, server_default="detected"))
    _add_column_if_missing("platform_incidents", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    _add_column_if_missing("platform_incidents", sa.Column("fixed_by", sa.String(24), nullable=False, server_default=""))

    _add_column_if_missing("tool_executions", sa.Column("selection_reason", sa.String(255), nullable=False, server_default=""))
    _add_column_if_missing("tool_executions", sa.Column("failure_class", sa.String(64), nullable=False, server_default=""))

    _add_column_if_missing("agent_execution_steps", sa.Column("selection_reason", sa.String(255), nullable=False, server_default=""))
    _add_column_if_missing("agent_execution_steps", sa.Column("failure_class", sa.String(64), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("agent_execution_steps", "failure_class")
    op.drop_column("agent_execution_steps", "selection_reason")
    op.drop_column("tool_executions", "failure_class")
    op.drop_column("tool_executions", "selection_reason")
    op.drop_column("platform_incidents", "fixed_by")
    op.drop_column("platform_incidents", "verified_at")
    op.drop_column("platform_incidents", "fix_state")
    op.drop_column("platform_incidents", "fix_options_json")
    op.drop_column("platform_incidents", "diagnosis_json")
    op.drop_column("platform_incidents", "repro_json")
    op.drop_column("platform_incidents", "error_code")
