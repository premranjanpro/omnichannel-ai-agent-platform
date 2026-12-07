"""Reconcile remaining schema drift (missing column, FKs, and ORM-declared indexes) for clean alembic check.

Revision ID: 0037_reconcile_schema_drift
Revises: 0036_conversation_feedback
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037_reconcile_schema_drift"
down_revision: str | Sequence[str] | None = "0036_conversation_feedback"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    if column.name not in existing:
        op.add_column(table, column)


def _add_fk_if_missing(
    constraint_name: str,
    source_table: str,
    referent_table: str,
    local_cols: list[str],
    remote_cols: list[str],
    *,
    ondelete: str | None = None,
) -> None:
    existing = sa.inspect(op.get_bind()).get_foreign_keys(source_table)
    for fk in existing:
        if fk.get("referred_table") == referent_table and fk.get("constrained_columns") == local_cols:
            return
    op.create_foreign_key(
        constraint_name,
        source_table,
        referent_table,
        local_cols,
        remote_cols,
        ondelete=ondelete,
    )


def upgrade() -> None:
    # 0. Allow nullable tenant_id on documents & document_chunks for global superadmin KB templates
    op.alter_column("documents", "tenant_id", existing_type=sa.Uuid(), nullable=True)
    op.alter_column("document_chunks", "tenant_id", existing_type=sa.Uuid(), nullable=True)

    # 1. Missing column on incremental upgrades
    _add_column_if_missing(
        "payment_gateway_configs",
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    # 2. Missing foreign keys on vault_entry_id columns
    _add_fk_if_missing(
        "fk_api_connections_vault_entry_id",
        "api_connections",
        "secret_vault_entries",
        ["vault_entry_id"],
        ["id"],
        ondelete="SET NULL",
    )
    _add_fk_if_missing(
        "fk_mcp_connections_vault_entry_id",
        "mcp_connections",
        "secret_vault_entries",
        ["vault_entry_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # 3. Missing single-column indexes declared on ORM models
    indexes = [
        ("ix_api_tools_audience_role", "api_tools", ["audience_role"]),
        ("ix_customer_profiles_audience_role", "customer_profiles", ["audience_role"]),
        ("ix_flows_audience_role", "flows", ["audience_role"]),
        ("ix_knowledge_bases_audience_role", "knowledge_bases", ["audience_role"]),
        ("ix_knowledge_gaps_status", "knowledge_gaps", ["status"]),
        ("ix_conversation_feedback_customer_profile_id", "conversation_feedback", ["customer_profile_id"]),
        ("ix_setup_actions_idempotency_key", "setup_actions", ["idempotency_key"]),
        ("ix_setup_actions_status", "setup_actions", ["status"]),
        ("ix_setup_plans_blueprint_id", "setup_plans", ["blueprint_id"]),
        ("ix_setup_plans_status", "setup_plans", ["status"]),
        ("ix_setup_questions_plan_id", "setup_questions", ["plan_id"]),
        ("ix_setup_questions_status", "setup_questions", ["status"]),
        ("ix_payment_gateway_configs_provider", "payment_gateway_configs", ["provider"]),
        ("ix_payment_links_scope", "payment_links", ["scope"]),
        ("ix_payment_links_status", "payment_links", ["status"]),
        ("ix_payment_transactions_gateway_config_id", "payment_transactions", ["gateway_config_id"]),
        ("ix_platform_incidents_error_code", "platform_incidents", ["error_code"]),
    ]
    for ix_name, tbl, cols in indexes:
        op.create_index(ix_name, tbl, cols, if_not_exists=True)


def downgrade() -> None:
    indexes = [
        ("ix_payment_transactions_gateway_config_id", "payment_transactions"),
        ("ix_platform_incidents_error_code", "platform_incidents"),
        ("ix_payment_links_status", "payment_links"),
        ("ix_payment_links_scope", "payment_links"),
        ("ix_payment_gateway_configs_provider", "payment_gateway_configs"),
        ("ix_setup_questions_status", "setup_questions"),
        ("ix_setup_questions_plan_id", "setup_questions"),
        ("ix_setup_plans_status", "setup_plans"),
        ("ix_setup_plans_blueprint_id", "setup_plans"),
        ("ix_setup_actions_status", "setup_actions"),
        ("ix_setup_actions_idempotency_key", "setup_actions"),
        ("ix_conversation_feedback_customer_profile_id", "conversation_feedback"),
        ("ix_knowledge_gaps_status", "knowledge_gaps"),
        ("ix_knowledge_bases_audience_role", "knowledge_bases"),
        ("ix_flows_audience_role", "flows"),
        ("ix_customer_profiles_audience_role", "customer_profiles"),
        ("ix_api_tools_audience_role", "api_tools"),
    ]
    for ix_name, tbl in indexes:
        op.drop_index(ix_name, table_name=tbl, if_exists=True)
