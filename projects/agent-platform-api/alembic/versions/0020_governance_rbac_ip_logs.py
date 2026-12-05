"""Governance: Tenant block/read-only/timed-block, IP rules, read/add/edit RBAC & request/login logs

Revision ID: 0020_governance_rbac_ip_logs
Revises: 0019_membership_menu_permissions
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020_governance_rbac_ip_logs"
down_revision: str | Sequence[str] | None = "0019_membership_menu_permissions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tenants", sa.Column("allowed_ips_json", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("tenants", sa.Column("blocked_ips_json", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("tenants", sa.Column("superadmin_allowed_ips_json", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("tenants", sa.Column("superadmin_blocked_ips_json", sa.JSON(), nullable=False, server_default="[]"))

    op.add_column(
        "tenant_memberships",
        sa.Column("menu_permissions_json", sa.JSON(), nullable=False, server_default="{}"),
    )

    op.create_table(
        "login_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("email", sa.String(255), nullable=False, index=True),
        sa.Column("ip_address", sa.String(64), nullable=False, server_default="", index=True),
        sa.Column("user_agent", sa.String(500), nullable=False, server_default=""),
        sa.Column("status", sa.String(32), nullable=False, server_default="success", index=True),
        sa.Column("failure_reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
    )

    op.create_table(
        "api_request_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("actor_email", sa.String(255), nullable=False, server_default=""),
        sa.Column("method", sa.String(16), nullable=False, index=True),
        sa.Column("path", sa.String(500), nullable=False, index=True),
        sa.Column("status_code", sa.Integer(), nullable=False, index=True),
        sa.Column("ip_address", sa.String(64), nullable=False, server_default="", index=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("request_body_json", sa.JSON(), nullable=True),
        sa.Column("response_body_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
    )


def downgrade() -> None:
    op.drop_table("api_request_logs")
    op.drop_table("login_logs")
    op.drop_column("tenant_memberships", "menu_permissions_json")
    op.drop_column("tenants", "superadmin_blocked_ips_json")
    op.drop_column("tenants", "superadmin_allowed_ips_json")
    op.drop_column("tenants", "blocked_ips_json")
    op.drop_column("tenants", "allowed_ips_json")
    op.drop_column("tenants", "blocked_until")
