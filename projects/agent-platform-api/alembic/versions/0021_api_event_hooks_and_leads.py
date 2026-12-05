"""Add ApiTool.event_hooks_json and LeadRecord table for universal AI lifecycle

Revision ID: 0021_api_event_hooks_and_leads
Revises: 0020_governance_rbac_ip_logs
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_api_event_hooks_and_leads"
down_revision: str | Sequence[str] | None = "0020_governance_rbac_ip_logs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "api_tools",
        sa.Column("event_hooks_json", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.create_table(
        "lead_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("customer_profile_id", sa.Uuid(), sa.ForeignKey("customer_profiles.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("agent_id", sa.Uuid(), sa.ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("conversation_id", sa.Uuid(), sa.ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("customer_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("contact_info", sa.String(255), nullable=False, server_default=""),
        sa.Column("source_channel", sa.String(32), nullable=False, server_default="web_public"),
        sa.Column("intent_type", sa.String(64), nullable=False, server_default="lead", index=True),
        sa.Column("ai_score", sa.String(16), nullable=False, server_default="warm", index=True),
        sa.Column("ai_analysis_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("budget_or_value", sa.String(120), nullable=False, server_default=""),
        sa.Column("follow_up_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("follow_up_channel", sa.String(32), nullable=False, server_default="whatsapp"),
        sa.Column("status", sa.String(32), nullable=False, server_default="new", index=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("lead_records")
    op.drop_column("api_tools", "event_hooks_json")
