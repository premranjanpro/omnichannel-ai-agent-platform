"""Complete strict RLS on remaining tenant-scoped tables, add user MFA/rotation columns, and add composite indexes.

Revision ID: 0024_rls_complete_and_auth
Revises: 0023_consolidate_schema_columns
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024_rls_complete_and_auth"
down_revision: str | Sequence[str] | None = "0023_consolidate_schema_columns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REMAINING_TENANT_TABLES = [
    "agent_knowledge_bases",
    "email_drafts",
    "tenant_plugins",
    "ai_model_configs",
    "contacts",
    "generated_files",
    "broadcast_campaigns",
    "eval_suites",
    "payment_gateway_configs",
    "wallet_accounts",
    "wallet_ledger",
    "payment_links",
    "payment_transactions",
    "tenant_roles",
    "login_logs",
    "agent_run_logs",
    "channel_outbox",
    "tool_idempotency_records",
]


def _rls_sql(table: str) -> str:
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


def upgrade() -> None:
    op.add_column("users", sa.Column("must_rotate_password", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("mfa_secret_encrypted", sa.Text(), nullable=False, server_default=""))

    for table in REMAINING_TENANT_TABLES:
        policy_sql = _rls_sql(table).replace("'", "''")
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = '{table}' AND column_name = 'tenant_id'
                ) THEN
                    EXECUTE 'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY';
                    EXECUTE 'ALTER TABLE {table} FORCE ROW LEVEL SECURITY';
                    EXECUTE '{policy_sql}';
                END IF;
            END $$;
            """
        )

    # Grant non-superuser role access on existing tables if role exists
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agentos_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO agentos_app;
                GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO agentos_app;
            END IF;
        END $$;
        """
    )

    # Composite indexes for high-volume tenant-scoped queries
    op.create_index("ix_messages_tenant_created", "messages", ["tenant_id", "created_at"], unique=False, if_not_exists=True)
    op.create_index("ix_tool_exec_tenant_created", "tool_executions", ["tenant_id", "created_at"], unique=False, if_not_exists=True)
    op.create_index("ix_cost_ledger_tenant_created", "cost_ledger_entries", ["tenant_id", "created_at"], unique=False, if_not_exists=True)
    op.create_index("ix_outbox_status_retry", "channel_outbox", ["status", "next_retry_at"], unique=False, if_not_exists=True)
    op.create_index("ix_audit_logs_tenant_created", "audit_logs", ["tenant_id", "created_at"], unique=False, if_not_exists=True)


def downgrade() -> None:
    op.drop_index("ix_audit_logs_tenant_created", table_name="audit_logs", if_exists=True)
    op.drop_index("ix_outbox_status_retry", table_name="channel_outbox", if_exists=True)
    op.drop_index("ix_cost_ledger_tenant_created", table_name="cost_ledger_entries", if_exists=True)
    op.drop_index("ix_tool_exec_tenant_created", table_name="tool_executions", if_exists=True)
    op.drop_index("ix_messages_tenant_created", table_name="messages", if_exists=True)

    for table in reversed(REMAINING_TENANT_TABLES):
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = '{table}' AND column_name = 'tenant_id'
                ) THEN
                    EXECUTE 'DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}';
                    EXECUTE 'ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY';
                    EXECUTE 'ALTER TABLE {table} DISABLE ROW LEVEL SECURITY';
                END IF;
            END $$;
            """
        )

    op.drop_column("users", "mfa_secret_encrypted")
    op.drop_column("users", "mfa_enabled")
    op.drop_column("users", "must_rotate_password")
