"""Add P1 metadata columns (RAG doc metadata, ApiTool identity, MCP version/cost, CostLedger fields, VoiceCallEvent).

Revision ID: 0025_p1_core_channels_billing
Revises: 0024_rls_complete_and_auth
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_p1_core_channels_billing"
down_revision: str | Sequence[str] | None = "0024_rls_complete_and_auth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    """Idempotent add_column: tables created by 0022 from current models already have these columns."""
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def upgrade() -> None:
    op.add_column("documents", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("documents", sa.Column("checksum", sa.String(128), nullable=False, server_default=""))
    op.add_column("documents", sa.Column("source", sa.String(64), nullable=False, server_default="upload"))
    op.add_column("documents", sa.Column("owner", sa.String(255), nullable=False, server_default=""))
    op.add_column("documents", sa.Column("visibility", sa.String(32), nullable=False, server_default="tenant"))
    op.add_column("documents", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column("document_chunks", sa.Column("section_title", sa.String(255), nullable=False, server_default=""))
    op.add_column("document_chunks", sa.Column("paragraph_index", sa.Integer(), nullable=False, server_default="0"))

    op.add_column("api_tools", sa.Column("operation_id", sa.String(160), nullable=False, server_default=""))
    op.add_column("api_tools", sa.Column("schema_hash", sa.String(64), nullable=False, server_default=""))

    op.add_column("mcp_connections", sa.Column("server_version", sa.String(64), nullable=False, server_default=""))
    _add_column_if_missing("mcp_execution_logs", sa.Column("cost_inr", sa.Float(), nullable=False, server_default="0"))

    _add_column_if_missing("cost_ledger_entries", sa.Column("provider", sa.String(64), nullable=False, server_default=""))
    _add_column_if_missing("cost_ledger_entries", sa.Column("channel", sa.String(32), nullable=False, server_default=""))
    _add_column_if_missing("cost_ledger_entries", sa.Column("tool_name", sa.String(120), nullable=False, server_default=""))
    _add_column_if_missing("cost_ledger_entries", sa.Column("correlation_id", sa.String(64), nullable=False, server_default=""))
    _add_column_if_missing("cost_ledger_entries", sa.Column("idempotency_key", sa.String(128), nullable=True))
    op.create_index("ix_cost_ledger_idem", "cost_ledger_entries", ["idempotency_key"], unique=False, if_not_exists=True)

    op.create_table(
        "voice_call_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("call_id", sa.Uuid(), sa.ForeignKey("voice_calls.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("speaker", sa.String(16), nullable=False, server_default="caller"),
        sa.Column("transcript", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("voice_call_events")
    op.drop_index("ix_cost_ledger_idem", table_name="cost_ledger_entries", if_exists=True)
    for col in ("idempotency_key", "correlation_id", "tool_name", "channel", "provider"):
        op.drop_column("cost_ledger_entries", col)
    op.drop_column("mcp_execution_logs", "cost_inr")
    op.drop_column("mcp_connections", "server_version")
    op.drop_column("api_tools", "schema_hash")
    op.drop_column("api_tools", "operation_id")
    op.drop_column("document_chunks", "paragraph_index")
    op.drop_column("document_chunks", "section_title")
    for col in ("deleted_at", "visibility", "owner", "source", "checksum", "version"):
        op.drop_column("documents", col)
