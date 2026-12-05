"""Consolidate startup schema columns into Alembic migration

Revision ID: 0023_consolidate_schema_columns
Revises: 0022_strict_postgres_rls
Create Date: 2026-12-06
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0023_consolidate_schema_columns"
down_revision: str | Sequence[str] | None = "0022_strict_postgres_rls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATEMENTS = [
    "ALTER TABLE tenant_control_configs ADD COLUMN IF NOT EXISTS default_public_role VARCHAR(64) NOT NULL DEFAULT 'customer'",
    "ALTER TABLE ai_model_configs ADD COLUMN IF NOT EXISTS input_cost_per_1k_usd FLOAT NOT NULL DEFAULT 0.0005",
    "ALTER TABLE ai_model_configs ADD COLUMN IF NOT EXISTS output_cost_per_1k_usd FLOAT NOT NULL DEFAULT 0.0015",
    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS max_actions_per_run INTEGER NOT NULL DEFAULT 5",
    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS daily_cost_cap_inr FLOAT NOT NULL DEFAULT 100.0",
    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS allowed_tool_names_json JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS heartbeat_interval_minutes INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS runner_type VARCHAR(32) NOT NULL DEFAULT 'internal'",
    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS external_webhook_url VARCHAR(500) NOT NULL DEFAULT ''",
    "ALTER TABLE agent_schedule_configs ADD COLUMN IF NOT EXISTS external_secret VARCHAR(255) NOT NULL DEFAULT ''",
    "ALTER TABLE api_connections ADD COLUMN IF NOT EXISTS auth_in VARCHAR(16) NOT NULL DEFAULT 'header'",
    "ALTER TABLE api_connections ADD COLUMN IF NOT EXISTS vault_entry_id UUID",
    "ALTER TABLE api_connections ADD COLUMN IF NOT EXISTS spec_version VARCHAR(64) NOT NULL DEFAULT '1.0.0'",
    "ALTER TABLE api_connections ADD COLUMN IF NOT EXISTS security_schemes_json JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS requires_confirmation BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS response_mapping_json JSON NOT NULL DEFAULT '{}'",
    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS example_input_json JSON NOT NULL DEFAULT '{}'",
    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS example_output_json JSON NOT NULL DEFAULT '{}'",
    "ALTER TABLE api_tools ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS vault_entry_id UUID",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS discovered_resources_json JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS discovered_prompts_json JSON NOT NULL DEFAULT '[]'",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS tool_policies_json JSON NOT NULL DEFAULT '{}'",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS health_status VARCHAR(32) NOT NULL DEFAULT 'healthy'",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS consecutive_failures INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS circuit_state VARCHAR(16) NOT NULL DEFAULT 'closed'",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS avg_latency_ms INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS last_health_check_at TIMESTAMPTZ",
    "ALTER TABLE mcp_connections ADD COLUMN IF NOT EXISTS schema_version VARCHAR(64) NOT NULL DEFAULT '1'",
]


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for stmt in _STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    # Additive columns retained on downgrade to preserve existing tenant data
    pass
