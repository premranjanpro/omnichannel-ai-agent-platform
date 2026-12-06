"""Strict default-deny PostgreSQL Row-Level Security (RLS) across all tenant-scoped tables

Revision ID: 0022_strict_postgres_rls
Revises: 0021_api_event_hooks_and_leads
Create Date: 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022_strict_postgres_rls"
down_revision: str | Sequence[str] | None = "0021_api_event_hooks_and_leads"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALL_TENANT_SCOPED_TABLES = [
    "tenant_memberships",
    "tenant_usage_quotas",
    "tenant_control_configs",
    "agents",
    "agent_schedule_configs",
    "agent_routines",
    "agent_delegation_rules",
    "agent_execution_runs",
    "agent_execution_steps",
    "knowledge_bases",
    "documents",
    "document_chunks",
    "ingestion_jobs",
    "conversations",
    "messages",
    "customer_profiles",
    "customer_memories",
    "lead_records",
    "api_connections",
    "api_tools",
    "agent_tools",
    "tool_executions",
    "mcp_connections",
    "mcp_execution_logs",
    "flows",
    "flow_runs",
    "approval_requests",
    "secret_vault_entries",
    "whatsapp_channels",
    "whatsapp_sessions",
    "whatsapp_templates",
    "voice_channels",
    "voice_calls",
    "platform_incidents",
    "cost_ledger_entries",
    "audit_logs",
    "api_request_logs",
]


def build_strict_rls_sql(table: str) -> str:
    """Return default-deny USING + WITH CHECK PostgreSQL RLS policy SQL for a tenant-scoped table."""
    return (
        f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}; "
        f"CREATE POLICY {table}_tenant_isolation ON {table} "
        "USING ("
        "  current_setting('app.is_superadmin', true) = 'true' "
        "  OR ("
        "    NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL "
        "    AND tenant_id::text = current_setting('app.current_tenant_id', true)"
        "  )"
        ") "
        "WITH CHECK ("
        "  current_setting('app.is_superadmin', true) = 'true' "
        "  OR ("
        "    NULLIF(current_setting('app.current_tenant_id', true), '') IS NOT NULL "
        "    AND tenant_id::text = current_setting('app.current_tenant_id', true)"
        "  )"
        ");"
    )


def _ensure_startup_only_tables() -> None:
    """Create tables that historically existed only via startup ``create_all``.

    Without this, ``alembic upgrade head`` fails on a fresh database (0023 ALTERs these tables)
    and the RLS loop below silently skips them, leaving them without tenant isolation policies.
    Uses ``checkfirst`` so existing databases are untouched.
    """
    from app.database.models import Base

    wanted = [
        "agent_schedule_configs",
        "agent_routines",
        "agent_delegation_rules",
        "agent_execution_runs",
        "agent_execution_steps",
        "agent_run_logs",
        "channel_outbox",
        "cost_ledger_entries",
        "mcp_execution_logs",
        "platform_default_configs",
        "platform_incidents",
        "tenant_control_configs",
        "tool_idempotency_records",
    ]
    tables = [Base.metadata.tables[name] for name in wanted if name in Base.metadata.tables]
    Base.metadata.create_all(bind=op.get_bind(), tables=tables, checkfirst=True)


def upgrade() -> None:
    _ensure_startup_only_tables()
    for table in ALL_TENANT_SCOPED_TABLES:
        policy_sql = build_strict_rls_sql(table).replace("'", "''")
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_name = '{table}'
                ) THEN
                    EXECUTE 'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY';
                    EXECUTE 'ALTER TABLE {table} FORCE ROW LEVEL SECURITY';
                    EXECUTE '{policy_sql}';
                END IF;
            END $$;
            """
        )


def downgrade() -> None:
    for table in reversed(ALL_TENANT_SCOPED_TABLES):
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_name = '{table}'
                ) THEN
                    EXECUTE 'DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}';
                    EXECUTE 'ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY';
                END IF;
            END $$;
            """
        )
