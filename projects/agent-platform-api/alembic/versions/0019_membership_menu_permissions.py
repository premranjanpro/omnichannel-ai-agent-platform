"""Phase 30 TenantMembership allowed_menus_json for Staff RBAC

Revision ID: 0019_membership_menu_permissions
Revises: 0018_role_scoped_rag_tools_flows
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_membership_menu_permissions"
down_revision: str | Sequence[str] | None = "0018_role_scoped_rag_tools_flows"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenant_memberships",
        sa.Column("allowed_menus_json", sa.JSON(), nullable=False, server_default='["*"]'),
    )


def downgrade() -> None:
    op.drop_column("tenant_memberships", "allowed_menus_json")
