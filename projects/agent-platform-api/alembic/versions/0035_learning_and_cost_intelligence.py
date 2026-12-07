"""Learning loop knowledge_gaps table and CostLedgerEntry category/plan_id columns.

Revision ID: 0035_learning_and_cost_intel
Revises: 0034_self_healing_and_traces
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035_learning_and_cost_intel"
down_revision: str | Sequence[str] | None = "0034_self_healing_and_traces"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    """Idempotent add_column: tables created by 0022 from current models already have these columns."""
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def upgrade() -> None:
    _add_column_if_missing("cost_ledger_entries", sa.Column("category", sa.String(24), nullable=False, server_default="llm"))
    _add_column_if_missing("cost_ledger_entries", sa.Column("plan_id", sa.Uuid(), nullable=True))
    op.create_index("ix_cost_ledger_entries_category", "cost_ledger_entries", ["category"], if_not_exists=True)

    op.create_table(
        "knowledge_gaps",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("normalized_key", sa.String(180), nullable=False),
        sa.Column("occurrences", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("sample_conversation_ids_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("source_reason", sa.String(48), nullable=False, server_default="low_confidence"),
        sa.Column("status", sa.String(24), nullable=False, server_default="new"),
        sa.Column("draft_answer", sa.Text(), nullable=False, server_default=""),
        sa.Column("requires_owner_review", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("resolved_document_id", sa.Uuid(), sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        if_not_exists=True,
    )
    op.create_index("ix_knowledge_gaps_tenant_id", "knowledge_gaps", ["tenant_id"], if_not_exists=True)
    op.create_index("ix_knowledge_gaps_normalized_key", "knowledge_gaps", ["normalized_key"], if_not_exists=True)

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE knowledge_gaps ENABLE ROW LEVEL SECURITY;")
        op.execute("DROP POLICY IF EXISTS knowledge_gaps_tenant_isolation ON knowledge_gaps;")
        op.execute(
            "CREATE POLICY knowledge_gaps_tenant_isolation ON knowledge_gaps "
            "USING (tenant_id::text = current_setting('app.current_tenant_id', true));"
        )


def downgrade() -> None:
    op.drop_table("knowledge_gaps")
    op.drop_index("ix_cost_ledger_entries_category", table_name="cost_ledger_entries")
    op.drop_column("cost_ledger_entries", "plan_id")
    op.drop_column("cost_ledger_entries", "category")
