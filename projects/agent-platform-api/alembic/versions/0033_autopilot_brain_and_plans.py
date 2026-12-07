"""Autopilot Business Brain v2, versioned setup plans, locks, questions, and capability matrix.

Revision ID: 0033_autopilot_brain_and_plans
Revises: 0032_autopilot_foundation
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033_autopilot_brain_and_plans"
down_revision: str | Sequence[str] | None = "0032_autopilot_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TENANT_TABLES = (
    "business_blueprints",
    "setup_plans",
    "setup_actions",
    "tenant_setup_locks",
    "setup_questions",
    "capability_matrix",
)


def upgrade() -> None:
    op.create_table(
        "business_blueprints",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("source_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("blueprint_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("evidence_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("overall_confidence", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "version", name="uq_tenant_blueprint_version"),
        if_not_exists=True,
    )
    op.create_index("ix_business_blueprints_tenant_id", "business_blueprints", ["tenant_id"], if_not_exists=True)

    op.create_table(
        "setup_plans",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("blueprint_id", sa.Uuid(), sa.ForeignKey("business_blueprints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("parent_plan_id", sa.Uuid(), sa.ForeignKey("setup_plans.id", ondelete="SET NULL"), nullable=True),
        sa.Column("base_blueprint_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("mode", sa.String(24), nullable=False, server_default="copilot"),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        if_not_exists=True,
    )
    op.create_index("ix_setup_plans_tenant_id", "setup_plans", ["tenant_id"], if_not_exists=True)

    op.create_table(
        "setup_actions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("setup_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("layer", sa.String(32), nullable=False, server_default="platform"),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("why", sa.Text(), nullable=False, server_default=""),
        sa.Column("effect_class", sa.String(32), nullable=False, server_default="write"),
        sa.Column("reversibility", sa.String(24), nullable=False, server_default="reversible"),
        sa.Column("risk", sa.String(24), nullable=False, server_default="review"),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False, server_default=""),
        sa.Column("depends_on_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("payload_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("applied_json", sa.JSON(), nullable=True),
        sa.Column("undo_json", sa.JSON(), nullable=True),
        sa.Column("compensation_json", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=False, server_default=""),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("applied_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("plan_id", "key", name="uq_plan_action_key"),
        if_not_exists=True,
    )
    op.create_index("ix_setup_actions_tenant_id", "setup_actions", ["tenant_id"], if_not_exists=True)
    op.create_index("ix_setup_actions_plan_id", "setup_actions", ["plan_id"], if_not_exists=True)

    op.create_table(
        "tenant_setup_locks",
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("holder", sa.String(120), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        if_not_exists=True,
    )

    op.create_table(
        "setup_questions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.Uuid(), sa.ForeignKey("setup_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False, server_default="text"),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("options_json", sa.JSON(), nullable=True),
        sa.Column("affects_actions_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("answer_json", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        if_not_exists=True,
    )
    op.create_index("ix_setup_questions_tenant_id", "setup_questions", ["tenant_id"], if_not_exists=True)

    op.create_table(
        "capability_matrix",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("blueprint_id", sa.Uuid(), sa.ForeignKey("business_blueprints.id", ondelete="SET NULL"), nullable=True),
        sa.Column("capability_key", sa.String(120), nullable=False),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("mode", sa.String(24), nullable=False, server_default="unavailable"),
        sa.Column("backing_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("missing_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "capability_key", name="uq_tenant_capability_key"),
        if_not_exists=True,
    )
    op.create_index("ix_capability_matrix_tenant_id", "capability_matrix", ["tenant_id"], if_not_exists=True)

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in _TENANT_TABLES:
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
            op.execute(
                f"CREATE POLICY {tbl}_tenant_isolation ON {tbl} "
                f"USING (tenant_id::text = current_setting('app.current_tenant_id', true));"
            )


def downgrade() -> None:
    for tbl in reversed(_TENANT_TABLES):
        op.drop_table(tbl)
