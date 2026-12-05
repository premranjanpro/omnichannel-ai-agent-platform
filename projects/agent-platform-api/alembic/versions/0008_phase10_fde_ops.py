"""Phase 10 FDE Ops: tenant_usage_quotas and eval_suites

Revision ID: 0008_phase10_fde_ops
Revises: 0007_phase7_voice_livekit
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_phase10_fde_ops"
down_revision: str | Sequence[str] | None = "0007_phase7_voice_livekit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tenant_usage_quotas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("plan", sa.String(length=64), nullable=False),
        sa.Column("monthly_token_limit", sa.Integer(), nullable=False),
        sa.Column("tokens_used", sa.Integer(), nullable=False),
        sa.Column("voice_minutes_limit", sa.Integer(), nullable=False),
        sa.Column("voice_minutes_used", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id"),
    )
    op.create_index("ix_tenant_usage_quotas_tenant_id", "tenant_usage_quotas", ["tenant_id"])

    op.create_table(
        "eval_suites",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("test_cases_json", sa.JSON(), nullable=False),
        sa.Column("min_pass_rate", sa.Float(), nullable=False),
        sa.Column("last_pass_rate", sa.Float(), nullable=True),
        sa.Column("last_passed", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_eval_suites_tenant_id", "eval_suites", ["tenant_id"])
    op.create_index("ix_eval_suites_agent_id", "eval_suites", ["agent_id"])


def downgrade() -> None:
    op.drop_table("eval_suites")
    op.drop_table("tenant_usage_quotas")
