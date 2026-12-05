"""Phase 12 PostgreSQL Row-Level Security (RLS) & pgvector readiness

Revision ID: 0009_postgres_rls
Revises: 0008_phase10_fde_ops
Create Date: 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_postgres_rls"
down_revision: str | Sequence[str] | None = "0008_phase10_fde_ops"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_SCOPED_TABLES = [
    "agents",
    "knowledge_bases",
    "documents",
    "document_chunks",
    "conversations",
    "messages",
    "api_connections",
    "api_tools",
    "flows",
    "flow_runs",
    "approval_requests",
    "secret_vault_entries",
    "whatsapp_channels",
    "voice_channels",
]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    for table in TENANT_SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY {table}_tenant_isolation ON {table}
            USING (
                current_setting('app.current_tenant_id', true) IS NULL
                OR current_setting('app.current_tenant_id', true) = ''
                OR tenant_id::text = current_setting('app.current_tenant_id', true)
            );
            """
        )


def downgrade() -> None:
    for table in reversed(TENANT_SCOPED_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table};")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
