"""Add conversation session metadata and contextual post-chat feedback table.

Revision ID: 0036_conversation_feedback
Revises: 0035_learning_and_cost_intel
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036_conversation_feedback"
down_revision: str | Sequence[str] | None = "0035_learning_and_cost_intel"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    """Idempotent add_column for fresh DBs where 0022 creates tables from current models."""
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def upgrade() -> None:
    _add_column_if_missing("conversations", sa.Column("session_number", sa.Integer(), nullable=False, server_default="1"))
    _add_column_if_missing("conversations", sa.Column("session_summary", sa.Text(), nullable=False, server_default=""))
    _add_column_if_missing("conversations", sa.Column("feedback_state", sa.String(24), nullable=False, server_default="none"))
    _add_column_if_missing("conversations", sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "conversation_feedback",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.Uuid(), sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("customer_profile_id", sa.Uuid(), sa.ForeignKey("customer_profiles.id", ondelete="SET NULL"), nullable=True),
        sa.Column("external_user_id", sa.String(255), nullable=True),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column("dismissed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("prompt_question", sa.Text(), nullable=False, server_default=""),
        sa.Column("selected_tags_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("topic_label", sa.String(64), nullable=False, server_default="general"),
        sa.Column("sentiment", sa.String(24), nullable=False, server_default="neutral"),
        sa.Column("conversation_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        if_not_exists=True,
    )
    op.create_index("ix_conversation_feedback_tenant_id", "conversation_feedback", ["tenant_id"], if_not_exists=True)
    op.create_index("ix_conversation_feedback_agent_id", "conversation_feedback", ["agent_id"], if_not_exists=True)
    op.create_index("ix_conversation_feedback_external_user_id", "conversation_feedback", ["external_user_id"], if_not_exists=True)

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE conversation_feedback ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE conversation_feedback FORCE ROW LEVEL SECURITY")
        op.execute("DROP POLICY IF EXISTS conversation_feedback_tenant_isolation ON conversation_feedback")
        op.execute(
            "CREATE POLICY conversation_feedback_tenant_isolation ON conversation_feedback "
            "USING (current_setting('app.is_superadmin', true) = 'true' "
            "OR tenant_id::text = current_setting('app.current_tenant_id', true)) "
            "WITH CHECK (current_setting('app.is_superadmin', true) = 'true' "
            "OR tenant_id::text = current_setting('app.current_tenant_id', true))"
        )


def downgrade() -> None:
    op.drop_table("conversation_feedback")
    op.drop_column("conversations", "ended_at")
    op.drop_column("conversations", "feedback_state")
    op.drop_column("conversations", "session_summary")
    op.drop_column("conversations", "session_number")
